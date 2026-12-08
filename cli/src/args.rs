//! Command-line words ↔ commands: `out1.eq1 type=bell freq=440`, and back. Pure functions, no I/O.
//! The syntax is in README.md, "What a target and a field are".

use admark::{BANDS, CHANNELS, Channel, Command, EqField, Error, FilterType, Frame, Param, Seq};

/// Other names `type=` accepts, with the filter type each stands for.
pub const ALIASES: [(&str, FilterType); 1] = [("peak", FilterType::Bell)];

/// Flags that lift a safety guard. See README.md, "Which commands need a flag".
#[derive(Clone, Copy, Debug, Default)]
pub struct Allow {
    /// Allows addresses never seen in a capture.
    pub unverified: bool,
    /// Allows unmuting an output and raising an output's gain above 0 dB.
    pub force: bool,
}

/// A channel, or one EQ band of it when `band` is set.
#[derive(Clone, Copy, Debug, PartialEq)]
struct Target {
    ch: Channel,
    band: Option<u8>,
}

/// Parses `words`, targets then `FIELD=VALUE` fields, into commands: for each field, one command per target.
///
/// Every command returned encodes. Returns a message naming the faulty words if a target, field or value
/// is invalid, or if a command needs a flag that `allow` lacks.
pub fn parse<S: AsRef<str>>(words: &[S], allow: Allow) -> Result<Vec<Command>, String> {
    let words: Vec<&str> = words.iter().map(AsRef::as_ref).collect();
    let (heads, fields) = words.split_at(words.iter().position(|w| w.contains('=')).unwrap_or(words.len()));
    if heads.is_empty() {
        return Err(format!("no target: start with one of {}", targets()));
    }
    if fields.is_empty() {
        return Err("no field: add FIELD=VALUE, such as gain=-6".into());
    }
    if let Some(word) = fields.iter().find(|w| !w.contains('=')) {
        return Err(format!("{word}: targets go before fields"));
    }
    let picked = heads
        .iter()
        .map(|&w| target(w).map(|t| (w, t)).ok_or_else(|| format!("{w}: not a target; targets are {}", targets())))
        .collect::<Result<Vec<_>, _>>()?;
    fields
        .iter()
        .flat_map(|&f| picked.iter().map(move |&(w, t)| (w, t, f)))
        .map(|(w, t, f)| command(t, f, allow).map_err(|why| format!("{w} {f}: {why}")))
        .collect()
}

/// Parses `text`, one `parse` command per line. Skips blank lines and lines starting with `#`.
/// An error message starts with the 1-based line number.
pub fn parse_lines(text: &str, allow: Allow) -> Result<Vec<Command>, String> {
    text.lines()
        .enumerate()
        .map(|(i, line)| (i + 1, line.trim()))
        .filter(|(_, line)| !line.is_empty() && !line.starts_with('#'))
        .map(|(n, line)| parse(&line.split_whitespace().collect::<Vec<_>>(), allow).map_err(|e| format!("{n}: {e}")))
        .collect::<Result<Vec<_>, _>>()
        .map(|cmds| cmds.concat())
}

/// Returns `cmd` as `set` arguments, such as `out1.eq1 type=bell`. `parse` reads them back to `cmd`.
pub fn show(cmd: &Command) -> String {
    format!("{} {}={}", target_name(cmd), field_name(cmd.param()), value_name(cmd))
}

/// Returns the target of `cmd` as typed: `out1`, or `out1.eq3` for an EQ field.
pub fn target_name(cmd: &Command) -> String {
    let band = cmd.band().map(|b| format!(".eq{b}")).unwrap_or_default();
    format!("{}{band}", channel_name(cmd.channel()))
}

/// Returns the value of `cmd` as typed: `on`, `bell`, `-6`.
pub fn value_name(cmd: &Command) -> String {
    match (flag_words(cmd.param()), *cmd) {
        (Some((off, on)), _) => if cmd.value() == 0.0 { off } else { on }.to_string(),
        (_, Command::Eq { field: EqField::Type(t), .. }) => type_name(t).to_string(),
        _ => cmd.value().to_string(),
    }
}

