//! Commands: what a set-parameter frame changes, and how that maps to IDs, selectors and values.
//! See docs/wire-format.md, "Which command IDs are known" and "How channels, bands and links are addressed".

use crate::Error;
use crate::frame::{self, Frame, Seq};
use crate::value::Codec;

/// Channels per bus, inputs or outputs.
pub const CHANNELS: u8 = 4;
/// PEQ bands per channel.
pub const BANDS: u8 = 10;

/// Opcode of every set-parameter frame.
const OP_SET: u8 = 0xed;
/// Band selector of band 1. Controls without a band carry it too.
const BAND_1: u8 = 0x2a;
/// Band selector of the output 1/2 link.
const LINK_INDEX: u8 = 0x28;

/// One channel of a unit, numbered from 1 as on the unit.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub enum Channel {
    In(u8),
    Out(u8),
}

impl Channel {
    /// Returns the channel selector, byte 8 of a frame. `Error::Channel` if the number is not 1 to 4.
    const fn selector(self) -> Result<u8, Error> {
        match self {
            Channel::In(n @ 1..=CHANNELS) => Ok(0x7c - n),
            Channel::Out(n @ 1..=CHANNELS) => Ok(0xfc - n),
            _ => Err(Error::Channel),
        }
    }

    /// Returns the channel whose selector is `byte`. `Error::Channel` for any other byte.
    const fn from_selector(byte: u8) -> Result<Channel, Error> {
        match byte {
            0x78..=0x7b => Ok(Channel::In(0x7c - byte)),
            0xf8..=0xfb => Ok(Channel::Out(0xfc - byte)),
            _ => Err(Error::Channel),
        }
    }

    /// Returns the C code of this channel: inputs 1 to 4, outputs 5 to 8.
    pub(crate) const fn code(self) -> u8 {
        match self {
            Channel::In(n) => n,
            Channel::Out(n) => n.saturating_add(CHANNELS),
        }
    }

    /// Returns the channel with C code `code`. `Error::Channel` outside 1 to 8.
    pub(crate) const fn from_code(code: u8) -> Result<Channel, Error> {
        match code {
            1..=CHANNELS => Ok(Channel::In(code)),
            5..=8 => Ok(Channel::Out(code - CHANNELS)),
            _ => Err(Error::Channel),
        }
    }

    /// Returns true if this channel's selector was seen in a capture.
    const fn seen(self) -> bool {
        matches!(self, Channel::In(1 | 2) | Channel::Out(1..=CHANNELS))
    }
}

/// EQ filter type. The discriminant is the code on the wire, before masking.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
#[repr(u8)]
pub enum FilterType {
    Bell = 0,
    Notch = 1,
    AllPass = 2,
    LowShelf = 3,
    HighShelf = 4,
    BandPass = 5,
    HighPass = 6,
    /// Code 7 was never seen.
    LowPass = 8,
}

impl FilterType {
    /// cbindgen:ignore
    pub const ALL: [FilterType; 8] = [
        FilterType::Bell,
        FilterType::Notch,
        FilterType::AllPass,
        FilterType::LowShelf,
        FilterType::HighShelf,
        FilterType::BandPass,
        FilterType::HighPass,
        FilterType::LowPass,
    ];

    pub const fn code(self) -> u8 {
        self as u8
    }

    /// Returns the filter type with wire code `code`. `Error::Value` for 7 and above 8.
    pub fn from_code(code: u8) -> Result<FilterType, Error> {
        Self::ALL.into_iter().find(|t| t.code() == code).ok_or(Error::Value)
    }

    /// Returns the label of the GUI's drop-down, e.g. "Low Shelf".
    pub const fn label(self) -> &'static str {
        match self {
            FilterType::Bell => "Bell",
            FilterType::Notch => "Notch",
            FilterType::AllPass => "AllPass",
            FilterType::LowShelf => "Low Shelf",
            FilterType::HighShelf => "High Shelf",
            FilterType::BandPass => "Band Pass",
            FilterType::HighPass => "High Pass",
            FilterType::LowPass => "Low Pass",
        }
    }
}

/// A control a frame can set. The discriminant is the C code.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
#[repr(u8)]
pub enum Param {
    /// Input or output gain, in dB.
    Gain = 0,
    /// Input or output delay, in ms.
    Delay = 1,
    /// Mute: 1 mutes.
    Mute = 2,
    /// Output polarity: 1 inverts.
    Polarity = 3,
    /// Pair link: 1 links the pair the channel belongs to.
    Link = 4,
    /// EQ band switch: 1 enables the band.
    EqEnable = 5,
    /// EQ filter type: a filter code.
    EqType = 6,
    /// EQ frequency, in Hz.
    EqFreq = 7,
    /// EQ Q.
    EqQ = 8,
    /// EQ gain, in dB.
    EqGain = 9,
}

