//! Mock model of ADMARK AD42/AD442 units, shared by the GUI and, later, the protocol layer.
//!
//! - [`model`]: one field per GUI control. No wire format.
//! - [`catalog`]: ranges and option lists, the single source for the GUI and for clamping.
//! - [`session`]: the units, with undo, presets and a channel clipboard. Every GUI action is an [`session::Op`].
//! - [`sim`]: fake meter readings that react to the settings.

pub mod catalog;
pub mod model;
pub mod session;
pub mod sim;
