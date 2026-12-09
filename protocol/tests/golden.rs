//! Frames and value bytes quoted in docs/wire-format.md: the library must build them byte for byte.

use zerodsp::{Channel, Channel::In, Channel::Out, Command, EqField, Error, FilterType, Seq, poll};

/// Parses spaced hex such as "00 0c 44".
fn hex(s: &str) -> Vec<u8> {
    s.split_whitespace().map(|b| u8::from_str_radix(b, 16).unwrap()).collect()
}

fn seq(byte: u8) -> Seq {
    Seq::new(byte).unwrap()
}

fn eq(ch: Channel, band: u8, field: EqField) -> Command {
    Command::Eq { ch, band, field }
}

/// Checks that `cmd` with sequence byte `s` encodes to `frame`, and that `frame` decodes back.
fn assert_frame(cmd: Command, s: u8, frame: &str) {
    let expected = hex(frame);
    assert_eq!(*cmd.encode(seq(s)).unwrap(), expected, "{cmd:?}");
    assert_eq!(Command::decode(&expected), Ok((cmd, seq(s))), "{frame}");
}

/// Checks the bytes of `cmd`'s frame that follow the opcode, up to the trailer.
fn assert_body(cmd: Command, after_ed: &str) {
    let frame = cmd.encode(Seq::FIRST).unwrap();
    assert_eq!(frame[5..frame.len() - 5], hex(after_ed), "{cmd:?}");
}

#[test]
fn whole_frames() {
    assert_frame(Command::Gain { ch: In(1), db: -11.0 }, 0x1c, "00 0c 44 4a ed 25 62 d7 7b 2a 98 a3 fd 00 ff 1c a1");
    assert_frame(Command::Gain { ch: In(1), db: -10.0 }, 0x20, "00 0c 44 4a ed 25 62 d7 7b 2a 9f 0f fd 00 ff 20 36");
    assert_frame(Command::Mute { ch: Out(1), on: true }, 0xd7, "00 0b 44 4a ed 2a 65 d9 fb 2a 62 fd 00 ff d7 b2");
    assert_frame(
        Command::Delay { ch: In(1), ms: 1.0 },
        0x38,
        "00 0e 44 4a ed 27 60 df 7b 2a 63 17 b1 6c fd 00 ff 38 1d",
    );
    assert_frame(Command::Link { ch: Out(1), on: true }, 0x93, "00 0b 44 4a ed 2a 68 ce fb 28 62 fd 00 ff 93 ee");
    // Capture 130720, sent to the AD442 between two steps.
    assert_frame(Command::Link { ch: In(1), on: false }, 0x6a, "00 0b 44 4a ed 2a 68 ce 7b 28 63 fd 00 ff 6a 96");
}

#[test]
fn eq_band_and_output_addressing() {
    let freq = |ch, band, hz| eq(ch, band, EqField::Freq(hz));
    assert_frame(freq(Out(1), 2, 1200.0), 0x12, "00 0c 44 4a ed 25 67 d6 fb 2b 67 a7 fd 00 ff 12 d1");
    assert_frame(freq(Out(2), 1, 1200.0), 0x4c, "00 0c 44 4a ed 25 67 d6 fa 2a 67 a7 fd 00 ff 4c 8f");
    assert_frame(freq(Out(1), 10, 1200.0), 0xa9, "00 0c 44 4a ed 25 67 d6 fb 23 67 a7 fd 00 ff a9 62");
    assert_frame(freq(Out(1), 10, 1000.0), 0x0b, "00 0c 44 4a ed 25 67 d6 fb 23 60 ff fd 00 ff 0b 9f");
}

#[test]
fn polls() {
    for (s, frame) in [
        (0x8b, "00 04 44 4a fd 00 ff 8b 29"),
        (0x37, "00 04 44 4a fd 00 ff 37 95"),
        (0x39, "00 04 44 4a fd 00 ff 39 9b"),
    ] {
        assert_eq!(*poll(seq(s)), hex(frame));
        assert_eq!(Command::decode(&hex(frame)), Err(Error::Unsupported));
    }
}

#[test]
fn gain_values() {
    let table = [
        (-48.0, "8e 57"),
        (-47.9, "8e 5d"),
        (-47.5, "8e 65"),
        (-15.0, "99 33"),
        (-14.0, "99 9f"),
        (-13.0, "99 fb"),
        (-12.0, "98 47"),
        (-11.5, "98 95"),
        (-11.2, "98 b7"),
        (-11.1, "98 bd"),
        (-11.0, "98 a3"),
        (-10.5, "98 f1"),
        (-10.1, "9f 19"),
        (-10.0, "9f 0f"),
        (0.0, "63 17"),
        (11.9, "67 b1"),
        (12.0, "67 a7"),
    ];
    for (db, bytes) in table {
        for ch in [In(1), In(2)] {
            let selector = if ch == In(1) { "7b" } else { "7a" };
            assert_body(Command::Gain { ch, db }, &format!("25 62 d7 {selector} 2a {bytes}"));
        }
    }
    assert_body(eq(Out(1), 1, EqField::Gain(1.0)), "25 67 d7 fb 2a 63 73");
}