/// Bounds and resolution of a parameter's value.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Range {
    pub min: f64,
    pub max: f64,
    /// Values are rounded to a multiple of this.
    pub step: f64,
    /// True if a unit was seen accepting values across the range. Otherwise the range is the GUI catalog's.
    pub verified: bool,
}

/// Wire layout of a parameter.
struct Spec {
    /// Parameter ID, bytes 5 to 7.
    id: [u8; 3],
    codec: Codec,
    /// Raw wire units per unit of value: 100 for 0.01 dB steps.
    scale: f64,
    min: f64,
    max: f64,
    verified: bool,
}

impl Param {
    /// Every parameter, in C code order.
    ///
    /// cbindgen:ignore
    pub const ALL: [Param; 10] = [
        Param::Gain,
        Param::Delay,
        Param::Mute,
        Param::Polarity,
        Param::Link,
        Param::EqEnable,
        Param::EqType,
        Param::EqFreq,
        Param::EqQ,
        Param::EqGain,
    ];

    /// Returns the parameter with C code `code`. `Error::Param` for an unknown code.
    pub(crate) fn from_code(code: u8) -> Result<Param, Error> {
        Self::ALL.get(usize::from(code)).copied().ok_or(Error::Param)
    }

    /// Returns true for the five fields of an EQ band.
    pub const fn is_eq(self) -> bool {
        matches!(self, Param::EqEnable | Param::EqType | Param::EqFreq | Param::EqQ | Param::EqGain)
    }

    /// Returns the bounds, step and verification status of this parameter's value.
    pub const fn range(self) -> Range {
        let s = self.spec();
        Range { min: s.min, max: s.max, step: 1.0 / s.scale, verified: s.verified }
    }

    /// Ranges other than gain and the booleans copy `gui/core/src/catalog.rs`.
    const fn spec(self) -> Spec {
        let (id, codec, scale, min, max, verified) = match self {
            Param::Gain => ([0x25, 0x62, 0xd7], Codec::I16, 100.0, -48.0, 12.0, true),
            Param::Delay => ([0x27, 0x60, 0xdf], Codec::U32, 1000.0, 0.0, 100.0, false),
            Param::Mute => ([0x2a, 0x65, 0xd9], Codec::Bool, 1.0, 0.0, 1.0, true),
            Param::Polarity => ([0x2a, 0x6a, 0xd8], Codec::Bool, 1.0, 0.0, 1.0, true),
            Param::Link => ([0x2a, 0x68, 0xce], Codec::Bool, 1.0, 0.0, 1.0, true),
            Param::EqEnable => ([0x2a, 0x67, 0xcf], Codec::Bool, 1.0, 0.0, 1.0, true),
            Param::EqType => ([0x2a, 0x67, 0xd4], Codec::Type, 1.0, 0.0, 8.0, true),
            Param::EqFreq => ([0x25, 0x67, 0xd6], Codec::U16, 1.0, 20.0, 20000.0, false),
            Param::EqQ => ([0x25, 0x67, 0xd5], Codec::U16, 10.0, 0.1, 20.0, false),
            Param::EqGain => ([0x25, 0x67, 0xd7], Codec::I16, 100.0, -18.0, 18.0, false),
        };
        Spec { id, codec, scale, min, max, verified }
    }

    /// Rounds `value` to this parameter's step and checks it against its range. Returns the raw wire integer.
    fn quantize(self, value: f64) -> Result<i64, Error> {
        let s = self.spec();
        let raw = (value * s.scale).round();
        if raw.is_finite() && (s.min * s.scale).round() <= raw && raw <= (s.max * s.scale).round() {
            Ok(raw as i64)
        } else {
            Err(Error::Value)
        }
    }

