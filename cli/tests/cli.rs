//! The `admark` binary against a fake unit on 127.0.0.1: frames sent, replies matched, exit codes.

use std::io::{BufRead, BufReader, Lines, Read, Write};
use std::net::TcpListener;
use std::process::{self, Child, ChildStdout, Output, Stdio};
use std::thread::{self, JoinHandle};

use admark::Channel::Out;
use admark::{Command, Seq};

/// Returns a reply to sequence byte `seq`, with the header of the most common reply in the captures.
fn reply(seq: u8) -> Vec<u8> {
    let mut r = vec![0x44, 0x44, 0x57, 0x00, 0x00, 0x00, 0x00, seq, 0x00, 0x1f];
    r.resize(41, 0x5a);
    r
}

fn seq_of(frame: &[u8]) -> u8 {
    frame[frame.len() - 2]
}

/// Starts a fake unit that accepts one connection and answers the i-th frame with `respond(i, frame)`.
/// Returns its address, and a handle that yields every frame received once the client hangs up.
fn unit(respond: impl Fn(usize, &[u8]) -> Vec<u8> + Send + 'static) -> (String, JoinHandle<Vec<Vec<u8>>>) {
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let addr = listener.local_addr().unwrap().to_string();
    let handle = thread::spawn(move || {
        let (mut sock, _) = listener.accept().unwrap();
        let (mut got, mut pending, mut buf) = (Vec::new(), Vec::new(), [0; 1024]);
        loop {
            let n = sock.read(&mut buf).unwrap_or(0);
            if n == 0 {
                return got;
            }
            pending.extend_from_slice(&buf[..n]);
            let mut frames = admark::split(&pending);
            let whole: Vec<Vec<u8>> = frames.by_ref().map(<[u8]>::to_vec).collect();
            pending = frames.rest().to_vec();
            for frame in whole {
                let _ = sock.write_all(&respond(got.len(), &frame));
                got.push(frame);
            }
        }
    });
    (addr, handle)
}

/// Runs `admark args` with `stdin` and no `ADMARK_HOST`.
fn admark_in(args: &[&str], stdin: &str) -> Output {
    let mut child = process::Command::new(env!("CARGO_BIN_EXE_admark"))
        .args(args)
        .env_remove("ADMARK_HOST")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    // The child may exit without reading stdin.
    let _ = child.stdin.take().unwrap().write_all(stdin.as_bytes());
    child.wait_with_output().unwrap()
}

fn admark(args: &[&str]) -> Output {
    admark_in(args, "")
}

fn out(o: &Output) -> String {
    String::from_utf8_lossy(&o.stdout).into_owned()
}

fn err(o: &Output) -> String {
    String::from_utf8_lossy(&o.stderr).into_owned()
}

#[test]
fn set_sends_each_field_to_every_target_and_exits_0() {
    let (addr, unit) = unit(|_, f| reply(seq_of(f)));
    let o = admark(&["-H", &addr, "set", "out1", "out2", "mute=on", "gain=-6"]);
    assert_eq!(o.status.code(), Some(0), "{}", err(&o));
    let got: Vec<_> = unit.join().unwrap().iter().map(|f| Command::decode(f).unwrap()).collect();
    let want = [
        Command::Mute { ch: Out(1), on: true },
        Command::Mute { ch: Out(2), on: true },
        Command::Gain { ch: Out(1), db: -6.0 },
        Command::Gain { ch: Out(2), db: -6.0 },
    ];
    let seqs = (1..=4).map(|s| Seq::new(s).unwrap());
    assert_eq!(got, want.into_iter().zip(seqs).collect::<Vec<_>>());
}

#[test]
fn a_missing_reply_is_reported_the_rest_is_sent_and_it_exits_3() {
    let (addr, unit) = unit(|i, f| if i == 0 { vec![] } else { reply(seq_of(f)) });
    let o = admark(&["-H", &addr, "-t", "100", "set", "out1", "mute=on", "gain=-6"]);
    assert_eq!(o.status.code(), Some(3));
    assert!(err(&o).contains("admark: out1 mute=on: no reply within 100 ms\n"), "{}", err(&o));
    assert!(err(&o).ends_with("admark: 1 of 2 frames got no reply\n"), "{}", err(&o));
    assert_eq!(unit.join().unwrap().len(), 2);
}

#[test]
fn a_stray_reply_is_skipped_and_shown_with_v() {
    let (addr, unit) = unit(|_, f| [reply(0x7f), reply(seq_of(f))].concat());
    let o = admark(&["-H", &addr, "-v", "set", "out1", "mute=on"]);
    assert_eq!(o.status.code(), Some(0), "{}", err(&o));
    let lines: Vec<_> = err(&o).lines().map(str::to_owned).collect();
    assert_eq!(lines.len(), 3, "{lines:?}");
    assert!(
        lines[0].starts_with("> 00 0b 44 4a ed 2a 65 d9 fb 2a 62 fd 00 ff 01") && lines[0].ends_with("out1 mute=on")
    );
    assert!(lines[1].starts_with("< 44 44 57 00 00 00 00 7f") && lines[1].ends_with("(stray)"));
    assert!(lines[2].starts_with("< 44 44 57 00 00 00 00 01"));
    unit.join().unwrap();
}

