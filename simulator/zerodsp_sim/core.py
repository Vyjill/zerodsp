"""The simulated unit: its state, what it does with one frame, and its reply. Pure: no I/O, no threads.

What each kind of frame does is in simulator/README.md, "What it does with each frame".
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

import zerodsp
from zerodsp import BANDS, ZeroDSPError, Channel, Command, Error, FilterType, Param

from . import words

PORT = 50675
"""TCP port of the unit's control protocol."""
EQ_HZ = (20.0, 40.0, 80.0, 160.0, 320.0, 640.0, 1280.0, 2560.0, 5120.0, 10240.0)
"""Starting EQ frequencies: octaves from 20 Hz, as in gui/core."""
REPLY_BODY = bytes.fromhex("e82bc66dd584611110266d3263344d2b365a172d7bead3b153802740175a0e")
"""Body of the most common reply in the captures, to a poll. Not decoded: every reply carries it as is."""

Key = tuple[Param, Channel, int]
"""A control: parameter, channel, and EQ band, or 0 for a control without bands."""


class Model(Enum):
    AD42 = "AD42"
    AD442 = "AD442"


class Kind(Enum):
    """What a frame turned out to be."""

    SET = "set"
    POLL = "poll"
    UNREAD = "not read"
    MALFORMED = "malformed"


def defaults() -> dict[Key, float]:
    """Returns every control at its starting value, the GUI's: 0 dB, unmuted, flat bells, links off."""
    values: dict[Key, float] = {}
    for ch in Channel:
        for param in (Param.GAIN, Param.DELAY, Param.MUTE):
            values[(param, ch, 0)] = 0.0
        if ch >= Channel.OUT1:
            values[(Param.POLARITY, ch, 0)] = 0.0
        if ch == pair_head(ch):
            values[(Param.LINK, ch, 0)] = 0.0
        for band, hz in enumerate(EQ_HZ, start=1):
            values[(Param.EQ_ENABLE, ch, band)] = 1.0
            values[(Param.EQ_TYPE, ch, band)] = float(FilterType.BELL)
            values[(Param.EQ_FREQ, ch, band)] = hz
            values[(Param.EQ_Q, ch, band)] = 1.0
            values[(Param.EQ_GAIN, ch, band)] = 0.0
    return values


def pair_head(channel: Channel) -> Channel:
    """Returns the first channel of `channel`'s link pair: IN1 for IN1 and IN2. A link frame addresses it."""
    return Channel(channel - (channel + 1) % 2)


def key(cmd: Command) -> Key:
    """Returns the control that `cmd` sets."""
    return (cmd.param, cmd.channel, cmd.band if cmd.param.is_eq else 0)


@dataclass
class Unit:
    """One simulated unit: the value of every control a frame can set."""

    model: Model = Model.AD42
    values: dict[Key, float] = field(default_factory=defaults)

    def apply(self, cmd: Command) -> float:
        """Sets what `cmd` sets. Returns the value it replaced.

        `cmd` must address an existing control, as every command `Command.decode` returns does.
        """
        k = key(cmd)
        old, self.values[k] = self.values[k], cmd.value
        return old

    def reset(self) -> None:
        """Puts every control back to its starting value."""
        self.values = defaults()


@dataclass(frozen=True)
class Outcome:
    """What the simulator does with one frame, and what it shows for it."""

    kind: Kind
    text: str
    """The frame read: `set` words, `poll`, or why it could not be read."""
    effect: str
    """`was off`, `unchanged`, `no reply`, or empty."""
    seq: int | None
    """The frame's sequence byte, or None if it is 00 or ff, or the frame is too short to hold one."""
    expected: int | None
    """The sequence byte that should have come, if this one does not follow the previous frame's."""
    reply: bytes | None
    command: Command | None = None