#[test]
fn delay_values() {
    let table = [
        (0.0, "63 17 b2 84"),
        (0.5, "63 17 b3 70"),
        (1.0, "63 17 b1 6c"),
        (1.5, "63 17 b7 58"),
        (2.0, "63 17 b5 54"),
        (3.0, "63 17 b9 3c"),
        (5.0, "63 17 a1 0c"),
        (10.0, "63 17 95 94"),
    ];
    for (ms, bytes) in table {
        assert_body(Command::Delay { ch: In(1), ms }, &format!("27 60 df 7b 2a {bytes}"));
    }
    for (n, selector) in [(1, "fb"), (2, "fa"), (3, "f9"), (4, "f8")] {
        assert_body(Command::Delay { ch: Out(n), ms: 2.0 }, &format!("27 60 df {selector} 2a 63 17 b5 54"));
    }
}

#[test]
fn output_1_controls() {
    let o1 = Out(1);
    assert_body(Command::Gain { ch: o1, db: -11.0 }, "25 62 d7 fb 2a 98 a3");
    assert_body(Command::Gain { ch: o1, db: -12.0 }, "25 62 d7 fb 2a 98 47");
    assert_body(Command::Mute { ch: o1, on: false }, "2a 65 d9 fb 2a 63");
    assert_body(Command::Mute { ch: o1, on: true }, "2a 65 d9 fb 2a 62");
    assert_body(Command::Polarity { ch: o1, inverted: true }, "2a 6a d8 fb 2a 62");
    assert_body(Command::Polarity { ch: o1, inverted: false }, "2a 6a d8 fb 2a 63");
    assert_body(eq(o1, 1, EqField::Freq(1200.0)), "25 67 d6 fb 2a 67 a7");
    assert_body(eq(o1, 1, EqField::Freq(1000.0)), "25 67 d6 fb 2a 60 ff");
    assert_body(eq(o1, 1, EqField::Q(1.4)), "25 67 d5 fb 2a 63 19");
    assert_body(eq(o1, 1, EqField::Q(1.0)), "25 67 d5 fb 2a 63 1d");
    assert_body(eq(o1, 1, EqField::Enable(true)), "2a 67 cf fb 2a 62");
    assert_body(eq(o1, 1, EqField::Enable(false)), "2a 67 cf fb 2a 63");
}

#[test]
fn filter_types() {
    let table = [
        (FilterType::Bell, "e3"),
        (FilterType::Notch, "e2"),
        (FilterType::AllPass, "e1"),
        (FilterType::LowShelf, "e0"),
        (FilterType::HighShelf, "e7"),
        (FilterType::BandPass, "e6"),
        (FilterType::HighPass, "e5"),
        (FilterType::LowPass, "eb"),
    ];
    for (kind, byte) in table {
        assert_body(eq(Out(1), 1, EqField::Type(kind)), &format!("2a 67 d4 fb 2a {byte}"));
    }
}

/// The dry-run example of cli/README.md.
#[test]
fn whole_eq_band() {
    let frames = [
        "00 0b 44 4a ed 2a 67 d4 fb 2a e3 fd 00 ff 01 ea",
        "00 0c 44 4a ed 25 67 d6 fb 2a 62 af fd 00 ff 02 cd",
        "00 0c 44 4a ed 25 67 d5 fb 2a 63 06 fd 00 ff 03 67",
        "00 0c 44 4a ed 25 67 d7 fb 2a 9d c3 fd 00 ff 04 59",
    ];
    let mut s = Seq::FIRST;
    for (cmd, frame) in Command::eq(Out(1), 1, FilterType::Bell, 440.0, 1.7, -3.0).into_iter().zip(frames) {
        assert_eq!(cmd.encode(s).unwrap().to_string(), frame);
        s = s.next();
    }
}

#[test]
fn undecoded_forms_are_unsupported() {
    let frames = [
        "00 18 44 4a ed 27 60 df fb 2a 63 17 b1 6c cc 9c 66 3a cc 2b 36 5a 1c c3 fd 00 ff ae 45",
        "00 13 44 4a ed 2a 67 cf fb 2a 63 13 ba 81 c8 16 64 32 4d fd 00 ff 60 e5",
        "00 13 44 4a ed 2a 67 d4 fb 2a e0 13 ba 81 ca 16 64 32 53 fd 00 ff 86 87",
        "00 27 44 4a ea 2a 6f f4 7b 2a 09 14 b5 83 c6 96 64 58 4e 2c 31 54 1e 2b \
         11 e9 d4 b6 4f 87 03 2a 14 54 fc 0f ea 2d 08 fd 00 ff 1b e2",
        "00 04 44 4a fd 01 ff d1 72",
    ];
    for frame in frames {
        assert_eq!(Command::decode(&hex(frame)), Err(Error::Unsupported), "{frame}");
    }
}
