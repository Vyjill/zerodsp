//! `admark sim`: a simulated unit on TCP. Prints each frame it receives, in hex and as `set` words,
//! applies it to a [`Unit`], and answers it as a unit does. See README.md, "Test without a unit".

use std::io::{self, Read, Write};
use std::net::{TcpListener, TcpStream};
use std::sync::{Arc, Mutex, PoisonError};
use std::thread;

use admark::{Command, Error, Seq};

use crate::args::{is_poll, show, spaced, value_name};
use crate::unit::{Model, Unit};

/// Body of the most common reply in the captures, to a poll. Not decoded: every reply carries it as is.
const REPLY_BODY: [u8; 31] = [
    0xe8, 0x2b, 0xc6, 0x6d, 0xd5, 0x84, 0x61, 0x11, 0x10, 0x26, 0x6d, 0x32, 0x63, 0x34, 0x4d, 0x2b, 0x36, 0x5a, 0x17,
    0x2d, 0x7b, 0xea, 0xd3, 0xb1, 0x53, 0x80, 0x27, 0x40, 0x17, 0x5a, 0x0e,
];
/// Hex width of a 19-byte frame, the longest the library builds: frame lines align up to it.
const HEX_WIDTH: usize = 19 * 3 - 1;

/// What the simulator does with one frame.
#[derive(Debug, PartialEq)]
pub struct Outcome {
    /// What the frame says and does, after its hex: `out1 mute=on   (was off)`.
    pub text: String,
    pub reply: Option<Vec<u8>>,
    pub poll: bool,
}

/// Listens on `addr` and serves every connection, each on its own thread, against one shared unit of `model`.
/// Prints one line per frame and per connection. Prints polls and replies too if `verbose`.
/// Each line on stdin prints the state. Returns only if `addr` cannot be bound.
pub fn serve(addr: &str, model: Model, verbose: bool) -> io::Result<()> {
    let listener = TcpListener::bind(addr)?;
    println!("{} simulator listening on {}", model.name(), listener.local_addr()?);
    println!("Enter prints the state. Ctrl-C stops.");
    let unit = Arc::new(Mutex::new(Unit::new(model)));
    let shown = Arc::clone(&unit);
    thread::spawn(move || {
        for _ in io::stdin().lines().map_while(Result::ok) {
            print!("{}", lock(&shown).render());
        }
    });
    for (id, stream) in (1..).zip(listener.incoming()) {
        match stream {
            Ok(stream) => {
                let unit = Arc::clone(&unit);
                thread::spawn(move || connection(id, stream, &unit, verbose));
            }
            Err(e) => println!("c{id} not accepted: {e}"),
        }
    }
    Ok(())
}

/// Serves connection number `id` until the client closes it.
fn connection(id: usize, mut stream: TcpStream, unit: &Mutex<Unit>, verbose: bool) {
    let peer = stream.peer_addr().map_or_else(|e| e.to_string(), |a| a.to_string());
    println!("c{id} connected from {peer}");
    let _ = stream.set_nodelay(true);
    let (mut pending, mut buf) = (Vec::new(), [0; 4096]);
    let (mut last, mut frames, mut polls) = (None, 0, 0);
    let end = loop {
        let n = match stream.read(&mut buf) {
            Ok(0) => break "closed".to_string(),
            Ok(n) => n,
            Err(e) if e.kind() == io::ErrorKind::Interrupted => continue,
            Err(e) => break e.to_string(),
        };
        pending.extend_from_slice(&buf[..n]);
        let mut split = admark::split(&pending);
        for frame in split.by_ref() {
            let out = handle(&mut lock(unit), frame, last);
            last = Seq::new(frame[frame.len() - 2]).ok();
            if out.poll {
                polls += 1;
            } else {
                frames += 1;
            }
            if verbose || !out.poll {
                println!("c{id} > {:HEX_WIDTH$}   {}", spaced(frame), out.text);
            }
            if let Some(reply) = &out.reply {
                if verbose {
                    println!("c{id} < {}", spaced(reply));
                }
                if let Err(e) = stream.write_all(reply) {
                    println!("c{id} reply not sent: {e}");
                }
            }
        }
        pending = split.rest().to_vec();
    };
    let tail = if pending.is_empty() { String::new() } else { format!(", {} bytes left over", pending.len()) };
    println!("c{id} {end}: {}, {}{tail}", count(frames, "frame"), count(polls, "poll"));
}

/// Returns `n` and `what`, plural unless `n` is 1: `3 frames`.
fn count(n: usize, what: &str) -> String {
    format!("{n} {what}{}", if n == 1 { "" } else { "s" })
}