def handle(unit: Unit, frame: bytes, last: int | None) -> Outcome:
    """Handles `frame`, one whole request frame of a connection whose previous frame had sequence byte `last`.

    Changes `unit` if `frame` is a set frame. Returns the reply to send, if any, and what to show.
    `last` is None for the first frame of a connection: no sequence jump can be reported then.
    """
    seq = frame[-2] if len(frame) >= 2 and frame[-2] not in (0x00, 0xFF) else None
    expected = zerodsp.seq_next(last) if last is not None else None
    expected = expected if seq is not None and seq != expected else None
    try:
        cmd, _ = Command.decode(frame)
    except ZeroDSPError as e:
        if seq is not None and frame == zerodsp.poll(seq):
            return Outcome(Kind.POLL, "poll", "", seq, expected, reply(seq))
        if e.error in (Error.FRAME, Error.SEQ) or seq is None:
            return Outcome(Kind.MALFORMED, str(e), "no reply", seq, expected, None)
        return Outcome(Kind.UNREAD, str(e), "", seq, expected, reply(seq))
    old = unit.apply(cmd)
    effect = "unchanged" if old == cmd.value else f"was {words.value(cmd.param, old)}"
    return Outcome(Kind.SET, words.show(cmd), effect, seq, expected, reply(seq), cmd)


def reply(seq: int) -> bytes:
    """Returns the reply to the request with sequence byte `seq`: the captured header, then `REPLY_BODY`.

    The header follows docs/wire-format.md, "What the DSP sends back".
    """
    return b"DDW\x00\x00\x00\x00" + bytes([seq]) + len(REPLY_BODY).to_bytes(2, "big") + REPLY_BODY


def channel_row(values: dict[Key, float], ch: Channel) -> tuple[str, ...]:
    """Returns the cells of `ch` in the channel table: name, gain, delay, mute, polarity, link."""
    get = lambda param: values[(param, ch, 0)]  # noqa: E731
    polarity = words.value(Param.POLARITY, get(Param.POLARITY)) if ch >= Channel.OUT1 else "-"
    link = words.value(Param.LINK, values[(Param.LINK, pair_head(ch), 0)])
    gain, delay = (words.with_unit(p, get(p)) for p in (Param.GAIN, Param.DELAY))
    return words.channel_name(ch), gain, delay, words.value(Param.MUTE, get(Param.MUTE)), polarity, link


EQ_FIELDS = (Param.EQ_ENABLE, Param.EQ_TYPE, Param.EQ_FREQ, Param.EQ_Q, Param.EQ_GAIN)


def band_row(values: dict[Key, float], ch: Channel, band: int) -> tuple[str, ...]:
    """Returns the cells of EQ band `band` of `ch`: band, on, type, frequency, Q, gain."""
    return (str(band), *(words.with_unit(p, values[(p, ch, band)]) for p in EQ_FIELDS))


def changed_bands(values: dict[Key, float]) -> list[str]:
    """Returns each EQ band that differs from its starting value, as the `set` words of the fields that differ."""
    start = defaults()
    lines = []
    for ch in Channel:
        for band in range(1, BANDS + 1):
            cmds = [Command(p, ch, values[(p, ch, band)], band) for p in EQ_FIELDS]
            fields = [words.show(c).split(" ", 1)[1] for c in cmds if c.value != start[key(c)]]
            if fields:
                lines.append(f"{words.channel_name(ch)}.eq{band} {' '.join(fields)}")
    return lines


def render(unit: Unit) -> str:
    """Returns the state of `unit` as text that ends with a blank line: one row per channel, then the EQ bands
    that differ from their starting value, as `set` words.
    """
    rows = [f"{unit.model.value} state", f"{'':<6}{'gain':>9}{'delay':>10}  {'mute':<6}{'polarity':<10}link"]
    for ch in Channel:
        name, gain, delay, mute, polarity, link = channel_row(unit.values, ch)
        rows.append(f"{name:<6}{gain:>9}{delay:>10}  {mute:<6}{polarity:<10}{link}")
    bands = changed_bands(unit.values)
    rows += ["EQ bands off their start value:", *(f"  {b}" for b in bands)] if bands else ["EQ: every band at its start value"]
    return "\n".join(rows) + "\n\n"