    /// Returns the channel and band selectors of this parameter on channel `ch`, band `band`.
    ///
    /// `band` counts only for EQ fields. Errors: `Channel`, `Band`, `Absent` (polarity on an input),
    /// `Unknown` (a 3/4 link). A link frame addresses the pair through its first channel.
    pub(crate) fn address(self, ch: Channel, band: u8) -> Result<(u8, u8), Error> {
        let selector = ch.selector()?;
        match (self, ch) {
            (Param::Polarity, Channel::In(_)) => Err(Error::Absent),
            (Param::Link, Channel::In(1 | 2)) => Ok((Channel::In(1).selector()?, LINK_INDEX)),
            (Param::Link, Channel::Out(1 | 2)) => Ok((Channel::Out(1).selector()?, LINK_INDEX)),
            (Param::Link, _) => Err(Error::Unknown),
            (p, _) if p.is_eq() => match band {
                1..=BANDS => Ok((selector, BAND_1 ^ (band - 1))),
                _ => Err(Error::Band),
            },
            _ => Ok((selector, BAND_1)),
        }
    }

    /// Returns true if `address(ch, band)` succeeds and each of its bytes was seen in a capture.
    pub(crate) fn seen(self, ch: Channel, band: u8) -> bool {
        // Mute and EQ frames were captured on outputs only. Bands 1, 2 and 10 were captured.
        let bus_seen = matches!(self, Param::Gain | Param::Delay | Param::Link) || matches!(ch, Channel::Out(_));
        let band_seen = !self.is_eq() || matches!(band, 1 | 2 | 10);
        self.address(ch, band).is_ok() && ch.seen() && bus_seen && band_seen
    }
}

/// One field of an EQ band.
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum EqField {
    Enable(bool),
    Type(FilterType),
    /// Frequency, in Hz.
    Freq(f64),
    Q(f64),
    /// Gain, in dB.
    Gain(f64),
}

/// One control change: the content of one set-parameter frame.
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Command {
    Gain {
        ch: Channel,
        db: f64,
    },
    Delay {
        ch: Channel,
        ms: f64,
    },
    Mute {
        ch: Channel,
        on: bool,
    },
    /// Outputs only.
    Polarity {
        ch: Channel,
        inverted: bool,
    },
    /// Links the pair that `ch` belongs to.
    Link {
        ch: Channel,
        on: bool,
    },
    Eq {
        ch: Channel,
        band: u8,
        field: EqField,
    },
}

impl Command {
    /// Builds the command that sets `param` of channel `ch` to `value`.
    ///
    /// `band` counts only when `param` is an EQ field. For a boolean, `value` must be 0 or 1;
    /// for a filter type, its code. Otherwise returns `Error::Value`. Ranges are checked by `encode`.
    pub fn new(param: Param, ch: Channel, band: u8, value: f64) -> Result<Command, Error> {
        let flag = || {
            if value == 0.0 {
                Ok(false)
            } else if value == 1.0 {
                Ok(true)
            } else {
                Err(Error::Value)
            }
        };
        let eq = |field| Command::Eq { ch, band, field };
        Ok(match param {
            Param::Gain => Command::Gain { ch, db: value },
            Param::Delay => Command::Delay { ch, ms: value },
            Param::Mute => Command::Mute { ch, on: flag()? },
            Param::Polarity => Command::Polarity { ch, inverted: flag()? },
            Param::Link => Command::Link { ch, on: flag()? },
            Param::EqEnable => eq(EqField::Enable(flag()?)),
            Param::EqType if value.fract() == 0.0 && (0.0..=255.0).contains(&value) => {
                eq(EqField::Type(FilterType::from_code(value as u8)?))
            }
            Param::EqType => return Err(Error::Value),
            Param::EqFreq => eq(EqField::Freq(value)),
            Param::EqQ => eq(EqField::Q(value)),
            Param::EqGain => eq(EqField::Gain(value)),
        })
    }

    /// Returns the four commands that set EQ band `band` of `ch`: type, frequency, Q, gain, in that order.
    pub fn eq(ch: Channel, band: u8, kind: FilterType, hz: f64, q: f64, db: f64) -> [Command; 4] {
        [EqField::Type(kind), EqField::Freq(hz), EqField::Q(q), EqField::Gain(db)].map(|field| Command::Eq {
            ch,
            band,
            field,
        })
    }

    pub const fn param(&self) -> Param {
        match self {
            Command::Gain { .. } => Param::Gain,
            Command::Delay { .. } => Param::Delay,
            Command::Mute { .. } => Param::Mute,
            Command::Polarity { .. } => Param::Polarity,
            Command::Link { .. } => Param::Link,
            Command::Eq { field, .. } => match field {
                EqField::Enable(_) => Param::EqEnable,
                EqField::Type(_) => Param::EqType,
                EqField::Freq(_) => Param::EqFreq,
                EqField::Q(_) => Param::EqQ,
                EqField::Gain(_) => Param::EqGain,
            },
        }
    }

