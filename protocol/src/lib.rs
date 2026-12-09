//! Builds and reads the control frames of ADMARK AD42 and AD442 units. No I/O.
//!
//! A [`Command`] is one control change. [`Command::encode`] turns it into a [`Frame`] for TCP port 50675;
//! [`Command::decode`] reads one back. The caller owns the per-connection [`Seq`] counter.
//!
//! ```
//! use zerodsp::{Channel::Out, Command, FilterType, Seq};
//!
//! let mut seq = Seq::FIRST;
//! for cmd in Command::eq(Out(1), 1, FilterType::Bell, 440.0, 1.7, -3.0) {
//!     let frame = cmd.encode(seq)?;
//!     assert_eq!(Command::decode(&frame)?, (cmd, seq));
//!     seq = seq.next();
//! }
//! # Ok::<(), zerodsp::Error>(())
//! ```
//!
//! docs/protocol-contract.md states what the API promises; docs/protocol-ffi.md covers the C ABI in [`ffi`].

mod command;
mod error;
pub mod ffi;
mod frame;
mod reply;
mod value;

pub use command::{BANDS, CHANNELS, Channel, Command, EqField, FilterType, Param, Range};
pub use error::Error;
pub use frame::{FRAME_MAX, Frame, Seq, Split, frame_len, poll, split};
pub use reply::{reply_len, reply_seq};
