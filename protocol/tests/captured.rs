//! Every request frame the GUI sent in `research/captures/`, polls excluded.
//! Rebuild `tests/data/frames.hex` with `make fixtures`.

use std::collections::BTreeMap;

use zerodsp::{Command, Error};

const FRAMES: &str = include_str!("data/frames.hex");

fn frames() -> impl Iterator<Item = Vec<u8>> {
    FRAMES
        .lines()
        .filter(|l| !l.starts_with('#') && !l.is_empty())
        .map(|l| (0..l.len()).step_by(2).map(|i| u8::from_str_radix(&l[i..i + 2], 16).unwrap()).collect())
}

#[test]
fn captured_frames_decode_and_encode_back() {
    let mut decoded = 0;
    let mut unsupported: BTreeMap<usize, usize> = BTreeMap::new();
    for frame in frames() {
        match Command::decode(&frame) {
            Ok((cmd, seq)) => {
                assert_eq!(*cmd.encode(seq).unwrap(), *frame, "{cmd:?}");
                decoded += 1;
            }
            Err(Error::Unsupported) => *unsupported.entry(frame.len()).or_default() += 1,
            Err(e) => panic!("{e:?}: {frame:02x?}"),
        }
    }
    assert_eq!(decoded, 114);
    // 44: `ea` message. 29: linked delay. 24, 25: EQ and gain with 8 extra bytes. 9: `fd 01 ff` poll.
    assert_eq!(unsupported, BTreeMap::from([(9, 1), (24, 2), (25, 1), (29, 7), (44, 47)]));
}