/// Handles `frame`, one whole frame of a connection whose previous frame carried sequence byte `last`.
///
/// A set frame changes `unit` and is answered. A poll, or a well-formed frame the library does not read,
/// is answered and changes nothing. A malformed frame, or a sequence byte of 00 or ff, gets no reply:
/// what the real unit does then is not known.
pub fn handle(unit: &mut Unit, frame: &[u8], last: Option<Seq>) -> Outcome {
    let seq = frame.len().checked_sub(2).and_then(|i| Seq::new(frame[i]).ok());
    let poll = is_poll(frame);
    let (mut text, answered) = match Command::decode(frame) {
        Ok((cmd, _)) => {
            let old = unit.apply(cmd);
            let effect = if old == cmd { "(unchanged)".to_string() } else { format!("(was {})", value_name(&old)) };
            (format!("{}   {effect}", show(&cmd)), true)
        }
        Err(_) if poll => ("# poll".to_string(), true),
        Err(e @ (Error::Frame | Error::Seq)) => (format!("{e}: no reply"), false),
        Err(e) => (format!("not read: {e}"), true),
    };
    match (seq, last.map(Seq::next)) {
        (Some(got), Some(want)) if got != want => text += &format!("   sequence jump: expected {:02x}", want.get()),
        _ => {}
    }
    Outcome { text, reply: seq.filter(|_| answered).map(reply), poll }
}

/// Returns the reply to the request with sequence byte `seq`. Its header follows docs/wire-format.md,
/// "What the DSP sends back"; its body is `REPLY_BODY`.
pub fn reply(seq: Seq) -> Vec<u8> {
    let mut r = vec![b'D', b'D', b'W', 0, 0, 0, 0, seq.get()];
    r.extend_from_slice(&(REPLY_BODY.len() as u16).to_be_bytes());
    r.extend_from_slice(&REPLY_BODY);
    r
}

/// Locks `unit`. A thread that panicked holding the lock left a whole state: each change is one assignment.
fn lock(unit: &Mutex<Unit>) -> std::sync::MutexGuard<'_, Unit> {
    unit.lock().unwrap_or_else(PoisonError::into_inner)
}

#[cfg(test)]
mod tests {
    use super::*;
    use admark::Channel::Out;

    fn seq(byte: u8) -> Seq {
        Seq::new(byte).unwrap()
    }

    fn unit() -> Unit {
        Unit::new(Model::Ad42)
    }

    #[test]
    fn a_set_frame_changes_the_state_and_is_answered() {
        let mut u = unit();
        let frame = Command::Mute { ch: Out(1), on: true }.encode(seq(1)).unwrap();
        let out = handle(&mut u, &frame, None);
        assert_eq!(out.text, "out1 mute=on   (was off)");
        assert_eq!(out.reply, Some(reply(seq(1))));
        assert!(!out.poll);
        assert_eq!(handle(&mut u, &frame, None).text, "out1 mute=on   (unchanged)");
    }

    #[test]
    fn a_poll_is_answered_and_changes_nothing() {
        let mut u = unit();
        let out = handle(&mut u, &admark::poll(seq(0x8b)), None);
        assert_eq!((out.text.as_str(), out.poll), ("# poll", true));
        assert_eq!(admark::reply_seq(&out.reply.unwrap()), Ok(seq(0x8b)));
        assert_eq!(u, unit());
    }

    #[test]
    fn a_frame_the_library_does_not_read_is_answered() {
        // The 24-byte EQ message of docs/wire-format.md, "Messages not decoded yet".
        let frame = admark_hex("00 13 44 4a ed 2a 67 cf fb 2a 63 13 ba 81 c8 16 64 32 4d fd 00 ff 60 e5");
        let out = handle(&mut unit(), &frame, None);
        assert_eq!(out.text, "not read: frame form not supported by this library");
        assert_eq!(admark::reply_seq(&out.reply.unwrap()), Ok(seq(0x60)));
    }

    #[test]
    fn a_malformed_frame_gets_no_reply() {
        let mut frame = admark::poll(seq(1)).to_vec();
        frame[8] ^= 1;
        let out = handle(&mut unit(), &frame, None);
        assert_eq!((out.text.as_str(), out.reply), ("malformed frame: no reply", None));
    }

    #[test]
    fn a_sequence_jump_is_reported_and_answered() {
        let out = handle(&mut unit(), &admark::poll(seq(5)), Some(seq(2)));
        assert_eq!(out.text, "# poll   sequence jump: expected 03");
        assert!(out.reply.is_some());
        assert_eq!(handle(&mut unit(), &admark::poll(seq(1)), Some(seq(0xfe))).text, "# poll");
    }

    #[test]
    fn reply_matches_the_captured_header() {
        let r = reply(seq(0x20));
        assert_eq!(r.len(), 41);
        assert_eq!(admark::reply_len(&r), Some(41));
        assert_eq!(admark::reply_seq(&r), Ok(seq(0x20)));
    }

    fn admark_hex(text: &str) -> Vec<u8> {
        crate::args::hex(text).unwrap()
    }
}