/// Returns the name of `ch` in a target: `in1`, `out4`.
pub fn channel_name(ch: Channel) -> String {
    match ch {
        Channel::In(n) => format!("in{n}"),
        Channel::Out(n) => format!("out{n}"),
    }
}

/// Returns every target, for messages: `in1 … in4, out1 … out4, in1.eq1 … out4.eq10`.
pub fn targets() -> String {
    format!("in1 … in{CHANNELS}, out1 … out{CHANNELS}, in1.eq1 … out{CHANNELS}.eq{BANDS}")
}

/// Returns what `frame` carries, as `decode` prints it: the value rounded, a link on its pair's first channel.
/// Falls back to `cmd`, the command `frame` was built from.
pub fn label(frame: &Frame, cmd: &Command) -> String {
    show(&Command::decode(frame).map_or(*cmd, |(c, _)| c))
}

/// Reads every frame of `stream`. Returns each frame with its `set` text, `# poll` for a poll,
/// or why it could not be read. An incomplete tail comes last, as an error.
pub fn decode(stream: &[u8]) -> Vec<(&[u8], Result<String, String>)> {
    let mut frames = admark::split(stream);
    let mut out: Vec<_> = frames.by_ref().map(|f| (f, read(f))).collect();
    if !frames.rest().is_empty() {
        out.push((frames.rest(), Err("incomplete frame".into())));
    }
    out
}

/// Reads hex digits into bytes, ignoring whitespace. Returns `None` for any other character or an odd digit count.
pub fn hex(text: &str) -> Option<Vec<u8>> {
    let digits: Vec<u32> =
        text.chars().filter(|c| !c.is_whitespace()).map(|c| c.to_digit(16)).collect::<Option<_>>()?;
    if digits.len() % 2 != 0 {
        return None;
    }
    Some(digits.chunks(2).map(|p| (p[0] << 4 | p[1]) as u8).collect())
}

/// Returns `bytes` as spaced hex: `44 44 57 …`.
pub fn spaced(bytes: &[u8]) -> String {
    bytes.iter().map(|b| format!("{b:02x}")).collect::<Vec<_>>().join(" ")
}

/// Reads `in2`, `out1` or `out1.eq3`. Numbers are range-checked later, by `encode`.
fn target(word: &str) -> Option<Target> {
    let (ch, band) = match word.split_once(".eq") {
        Some((ch, band)) => (ch, Some(band.parse().ok()?)),
        None => (word, None),
    };
    let ch = match (ch.strip_prefix("in"), ch.strip_prefix("out")) {
        (Some(n), _) => Channel::In(n.parse().ok()?),
        (_, Some(n)) => Channel::Out(n.parse().ok()?),
        _ => return None,
    };
    Some(Target { ch, band })
}

/// Builds the command that sets `field`, `NAME=VALUE`, on `t`, and checks that it encodes. Returns why not.
fn command(t: Target, field: &str, allow: Allow) -> Result<Command, String> {
    let (name, text) = field.split_once('=').unwrap_or((field, ""));
    let eq = t.band.is_some();
    let param = Param::ALL
        .into_iter()
        .find(|&p| p.is_eq() == eq && field_name(p) == name)
        .ok_or_else(|| format!("no such field; fields are {}", field_names(eq)))?;
    let value = value(param, text).ok_or_else(|| format!("expected {}", expected(param)))?;
    let cmd = Command::new(param, t.ch, t.band.unwrap_or(1), value)
        .and_then(|cmd| cmd.encode(Seq::FIRST).map(|_| cmd))
        .map_err(|e| reason(param, e))?;
    guard(&cmd, allow)?;
    Ok(cmd)
}

