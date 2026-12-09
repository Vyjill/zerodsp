//! C ABI over the Rust API: the only module with `unsafe`. See docs/protocol-ffi.md.
//!
//! Codes cross the boundary as plain integers and are converted with checks:
//! an out-of-range value in a Rust enum would be undefined behaviour.

use std::ffi::{CStr, c_char};
use std::{ptr, slice};

use crate::command::{BANDS, CHANNELS};
use crate::frame::{self, FRAME_MAX};
use crate::reply;
use crate::{Channel, Command, Error, FilterType, Param, Seq};

/// Channel codes: inputs.
pub const ZERODSP_IN1: u8 = 1;
pub const ZERODSP_IN2: u8 = 2;
pub const ZERODSP_IN3: u8 = 3;
pub const ZERODSP_IN4: u8 = 4;
/// Channel codes: outputs.
pub const ZERODSP_OUT1: u8 = 5;
pub const ZERODSP_OUT2: u8 = 6;
pub const ZERODSP_OUT3: u8 = 7;
pub const ZERODSP_OUT4: u8 = 8;

const VERSION: &CStr = match CStr::from_bytes_with_nul(concat!(env!("CARGO_PKG_VERSION"), "\0").as_bytes()) {
    Ok(v) => v,
    Err(_) => panic!("the package version holds a NUL byte"),
};

/// Writes into `buf` the frame that sets `param` of `channel` to `value`, with sequence byte `seq`.
///
/// `band` counts only for EQ parameters. A boolean `value` is 0 or 1; a filter type is its code.
/// Returns the frame length, or a negative `zerodsp_error`. Writes nothing on error.
///
/// # Safety
///
/// `buf` must be NULL or valid for writes of `cap` bytes.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn zerodsp_set(
    param: u8,
    channel: u8,
    band: u8,
    value: f64,
    seq: u8,
    buf: *mut u8,
    cap: usize,
) -> i32 {
    result((|| {
        let cmd = Command::new(Param::from_code(param)?, Channel::from_code(channel)?, band, value)?;
        let frame = cmd.encode(Seq::new(seq)?)?;
        unsafe { write(&frame, buf, cap) }
    })())
}

/// Writes into `buf` the four frames that set EQ band `band` of `channel`: type, frequency, Q, gain.
///
/// Reads the first sequence byte from `*seq` and stores the one to use next.
/// Returns the total length, or a negative `zerodsp_error`. On error, writes nothing and leaves `*seq` alone.
///
/// # Safety
///
/// `seq` must be NULL or valid for reads and writes. `buf` must be NULL or valid for writes of `cap` bytes.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn zerodsp_set_eq(
    channel: u8,
    band: u8,
    kind: u8,
    hz: f64,
    q: f64,
    db: f64,
    seq: *mut u8,
    buf: *mut u8,
    cap: usize,
) -> i32 {
    result((|| {
        if seq.is_null() {
            return Err(Error::Null);
        }
        let ch = Channel::from_code(channel)?;
        let mut next = Seq::new(unsafe { seq.read() })?;
        let mut bytes = [0; 4 * FRAME_MAX];
        let mut len = 0;
        for cmd in Command::eq(ch, band, FilterType::from_code(kind)?, hz, q, db) {
            let frame = cmd.encode(next)?;
            bytes[len..len + frame.len()].copy_from_slice(&frame);
            len += frame.len();
            next = next.next();
        }
        let n = unsafe { write(&bytes[..len], buf, cap)? };
        unsafe { seq.write(next.get()) };
        Ok(n)
    })())
}

/// Writes the poll frame with sequence byte `seq` into `buf`. Returns its length, or a negative `zerodsp_error`.
///
/// # Safety
///
/// `buf` must be NULL or valid for writes of `cap` bytes.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn zerodsp_poll(seq: u8, buf: *mut u8, cap: usize) -> i32 {
    result(Seq::new(seq).and_then(|s| unsafe { write(&frame::poll(s), buf, cap) }))
}

