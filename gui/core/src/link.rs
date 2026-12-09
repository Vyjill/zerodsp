//! The link thread to one live unit: sends queued commands one at a time over an [`zerodsp_link::Link`],
//! and polls the unit when idle.
//!
//! A command queued while an older one for the same control still waits replaces it: a drag sends
//! only what the unit can take. The thread reconnects by itself until the [`Link`] is dropped.

use std::collections::VecDeque;
use std::io;
use std::sync::{Arc, Condvar, Mutex, MutexGuard};
use std::thread;
use std::time::{Duration, Instant};

use zerodsp::{poll, Command, Param, Seq};
use serde::Serialize;

use crate::wire;

const REPLY_TIMEOUT: Duration = Duration::from_millis(500);
/// Gap between polls while nothing else is sent: ALLControl's median, see docs/wire-format.md.
const POLL_EVERY: Duration = Duration::from_millis(60);
/// Wait before connecting again after a failure.
const RETRY_EVERY: Duration = Duration::from_secs(2);
/// Unanswered polls in a row after which the unit counts as offline.
const SILENT_POLLS: u32 = 5;

/// What the GUI shows of a link.
#[derive(Clone, Debug, Default, PartialEq, Serialize)]
pub struct Status {
    /// Connected, and the unit answers.
    pub online: bool,
    /// Commands queued or waiting for their reply.
    pub pending: usize,
    /// Set frames the unit answered.
    pub answered: u64,
    /// Set frames that got no reply in time. The unit may or may not have applied them.
    pub unanswered: u64,
    /// The last problem, such as a refused connection or a missing reply. Cleared by the next success.
    pub error: Option<String>,
}

/// The link to one unit. Dropping it closes the connection.
pub struct Link {
    shared: Arc<Shared>,
}

struct Shared {
    state: Mutex<State>,
    wake: Condvar,
}

#[derive(Default)]
struct State {
    queue: VecDeque<Command>,
    in_flight: Option<Command>,
    status: Status,
    closed: bool,
}

type Key = (Param, zerodsp::Channel, Option<u8>);

fn key(cmd: &Command) -> Key {
    (cmd.param(), cmd.channel(), cmd.band())
}

impl Link {
    /// Starts a link to `address`: an IP address, a name, or `host:port`. The port is 50675 unless named.
    ///
    /// Returns an error only if `address` does not resolve. Connecting happens on the link's thread;
    /// [`Link::status`] reports how it goes.
    pub fn open(address: &str) -> Result<Link, String> {
        zerodsp_link::resolve(address).map_err(|e| format!("{address}: {e}"))?;
        let shared = Arc::new(Shared { state: Mutex::default(), wake: Condvar::new() });
        let worker = Arc::clone(&shared);
        let address = address.to_owned();
        thread::Builder::new()
            .name(format!("link {address}"))
            .spawn(move || run(&worker, &address))
            .map_err(|e| e.to_string())?;
        Ok(Link { shared })
    }

    /// Queues `commands`, in order. Each replaces a queued, unsent command for the same control.
    pub fn send(&self, commands: impl IntoIterator<Item = Command>) {
        let mut state = self.shared.lock();
        for cmd in commands {
            match state.queue.iter_mut().find(|queued| key(queued) == key(&cmd)) {
                Some(queued) => *queued = cmd,
                None => state.queue.push_back(cmd),
            }
        }
        drop(state);
        self.shared.wake.notify_all();
    }

    pub fn status(&self) -> Status {
        let state = self.shared.lock();
        Status { pending: state.queue.len() + usize::from(state.in_flight.is_some()), ..state.status.clone() }
    }
}

impl Drop for Link {
    fn drop(&mut self) {
        self.shared.lock().closed = true;
        self.shared.wake.notify_all();
    }
}

impl Shared {
    fn lock(&self) -> MutexGuard<'_, State> {
        self.state.lock().unwrap_or_else(|poisoned| poisoned.into_inner())
    }

    /// Waits until `until`, or until woken by a command or a close. Returns false once the link is closed.
    fn sleep(&self, until: Instant) -> bool {
        let mut state = self.lock();
        while !state.closed && state.queue.is_empty() {
            let left = until.saturating_duration_since(Instant::now());
            if left.is_zero() {
                break;
            }
            state = self.wake.wait_timeout(state, left).unwrap_or_else(|p| p.into_inner()).0;
        }
        !state.closed
    }
}

/// Connects to `address`, serves, and reconnects after a failure, until the link is closed.
fn run(shared: &Shared, address: &str) {
    loop {
        let result = zerodsp_link::Link::connect(address, REPLY_TIMEOUT).and_then(|conn| {
            let mut state = shared.lock();
            state.status.online = true;
            state.status.error = None;
            drop(state);
            serve(shared, conn)
        });
        let mut state = shared.lock();
        state.status.online = false;
        if let Err(e) = result {
            state.status.error = Some(e.to_string());
        }
        if state.closed {
            return;
        }
        drop(state);
        if !shared.sleep(Instant::now() + RETRY_EVERY) {
            return;
        }
    }
}

