//! The reference sections that end each help page. Ranges, steps, channels, bands and verified addresses
//! are computed from the library, so the help cannot drift from what `set` accepts.

use admark::{BANDS, CHANNELS, Channel, Command, FilterType, Param, Seq};
use clap::builder::styling::Styles;

use crate::args::{ALIASES, channel_name, field_name, flag_words, type_name, unit};
use crate::link::{CONNECT_TIMEOUT, PORT};

/// Styles of every help page. The sections built here reuse its header and literal styles.
pub const STYLES: Styles = Styles::styled();

/// Returns the reference that ends `admark --help`.
pub fn main() -> String {
    page(&[
        section(
            "Connection",
            &[
                line(format!(
                    "TCP port {PORT}, one connection per run, connect timeout {} s.",
                    CONNECT_TIMEOUT.as_secs()
                )),
                line("The sequence byte starts at 01 on each connection, polls included."),
                line("Each frame waits up to --timeout for the reply carrying its sequence byte."),
                line("A missing reply is reported, and the next frame goes anyway."),
                line("Replies to other sequence bytes are skipped. -v shows them as (stray)."),
            ],
        ),
        section(
            "Examples",
            &[
                row("admark -H 169.254.107.75 set out1 mute=on", "Mute output 1"),
                row("admark set -n out1.eq1 type=bell freq=440", "Print the two frames, send nothing"),
                row("admark decode 000c444aed2562d77b2a98a3fd00ff1ca1", "Prints in1 gain=-11"),
                row("admark poll -c 0 -i 1000", "Poll once a second until Ctrl-C"),
                row("admark sim", "Simulate a unit, to test without one"),
            ],
        ),
        exit_codes(&[
            "Every frame sent and answered; with -n, every frame printed",
            "Bad argument, value, file or frame; set sent nothing",
            "Connection failed or closed, or a malformed reply",
            "Sent, but at least one frame got no reply within --timeout",
        ]),
        format!("{} lists every target, field, value and range.\n", literal("admark help set")),
    ])
}

/// Returns the usage line of `admark set`, which `-f` makes two.
pub fn set_usage() -> String {
    let set = literal("admark set");
    format!("{set} [OPTIONS] <TARGET>... <FIELD=VALUE>...\n       {set} [OPTIONS] --file <FILE>")
}

/// Returns the reference that ends `admark set --help`: every target, field, value, range and guard.
pub fn set() -> String {
    let channels = channel_list(&channels().collect::<Vec<_>>());
    page(&[
        section(
            "Rules",
            &[
                line("Targets come first, then fields. An argument that contains = is a field."),
                line("Each field goes to every target, in order, then the next field. One frame each."),
                line("Everything is checked before connecting: an error sends nothing."),
                line("-n prints each frame, then the command read back from it, with the value as rounded."),
            ],
        ),
        section(
            "Targets",
            &[
                row(format!("in1 … in{CHANNELS}"), "Input channels"),
                row(format!("out1 … out{CHANNELS}"), "Output channels"),
                row(format!("in1.eq1 … out{CHANNELS}.eq{BANDS}"), format!("EQ band 1 to {BANDS} of a channel")),
            ],
        ),
        section(&format!("Channel fields, on {channels}"), &fields(false)),
        section(&format!("EQ fields, on every channel, bands 1 to {BANDS}"), &fields(true)),
        section("EQ types, with their name in ALLControl", &types()),
        section(
            "Values",
            &[
                line("Numbers are rounded to their step. Out of range is an error, never clamped."),
                line("(*) Range from the GUI catalog: no unit was seen accepting all of it."),
            ],
        ),
        section("Addresses seen in a capture; any other needs --unverified", &seen()),
        section(
            "Guards",
            &[
                row("--unverified", "Allows an address not listed above. It may reach another control."),
                row("--force", "Allows mute=off on an output, and an output gain above 0 dB."),
            ],
        ),
        section(
            "File, with -f FILE, or -f - for stdin",
            &[
                line("One command per line: TARGET… FIELD=VALUE…"),
                line("Blank lines and lines starting with # are skipped. Errors name the line: show.txt:3: …"),
            ],
        ),
        section(
            "Examples",
            &[
                row("admark set out1.eq1 type=bell freq=440 q=1.7 gain=-3", "A whole EQ band: four frames"),
                row("admark set out1 out2 mute=on gain=-6", "Mute both outputs, then set both gains"),
                row("admark set out1.eq{1..10} enable=off", "Every band of out1, by shell expansion"),
                row("admark set --force out1 mute=off", "Unmute an output"),
                row("admark set -n --unverified in3 gain=-3", "Print the frame of an unverified address"),
                row("admark set -f show.txt", "Every command of a file, on one connection"),
            ],
        ),
        exit_codes(&[
            "Every frame sent and answered; with -n, every frame printed",
            "Bad target, field, value or file, or a guard flag missing; nothing sent",
            "Connection failed or closed, or a malformed reply",
            "Every frame sent, but at least one got no reply within --timeout",
        ]),
    ])
}

