//! Errors of the Rust API. The C ABI returns their codes, which are negative.

use std::ffi::CStr;
use std::fmt;

/// Why a frame could not be built or read.
///
/// The discriminant is the code the C ABI returns. A code never changes meaning.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
#[repr(i32)]
pub enum Error {
    /// The channel is not 1 to 4, or a decoded channel selector is unknown.
    Channel = -1,
    /// The EQ band is not 1 to 10.
    Band = -2,
    /// The value is out of range, not finite, or not a valid boolean or filter code.
    Value = -3,
    /// The unit has no such control on this channel: polarity on an input.
    Absent = -4,
    /// The control exists, but its frame was never captured: the 3/4 links.
    Unknown = -5,
    /// The sequence byte is 00 or ff.
    Seq = -6,
    /// The bytes are not a well-formed frame: length header, signature, trailer or check byte.
    Frame = -7,
    /// A well-formed frame that this library does not build.
    Unsupported = -8,
    /// C only: the parameter code is unknown.
    Param = -9,
    /// C only: the output buffer is too small.
    Buffer = -10,
    /// C only: a required pointer is NULL.
    Null = -11,
}

impl Error {
    /// cbindgen:ignore
    pub const ALL: [Error; 11] = [
        Error::Channel,
        Error::Band,
        Error::Value,
        Error::Absent,
        Error::Unknown,
        Error::Seq,
        Error::Frame,
        Error::Unsupported,
        Error::Param,
        Error::Buffer,
        Error::Null,
    ];

    /// Returns the negative code the C ABI uses for this error.
    pub const fn code(self) -> i32 {
        self as i32
    }

    /// Returns the error whose C code is `code`, or `None` if `code` is not an error code.
    pub fn from_code(code: i32) -> Option<Error> {
        Self::ALL.into_iter().find(|e| e.code() == code)
    }

    /// Returns a one-line description, as a C string so the C ABI can hand it out as is.
    pub const fn message(self) -> &'static CStr {
        match self {
            Error::Channel => c"channel is not in1 to in4 or out1 to out4",
            Error::Band => c"EQ band is not 1 to 10",
            Error::Value => c"value is out of range or not valid for this parameter",
            Error::Absent => c"the unit has no such control on this channel",
            Error::Unknown => c"no captured frame for this control",
            Error::Seq => c"sequence byte is 00 or ff",
            Error::Frame => c"malformed frame",
            Error::Unsupported => c"frame form not supported by this library",
            Error::Param => c"unknown parameter code",
            Error::Buffer => c"buffer too small",
            Error::Null => c"NULL pointer",
        }
    }
}

impl fmt::Display for Error {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(self.message().to_str().unwrap_or("invalid error message"))
    }
}

impl std::error::Error for Error {}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn codes_are_negative_unique_and_listed() {
        for (i, e) in Error::ALL.into_iter().enumerate() {
            assert_eq!(e.code(), -(i as i32) - 1, "{e:?}");
            assert_eq!(Error::from_code(e.code()), Some(e));
            assert!(!e.to_string().is_empty());
        }
        assert_eq!(Error::from_code(0), None);
        assert_eq!(Error::from_code(-12), None);
    }
}