/// Sends queued commands, and polls while the queue is empty. Returns when the link closes or the connection fails.
fn serve(shared: &Shared, mut conn: zerodsp_link::Link) -> io::Result<()> {
    let (mut seq, mut silent, mut last) = (Seq::FIRST, 0, Instant::now());
    while shared.sleep(last + POLL_EVERY) {
        last = Instant::now();
        let next = {
            let mut state = shared.lock();
            state.in_flight = state.queue.pop_front();
            state.in_flight
        };
        let Some(cmd) = next else {
            let answered = conn.exchange(&poll(seq), seq)?.reply.is_some();
            seq = seq.next();
            silent = if answered { 0 } else { silent + 1 };
            shared.lock().status.online = silent < SILENT_POLLS;
            continue;
        };
        let frame = match cmd.encode(seq) {
            Ok(frame) => frame,
            Err(e) => {
                let mut state = shared.lock();
                state.in_flight = None;
                state.status.error = Some(format!("{}: {e}", wire::label(&cmd)));
                continue;
            }
        };
        let answered = match conn.exchange(&frame, seq) {
            Ok(answer) => answer.reply.is_some(),
            Err(e) => {
                let mut state = shared.lock();
                if let Some(cmd) = state.in_flight.take() {
                    if !state.queue.iter().any(|queued| key(queued) == key(&cmd)) {
                        state.queue.push_front(cmd);
                    }
                }
                return Err(e);
            }
        };
        seq = seq.next();
        silent = 0;
        let mut state = shared.lock();
        state.in_flight = None;
        state.status.online = true;
        if answered {
            state.status.answered += 1;
            state.status.error = None;
        } else {
            state.status.unanswered += 1;
            state.status.error = Some(format!("{}: no reply", wire::label(&cmd)));
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::{Read, Write};
    use std::net::TcpListener;
    use std::sync::mpsc;

    /// A fake unit on a free port. It answers every frame but the first `unanswered` set frames,
    /// and reports each set frame's command.
    fn fake_unit(unanswered: usize) -> (String, mpsc::Receiver<Command>) {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let address = listener.local_addr().unwrap().to_string();
        let (tx, rx) = mpsc::channel();
        thread::spawn(move || {
            let (mut stream, _) = listener.accept().unwrap();
            let (mut pending, mut buf, mut sets) = (Vec::new(), [0; 4096], 0);
            while let Ok(n @ 1..) = stream.read(&mut buf) {
                pending.extend_from_slice(&buf[..n]);
                let mut split = zerodsp::split(&pending);
                let frames: Vec<Vec<u8>> = split.by_ref().map(<[u8]>::to_vec).collect();
                pending = split.rest().to_vec();
                for frame in frames {
                    let seq = frame[frame.len() - 2];
                    if let Ok((cmd, _)) = Command::decode(&frame) {
                        sets += 1;
                        let _ = tx.send(cmd);
                        if sets <= unanswered {
                            continue;
                        }
                    }
                    let mut reply = vec![0x44, 0x44, 0x57, 0, 0, 0, 0, seq, 0x00, 0x1f];
                    reply.resize(41, 0x5a);
                    if stream.write_all(&reply).is_err() {
                        return;
                    }
                }
            }
        });
        (address, rx)
    }

    fn wait_for(link: &Link, done: impl Fn(&Status) -> bool) -> Status {
        let deadline = Instant::now() + Duration::from_secs(5);
        loop {
            let status = link.status();
            if done(&status) || Instant::now() > deadline {
                return status;
            }
            thread::sleep(Duration::from_millis(10));
        }
    }

    fn gain(n: u8, db: f64) -> Command {
        Command::Gain { ch: zerodsp::Channel::Out(n), db }
    }

    #[test]
    fn commands_reach_the_unit_in_order() {
        let (address, rx) = fake_unit(0);
        let link = Link::open(&address).unwrap();
        link.send([gain(1, -6.0), gain(2, -3.0)]);
        let got: Vec<Command> = rx.iter().take(2).collect();
        assert_eq!(got, [gain(1, -6.0), gain(2, -3.0)]);
        let status = wait_for(&link, |s| s.answered == 2 && s.pending == 0);
        assert_eq!((status.online, status.answered, status.unanswered, status.error), (true, 2, 0, None));
    }

    #[test]
    fn a_newer_command_replaces_a_queued_one_for_the_same_control() {
        let state = Shared { state: Mutex::default(), wake: Condvar::new() };
        let link = Link { shared: Arc::new(state) };
        link.send([gain(1, -1.0), gain(2, -2.0), gain(1, -3.0)]);
        let queued: Vec<Command> = link.shared.lock().queue.iter().copied().collect();
        assert_eq!(queued, [gain(1, -3.0), gain(2, -2.0)]);
    }

    #[test]
    fn a_missing_reply_is_counted_and_the_next_frame_still_goes() {
        let (address, rx) = fake_unit(1);
        let link = Link::open(&address).unwrap();
        link.send([gain(1, -6.0)]);
        assert_eq!(rx.recv_timeout(Duration::from_secs(5)).unwrap(), gain(1, -6.0));
        let status = wait_for(&link, |s| s.unanswered == 1);
        assert_eq!(status.error.as_deref(), Some("Out 1 gain: no reply"));
        link.send([gain(1, -7.0)]);
        let status = wait_for(&link, |s| s.answered == 1);
        assert_eq!((status.answered, status.error), (1, None));
    }

    #[test]
    fn a_refused_connection_is_reported() {
        let port = TcpListener::bind("127.0.0.1:0").unwrap().local_addr().unwrap().port();
        let link = Link::open(&format!("127.0.0.1:{port}")).unwrap();
        let status = wait_for(&link, |s| s.error.is_some());
        assert!(!status.online);
        assert!(status.error.is_some());
        assert!(Link::open("no-such-host.invalid").is_err());
    }
}
