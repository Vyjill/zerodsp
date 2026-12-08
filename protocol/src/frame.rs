//! The frame around every request: length header, signature, trailer, sequence byte, check byte.
//! See docs/wire-format.md, "How a PC → DSP message is built".

use std::fmt;
use std::ops::Deref;

use crate::Error;

/// Longest frame this library builds, in bytes. Sizes C buffers.
pub const FRAME_MAX: usize = 64;

const SIGNATURE: [u8; 2] = *b"DJ";
const TRAILER: [u8; 3] = [0xfd, 0x00, 0xff];
/// The XOR of every byte of a valid frame.
const CHECK: u8 = 0xaa;
/// Bytes around the body: length (2), signature (2), trailer (3), sequence (1), check (1).
const OVERHEAD: usize = 9;
/// The length header counts every byte but these.
const LEN_BIAS: usize = 5;

/// The sequence byte: one counter per connection, from 01 to fe, then back to 01.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub struct Seq(u8);

impl Seq {
    /// The first sequence byte of a connection.
    pub const FIRST: Seq = Seq(0x01);
    const LAST: u8 = 0xfe;

    /// Returns `byte` as a sequence byte. Returns `Error::Seq` for 00 and ff, which the counter never takes.
    pub const fn new(byte: u8) -> Result<Seq, Error> {
        match byte {
            0x00 | 0xff => Err(Error::Seq),
            _ => Ok(Seq(byte)),
        }
    }

    pub const fn get(self) -> u8 {
        self.0
    }

    /// Returns the sequence byte after this one. fe wraps to 01.
    pub const fn next(self) -> Seq {
        if self.0 == Self::LAST { Self::FIRST } else { Seq(self.0 + 1) }
    }
}

/// One frame, held on the stack. Derefs to its bytes. Displays as spaced hex: `00 04 44 4a …`.
#[derive(Clone, Copy, PartialEq, Eq, Hash)]
pub struct Frame {
    bytes: [u8; FRAME_MAX],
    len: usize,
}

impl Deref for Frame {
    type Target = [u8];

    fn deref(&self) -> &[u8] {
        &self.bytes[..self.len]
    }
}

impl AsRef<[u8]> for Frame {
    fn as_ref(&self) -> &[u8] {
        self
    }
}

impl fmt::Display for Frame {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        for (i, b) in self.iter().enumerate() {
            if i > 0 {
                f.write_str(" ")?;
            }
            write!(f, "{b:02x}")?;
        }
        Ok(())
    }
}

impl fmt::Debug for Frame {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "Frame({self})")
    }
}

/// Wraps `body`, the bytes between signature and trailer, into a frame with sequence byte `seq`.
///
/// Bodies come from this crate and never exceed `FRAME_MAX - OVERHEAD` bytes.
pub(crate) fn seal(body: &[u8], seq: Seq) -> Frame {
    let len = body.len() + OVERHEAD;
    let mut bytes = [0; FRAME_MAX];
    bytes[..2].copy_from_slice(&((len - LEN_BIAS) as u16).to_be_bytes());
    bytes[2..4].copy_from_slice(&SIGNATURE);
    bytes[4..len - 5].copy_from_slice(body);
    bytes[len - 5..len - 2].copy_from_slice(&TRAILER);
    bytes[len - 2] = seq.0;
    bytes[len - 1] = xor(&bytes[..len - 1]) ^ CHECK;
    Frame { bytes, len }
}

/// Returns the poll frame with sequence byte `seq`. The GUI sends one to each unit about 16 times a second.
pub fn poll(seq: Seq) -> Frame {
    seal(&[], seq)
}

/// Checks `frame` and returns its body and sequence byte.
///
/// Returns `Error::Frame` if the length header, signature, trailer or check byte is wrong,
/// `Error::Unsupported` for the `fd 01 ff` trailer variant, and `Error::Seq` for a sequence byte of 00 or ff.
pub(crate) fn open(frame: &[u8]) -> Result<(&[u8], Seq), Error> {
    let len = frame.len();
    if len < OVERHEAD || frame_len(frame) != Some(len) || frame[2..4] != SIGNATURE || xor(frame) != CHECK {
        return Err(Error::Frame);
    }
    let trailer = &frame[len - 5..len - 2];
    if trailer[0] != TRAILER[0] || trailer[2] != TRAILER[2] {
        return Err(Error::Frame);
    }
    if trailer != TRAILER {
        return Err(Error::Unsupported);
    }
    Ok((&frame[4..len - 5], Seq::new(frame[len - 2])?))
}

