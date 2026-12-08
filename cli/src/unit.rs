//! The state of a simulated unit: the value of every control a frame can set. Pure, no I/O.
//! It starts at the defaults of the mock GUI (`gui/core`): the real unit's power-on state is not known.

use std::fmt::Write;

use admark::{BANDS, CHANNELS, Channel, Command, EqField, FilterType, Param};
use clap::ValueEnum;

use crate::args::{channel_name, field_name, flag_words, value_name};

/// Default EQ frequencies: octaves from 20 Hz, as in `gui/core`.
const EQ_HZ: [f64; BANDS as usize] = [20.0, 40.0, 80.0, 160.0, 320.0, 640.0, 1280.0, 2560.0, 5120.0, 10240.0];

/// The unit to simulate. Both take the same frames: the protocol shows no difference between them yet.
#[derive(Clone, Copy, Debug, PartialEq, Eq, ValueEnum)]
pub enum Model {
    Ad42,
    Ad442,
}

impl Model {
    pub const fn name(self) -> &'static str {
        match self {
            Model::Ad42 => "AD42",
            Model::Ad442 => "AD442",
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq)]
struct Band {
    on: bool,
    kind: FilterType,
    hz: f64,
    q: f64,
    db: f64,
}

impl Band {
    /// Returns band `i`, zero-based, as a new channel has it: a flat bell.
    const fn default(i: usize) -> Band {
        Band { on: true, kind: FilterType::Bell, hz: EQ_HZ[i], q: 1.0, db: 0.0 }
    }

    const fn fields(&self) -> [EqField; 5] {
        [
            EqField::Enable(self.on),
            EqField::Type(self.kind),
            EqField::Freq(self.hz),
            EqField::Q(self.q),
            EqField::Gain(self.db),
        ]
    }
}

#[derive(Clone, Copy, Debug, PartialEq)]
struct Strip {
    gain: f64,
    delay: f64,
    mute: bool,
    /// Outputs only: frames cannot set it on an input.
    inverted: bool,
    eq: [Band; BANDS as usize],
}

/// One simulated unit.
#[derive(Clone, Debug, PartialEq)]
pub struct Unit {
    pub model: Model,
    /// Inputs, then outputs.
    strips: [[Strip; CHANNELS as usize]; 2],
    /// Pair links 1/2 and 3/4 of the inputs, then of the outputs. Frames set the 1/2 links only.
    links: [[bool; 2]; 2],
}

impl Unit {
    pub fn new(model: Model) -> Unit {
        let eq = std::array::from_fn(Band::default);
        let strip = Strip { gain: 0.0, delay: 0.0, mute: false, inverted: false, eq };
        Unit { model, strips: [[strip; CHANNELS as usize]; 2], links: [[false; 2]; 2] }
    }

    /// Sets what `cmd` sets. Returns the command that would set it back: same control, previous value.
    ///
    /// `cmd` must address an existing control, as every command `Command::decode` returns does.
    pub fn apply(&mut self, cmd: Command) -> Command {
        let mut old = cmd;
        let (bus, i) = slot(cmd.channel());
        let strip = &mut self.strips[bus][i];
        match &mut old {
            Command::Gain { db, .. } => std::mem::swap(&mut strip.gain, db),
            Command::Delay { ms, .. } => std::mem::swap(&mut strip.delay, ms),
            Command::Mute { on, .. } => std::mem::swap(&mut strip.mute, on),
            Command::Polarity { inverted, .. } => std::mem::swap(&mut strip.inverted, inverted),
            Command::Link { on, .. } => std::mem::swap(&mut self.links[bus][i / 2], on),
            Command::Eq { band, field, .. } => {
                let b = &mut strip.eq[usize::from(*band) - 1];
                match field {
                    EqField::Enable(v) => std::mem::swap(&mut b.on, v),
                    EqField::Type(v) => std::mem::swap(&mut b.kind, v),
                    EqField::Freq(v) => std::mem::swap(&mut b.hz, v),
                    EqField::Q(v) => std::mem::swap(&mut b.q, v),
                    EqField::Gain(v) => std::mem::swap(&mut b.db, v),
                }
            }
        }
        old
    }