/// Reads `text` as a value of `param`, the way `Command::new` takes it: a boolean as 0 or 1, a filter type
/// as its code. Returns `None` if `text` is not a value of that kind.
fn value(param: Param, text: &str) -> Option<f64> {
    if let Some((off, on)) = flag_words(param) {
        return [off, on].into_iter().position(|w| w == text).map(|i| i as f64);
    }
    let number = |t: &str| t.parse().ok().filter(|x: &f64| x.is_finite());
    match param {
        Param::EqType => {
            let alias = ALIASES.into_iter().find(|&(a, _)| a == text).map(|(_, t)| t);
            let named = || FilterType::ALL.into_iter().find(|&t| type_name(t) == text);
            alias.or_else(named).map(|t| f64::from(t.code()))
        }
        Param::EqFreq => text.strip_suffix('k').map_or_else(|| number(text), |n| number(n).map(|x| x * 1000.0)),
        _ => number(text),
    }
}

/// Returns why `cmd` needs a flag that `allow` lacks.
fn guard(cmd: &Command, allow: Allow) -> Result<(), String> {
    if !allow.unverified && !cmd.verified() {
        return Err("address never seen in a capture; pass --unverified".into());
    }
    let risk = match *cmd {
        Command::Mute { ch: Channel::Out(_), on: false } => "unmutes an output",
        Command::Gain { ch: Channel::Out(_), db } if db > 0.0 => "raises an output above 0 dB",
        _ => return Ok(()),
    };
    if allow.force { Ok(()) } else { Err(format!("{risk}; pass --force")) }
}

/// Explains `err`, returned for a command on `param`. Adds the range to `Error::Value`.
fn reason(param: Param, err: Error) -> String {
    match err {
        Error::Value => {
            let r = param.range();
            format!("out of range: {} to {}{}", r.min, r.max, unit(param))
        }
        _ => err.to_string(),
    }
}

/// Returns the field name of `param`, as typed and printed.
pub const fn field_name(param: Param) -> &'static str {
    match param {
        Param::Gain | Param::EqGain => "gain",
        Param::Delay => "delay",
        Param::Mute => "mute",
        Param::Polarity => "polarity",
        Param::Link => "link",
        Param::EqEnable => "enable",
        Param::EqType => "type",
        Param::EqFreq => "freq",
        Param::EqQ => "q",
    }
}

/// Returns the field names of an EQ target if `eq`, else of a channel target.
fn field_names(eq: bool) -> String {
    Param::ALL.into_iter().filter(|p| p.is_eq() == eq).map(field_name).collect::<Vec<_>>().join(", ")
}

/// Returns the words for 0 and 1 of a boolean parameter, as typed and printed: `("off", "on")`.
/// Returns `None` for any other parameter.
pub const fn flag_words(param: Param) -> Option<(&'static str, &'static str)> {
    match param {
        Param::Mute | Param::Link | Param::EqEnable => Some(("off", "on")),
        Param::Polarity => Some(("normal", "inverted")),
        _ => None,
    }
}

/// Returns the name of filter type `t`, as typed and printed.
pub const fn type_name(t: FilterType) -> &'static str {
    match t {
        FilterType::Bell => "bell",
        FilterType::Notch => "notch",
        FilterType::AllPass => "allpass",
        FilterType::LowShelf => "lowshelf",
        FilterType::HighShelf => "highshelf",
        FilterType::BandPass => "bandpass",
        FilterType::HighPass => "highpass",
        FilterType::LowPass => "lowpass",
    }
}

/// Describes the values `param` accepts, for an error message.
fn expected(param: Param) -> String {
    if let Some((off, on)) = flag_words(param) {
        return format!("{off} or {on}");
    }
    match param {
        Param::EqType => format!("one of {}", FilterType::ALL.map(type_name).join(", ")),
        Param::EqFreq => "a number, such as 440 or 1.2k".into(),
        _ => "a number".into(),
    }
}

