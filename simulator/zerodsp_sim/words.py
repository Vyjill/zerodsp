"""Commands as `set` words, the way `zerodsp decode` prints them: `out1.eq1 type=bell`.

The CLI owns these words, in cli/src/args.rs. tests/test_words.py checks this copy against `zerodsp decode`.
"""

from __future__ import annotations

from zerodsp import CHANNELS, Channel, Command, FilterType, Param

FIELDS = {
    Param.GAIN: "gain",
    Param.DELAY: "delay",
    Param.MUTE: "mute",
    Param.POLARITY: "polarity",
    Param.LINK: "link",
    Param.EQ_ENABLE: "enable",
    Param.EQ_TYPE: "type",
    Param.EQ_FREQ: "freq",
    Param.EQ_Q: "q",
    Param.EQ_GAIN: "gain",
}
FLAGS = {
    Param.MUTE: ("off", "on"),
    Param.LINK: ("off", "on"),
    Param.EQ_ENABLE: ("off", "on"),
    Param.POLARITY: ("normal", "inverted"),
}
TYPES = {
    FilterType.BELL: "bell",
    FilterType.NOTCH: "notch",
    FilterType.ALL_PASS: "allpass",
    FilterType.LOW_SHELF: "lowshelf",
    FilterType.HIGH_SHELF: "highshelf",
    FilterType.BAND_PASS: "bandpass",
    FilterType.HIGH_PASS: "highpass",
    FilterType.LOW_PASS: "lowpass",
}
UNITS = {Param.GAIN: "dB", Param.EQ_GAIN: "dB", Param.DELAY: "ms", Param.EQ_FREQ: "Hz"}


def channel_name(channel: Channel) -> str:
    """Returns the name of `channel` in a target: `in1`, `out4`."""
    return f"in{channel}" if channel <= CHANNELS else f"out{channel - CHANNELS}"


def number(value: float) -> str:
    """Returns `value` as Rust prints an f64: the shortest form that reads back, without a trailing `.0`."""
    text = repr(float(value))
    return text[:-2] if text.endswith(".0") else text


def value(param: Param, raw: float) -> str:
    """Returns `raw`, a value of `param` as the library carries it, as typed: `on`, `bell`, `-6`."""
    if param in FLAGS:
        return FLAGS[param][raw != 0]
    if param is Param.EQ_TYPE:
        return TYPES[FilterType(int(raw))]
    return number(raw)


def with_unit(param: Param, raw: float) -> str:
    """Returns `value(param, raw)` followed by its unit, if it has one: `-6 dB`, `on`."""
    unit = UNITS.get(param)
    return f"{value(param, raw)} {unit}" if unit else value(param, raw)


def target(cmd: Command) -> str:
    """Returns the target of `cmd` as typed: `out1`, or `out1.eq3` for an EQ field."""
    band = f".eq{cmd.band}" if cmd.param.is_eq else ""
    return channel_name(cmd.channel) + band


def show(cmd: Command) -> str:
    """Returns `cmd` as `set` arguments, such as `out1.eq1 type=bell`."""
    return f"{target(cmd)} {FIELDS[cmd.param]}={value(cmd.param, cmd.value)}"