    /// Returns the state as text that ends with a blank line: one row per channel, then the EQ bands
    /// that differ from their default, as `set` words.
    pub fn render(&self) -> String {
        let word = |param, on: bool| flag_words(param).map_or("", |(off, yes)| if on { yes } else { off });
        let mut out = format!("{} state\n", self.model.name());
        out += &format!("{:<6}{:>9}{:>10}  {:<6}{:<10}link\n", "", "gain", "delay", "mute", "polarity");
        for ch in channels() {
            let (bus, i) = slot(ch);
            let s = &self.strips[bus][i];
            let polarity = if bus == 0 { "-" } else { word(Param::Polarity, s.inverted) };
            let (mute, link) = (word(Param::Mute, s.mute), word(Param::Link, self.links[bus][i / 2]));
            let _ = writeln!(
                out,
                "{:<6}{:>6} dB{:>7} ms  {mute:<6}{polarity:<10}{link}",
                channel_name(ch),
                s.gain,
                s.delay
            );
        }
        let mut bands = String::new();
        for ch in channels() {
            let (bus, i) = slot(ch);
            for (b, band) in self.strips[bus][i].eq.iter().enumerate() {
                let words: Vec<String> = band
                    .fields()
                    .into_iter()
                    .zip(Band::default(b).fields())
                    .filter(|(now, default)| now != default)
                    .map(|(field, _)| {
                        let cmd = Command::Eq { ch, band: b as u8 + 1, field };
                        format!("{}={}", field_name(cmd.param()), value_name(&cmd))
                    })
                    .collect();
                if !words.is_empty() {
                    let _ = writeln!(bands, "  {}.eq{} {}", channel_name(ch), b + 1, words.join(" "));
                }
            }
        }
        if bands.is_empty() {
            out += "EQ: every band at its default\n";
        } else {
            out += &format!("EQ bands off their default:\n{bands}");
        }
        out + "\n"
    }
}

/// Returns every channel: inputs, then outputs.
fn channels() -> impl Iterator<Item = Channel> {
    (1..=CHANNELS).map(Channel::In).chain((1..=CHANNELS).map(Channel::Out))
}

/// Returns the bus of `ch`, inputs 0 and outputs 1, and its zero-based index on that bus.
fn slot(ch: Channel) -> (usize, usize) {
    match ch {
        Channel::In(n) => (0, usize::from(n) - 1),
        Channel::Out(n) => (1, usize::from(n) - 1),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use admark::Channel::{In, Out};

    #[test]
    fn apply_returns_the_previous_value() {
        let mut unit = Unit::new(Model::Ad42);
        let mute = Command::Mute { ch: Out(2), on: true };
        assert_eq!(unit.apply(mute), Command::Mute { ch: Out(2), on: false });
        assert_eq!(unit.apply(mute), mute, "unchanged");
        let freq = Command::Eq { ch: Out(1), band: 10, field: EqField::Freq(12000.0) };
        assert_eq!(unit.apply(freq), Command::Eq { ch: Out(1), band: 10, field: EqField::Freq(10240.0) });
    }

    #[test]
    fn a_link_frame_sets_its_pair() {
        let mut unit = Unit::new(Model::Ad42);
        unit.apply(Command::Link { ch: In(1), on: true });
        let rows: Vec<String> = unit.render().lines().skip(2).take(4).map(str::to_owned).collect();
        assert!(rows[0].ends_with(" on") && rows[1].ends_with(" on"), "{rows:?}");
        assert!(rows[2].ends_with(" off") && rows[3].ends_with(" off"), "{rows:?}");
    }

    #[test]
    fn render_lists_each_channel_and_the_bands_off_their_default() {
        let mut unit = Unit::new(Model::Ad442);
        assert!(unit.render().contains("EQ: every band at its default\n"));
        for cmd in [
            Command::Gain { ch: Out(1), db: -6.5 },
            Command::Polarity { ch: Out(1), inverted: true },
            Command::Eq { ch: Out(3), band: 2, field: EqField::Type(FilterType::LowShelf) },
            Command::Eq { ch: Out(3), band: 2, field: EqField::Gain(-3.0) },
        ] {
            unit.apply(cmd);
        }
        let text = unit.render();
        assert!(text.starts_with("AD442 state\n"), "{text}");
        assert!(text.contains("\nin1        0 dB      0 ms  off   -         off\n"), "{text}");
        assert!(text.contains("\nout1    -6.5 dB      0 ms  off   inverted  off\n"), "{text}");
        assert!(text.ends_with("EQ bands off their default:\n  out3.eq2 type=lowshelf gain=-3\n\n"), "{text}");
    }
}
