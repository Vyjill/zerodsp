//! The session against the Python simulator (simulator/), over TCP: GUI edits must change the simulated unit.
//!
//! Skipped, with a message, when the simulator cannot start: no python3, or libzerodsp not built
//! (`make -C protocol lib`).

use std::io::{BufRead, BufReader, Write};
use std::path::Path;
use std::process::{Child, ChildStdin, ChildStdout, Command, Stdio};
use std::thread;
use std::time::{Duration, Instant};

use zerodsp_core::model::Model;
use zerodsp_core::session::{Change, Op, Session};
use serde_json::{json, Value};

struct Simulator {
    child: Child,
    stdin: ChildStdin,
    stdout: BufReader<ChildStdout>,
    address: String,
}

impl Simulator {
    /// Starts `python3 -m zerodsp_sim --headless` on a free port. Returns None if it does not start.
    fn start() -> Option<Simulator> {
        let repo = Path::new(env!("CARGO_MANIFEST_DIR")).join("../..");
        let path = std::env::join_paths([repo.join("protocol/python"), repo.join("simulator")]).ok()?;
        let mut child = Command::new("python3")
            .args(["-m", "zerodsp_sim", "--headless", "-l", "127.0.0.1:0"])
            .env("PYTHONPATH", path)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .ok()?;
        let stdin = child.stdin.take()?;
        let mut stdout = BufReader::new(child.stdout.take()?);
        let mut first = String::new();
        stdout.read_line(&mut first).ok()?;
        let Some(address) = first.trim().strip_prefix("AD42 simulator listening on ") else {
            let _ = child.kill();
            let mut why = String::new();
            let _ = std::io::Read::read_to_string(&mut child.stderr.take()?, &mut why);
            eprintln!("skipped: the simulator did not start: {}", why.lines().last().unwrap_or("no output"));
            return None;
        };
        let address = address.to_owned();
        Some(Simulator { child, stdin, stdout, address })
    }

    /// Asks for the state. Returns every line printed since the last call, up to the state's closing blank line.
    fn lines(&mut self) -> Vec<String> {
        self.stdin.write_all(b"\n").unwrap();
        self.stdin.flush().unwrap();
        let mut lines = Vec::new();
        loop {
            let mut line = String::new();
            assert!(self.stdout.read_line(&mut line).unwrap() > 0, "the simulator exited");
            let line = line.trim_end_matches('\n').to_owned();
            if line.is_empty() {
                return lines;
            }
            lines.push(line);
        }
    }
}

impl Drop for Simulator {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

fn set(s: &mut Session, id: &str, pointer: &str, value: Value) {
    s.apply(id, Op::Set { pointer: pointer.into(), value }).unwrap();
}

/// Waits until unit `id` has sent everything, then returns its counts of answered and unanswered frames.
fn settle(s: &Session, id: &str) -> (u64, u64) {
    let deadline = Instant::now() + Duration::from_secs(10);
    loop {
        let link = s.view(id).unwrap().link.unwrap();
        if link.status.online && link.status.pending == 0 || Instant::now() > deadline {
            return (link.status.answered, link.status.unanswered);
        }
        thread::sleep(Duration::from_millis(20));
    }
}

/// Returns the simulator's state row of a channel, as `zerodsp_sim.core.render` prints it.
fn row(name: &str, gain: &str, delay: &str, mute: &str, polarity: &str, link: &str) -> String {
    format!("{name:<6}{gain:>9}{delay:>10}  {mute:<6}{polarity:<10}{link}")
}

#[test]
fn gui_edits_change_the_simulated_unit() {
    let Some(mut sim) = Simulator::start() else { return };
    let mut s = Session::mock();
    let id = s.connect(&sim.address, Model::AD42, true).unwrap();

    set(&mut s, &id, "/program/outputs/0/mute", json!(true));
    set(&mut s, &id, "/program/outputs/0/gain_db", json!(-6.5));
    let band = "/program/outputs/0/peq/2";
    let changes = vec![
        Change { pointer: format!("{band}/freq_hz"), value: json!(500) },
        Change { pointer: format!("{band}/gain_db"), value: json!(-6) },
    ];
    s.apply(&id, Op::SetMany { changes }).unwrap();
    set(&mut s, &id, "/program/output_links/0", json!(true));
    set(&mut s, &id, "/program/inputs/3/delay_ms", json!(2.5));
    assert_eq!(settle(&s, &id), (9, 0), "mute, gain, freq, gain, link, Out 2 gain, freq and gain, In 4 delay");
    s.apply(&id, Op::Undo).unwrap();
    assert_eq!(settle(&s, &id), (10, 0), "the undo sends In 4 delay back to 0");

    let lines = sim.lines();
    let frames = lines.iter().filter(|l| l.starts_with("c1 > ")).count();
    assert_eq!(frames, 10, "{lines:#?}");
    for expected in [
        row("in4", "0 dB", "0 ms", "off", "-", "off"),
        row("out1", "-6.5 dB", "0 ms", "on", "normal", "on"),
        row("out2", "-6.5 dB", "0 ms", "off", "normal", "on"),
        "  out1.eq3 freq=500 gain=-6".to_owned(),
        "  out2.eq3 freq=500 gain=-6".to_owned(),
    ] {
        assert!(lines.contains(&expected), "missing {expected:?} in {lines:#?}");
    }
}