/// Returns the total length of the request that starts with `head`, from its length header.
/// Returns `None` if `head` holds fewer than two bytes.
pub fn frame_len(head: &[u8]) -> Option<usize> {
    match head {
        [a, b, ..] => Some(usize::from(u16::from_be_bytes([*a, *b])) + LEN_BIAS),
        _ => None,
    }
}

/// Splits a request stream into whole frames. See [`Split`].
pub fn split(stream: &[u8]) -> Split<'_> {
    Split { rest: stream }
}

/// Iterator over the whole frames at the start of a request stream.
///
/// It trusts the length headers and checks nothing else: pass each frame to `Command::decode`.
#[derive(Clone, Debug)]
pub struct Split<'a> {
    rest: &'a [u8],
}

impl<'a> Split<'a> {
    /// Returns the bytes not yielded yet. Once the iterator ends, this is the incomplete tail to keep for the next read.
    pub fn rest(&self) -> &'a [u8] {
        self.rest
    }
}

impl<'a> Iterator for Split<'a> {
    type Item = &'a [u8];

    fn next(&mut self) -> Option<&'a [u8]> {
        let n = frame_len(self.rest).filter(|&n| n <= self.rest.len())?;
        let (frame, rest) = self.rest.split_at(n);
        self.rest = rest;
        Some(frame)
    }
}

fn xor(bytes: &[u8]) -> u8 {
    bytes.iter().fold(0, |acc, b| acc ^ b)
}

#[cfg(test)]
mod tests {
    use super::*;

    const POLL_8B: [u8; 9] = [0x00, 0x04, 0x44, 0x4a, 0xfd, 0x00, 0xff, 0x8b, 0x29];

    #[test]
    fn seq_runs_01_to_fe_and_wraps() {
        let mut seq = Seq::FIRST;
        for expected in (1..=0xfe).chain(1..=3) {
            assert_eq!(seq.get(), expected);
            seq = seq.next();
        }
        assert_eq!(Seq::new(0x00), Err(Error::Seq));
        assert_eq!(Seq::new(0xff), Err(Error::Seq));
    }

    #[test]
    fn poll_matches_capture() {
        assert_eq!(*poll(Seq(0x8b)), POLL_8B);
        assert_eq!(poll(Seq(0x8b)).to_string(), "00 04 44 4a fd 00 ff 8b 29");
    }

    #[test]
    fn open_checks_every_field() {
        assert_eq!(open(&POLL_8B), Ok((&[][..], Seq(0x8b))));
        let corrupt = |i: usize, b: u8| {
            let mut f = POLL_8B;
            f[i] = b;
            f[8] ^= POLL_8B[i] ^ b;
            open(&f).map(|_| ())
        };
        assert_eq!(corrupt(1, 0x05), Err(Error::Frame), "length");
        assert_eq!(corrupt(2, 0x45), Err(Error::Frame), "signature");
        assert_eq!(corrupt(4, 0xfe), Err(Error::Frame), "trailer");
        assert_eq!(corrupt(5, 0x01), Err(Error::Unsupported), "fd 01 ff");
        assert_eq!(corrupt(7, 0x00), Err(Error::Seq), "sequence");
        let mut bad_check = POLL_8B;
        bad_check[8] ^= 1;
        assert_eq!(open(&bad_check), Err(Error::Frame), "check byte");
        assert_eq!(open(&POLL_8B[..8]), Err(Error::Frame), "truncated");
    }

    #[test]
    fn split_yields_whole_frames_and_keeps_the_tail() {
        let stream = [&POLL_8B[..], &POLL_8B[..], &POLL_8B[..4]].concat();
        let mut it = split(&stream);
        assert_eq!(it.next(), Some(&POLL_8B[..]));
        assert_eq!(it.next(), Some(&POLL_8B[..]));
        assert_eq!(it.next(), None);
        assert_eq!(it.rest(), &POLL_8B[..4]);
        assert_eq!(split(&[0x00]).next(), None);
        assert_eq!(frame_len(&[0x00]), None);
    }
}