#[test]
fn a_malformed_reply_exits_2() {
    let (addr, _unit) = unit(|_, f| [b"XDW".as_slice(), &reply(seq_of(f))[3..]].concat());
    let o = admark(&["-H", &addr, "set", "out1", "mute=on"]);
    assert_eq!(o.status.code(), Some(2));
    assert!(err(&o).contains("malformed reply: 58 44 57"), "{}", err(&o));
}

#[test]
fn an_unreachable_unit_exits_2() {
    let closed = TcpListener::bind("127.0.0.1:0").unwrap().local_addr().unwrap().to_string();
    let o = admark(&["-H", &closed, "set", "out1", "mute=on"]);
    assert_eq!(o.status.code(), Some(2));
    assert!(err(&o).starts_with(&format!("admark: {closed}: ")), "{}", err(&o));
}

/// A connection attempt to the closed port 1 would exit with 2: exit 1 shows nothing was sent.
#[test]
fn errors_found_before_sending_exit_1() {
    let cases: [&[&str]; 6] = [
        &["set"],
        &["bogus"],
        &["-H", "127.0.0.1:1", "set", "out1", "gain=99"],
        &["-H", "127.0.0.1:1", "set", "out1", "mute=on", "mute=off"],
        &["-H", "127.0.0.1:1", "set", "-f", "/nonexistent"],
        &["set", "out1", "mute=on"],
    ];
    for args in cases {
        let o = admark(args);
        assert_eq!(o.status.code(), Some(1), "{args:?}: {}", err(&o));
        assert!(out(&o).is_empty(), "{args:?}");
    }
    assert!(err(&admark(&["set", "out1", "mute=on"])).contains("pass -H or set ADMARK_HOST"));
    assert_eq!(admark(&["--help"]).status.code(), Some(0));
}

#[test]
fn set_file_reports_the_failing_line() {
    let o = admark_in(&["set", "-n", "-f", "-"], "# show\nout1 mute=on\nout1 gain=x\n");
    assert_eq!(o.status.code(), Some(1));
    assert_eq!(err(&o), "admark: -:3: out1 gain=x: expected a number\n");
}

#[test]
fn dry_run_prints_the_readme_example() {
    let readme = include_str!("../README.md");
    let cmd = "$ admark set -n out1.eq1 type=bell freq=440 q=1.7 gain=-3\n";
    let example = readme.split(cmd).nth(1).and_then(|s| s.split("```").next()).expect("example in README.md");
    let o = admark(&["set", "-n", "out1.eq1", "type=bell", "freq=440", "q=1.7", "gain=-3"]);
    assert_eq!(o.status.code(), Some(0), "{}", err(&o));
    assert_eq!(out(&o), example);
}

#[test]
fn decode_output_replays_with_set() {
    let o = admark(&["decode", "00 0c 44 4a", "ed2562d77b2a98a3fd00ff1ca1", "000444 4afd00ff8b29"]);
    assert_eq!((o.status.code(), out(&o).as_str()), (Some(0), "in1 gain=-11\n# poll\n"));

    // frames.hex also holds frame forms the library does not read: decode reports them and exits 1.
    let decoded = admark_in(&["decode"], include_str!("../../protocol/tests/data/frames.hex"));
    assert_eq!(decoded.status.code(), Some(1));
    assert!(err(&decoded).ends_with("admark: 58 frames not read\n"), "{}", err(&decoded));
    let text = out(&decoded);
    let replay = admark_in(&["set", "-n", "--force", "--unverified", "-f", "-"], &text);
    assert_eq!(replay.status.code(), Some(0), "{}", err(&replay));
    let labels: Vec<_> = out(&replay).lines().map(|l| l.rsplit("   ").next().unwrap().to_owned()).collect();
    assert_eq!(labels.len(), 114);
    assert_eq!(labels, text.lines().collect::<Vec<_>>());
}

#[test]
fn poll_prints_one_line_per_poll_and_exits_3_if_one_is_unanswered() {
    let (addr, unit) = unit(|i, f| if i == 1 { vec![] } else { reply(seq_of(f)) });
    let o = admark(&["-H", &addr, "-t", "100", "poll", "-c", "3", "-i", "10"]);
    assert_eq!(o.status.code(), Some(3), "{}", err(&o));
    let lines: Vec<_> = out(&o).lines().map(str::to_owned).collect();
    assert!(lines[0].starts_with("01  41 bytes  ") && lines[0].ends_with(" ms"), "{lines:?}");
    assert_eq!(lines[1], "02  no reply");
    assert!(lines[2].starts_with("03  41 bytes"), "{lines:?}");
    let polls: Vec<_> = (1..=3).map(|s| admark::poll(Seq::new(s).unwrap()).to_vec()).collect();
    assert_eq!(unit.join().unwrap(), polls);
}