/// Reads the `len` bytes at `frame` as one set-parameter frame.
///
/// Stores its parameter, channel, band (0 for controls without bands), value and sequence byte
/// through the output pointers; a NULL output is skipped. Returns `len`, or a negative `zerodsp_error`.
///
/// # Safety
///
/// `frame` must be NULL or valid for reads of `len` bytes. Each output must be NULL or valid for writes.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn zerodsp_decode(
    frame: *const u8,
    len: usize,
    param: *mut u8,
    channel: *mut u8,
    band: *mut u8,
    value: *mut f64,
    seq: *mut u8,
) -> i32 {
    result((|| {
        let (cmd, s) = Command::decode(unsafe { read(frame, len)? })?;
        unsafe {
            store(param, cmd.param() as u8);
            store(channel, cmd.channel().code());
            store(band, cmd.band().unwrap_or(0));
            store(value, cmd.value());
            store(seq, s.get());
        }
        Ok(len)
    })())
}

/// Returns 1 if every address byte of `param` on `channel`, band `band`, was seen in a capture, else 0.
///
/// `band` counts only for EQ parameters. Returns a negative `zerodsp_error` if no frame exists for that address.
#[unsafe(no_mangle)]
pub extern "C" fn zerodsp_verified(param: u8, channel: u8, band: u8) -> i32 {
    result((|| {
        let (p, ch) = (Param::from_code(param)?, Channel::from_code(channel)?);
        p.address(ch, band)?;
        Ok(usize::from(p.seen(ch, band)))
    })())
}

/// Stores the bounds and step of `param` through `min`, `max` and `step`; a NULL output is skipped.
///
/// Returns 1 if a unit was seen accepting the range, 0 if it is the GUI catalog's, or a negative `zerodsp_error`.
///
/// # Safety
///
/// Each output must be NULL or valid for writes.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn zerodsp_range(param: u8, min: *mut f64, max: *mut f64, step: *mut f64) -> i32 {
    result(Param::from_code(param).map(|p| {
        let r = p.range();
        unsafe {
            store(min, r.min);
            store(max, r.max);
            store(step, r.step);
        }
        usize::from(r.verified)
    }))
}

/// Returns the total length of the request frame that starts with the `len` bytes at `head`, from its
/// length header. Cuts a request stream into frames.
///
/// Returns 0 while `len` is under two bytes, or a negative `zerodsp_error`.
///
/// # Safety
///
/// `head` must be NULL or valid for reads of `len` bytes.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn zerodsp_frame_len(head: *const u8, len: usize) -> i32 {
    result(unsafe { read(head, len) }.map(|h| frame::frame_len(h).unwrap_or(0)))
}

/// Returns the total length of the reply that starts with the `len` bytes at `head`.
///
/// Returns 0 while `len` is under ten bytes, or a negative `zerodsp_error`.
///
/// # Safety
///
/// `head` must be NULL or valid for reads of `len` bytes.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn zerodsp_reply_len(head: *const u8, len: usize) -> i32 {
    result(unsafe { read(head, len) }.map(|h| reply::reply_len(h).unwrap_or(0)))
}

/// Returns the sequence byte of the request that the `len`-byte reply at `reply` answers, or a negative `zerodsp_error`.
///
/// # Safety
///
/// `reply` must be NULL or valid for reads of `len` bytes.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn zerodsp_reply_seq(reply: *const u8, len: usize) -> i32 {
    result(unsafe { read(reply, len) }.and_then(reply::reply_seq).map(|s| usize::from(s.get())))
}

/// Returns the sequence byte that follows `seq`. fe, 00 and ff give 01.
#[unsafe(no_mangle)]
pub extern "C" fn zerodsp_seq_next(seq: u8) -> u8 {
    Seq::new(seq).map_or(Seq::FIRST, Seq::next).get()
}

/// Returns a static message for error code `code`. Do not free it.
#[unsafe(no_mangle)]
pub extern "C" fn zerodsp_strerror(code: i32) -> *const c_char {
    Error::from_code(code).map_or(c"not an error code", Error::message).as_ptr()
}

/// Returns the library version, e.g. "0.1.0". Static: do not free it.
#[unsafe(no_mangle)]
pub extern "C" fn zerodsp_version() -> *const c_char {
    VERSION.as_ptr()
}

/// Returns the C form of `r`: the count, or the negative error code.
fn result(r: Result<usize, Error>) -> i32 {
    r.map_or_else(Error::code, |n| i32::try_from(n).unwrap_or(i32::MAX))
}