/// Returns the reference that ends `admark decode --help`.
pub fn decode() -> String {
    page(&[
        section(
            "Input",
            &[
                line("Arguments are joined into one stream of frames. Spaces between hex digits are ignored."),
                line("Without arguments, each stdin line is one stream. Blank lines and # lines are skipped."),
            ],
        ),
        section(
            "Output, one line per frame",
            &[
                row("out1.eq1 type=bell", "A set frame, as the words that rebuild it with set"),
                row("# poll", "A poll frame; set -f skips the line"),
                line("A frame that cannot be read goes to stderr, in hex, with the reason. Decoding goes on."),
            ],
        ),
        section(
            "Examples",
            &[
                row("admark decode 000c444aed2562d77b2a98a3fd00ff1ca1", "Prints in1 gain=-11"),
                row("admark decode '00 04 44 4a fd 00 ff 8b 29'", "Spaces are fine: prints # poll"),
                row("admark decode < show.hex > show.txt", "Save frames as a file for set -f"),
            ],
        ),
        exit_codes(&["Every frame read", "Bad hex, or at least one frame that could not be read"]),
    ])
}

/// Returns the reference that ends `admark poll --help`.
pub fn poll() -> String {
    page(&[
        section(
            "Output, one line per poll",
            &[
                row("01  41 bytes  1.8 ms", "Sequence byte, reply length, round trip"),
                row("02  no reply", "Nothing within --timeout; the next poll goes anyway"),
                line("With -n, each poll frame in hex instead."),
            ],
        ),
        section(
            "Examples",
            &[
                row("admark poll", "Check that the unit answers"),
                row("admark poll -c 5", "Five polls, 60 ms apart, as ALLControl sends them"),
                row("admark poll -c 0 -i 1000", "One poll a second until Ctrl-C"),
            ],
        ),
        exit_codes(&[
            "Every poll answered; with -n, every poll printed",
            "Bad argument",
            "Connection failed or closed, or a malformed reply",
            "At least one poll got no reply within --timeout",
        ]),
    ])
}

/// Returns the reference that ends `admark sim --help`.
pub fn sim() -> String {
    page(&[
        section(
            "Behaviour",
            &[
                line("Answers each set frame and poll with a 41-byte reply that carries its sequence byte."),
                line("Applies each set frame to the state. A frame the library cannot read is answered, no change."),
                line("A malformed frame gets no reply. Clients share one state; each has its own sequence count."),
                line("The state starts at the mock GUI's defaults. The two models differ only by name."),
            ],
        ),
        section(
            "Output, one line per frame",
            &[
                row("c1 > 00 0b … d7 b2   out1 mute=on   (was off)", "Connection, frame, set words, old value"),
                row("c1 > 00 04 … 8b 29   # poll", "Polls and replies (c1 <) with -v only"),
                line("Enter prints the state: one row per channel, then the EQ bands off their default."),
            ],
        ),
        section(
            "Examples",
            &[
                row("admark sim", "Simulate an AD42 on 127.0.0.1"),
                row("admark -H 127.0.0.1 set out1 mute=on", "In another shell: mute its output 1"),
                row("admark sim -l 0.0.0.0:50675 -m ad442", "An AD442 that other machines can reach"),
            ],
        ),
        exit_codes(&["Not used: it runs until Ctrl-C", "Bad argument", "Cannot listen on the address"]),
    ])
}

/// A row of a section: a literal, such as a field, and its description.
/// An empty literal makes a plain line; an empty description, a bare literal.
type Row = (String, String);

fn row(literal: impl Into<String>, text: impl Into<String>) -> Row {
    (literal.into(), text.into())
}

fn line(text: impl Into<String>) -> Row {
    (String::new(), text.into())
}