#[test]
fn every_help_page_is_plain_when_piped_and_fits_100_columns() {
    let pages: [&[&str]; 6] = [
        &["--help"],
        &["set", "--help"],
        &["decode", "--help"],
        &["poll", "--help"],
        &["sim", "--help"],
        &["help", "set"],
    ];
    for page in pages {
        let o = admark(page);
        assert_eq!(o.status.code(), Some(0), "{page:?}");
        let text = out(&o);
        assert!(!text.contains('\x1b'), "{page:?}: styled while piped");
        let wide: Vec<_> = text.lines().filter(|l| l.chars().count() > 100).collect();
        assert!(wide.is_empty(), "{page:?}: {wide:#?}");
    }
}

#[test]
fn set_help_lists_ranges_from_the_library() {
    let text = out(&admark(&["set", "--help"]));
    for want in ["  gain=DB ", "-48 to 12 dB, step 0.01", "  lowshelf ", "Low Shelf", "out1 … out4; bands 1, 2, 10"] {
        assert!(text.contains(want), "{want:?} missing");
    }
}

#[test]
fn no_arguments_print_the_help_and_exit_1() {
    for args in [&[][..], &["set"]] {
        let o = admark(args);
        assert_eq!(o.status.code(), Some(1), "{args:?}");
        assert!(err(&o).contains("Usage:") && out(&o).is_empty(), "{args:?}");
    }
}

/// A running `admark sim`, killed when dropped.
struct Sim {
    child: Child,
    addr: String,
    lines: Lines<BufReader<ChildStdout>>,
}

impl Sim {
    /// Starts `admark sim` on a free port of 127.0.0.1.
    fn start() -> Sim {
        let mut child = process::Command::new(env!("CARGO_BIN_EXE_admark"))
            .args(["sim", "-l", "127.0.0.1:0"])
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .spawn()
            .unwrap();
        let mut lines = BufReader::new(child.stdout.take().unwrap()).lines();
        let first = lines.next().unwrap().unwrap();
        let addr = first.rsplit(' ').next().unwrap().to_owned();
        Sim { child, addr, lines }
    }

    /// Asks for the state. Returns every line printed up to the end of the state, which is a blank line.
    fn state(&mut self) -> Vec<String> {
        self.child.stdin.as_mut().unwrap().write_all(b"\n").unwrap();
        self.lines.by_ref().map(Result::unwrap).take_while(|l| !l.is_empty()).collect()
    }
}

impl Drop for Sim {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

#[test]
fn the_simulator_prints_applies_and_answers_each_frame() {
    let mut sim = Sim::start();
    let o = admark(&["-H", &sim.addr, "set", "out1", "mute=on", "gain=-6"]);
    assert_eq!(o.status.code(), Some(0), "{}", err(&o));
    let o = admark(&["-H", &sim.addr, "set", "--unverified", "out3.eq4", "type=lowshelf", "freq=120"]);
    assert_eq!(o.status.code(), Some(0), "{}", err(&o));
    let o = admark(&["-H", &sim.addr, "-t", "200", "poll", "-c", "2", "-i", "10"]);
    assert_eq!(o.status.code(), Some(0), "{}", err(&o));
    assert!(out(&o).starts_with("01  41 bytes"), "{}", out(&o));

    // The state comes after every frame line: the clients have exited, and each frame was answered.
    let lines = sim.state();
    let has = |want: &str| lines.iter().any(|l| l.contains(want));
    let mute = |l: &&String| l.starts_with("c1 > 00 0b 44 4a ed 2a 65 d9 fb 2a 62 fd 00 ff 01 64 ");
    assert!(lines.iter().find(mute).is_some_and(|l| l.ends_with(" out1 mute=on   (was off)")), "{lines:#?}");
    assert!(has("out1 gain=-6   (was 0)"), "{lines:#?}");
    assert!(has("out3.eq4 freq=120   (was 160)"), "{lines:#?}");
    assert!(!has("# poll"), "polls show with -v only: {lines:#?}");
    assert!(lines.contains(&"out1      -6 dB      0 ms  on    normal    off".to_owned()), "{lines:#?}");
    assert!(
        lines.ends_with(&["EQ bands off their default:".to_owned(), "  out3.eq4 type=lowshelf freq=120".to_owned()])
    );
}

#[test]
fn the_simulator_exits_2_if_it_cannot_listen() {
    let taken = TcpListener::bind("127.0.0.1:0").unwrap();
    let addr = taken.local_addr().unwrap().to_string();
    let o = admark(&["sim", "-l", &addr]);
    assert_eq!(o.status.code(), Some(2));
    assert!(err(&o).starts_with(&format!("admark: {addr}: ")), "{}", err(&o));
}