/// Returns the unit of `param`'s value with a leading space, such as `" dB"`, or `""` for none.
pub const fn unit(param: Param) -> &'static str {
    match param {
        Param::Gain | Param::EqGain => " dB",
        Param::Delay => " ms",
        Param::EqFreq => " Hz",
        _ => "",
    }
}

/// Reads one frame as `set` text. A poll reads as `# poll`, so `set -f` skips it.
fn read(frame: &[u8]) -> Result<String, String> {
    match Command::decode(frame) {
        Ok((cmd, _)) => Ok(show(&cmd)),
        Err(_) if is_poll(frame) => Ok("# poll".into()),
        Err(e) => Err(e.to_string()),
    }
}

pub fn is_poll(frame: &[u8]) -> bool {
    frame.len() >= 2 && Seq::new(frame[frame.len() - 2]).is_ok_and(|s| *admark::poll(s) == *frame)
}

#[cfg(test)]
mod tests {
    use super::*;
    use admark::Channel::{In, Out};

    const ALL: Allow = Allow { unverified: true, force: true };

    fn words(line: &str) -> Vec<&str> {
        line.split_whitespace().collect()
    }

    fn ok(line: &str) -> Vec<Command> {
        parse(&words(line), ALL).unwrap_or_else(|e| panic!("{line}: {e}"))
    }

    fn err(line: &str, allow: Allow) -> String {
        parse(&words(line), allow).expect_err(line)
    }

    #[test]
    fn sends_each_field_to_every_target_then_the_next_field() {
        let got = ok("out1 out2 mute=on gain=-6");
        let want = [
            Command::Mute { ch: Out(1), on: true },
            Command::Mute { ch: Out(2), on: true },
            Command::Gain { ch: Out(1), db: -6.0 },
            Command::Gain { ch: Out(2), db: -6.0 },
        ];
        assert_eq!(got, want);
    }

    #[test]
    fn reads_every_kind_of_value() {
        let eq = |field| Command::Eq { ch: Out(1), band: 2, field };
        assert_eq!(ok("out1.eq2 type=peak")[0], eq(EqField::Type(FilterType::Bell)));
        assert_eq!(ok("out1.eq2 type=lowshelf")[0], eq(EqField::Type(FilterType::LowShelf)));
        assert_eq!(ok("out1.eq2 freq=1.2k")[0], eq(EqField::Freq(1200.0)));
        assert_eq!(ok("out1.eq2 q=0.7")[0], eq(EqField::Q(0.7)));
        assert_eq!(ok("out1.eq2 enable=off")[0], eq(EqField::Enable(false)));
        assert_eq!(ok("out3 polarity=inverted")[0], Command::Polarity { ch: Out(3), inverted: true });
        assert_eq!(ok("in2 link=on")[0], Command::Link { ch: In(2), on: true });
        assert_eq!(ok("in4 delay=2.5")[0], Command::Delay { ch: In(4), ms: 2.5 });
    }

    #[test]
    fn errors_name_the_words_and_the_reason() {
        let cases = [
            ("", "no target"),
            ("out1", "no field"),
            ("out1 gain=-6 out2", "out2: targets go before fields"),
            ("output1 gain=-6", "output1: not a target"),
            ("out1.eq gain=-6", "out1.eq: not a target"),
            ("out1 freq=440", "out1 freq=440: no such field; fields are gain, delay, mute, polarity, link"),
            ("out1.eq1 mute=on", "no such field; fields are enable, type, freq, q, gain"),
            ("out1 gain=loud", "out1 gain=loud: expected a number"),
            ("out1 gain=inf", "expected a number"),
            ("out1 mute=yes", "expected off or on"),
            ("out1.eq1 type=peaky", "expected one of bell, notch,"),
            ("out1 gain=20", "out1 gain=20: out of range: -48 to 12 dB"),
            ("out1.eq1 freq=25k", "out of range: 20 to 20000 Hz"),
            ("out5 gain=-6", "channel is not in1 to in4 or out1 to out4"),
            ("out1.eq11 q=1", "EQ band is not 1 to 10"),
            ("in1 polarity=inverted", "no such control on this channel"),
            ("out3 link=on", "no captured frame"),
        ];
        for (line, want) in cases {
            let got = err(line, ALL);
            assert!(got.contains(want), "{line:?}: {got:?} lacks {want:?}");
        }
    }