/// Renders `heading` and `rows` the way clap renders its own sections: styled heading, aligned rows.
fn section(heading: &str, rows: &[Row]) -> String {
    let h = STYLES.get_header();
    let width = rows.iter().map(|(lit, _)| lit.chars().count()).max().unwrap_or(0);
    let mut out = format!("{h}{heading}:{h:#}\n");
    for (lit, text) in rows {
        let pad = width - lit.chars().count();
        out += &match (lit.is_empty(), text.is_empty()) {
            (true, _) => format!("  {text}\n"),
            (false, true) => format!("  {}\n", literal(lit)),
            (false, false) => format!("  {}{:pad$}  {text}\n", literal(lit), ""),
        };
    }
    out
}

/// Joins sections with a blank line, as clap separates its own.
fn page(sections: &[String]) -> String {
    sections.join("\n").trim_end().to_string()
}

/// Renders `descriptions` as the exit codes 0, 1, 2… they describe.
fn exit_codes(descriptions: &[&str]) -> String {
    section(
        "Exit codes",
        &descriptions.iter().enumerate().map(|(code, d)| row(code.to_string(), *d)).collect::<Vec<_>>(),
    )
}

fn literal(text: &str) -> String {
    let l = STYLES.get_literal();
    format!("{l}{text}{l:#}")
}

/// Returns a row per field of an EQ target if `eq`, else of a channel target.
fn fields(eq: bool) -> Vec<Row> {
    Param::ALL.into_iter().filter(|p| p.is_eq() == eq).map(|p| row(syntax(p), describe(p))).collect()
}

/// Returns `param` as typed, with a placeholder for its value: `gain=DB`, `mute=off|on`.
fn syntax(param: Param) -> String {
    let value = match param {
        Param::Gain | Param::EqGain => "DB".to_string(),
        Param::Delay => "MS".into(),
        Param::EqType => "TYPE".into(),
        Param::EqFreq => "HZ".into(),
        Param::EqQ => "Q".into(),
        Param::Mute | Param::Polarity | Param::Link | Param::EqEnable => {
            flag_words(param).map(|(off, on)| format!("{off}|{on}")).unwrap_or_default()
        }
    };
    format!("{}={value}", field_name(param))
}

/// Describes `param`: what it does or its range and step, then the channels it exists on, if not all.
fn describe(param: Param) -> String {
    let r = param.range();
    let mut parts = vec![match param {
        Param::Mute => "on mutes".to_string(),
        Param::Polarity => "inverted flips the signal".into(),
        Param::Link => "on links the pair the channel belongs to".into(),
        Param::EqEnable => "on enables the band".into(),
        Param::EqType => "a filter type, below".into(),
        Param::Gain | Param::Delay | Param::EqFreq | Param::EqQ | Param::EqGain => {
            let star = if r.verified { "" } else { " (*)" };
            format!("{} to {}{}, step {}{star}", r.min, r.max, unit(param), r.step)
        }
    }];
    if param == Param::EqFreq {
        parts.push("1.2k is 1200".into());
    }
    let on = exists_on(param);
    if on.len() < channels().count() {
        parts.push(format!("only on {}", channel_list(&on)));
    }
    parts.join("; ")
}

/// Returns a row per filter type: its name, its name in ALLControl, and its aliases.
fn types() -> Vec<Row> {
    FilterType::ALL
        .into_iter()
        .map(|t| {
            let aliases: Vec<_> = ALIASES.into_iter().filter(|&(_, a)| a == t).map(|(name, _)| name).collect();
            let alias = if aliases.is_empty() { String::new() } else { format!("; alias {}", aliases.join(", ")) };
            row(type_name(t), format!("{}{alias}", t.label()))
        })
        .collect()
}

/// Returns a row per group of fields whose addresses were seen on the same channels and bands.
fn seen() -> Vec<Row> {
    let mut groups: Vec<(bool, Vec<&str>, String)> = Vec::new();
    for p in Param::ALL {
        let (chs, bands) = seen_on(p);
        let on = match p.is_eq() {
            true => format!("{}; bands {}", channel_list(&chs), band_list(&bands)),
            false => channel_list(&chs),
        };
        match groups.iter_mut().find(|(eq, _, o)| *eq == p.is_eq() && *o == on) {
            Some((_, names, _)) => names.push(field_name(p)),
            None => groups.push((p.is_eq(), vec![field_name(p)], on)),
        }
    }
    groups
        .into_iter()
        .map(|(eq, names, on)| row(format!("{}{}", if eq { "EQ " } else { "" }, names.join(", ")), on))
        .collect()
}

/// Every channel, inputs then outputs.
fn channels() -> impl Iterator<Item = Channel> {
    (1..=CHANNELS).map(Channel::In).chain((1..=CHANNELS).map(Channel::Out))
}