    pub const fn channel(&self) -> Channel {
        match *self {
            Command::Gain { ch, .. }
            | Command::Delay { ch, .. }
            | Command::Mute { ch, .. }
            | Command::Polarity { ch, .. }
            | Command::Link { ch, .. }
            | Command::Eq { ch, .. } => ch,
        }
    }

    /// Returns the EQ band, or `None` for a control without bands.
    pub const fn band(&self) -> Option<u8> {
        match *self {
            Command::Eq { band, .. } => Some(band),
            _ => None,
        }
    }

    /// Returns the value as a number: a boolean as 0 or 1, a filter type as its code.
    pub fn value(&self) -> f64 {
        match *self {
            Command::Gain { db: v, .. }
            | Command::Delay { ms: v, .. }
            | Command::Eq { field: EqField::Freq(v) | EqField::Q(v) | EqField::Gain(v), .. } => v,
            Command::Mute { on: b, .. }
            | Command::Polarity { inverted: b, .. }
            | Command::Link { on: b, .. }
            | Command::Eq { field: EqField::Enable(b), .. } => f64::from(u8::from(b)),
            Command::Eq { field: EqField::Type(t), .. } => f64::from(t.code()),
        }
    }

    /// Returns the frame that carries this command, with sequence byte `seq`.
    ///
    /// Errors: `Channel`, `Band`, `Value`, `Absent`, `Unknown`. See docs/protocol-contract.md.
    pub fn encode(&self, seq: Seq) -> Result<Frame, Error> {
        let param = self.param();
        let spec = param.spec();
        let (selector, band) = param.address(self.channel(), self.band().unwrap_or(1))?;
        let raw = param.quantize(self.value())?;
        let end = 6 + spec.codec.width();
        let mut body = [0; 10];
        body[0] = OP_SET;
        body[1..4].copy_from_slice(&spec.id);
        body[4] = selector;
        body[5] = band;
        spec.codec.put(raw, &mut body[6..end]);
        Ok(frame::seal(&body[..end], seq))
    }

    /// Reads one whole set-parameter frame. Returns its command and sequence byte.
    ///
    /// Accepts exactly the frames `encode` builds: a well-formed frame of any other form returns
    /// `Error::Unsupported`. Other errors: `Frame`, `Seq`, `Channel`, `Band`, `Value`.
    pub fn decode(frame: &[u8]) -> Result<(Command, Seq), Error> {
        let (body, seq) = frame::open(frame)?;
        let &[OP_SET, a, b, c, selector, band, ref value @ ..] = body else {
            return Err(Error::Unsupported);
        };
        let param = Param::ALL.into_iter().find(|p| p.spec().id == [a, b, c]).ok_or(Error::Unsupported)?;
        let spec = param.spec();
        let raw = spec.codec.get(value).ok_or(Error::Unsupported)?;
        let band = if param.is_eq() { band_number(band)? } else { 1 };
        let cmd = Command::new(param, Channel::from_selector(selector)?, band, raw as f64 / spec.scale)?;
        // Catches what the fields above do not check, such as a band selector on a control without bands.
        if *cmd.encode(seq)? != *frame {
            return Err(Error::Unsupported);
        }
        Ok((cmd, seq))
    }

    /// Returns true if every address byte of this command's frame was seen in a capture:
    /// the parameter ID on that bus, the channel selector and the band selector. Says nothing about the value.
    pub fn verified(&self) -> bool {
        self.param().seen(self.channel(), self.band().unwrap_or(1))
    }
}

