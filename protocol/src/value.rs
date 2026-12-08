//! Value codecs. A value is a big-endian integer XORed with a mask that depends on its width.
//! See docs/wire-format.md, "How values are encoded".

const MASK_BOOL: u8 = 0x63;
const MASK_TYPE: u8 = 0xe3;
const MASK_16: u16 = 0x6317;
const MASK_32: u32 = 0x6317_b284;

/// How the integer value of a parameter is laid out on the wire.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum Codec {
    /// One byte: 0 or 1.
    Bool,
    /// One byte: a filter type code.
    Type,
    /// Two bytes, two's complement.
    I16,
    /// Two bytes, unsigned.
    U16,
    /// Four bytes, unsigned.
    U32,
}

impl Codec {
    /// Returns the number of bytes the value takes.
    pub(crate) const fn width(self) -> usize {
        match self {
            Codec::Bool | Codec::Type => 1,
            Codec::I16 | Codec::U16 => 2,
            Codec::U32 => 4,
        }
    }

    /// Writes `raw` into `out`, which holds exactly `width()` bytes.
    ///
    /// Bits above the width are dropped, so callers check `raw` against the range first.
    pub(crate) fn put(self, raw: i64, out: &mut [u8]) {
        match self {
            Codec::Bool => out.copy_from_slice(&[raw as u8 ^ MASK_BOOL]),
            Codec::Type => out.copy_from_slice(&[raw as u8 ^ MASK_TYPE]),
            Codec::I16 | Codec::U16 => out.copy_from_slice(&(raw as u16 ^ MASK_16).to_be_bytes()),
            Codec::U32 => out.copy_from_slice(&(raw as u32 ^ MASK_32).to_be_bytes()),
        }
    }

    /// Reads the integer value from `bytes`. Returns `None` if `bytes` does not hold exactly `width()` bytes.
    pub(crate) fn get(self, bytes: &[u8]) -> Option<i64> {
        Some(match (self, bytes) {
            (Codec::Bool, &[b]) => i64::from(b ^ MASK_BOOL),
            (Codec::Type, &[b]) => i64::from(b ^ MASK_TYPE),
            (Codec::I16, &[a, b]) => i64::from((u16::from_be_bytes([a, b]) ^ MASK_16) as i16),
            (Codec::U16, &[a, b]) => i64::from(u16::from_be_bytes([a, b]) ^ MASK_16),
            (Codec::U32, &[a, b, c, d]) => i64::from(u32::from_be_bytes([a, b, c, d]) ^ MASK_32),
            _ => return None,
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn put(codec: Codec, raw: i64) -> Vec<u8> {
        let mut out = vec![0; codec.width()];
        codec.put(raw, &mut out);
        out
    }

    #[test]
    fn worked_examples_from_docs() {
        assert_eq!(put(Codec::I16, -1100), [0x98, 0xa3]);
        assert_eq!(put(Codec::I16, 0), [0x63, 0x17]);
        assert_eq!(put(Codec::U32, 1000), [0x63, 0x17, 0xb1, 0x6c]);
        assert_eq!(put(Codec::Bool, 1), [0x62]);
        assert_eq!(put(Codec::Type, 8), [0xeb]);
    }

    #[test]
    fn get_inverts_put() {
        let cases = [
            (Codec::Bool, 0..=1),
            (Codec::Type, 0..=255),
            (Codec::I16, -32768..=32767),
            (Codec::U16, 0..=65535),
            (Codec::U32, 0..=200_000),
        ];
        for (codec, raws) in cases {
            for raw in raws {
                assert_eq!(codec.get(&put(codec, raw)), Some(raw), "{codec:?} {raw}");
            }
        }
    }

    #[test]
    fn get_rejects_wrong_widths() {
        assert_eq!(Codec::I16.get(&[0x63]), None);
        assert_eq!(Codec::Bool.get(&[]), None);
        assert_eq!(Codec::U32.get(&[0; 5]), None);
    }
}