/// Returns the command that sets `param` of `ch`, band `band`, to the lowest value of its range.
fn probe(param: Param, ch: Channel, band: u8) -> Option<Command> {
    Command::new(param, ch, band, param.range().min).ok()
}

/// Returns the channels where the unit has `param`: those where its frame encodes.
fn exists_on(param: Param) -> Vec<Channel> {
    channels().filter(|&ch| probe(param, ch, 1).is_some_and(|c| c.encode(Seq::FIRST).is_ok())).collect()
}

/// Returns the channels, and the bands for an EQ field, where an address of `param` was seen in a capture.
/// The help prints them as a product, which the `seen_addresses_are_a_product` test checks.
fn seen_on(param: Param) -> (Vec<Channel>, Vec<u8>) {
    let bands: Vec<u8> = if param.is_eq() { (1..=BANDS).collect() } else { vec![1] };
    let seen = |ch, band| probe(param, ch, band).is_some_and(|c| c.verified());
    let chs = channels().filter(|&ch| bands.iter().any(|&b| seen(ch, b))).collect();
    let seen_bands = bands.iter().copied().filter(|&b| channels().any(|ch| seen(ch, b))).collect();
    (chs, seen_bands)
}

fn channel_list(chs: &[Channel]) -> String {
    let follows =
        |a, b| matches!((a, b), (Channel::In(x), Channel::In(y)) | (Channel::Out(x), Channel::Out(y)) if y == x + 1);
    runs(chs, channel_name, follows)
}

fn band_list(bands: &[u8]) -> String {
    runs(bands, |b| b.to_string(), |a, b| b == a + 1)
}

/// Joins `items` with commas, writing each run of three or more as `first … last`.
/// `follows(a, b)` says whether `b` comes right after `a`.
fn runs<T: Copy>(items: &[T], name: impl Fn(T) -> String, follows: impl Fn(T, T) -> bool) -> String {
    let mut groups: Vec<Vec<T>> = Vec::new();
    for &x in items {
        match groups.last_mut() {
            Some(g) if g.last().is_some_and(|&last| follows(last, x)) => g.push(x),
            _ => groups.push(vec![x]),
        }
    }
    let group = |g: &Vec<T>| match *g.as_slice() {
        [first, _, .., last] => format!("{} … {}", name(first), name(last)),
        _ => g.iter().map(|&x| name(x)).collect::<Vec<_>>().join(", "),
    };
    groups.iter().map(group).collect::<Vec<_>>().join(", ")
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::args::targets;
    use admark::Channel::{In, Out};

    #[test]
    fn runs_collapse_three_or_more() {
        assert_eq!(channel_list(&channels().collect::<Vec<_>>()), "in1 … in4, out1 … out4");
        assert_eq!(channel_list(&[In(1), In(2), Out(1), Out(2), Out(3)]), "in1, in2, out1 … out3");
        assert_eq!(band_list(&[1, 2, 10]), "1, 2, 10");
        assert_eq!(band_list(&[1, 2, 3, 5]), "1 … 3, 5");
        assert_eq!(band_list(&[]), "");
    }

    /// `seen` prints channels × bands: that must be exactly the verified addresses.
    #[test]
    fn seen_addresses_are_a_product() {
        for p in Param::ALL {
            let (chs, bands) = seen_on(p);
            for ch in channels() {
                for band in 1..=BANDS {
                    let listed = chs.contains(&ch) && (!p.is_eq() || bands.contains(&band));
                    let verified = probe(p, ch, band).is_some_and(|c| c.verified());
                    assert_eq!(listed, verified, "{p:?} {ch:?} band {band}");
                }
            }
        }
    }

    #[test]
    fn set_reference_lists_every_field_type_and_target() {
        let text = set();
        for p in Param::ALL {
            assert!(text.contains(&syntax(p)), "{}", syntax(p));
        }
        for t in FilterType::ALL {
            assert!(text.contains(type_name(t)) && text.contains(t.label()), "{t:?}");
        }
        for (alias, _) in ALIASES {
            assert!(text.contains(&format!("alias {alias}")));
        }
        assert!(targets().split(", ").all(|t| text.contains(t)));
    }

    #[test]
    fn fields_carry_range_and_presence() {
        assert_eq!(describe(Param::Gain), "-48 to 12 dB, step 0.01");
        assert_eq!(describe(Param::Polarity), "inverted flips the signal; only on out1 … out4");
        assert_eq!(describe(Param::Link), "on links the pair the channel belongs to; only on in1, in2, out1, out2");
        assert_eq!(syntax(Param::Polarity), "polarity=normal|inverted");
    }
}