    #[test]
    fn guards_need_their_flag() {
        let none = Allow::default();
        assert!(err("out1 mute=off", none).ends_with("unmutes an output; pass --force"));
        assert!(err("out1 gain=0.5", none).contains("--force"));
        assert!(err("out1.eq5 freq=100", none).ends_with("pass --unverified"));
        assert!(err("in1 mute=on", none).contains("--unverified"));
        for line in ["out1 mute=on", "out1 gain=0", "in1 gain=6", "in2 delay=1", "out1.eq10 freq=100"] {
            assert!(parse(&words(line), none).is_ok(), "{line}");
        }
        assert!(parse(&words("out1 mute=off"), Allow { force: true, ..none }).is_ok());
    }

    #[test]
    fn parse_lines_skips_comments_and_numbers_errors() {
        let text = "# show\n\nout1 mute=on\n  in1 gain=-3  \n";
        assert_eq!(parse_lines(text, ALL).map(|c| c.len()), Ok(2));
        assert_eq!(parse_lines("out1 mute=on\nout9 mute=on", ALL).unwrap_err().split(':').next(), Some("2"));
    }

    /// The promise behind `decode | set -f -`: every captured frame the library reads prints as words
    /// that rebuild it. The library's `tests/captured.rs` counts the frames it does not read.
    #[test]
    fn captured_frames_print_as_words_that_rebuild_them() {
        let data = include_str!("../../protocol/tests/data/frames.hex");
        let mut n = 0;
        for line in data.lines().filter(|l| !l.starts_with('#')) {
            let frame = hex(line).unwrap();
            let Ok((cmd, seq)) = Command::decode(&frame) else { continue };
            let text = show(&cmd);
            assert_eq!(ok(&text), [cmd], "{text}");
            assert_eq!(*cmd.encode(seq).unwrap(), *frame, "{text}");
            n += 1;
        }
        assert_eq!(n, 114);
    }

    #[test]
    fn label_shows_the_value_on_the_wire() {
        let cmd = Command::Gain { ch: Out(1), db: -3.004 };
        assert_eq!(label(&cmd.encode(Seq::FIRST).unwrap(), &cmd), "out1 gain=-3");
        let link = Command::Link { ch: Out(2), on: true };
        assert_eq!(label(&link.encode(Seq::FIRST).unwrap(), &link), "out1 link=on");
    }

    #[test]
    fn decode_reads_frames_polls_and_tails() {
        let gain = hex("000c444aed2562d77b2a98a3fd00ff1ca1").unwrap();
        let poll = hex("00 04 44 4a fd 00 ff 8b 29").unwrap();
        let stream = [&gain[..], &poll, &gain[..5]].concat();
        let got: Vec<_> = decode(&stream).into_iter().map(|(_, r)| r).collect();
        assert_eq!(got, [Ok("in1 gain=-11".into()), Ok("# poll".into()), Err("incomplete frame".into())]);
        let mut bad = gain.clone();
        bad[16] ^= 1;
        assert_eq!(decode(&bad)[0].1, Err("malformed frame".into()));
    }

    #[test]
    fn hex_ignores_spaces_and_rejects_the_rest() {
        assert_eq!(hex(" 00 0c\t44 "), Some(vec![0x00, 0x0c, 0x44]));
        assert_eq!(hex("ABcd"), Some(vec![0xab, 0xcd]));
        assert_eq!(hex("0"), None);
        assert_eq!(hex("0g"), None);
        assert_eq!(hex("+1"), None);
        assert_eq!(spaced(&[0x44, 0x0a]), "44 0a");
    }
}
