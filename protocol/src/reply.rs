//! The header of the unit's replies. Only the length and the sequence byte are decoded.
//! See docs/wire-format.md, "What the DSP sends back".

use crate::{Error, Seq};

const SIGNATURE: [u8; 3] = *b"DDW";
/// Bytes a reply needs before its length is known; the length header counts every byte but these.
const HEADER: usize = 10;
const SEQ_AT: usize = 7;

/// Returns the total length of the reply that starts with `head`, from its length header.
/// Returns `None` if `head` holds fewer than ten bytes.
pub fn reply_len(head: &[u8]) -> Option<usize> {
    match head {
        [_, _, _, _, _, _, _, _, a, b, ..] => Some(usize::from(u16::from_be_bytes([*a, *b])) + HEADER),
        _ => None,
    }
}

/// Returns the sequence byte of the request that `reply` answers.
///
/// Returns `Error::Frame` if `reply` does not start with "DDW" or its length disagrees with its header,
/// and `Error::Seq` if the byte is 00 or ff.
pub fn reply_seq(reply: &[u8]) -> Result<Seq, Error> {
    if !reply.starts_with(&SIGNATURE) || reply_len(reply) != Some(reply.len()) {
        return Err(Error::Frame);
    }
    Seq::new(reply[SEQ_AT])
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Returns a 41-byte reply to sequence byte `seq`, with the header of the most common reply in the captures.
    fn reply(seq: u8) -> Vec<u8> {
        let mut r = vec![0x44, 0x44, 0x57, 0x00, 0x00, 0x00, 0x00, seq, 0x00, 0x1f];
        r.resize(41, 0x5a);
        r
    }

    #[test]
    fn reads_length_and_sequence_byte() {
        let r = reply(0x8b);
        assert_eq!(reply_len(&r[..9]), None);
        assert_eq!(reply_len(&r[..10]), Some(41));
        assert_eq!(reply_seq(&r), Seq::new(0x8b));
    }

    #[test]
    fn rejects_bad_replies() {
        let r = reply(0x8b);
        assert_eq!(reply_seq(&r[..40]), Err(Error::Frame));
        let mut not_ddw = r.clone();
        not_ddw[2] = 0x58;
        assert_eq!(reply_seq(&not_ddw), Err(Error::Frame));
        assert_eq!(reply_seq(&reply(0x00)), Err(Error::Seq));
    }
}