/// Returns the band number of band selector `byte`. `Error::Band` outside bands 1 to 10.
fn band_number(byte: u8) -> Result<u8, Error> {
    match byte ^ BAND_1 {
        n @ 0..BANDS => Ok(n + 1),
        _ => Err(Error::Band),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn codes_match_their_position() {
        for (i, p) in Param::ALL.into_iter().enumerate() {
            assert_eq!(p as usize, i);
            assert_eq!(Param::from_code(i as u8), Ok(p));
        }
        assert_eq!(Param::from_code(10), Err(Error::Param));
        for t in FilterType::ALL {
            assert_eq!(FilterType::from_code(t.code()), Ok(t));
        }
        assert_eq!(FilterType::from_code(7), Err(Error::Value));
        for code in 1..=8 {
            assert_eq!(Channel::from_code(code).map(Channel::code), Ok(code));
        }
        assert_eq!(Channel::from_code(0), Err(Error::Channel));
        assert_eq!(Channel::from_code(9), Err(Error::Channel));
    }

    #[test]
    fn selectors_follow_docs() {
        let sel = |ch: Channel| ch.selector().unwrap();
        assert_eq!([1, 2, 3, 4].map(|n| sel(Channel::In(n))), [0x7b, 0x7a, 0x79, 0x78]);
        assert_eq!([1, 2, 3, 4].map(|n| sel(Channel::Out(n))), [0xfb, 0xfa, 0xf9, 0xf8]);
        for byte in 0..=255 {
            if let Ok(ch) = Channel::from_selector(byte) {
                assert_eq!(ch.selector(), Ok(byte));
            }
        }
        assert_eq!(Channel::In(0).selector(), Err(Error::Channel));
        assert_eq!(Channel::Out(5).selector(), Err(Error::Channel));
    }

    #[test]
    fn band_selectors_follow_the_xor_rule() {
        let index = |band| Param::EqFreq.address(Channel::Out(1), band).unwrap().1;
        assert_eq!([1, 2, 3, 10].map(index), [0x2a, 0x2b, 0x28, 0x23]);
        for band in 1..=BANDS {
            assert_eq!(band_number(index(band)), Ok(band));
        }
        assert_eq!(Param::EqFreq.address(Channel::Out(1), 0), Err(Error::Band));
        assert_eq!(Param::EqFreq.address(Channel::Out(1), 11), Err(Error::Band));
        assert_eq!(band_number(0x2a ^ 10), Err(Error::Band));
    }

    #[test]
    fn quantize_rounds_then_checks_bounds() {
        assert_eq!(Param::Gain.quantize(-11.1), Ok(-1110));
        assert_eq!(Param::Gain.quantize(-48.004), Ok(-4800));
        assert_eq!(Param::Gain.quantize(-48.006), Err(Error::Value));
        assert_eq!(Param::Gain.quantize(12.0), Ok(1200));
        assert_eq!(Param::EqQ.quantize(1.75), Ok(18));
        assert_eq!(Param::EqQ.quantize(0.04), Err(Error::Value));
        for bad in [f64::NAN, f64::INFINITY, f64::NEG_INFINITY] {
            assert_eq!(Param::Delay.quantize(bad), Err(Error::Value));
        }
    }

    #[test]
    fn new_checks_booleans_and_filter_codes() {
        let ch = Channel::Out(1);
        assert_eq!(Command::new(Param::Mute, ch, 0, 1.0), Ok(Command::Mute { ch, on: true }));
        assert_eq!(Command::new(Param::Mute, ch, 0, 0.5), Err(Error::Value));
        assert_eq!(Command::new(Param::EqType, ch, 1, 8.0).map(|c| c.value()), Ok(8.0));
        for bad in [7.0, 2.5, -1.0, 256.0, f64::NAN] {
            assert_eq!(Command::new(Param::EqType, ch, 1, bad), Err(Error::Value), "{bad}");
        }
    }

    #[test]
    fn new_inverts_param_channel_band_value() {
        let cmds = Command::eq(Channel::Out(3), 7, FilterType::HighShelf, 440.0, 1.7, -3.0);
        for cmd in cmds {
            let band = cmd.band().unwrap();
            assert_eq!(Command::new(cmd.param(), cmd.channel(), band, cmd.value()), Ok(cmd));
        }
    }

    #[test]
    fn controls_exist_where_docs_say() {
        let (i1, o1, o3) = (Channel::In(1), Channel::Out(1), Channel::Out(3));
        assert_eq!(Param::Polarity.address(i1, 1), Err(Error::Absent));
        assert_eq!(Param::Link.address(Channel::In(2), 1), Ok((0x7b, 0x28)));
        assert_eq!(Param::Link.address(Channel::In(3), 1), Err(Error::Unknown));
        assert_eq!(Param::Link.address(o3, 1), Err(Error::Unknown));
        assert_eq!(Param::Link.address(Channel::Out(2), 1), Ok((0xfb, 0x28)));
        assert!(Param::Gain.seen(i1, 1) && Param::Gain.seen(Channel::In(2), 1));
        assert!(!Param::Gain.seen(Channel::In(3), 1), "input 3 selector is predicted");
        assert!(Param::Mute.seen(o1, 1) && !Param::Mute.seen(i1, 1), "input mute never captured");
        assert!(!Param::EqFreq.seen(i1, 1), "input EQ never captured");
        assert!(Param::EqFreq.seen(o3, 10) && !Param::EqFreq.seen(o3, 3));
        assert!(!Param::Link.seen(o3, 1));
    }
}
