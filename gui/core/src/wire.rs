//! Which fields of a [`Program`] a frame can set, as [`zerodsp::Command`]s.
//!
//! Only gain, delay, mute, polarity, the 1/2 links and the PEQ have known commands. Every other field
//! (names, source, HPF, LPF, limiter, compressor, routing, FIR, 3/4 links, unit settings) stays in the GUI.
//! See docs/wire-format.md, "Which command IDs are known".

use zerodsp::{Channel as Wire, Command, EqField, FilterType as WireType};

use crate::model::{default_peq, Bus, Channel, ChannelRef, FilterType, Program};

/// Returns every control of `program` that a frame can set, as the command that sets it.
///
/// The order is the sending order: the links, then each channel's gain, delay, mute and polarity,
/// then its PEQ bands. A band's type comes before its frequency, Q and gain, as in [`Command::eq`].
/// The list has the same length and order for every program, so two lists compare item by item.
pub fn controls(program: &Program) -> Vec<Command> {
    let mut out = vec![
        Command::Link { ch: Wire::In(1), on: program.input_links[0] },
        Command::Link { ch: Wire::Out(1), on: program.output_links[0] },
    ];
    for bus in [Bus::Inputs, Bus::Outputs] {
        for (index, ch) in program.bus(bus).iter().enumerate() {
            channel_controls(wire_channel(ChannelRef { bus, index }), ch, &mut out);
        }
    }
    out
}

/// Returns the commands that turn the controls of `before` into those of `after`, in sending order.
pub fn changes(before: &Program, after: &Program) -> Vec<Command> {
    controls(before).into_iter().zip(controls(after)).filter(|(a, b)| a != b).map(|(_, b)| b).collect()
}

/// Returns true if `before` and `after` differ in a field that no frame can set.
pub fn local_changes(before: &Program, after: &Program) -> bool {
    without_controls(before) != without_controls(after)
}

/// Returns the JSON pointers of the PEQ bands of `program` whose address was never seen in a capture,
/// such as `/program/inputs/0/peq/0`. See [`Command::verified`]: every field of a band shares its address.
pub fn unverified_bands(program: &Program) -> Vec<String> {
    let mut out = Vec::new();
    for (bus, name) in [(Bus::Inputs, "inputs"), (Bus::Outputs, "outputs")] {
        for (index, ch) in program.bus(bus).iter().enumerate() {
            let wire = wire_channel(ChannelRef { bus, index });
            for (band, _) in (1..).zip(&ch.peq) {
                if !(Command::Eq { ch: wire, band, field: EqField::Enable(true) }).verified() {
                    out.push(format!("/program/{name}/{index}/peq/{}", band - 1));
                }
            }
        }
    }
    out
}

/// Returns the unit's channel number of `at`: `In(1)` for the first input.
pub fn wire_channel(at: ChannelRef) -> Wire {
    let n = at.index as u8 + 1;
    match at.bus {
        Bus::Inputs => Wire::In(n),
        Bus::Outputs => Wire::Out(n),
    }
}

/// Returns what `cmd` sets, as the GUI labels it: "Out 1 gain", "In 2 EQ 3 type".
pub fn label(cmd: &Command) -> String {
    let ch = match cmd.channel() {
        Wire::In(n) => format!("In {n}"),
        Wire::Out(n) => format!("Out {n}"),
    };
    let field = match *cmd {
        Command::Gain { .. } => "gain",
        Command::Delay { .. } => "delay",
        Command::Mute { .. } => "mute",
        Command::Polarity { .. } => "polarity",
        Command::Link { .. } => return format!("{ch} link"),
        Command::Eq { band, field, .. } => {
            let name = match field {
                EqField::Enable(_) => "on",
                EqField::Type(_) => "type",
                EqField::Freq(_) => "frequency",
                EqField::Q(_) => "Q",
                EqField::Gain(_) => "gain",
            };
            return format!("{ch} EQ {band} {name}");
        }
    };
    format!("{ch} {field}")
}