/// Copies `bytes` to `buf` and returns their count. Writes nothing if `buf` is NULL or `cap` is too small.
///
/// # Safety
///
/// `buf` must be NULL or valid for writes of `cap` bytes.
unsafe fn write(bytes: &[u8], buf: *mut u8, cap: usize) -> Result<usize, Error> {
    if buf.is_null() {
        return Err(Error::Null);
    }
    if bytes.len() > cap {
        return Err(Error::Buffer);
    }
    unsafe { ptr::copy_nonoverlapping(bytes.as_ptr(), buf, bytes.len()) };
    Ok(bytes.len())
}

/// Returns the `len` bytes at `ptr`, or `Error::Null` if `ptr` is NULL.
///
/// # Safety
///
/// `ptr` must be NULL or valid for reads of `len` bytes for `'a`.
unsafe fn read<'a>(ptr: *const u8, len: usize) -> Result<&'a [u8], Error> {
    if ptr.is_null() { Err(Error::Null) } else { Ok(unsafe { slice::from_raw_parts(ptr, len) }) }
}

/// Stores `value` at `out`, unless `out` is NULL.
///
/// # Safety
///
/// `out` must be NULL or valid for writes.
unsafe fn store<T>(out: *mut T, value: T) {
    if !out.is_null() {
        unsafe { out.write(value) };
    }
}

const _: () = assert!(ZERODSP_OUT1 == CHANNELS + 1 && BANDS == 10);

#[cfg(test)]
mod tests {
    use super::*;
    use std::ffi::CStr;

    const GAIN_IN1_M11: [u8; 17] =
        [0x00, 0x0c, 0x44, 0x4a, 0xed, 0x25, 0x62, 0xd7, 0x7b, 0x2a, 0x98, 0xa3, 0xfd, 0x00, 0xff, 0x1c, 0xa1];

    #[test]
    fn set_writes_a_frame_or_nothing() {
        let mut buf = [0xee; FRAME_MAX];
        let gain = Param::Gain as u8;
        let n = unsafe { zerodsp_set(gain, ZERODSP_IN1, 0, -11.0, 0x1c, buf.as_mut_ptr(), buf.len()) };
        assert_eq!(&buf[..n as usize], GAIN_IN1_M11);

        let mut small = [0xee; 16];
        let set = |param, ch, value, seq, buf: &mut [u8]| unsafe {
            zerodsp_set(param, ch, 0, value, seq, buf.as_mut_ptr(), buf.len())
        };
        assert_eq!(set(gain, ZERODSP_IN1, -11.0, 0x1c, &mut small), Error::Buffer.code());
        assert_eq!(set(gain, 0, -11.0, 0x1c, &mut small), Error::Channel.code());
        assert_eq!(set(gain, ZERODSP_IN1, 13.0, 0x1c, &mut small), Error::Value.code());
        assert_eq!(set(gain, ZERODSP_IN1, -11.0, 0xff, &mut small), Error::Seq.code());
        assert_eq!(set(42, ZERODSP_IN1, -11.0, 0x1c, &mut small), Error::Param.code());
        assert_eq!(set(Param::Polarity as u8, ZERODSP_IN1, 1.0, 0x1c, &mut small), Error::Absent.code());
        assert_eq!(small, [0xee; 16]);
        let null = unsafe { zerodsp_set(gain, ZERODSP_IN1, 0, -11.0, 0x1c, ptr::null_mut(), 64) };
        assert_eq!(null, Error::Null.code());
    }

    #[test]
    fn set_eq_is_all_or_nothing() {
        let mut buf = [0; 4 * FRAME_MAX];
        let mut seq = 0xfd;
        let n = unsafe { zerodsp_set_eq(ZERODSP_OUT1, 1, 0, 440.0, 1.7, -3.0, &mut seq, buf.as_mut_ptr(), buf.len()) };
        assert_eq!(n, 16 + 3 * 17);
        assert_eq!(seq, 0x03);
        let seqs: Vec<u8> = frame::split(&buf[..n as usize]).map(|f| f[f.len() - 2]).collect();
        assert_eq!(seqs, [0xfd, 0xfe, 0x01, 0x02]);

        let mut small = [0xee; 60];
        let mut seq = 0x10;
        let n =
            unsafe { zerodsp_set_eq(ZERODSP_OUT1, 1, 0, 440.0, 1.7, -3.0, &mut seq, small.as_mut_ptr(), small.len()) };
        assert_eq!((n, seq, small), (Error::Buffer.code(), 0x10, [0xee; 60]));
        let n = unsafe { zerodsp_set_eq(ZERODSP_OUT1, 1, 0, 440.0, 1.7, 99.0, &mut seq, buf.as_mut_ptr(), buf.len()) };
        assert_eq!((n, seq), (Error::Value.code(), 0x10));
        let n = unsafe { zerodsp_set_eq(ZERODSP_OUT1, 1, 7, 440.0, 1.7, -3.0, &mut seq, buf.as_mut_ptr(), buf.len()) };
        assert_eq!(n, Error::Value.code(), "filter code 7");
        let n = unsafe {
            zerodsp_set_eq(ZERODSP_OUT1, 1, 0, 440.0, 1.7, -3.0, ptr::null_mut(), buf.as_mut_ptr(), buf.len())
        };
        assert_eq!(n, Error::Null.code());
    }

