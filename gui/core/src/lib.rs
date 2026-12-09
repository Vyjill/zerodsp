//! Model of ADMARK AD42/AD442 units for the GUI, and the link that sends its changes to a unit.
//!
//! - [`model`]: one field per GUI control. No wire format.
//! - [`catalog`]: ranges and option lists, the single source for the GUI and for clamping.
//! - [`session`]: the units, with undo, presets and a channel clipboard. Every GUI action is an [`session::Op`].
//! - [`wire`]: which model fields a frame can set, as protocol commands.
//! - [`link`]: one thread per live unit, which sends its commands over `zerodsp-link`.
//! - [`sim`]: fake meter readings that react to the settings.

pub mod catalog;
pub mod link;
pub mod model;
pub mod session;
pub mod sim;
pub mod wire;