fn channel_controls(wire: Wire, ch: &Channel, out: &mut Vec<Command>) {
    out.extend([
        Command::Gain { ch: wire, db: ch.gain_db },
        Command::Delay { ch: wire, ms: ch.delay_ms },
        Command::Mute { ch: wire, on: ch.mute },
    ]);
    if matches!(wire, Wire::Out(_)) {
        out.push(Command::Polarity { ch: wire, inverted: ch.polarity_inverted.unwrap_or(false) });
    }
    for (band, b) in (1..).zip(&ch.peq) {
        out.push(Command::Eq { ch: wire, band, field: EqField::Enable(b.enabled) });
        out.extend(Command::eq(wire, band, wire_type(b.kind), b.freq_hz, b.q, b.gain_db));
    }
}

fn wire_type(kind: FilterType) -> WireType {
    match kind {
        FilterType::Bell => WireType::Bell,
        FilterType::Notch => WireType::Notch,
        FilterType::AllPass => WireType::AllPass,
        FilterType::LowShelf => WireType::LowShelf,
        FilterType::HighShelf => WireType::HighShelf,
        FilterType::BandPass => WireType::BandPass,
        FilterType::HighPass => WireType::HighPass,
        FilterType::LowPass => WireType::LowPass,
    }
}

/// Returns `program` with every field of [`controls`] set to a fixed value.
fn without_controls(program: &Program) -> Program {
    let mut p = program.clone();
    p.input_links[0] = false;
    p.output_links[0] = false;
    for ch in p.inputs.iter_mut().chain(&mut p.outputs) {
        ch.gain_db = 0.0;
        ch.delay_ms = 0.0;
        ch.mute = false;
        ch.polarity_inverted = ch.polarity_inverted.map(|_| false);
        ch.peq = default_peq();
    }
    p
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::model::Model;

    fn program() -> Program {
        Program::new(Model::AD42)
    }

    #[test]
    fn every_control_encodes() {
        let all = controls(&program());
        assert_eq!(all.len(), 2 + 8 * 3 + 4 + 8 * 10 * 5);
        for cmd in &all {
            cmd.encode(zerodsp::Seq::FIRST).unwrap_or_else(|e| panic!("{}: {e}", label(cmd)));
        }
    }

    #[test]
    fn changes_lists_only_what_differs() {
        let before = program();
        let mut after = before.clone();
        after.outputs[0].mute = true;
        after.inputs[2].peq[3].kind = FilterType::LowShelf;
        after.inputs[2].peq[3].freq_hz = 120.0;
        after.outputs[3].hpf.enabled = true;
        let got: Vec<String> = changes(&before, &after).iter().map(label).collect();
        assert_eq!(got, ["In 3 EQ 4 type", "In 3 EQ 4 frequency", "Out 1 mute"]);
        assert!(local_changes(&before, &after), "the HPF has no command");
        after.outputs[3].hpf.enabled = false;
        assert!(!local_changes(&before, &after));
    }

    #[test]
    fn links_come_first_and_the_3_4_links_stay_local() {
        let before = program();
        let mut after = before.clone();
        after.outputs[1].gain_db = -6.0;
        after.output_links = [true, true];
        let got = changes(&before, &after);
        assert_eq!(got[0], Command::Link { ch: Wire::Out(1), on: true });
        assert_eq!(got[1], Command::Gain { ch: Wire::Out(2), db: -6.0 });
        assert!(local_changes(&before, &after));
    }

    #[test]
    fn only_output_bands_1_2_and_10_are_verified() {
        let bands = unverified_bands(&program());
        assert_eq!(bands.len(), 4 * 10 + 4 * 7, "every input band, output bands 3 to 9");
        assert!(bands.contains(&"/program/inputs/0/peq/0".to_owned()));
        assert!(bands.contains(&"/program/outputs/3/peq/2".to_owned()));
        for band in [0, 1, 9] {
            assert!(!bands.contains(&format!("/program/outputs/0/peq/{band}")), "band {}", band + 1);
        }
    }

    #[test]
    fn labels() {
        assert_eq!(label(&Command::Polarity { ch: Wire::Out(4), inverted: true }), "Out 4 polarity");
        assert_eq!(label(&Command::Eq { ch: Wire::In(1), band: 10, field: EqField::Q(2.0) }), "In 1 EQ 10 Q");
        assert_eq!(label(&Command::Link { ch: Wire::In(1), on: true }), "In 1 link");
    }
}