    #[test]
    fn decode_fills_the_outputs_it_gets() {
        let (mut param, mut channel, mut band, mut value, mut seq) = (0xee, 0xee, 0xee, 0.0, 0xee);
        let n = unsafe {
            zerodsp_decode(GAIN_IN1_M11.as_ptr(), 17, &mut param, &mut channel, &mut band, &mut value, &mut seq)
        };
        assert_eq!((n, param, channel, band, value, seq), (17, Param::Gain as u8, ZERODSP_IN1, 0, -11.0, 0x1c));
        let null = ptr::null_mut();
        let n = unsafe { zerodsp_decode(GAIN_IN1_M11.as_ptr(), 17, null, null, null, ptr::null_mut(), null) };
        assert_eq!(n, 17);
        let n = unsafe { zerodsp_decode(GAIN_IN1_M11.as_ptr(), 16, null, null, null, ptr::null_mut(), null) };
        assert_eq!(n, Error::Frame.code());
        let n = unsafe { zerodsp_decode(ptr::null(), 0, null, null, null, ptr::null_mut(), null) };
        assert_eq!(n, Error::Null.code());
    }

    #[test]
    fn small_functions() {
        let mut buf = [0; 9];
        assert_eq!(unsafe { zerodsp_poll(0x8b, buf.as_mut_ptr(), 9) }, 9);
        assert_eq!(buf, [0x00, 0x04, 0x44, 0x4a, 0xfd, 0x00, 0xff, 0x8b, 0x29]);
        assert_eq!([0x00, 0x01, 0xfe, 0xff].map(|s| zerodsp_seq_next(s)), [0x01, 0x02, 0x01, 0x01]);
        assert_eq!(unsafe { zerodsp_frame_len(buf.as_ptr(), 2) }, 9);
        assert_eq!(unsafe { zerodsp_frame_len(buf.as_ptr(), 1) }, 0);
        assert_eq!(unsafe { zerodsp_frame_len(ptr::null(), 0) }, Error::Null.code());
        assert_eq!(zerodsp_verified(Param::EqFreq as u8, ZERODSP_OUT1, 10), 1);
        assert_eq!(zerodsp_verified(Param::EqFreq as u8, ZERODSP_OUT1, 3), 0);
        assert_eq!(zerodsp_verified(Param::Link as u8, ZERODSP_IN3, 0), Error::Unknown.code());
        let (mut min, mut max) = (0.0, 0.0);
        assert_eq!(unsafe { zerodsp_range(Param::Gain as u8, &mut min, &mut max, ptr::null_mut()) }, 1);
        assert_eq!((min, max), (-48.0, 12.0));
        assert_eq!(unsafe { zerodsp_range(Param::EqQ as u8, ptr::null_mut(), ptr::null_mut(), ptr::null_mut()) }, 0);
        let mut reply = vec![0x44, 0x44, 0x57, 0, 0, 0, 0, 0x8b, 0x00, 0x1f];
        assert_eq!(unsafe { zerodsp_reply_len(reply.as_ptr(), 9) }, 0);
        assert_eq!(unsafe { zerodsp_reply_len(reply.as_ptr(), 10) }, 41);
        reply.resize(41, 0);
        assert_eq!(unsafe { zerodsp_reply_seq(reply.as_ptr(), 41) }, 0x8b);
        let text = |code| unsafe { CStr::from_ptr(zerodsp_strerror(code)) }.to_str().unwrap();
        assert_eq!(text(Error::Buffer.code()), "buffer too small");
        assert_eq!(text(5), "not an error code");
        let version = unsafe { CStr::from_ptr(zerodsp_version()) };
        assert_eq!(version.to_str(), Ok(env!("CARGO_PKG_VERSION")));
    }
}
