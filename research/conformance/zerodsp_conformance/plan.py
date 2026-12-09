"""The plan: every action the operator takes in ALLControl, in order, and the commands each one must send.

Expectations are written in the CLI's words, such as `out1.eq3 freq=1200`. `check` compares them with the commands
captured. `default()` is the plan the tool runs unless given another file. Its content is in README.md, "What the
default plan covers".
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from zerodsp import CHANNELS, Channel, Command, FilterType, Param
from zerodsp_sim import words

FORMAT = "zerodsp-conformance-plan"
SAFE = "Amplifiers off or speakers disconnected, no audio playing."
TARGET = re.compile(r"(in|out)([1-4])(?:\.eq(\d+))?")
GUI_TYPES = {
    FilterType.BELL: "Bell",
    FilterType.NOTCH: "Notch",
    FilterType.ALL_PASS: "AllPass",
    FilterType.LOW_SHELF: "Low Shelf",
    FilterType.HIGH_SHELF: "High Shelf",
    FilterType.BAND_PASS: "Band Pass",
    FilterType.HIGH_PASS: "High Pass",
    FilterType.LOW_PASS: "Low Pass",
}
"""Filter types as ALLControl names them."""


@dataclass(frozen=True)
class Action:
    """One thing the operator does in ALLControl.

    `expect` lists the commands it must send, in order, in the CLI's words. Empty, the action only records what
    happens. `caution` is shown in warning colour. `wait_s` asks the operator to wait that long before Done.
    """

    id: str
    group: str
    title: str
    instruction: str
    expect: tuple[str, ...] = ()
    caution: str = ""
    wait_s: int = 0

    def commands(self) -> list[Command]:
        """Returns the expected commands. Raises ValueError if one does not parse."""
        return [parse(text) for text in self.expect]

    def to_json(self) -> dict:
        """Returns this action as plan and run files store it: empty fields left out."""
        return {k: list(v) if k == "expect" else v for k, v in asdict(self).items() if v or k in ("id", "title")}

    @staticmethod
    def from_json(data: dict) -> Action:
        """Reads an action that `to_json` wrote. Keys that are not action fields, such as a run's results, are ignored."""
        names = {f.name for f in fields(Action)}
        return Action(**{k: tuple(v) if k == "expect" else v for k, v in data.items() if k in names})


@dataclass(frozen=True)
class Plan:
    name: str
    actions: tuple[Action, ...] = field(default=())

    def to_json(self) -> dict:
        """Returns this plan as a plan file stores it."""
        return {"format": FORMAT, "name": self.name, "actions": [a.to_json() for a in self.actions]}

    @staticmethod
    def from_json(data: dict) -> Plan:
        """Reads a plan that `to_json` wrote. Raises ValueError on a wrong format, a repeated id or a bad expectation."""
        if data.get("format") != FORMAT:
            raise ValueError(f"not a plan: format is {data.get('format')!r}, not {FORMAT!r}")
        plan = Plan(data["name"], tuple(Action.from_json(a) for a in data["actions"]))
        plan.validate()
        return plan

    @staticmethod
    def load(path: Path) -> Plan:
        return Plan.from_json(json.loads(path.read_text(encoding="utf-8")))

    def validate(self) -> None:
        """Raises ValueError if two actions share an id, or if an expectation does not parse or encode."""
        seen = set()
        for a in self.actions:
            if a.id in seen:
                raise ValueError(f"action id {a.id!r} is used twice")
            seen.add(a.id)
            for cmd in a.commands():
                cmd.encode(1)


def parse(text: str) -> Command:
    """Returns the command that `text` names in the CLI's words: `in1 gain=-6`, `out1.eq3 type=notch`.

    Raises ValueError if the target, the field or the value is not one the CLI accepts.
    """
    target, _, assignment = text.strip().partition(" ")
    name, _, value = assignment.partition("=")
    m = TARGET.fullmatch(target)
    if not m or not value:
        raise ValueError(f"{text!r}: expected TARGET FIELD=VALUE, such as out1.eq3 freq=1200")
    channel = Channel(int(m[2]) + (CHANNELS if m[1] == "out" else 0))
    band = int(m[3] or 0)
    params = [p for p, field_name in words.FIELDS.items() if field_name == name and p.is_eq == bool(band)]
    if not params:
        raise ValueError(f"{text!r}: no field {name!r} on {target}")
    param = params[0]
    if param in words.FLAGS:
        if value not in words.FLAGS[param]:
            raise ValueError(f"{text!r}: {name} is one of {', '.join(words.FLAGS[param])}")
        raw = float(words.FLAGS[param].index(value))
    elif param is Param.EQ_TYPE:
        types = {v: k for k, v in words.TYPES.items()}
        if value not in types:
            raise ValueError(f"{text!r}: type is one of {', '.join(types)}")
        raw = float(types[value])
    else:
        raw = float(value)
    return Command(param, channel, raw, band)


def address(cmd: Command) -> tuple[Param, Channel, int]:
    """Returns the control `cmd` sets: its parameter, channel, and EQ band or 0."""
    return cmd.param, cmd.channel, cmd.band if cmd.param.is_eq else 0


def same(a: Command, b: Command) -> bool:
    """Returns True if `a` and `b` set the same control to values within half a step of each other."""
    return address(a) == address(b) and abs(a.value - b.value) <= a.param.range().step / 2 + 1e-9


def check(expected: Sequence[Command], got: Sequence[Command]) -> tuple[bool, list[str]]:
    """Checks that `got`, the commands captured in order, holds every command of `expected` in that order.

    Other commands may come in between: ALLControl may send intermediate values. A missing command does not hide
    the ones after it: the search goes on from the last one found. Returns whether all were found, and one line per
    expected command. A missing one names the last value seen for its control, if any.
    """
    lines, pos, ok = [], 0, True
    for want in expected:
        found = next((i for i in range(pos, len(got)) if same(want, got[i])), None)
        if found is not None:
            lines.append(f"ok       {words.show(want)}")
            pos = found + 1
            continue
        ok = False
        seen = [c for c in got if address(c) == address(want)]
        tail = f": last seen {words.show(seen[-1])}" if seen else ": no command for this control"
        lines.append(f"missing  {words.show(want)}{tail}")
    return ok, lines


def label(channel: Channel) -> str:
    """Returns `channel` as ALLControl names it: `In 1`, `Out 4`."""
    return f"In {channel}" if channel <= CHANNELS else f"Out {channel - CHANNELS}"


def default() -> Plan:
    """Returns the default plan: discovery, access, files, presets, every control libzerodsp reads, then the controls
    it does not read yet: those actions only record their frames.
    """
    unlink = Action("setup.unlink", "Before the controls", "Unlink every pair",
                    "Unlink inputs 1/2 and 3/4, and outputs 1/2 and 3/4. In the message, note which ones were linked.")
    actions = [*_setup(), *_discovery(), *_access(), *_files(), *_presets(), unlink]
    actions += [a for ch in Channel for a in _channel(ch)]
    actions += [*_bands(), *_links(), *_filters(), *_limiter(), *_compressor(), *_routing(), *_settings(), *_fir()]
    actions += [*_unit(), *_meters(), *_open_questions(), *_end()]
    return Plan("default", tuple(actions))


def _setup() -> list[Action]:
    g = "Setup"
    return [
        Action("setup.safe", g, "Make the system safe", "Make sure nothing can reach a speaker. Click Done.", caution=SAFE),
        Action("setup.unit", g, "Open the unit under test",
               "Open the unit to test in ALLControl. In the message, write its model and the MAC in the title bar."),
        Action("setup.idle", g, "Idle baseline: touch nothing for 2 minutes",
               "Leave ALLControl alone. The periodic 44-byte ea message comes about every 30 s.", wait_s=120),
    ]


def _discovery() -> list[Action]:
    g = "Discovery"
    return [
        Action("discovery.launch", g, "Start ALLControl and let it find the units",
               "Close ALLControl first, then click Start. Open ALLControl and wait until every unit shows. "
               "This records how it finds units, and what it reads on connection."),
        Action("discovery.search", g, "Search for units again",
               "Run ALLControl's device search once more. In the message, name the menu item you used."),
        Action("discovery.switch", g, "Open the other unit, then come back",
               "Open the other unit in ALLControl, then open the unit under test again."),
        Action("discovery.cable", g, "Unplug the unit's network cable for 10 s",
               "Unplug the network cable of the unit under test. Wait 10 s. Plug it back. "
               "Click Done when ALLControl shows it online again."),
    ]


def _access() -> list[Action]:
    g = "Access"
    never = "Never change a password or the PIN."
    return [
        Action("access.state", g, "Note the access level",
               "In the message, write the access level ALLControl shows: User, Administrator or Developer."),
        Action("access.wrong", g, "Type a wrong administrator password",
               "Open the administrator login. Type a wrong password once, and confirm.", caution=never),
        Action("access.admin", g, "Log in as administrator",
               "Log in as administrator with the right password.",
               caution=f"{never} The frames may carry the password: keep the run folder private."),
        Action("access.logout", g, "Log out, then log in again",
               "Go back to user level, then log in as administrator again. The edits below may need it.", caution=never),
    ]


def _files() -> list[Action]:
    g = "Files"
    return [
        Action("file.save", g, "Save the settings to a file",
               "Save the unit's settings to a file on the PC, named conformance-before. It also restores them at the end."),
        Action("file.change", g, "Out 1 gain to -10 dB", "Set Out 1 gain to -10 dB.", ("out1 gain=-10",)),
        Action("file.load", g, "Load the file back",
               "Load conformance-before into the unit. Its frames should set Out 1 gain back to its saved value.",
               caution=SAFE),
    ]


def _presets() -> list[Action]:
    g = "Presets"
    return [
        Action("preset.list", g, "Open the preset list",
               "Open the unit's preset list. In the message, write the active preset and a free slot."),
        Action("preset.save", g, "Save a preset in the free slot",
               "Save the current settings as a preset in the free slot, named CONFORM.", caution="This overwrites the slot."),
        Action("preset.change", g, "Out 1 gain to -10 dB", "Set Out 1 gain to -10 dB.", ("out1 gain=-10",)),
        Action("preset.load", g, "Recall preset CONFORM",
               "Recall preset CONFORM. Out 1 gain should come back to its saved value.", caution=SAFE),
        Action("preset.switch", g, "Recall another preset, then CONFORM again",
               "Recall any other preset, then recall CONFORM again.",
               caution=f"The other preset changes every setting. {SAFE}"),
        Action("preset.update", g, "Change preset CONFORM",
               "Set Out 1 gain to -12 dB, then save over preset CONFORM.", ("out1 gain=-12",),
               caution="This overwrites preset CONFORM."),
    ]


def _channel(ch: Channel) -> list[Action]:
    """Returns the actions on one channel: each control libzerodsp reads, changed then set back."""
    g, name, at = label(ch), label(ch), words.channel_name(ch)
    eq = f"{at}.eq1"
    actions = [
        Action(f"{at}.gain", g, f"{name} gain: -6 dB, then 0 dB", f"Set {name} gain to -6 dB, then to 0 dB.",
               (f"{at} gain=-6", f"{at} gain=0")),
        Action(f"{at}.mute", g, f"{name} mute, then unmute", f"Mute {name}, then unmute it.",
               (f"{at} mute=on", f"{at} mute=off")),
        Action(f"{at}.delay", g, f"{name} delay: 1 ms, then 0 ms", f"Set {name} delay to 1 ms, then to 0 ms.",
               (f"{at} delay=1", f"{at} delay=0")),
    ]
    if ch > CHANNELS:
        actions.append(Action(f"{at}.polarity", g, f"{name} polarity: invert, then normal",
                              f"Invert {name} polarity, then set it back to normal.",
                              (f"{at} polarity=inverted", f"{at} polarity=normal")))
    return actions + [
        Action(f"{eq}.freq", g, f"{name} EQ band 1 frequency: 1200 Hz, then back",
               f"Set {name} EQ band 1 frequency to 1200 Hz, then type its previous value back.", (f"{eq} freq=1200",)),
        Action(f"{eq}.gain", g, f"{name} EQ band 1 gain: +3 dB, then 0 dB",
               f"Set {name} EQ band 1 gain to +3 dB, then to 0 dB.", (f"{eq} gain=3", f"{eq} gain=0")),
        Action(f"{eq}.q", g, f"{name} EQ band 1 Q: 2, then back",
               f"Set {name} EQ band 1 Q to 2, then type its previous value back.", (f"{eq} q=2",)),
        Action(f"{eq}.type", g, f"{name} EQ band 1 type: Notch, then Bell",
               f"Set {name} EQ band 1 type to Notch, then back to Bell.", (f"{eq} type=notch", f"{eq} type=bell")),
        Action(f"{eq}.enable", g, f"{name} EQ band 1: off, then on",
               f"Turn {name} EQ band 1 off, then on again.", (f"{eq} enable=off", f"{eq} enable=on")),
    ]


def _bands() -> list[Action]:
    g = "EQ bands"
    actions = [
        Action(f"out1.eq{b}.freq", g, f"Out 1 EQ band {b} frequency: 1200 Hz, then back",
               f"Set Out 1 EQ band {b} frequency to 1200 Hz, then type its previous value back.", (f"out1.eq{b} freq=1200",))
        for b in range(2, 11)
    ]
    order = [t for t in FilterType if t is not FilterType.BELL] + [FilterType.BELL]
    names = ", ".join(GUI_TYPES[t] for t in order)
    actions.append(Action("out1.eq1.types", g, "Out 1 EQ band 1: every filter type",
                          f"Set Out 1 EQ band 1 type to each in turn: {names}.",
                          tuple(f"out1.eq1 type={words.TYPES[t]}" for t in order)))
    return actions


def _links() -> list[Action]:
    g = "Links"
    return [
        Action("link.in12", g, "Link inputs 1/2, then unlink", "Link inputs 1 and 2, then unlink them.",
               ("in1 link=on", "in1 link=off")),
        Action("link.out12", g, "Link outputs 1/2, then unlink", "Link outputs 1 and 2, then unlink them.",
               ("out1 link=on", "out1 link=off")),
        Action("link.in34", g, "Link inputs 3/4, then unlink", "Link inputs 3 and 4, then unlink them. No frame is known yet."),
        Action("link.out34", g, "Link outputs 3/4, then unlink", "Link outputs 3 and 4, then unlink them. No frame is known yet."),
        Action("link.gain", g, "Linked inputs: In 1 gain -6 dB, then 0 dB",
               "Link inputs 1 and 2. Set In 1 gain to -6 dB, then to 0 dB. Unlink them.",
               ("in1 link=on", "in1 link=off")),
        Action("link.delay.setup", g, "Out 1 delay 1 ms, Out 2 delay 2 ms",
               "Set Out 1 delay to 1 ms and Out 2 delay to 2 ms.", ("out1 delay=1", "out2 delay=2")),
        Action("link.delay.on", g, "Link outputs 1/2", "Link outputs 1 and 2. Note the delays ALLControl now shows.",
               ("out1 link=on",)),
        Action("link.delay.change", g, "Linked: Out 1 delay to 3 ms",
               "Set Out 1 delay to 3 ms. Expected: a 29-byte frame with two delay fields, not read yet."),
        Action("link.delay.off", g, "Unlink outputs 1/2, delays back to 0 ms",
               "Unlink outputs 1 and 2. Set Out 1 and Out 2 delay to 0 ms.", ("out1 link=off", "out1 delay=0", "out2 delay=0")),
    ]


def _values(id: str, group: str, what: str, first: str, second: str, note: str = "", caution: str = "") -> Action:
    """Returns a recording action that sets `what` to `first`, then `second`, then back to its previous value.

    The operator writes the previous value in the message: three known values to model the encoding from. `note`
    ends the instruction. If `caution`, the window shows it in warning colour.
    """
    return Action(id, group, f"{what}: {first}, {second}, then back",
                  f"Write the current {what} in the message. Set it to {first}, then {second}, "
                  f"then type the previous value back. {note}".rstrip(), caution=caution)


def _toggle(id: str, group: str, what: str, note: str = "", caution: str = "") -> Action:
    """Returns a recording action that switches `what` twice, so it ends as it was. `note` and `caution` as `_values`."""
    return Action(id, group, f"{what}: switch, then switch back",
                  f"Write the state of {what} in the message. Switch it, then switch it back. {note}".rstrip(),
                  caution=caution)


def _options(id: str, group: str, what: str, note: str = "", caution: str = "") -> Action:
    """Returns a recording action that selects every option of the menu `what`, then the one it had.

    The operator lists the options in the message. `note` and `caution` as `_values`.
    """
    return Action(id, group, f"{what}: every option, then back",
                  f"Open the {what} menu. Write every option in the message, in order. Select each in turn, "
                  f"then the one it had at the start. {note}".rstrip(), caution=caution)


def _filters() -> list[Action]:
    g = "HPF and LPF"
    tweeter = f"Turning off or lowering an HPF can destroy a tweeter. {SAFE}"
    return [
        _toggle("out1.hpf.enable", g, "Out 1 HPF", caution=tweeter),
        _values("out1.hpf.freq", g, "Out 1 HPF frequency", "100 Hz", "200 Hz", caution=tweeter),
        _options("out1.hpf.type", g, "Out 1 HPF type", "Settles whether family and slope are one field or two.",
                 caution=tweeter),
        _toggle("out1.lpf.enable", g, "Out 1 LPF"),
        _values("out1.lpf.freq", g, "Out 1 LPF frequency", "5000 Hz", "10000 Hz"),
        _options("out1.lpf.type", g, "Out 1 LPF type"),
        _values("out2.hpf.freq", g, "Out 2 HPF frequency", "100 Hz", "200 Hz", "Gives the output selector.",
                caution=tweeter),
        _values("in1.hpf.freq", g, "In 1 HPF frequency", "100 Hz", "200 Hz", "Gives the input selector."),
        Action("out1.hpf.xover", g, "Out 1 HPF frequency in the X-over view: 150 Hz, then back",
               "Open the X-over view. Set Out 1 HPF frequency to 150 Hz there, then type the previous value back. "
               "Its frames should look like those of out1.hpf.freq.", caution=tweeter),
    ]


def _limiter() -> list[Action]:
    g = "Limiter"
    protect = f"The limiter protects the speakers. {SAFE}"
    return [
        _values("out1.limiter.threshold", g, "Out 1 limiter threshold", "0 dBu", "-6 dBu", caution=protect),
        _values("out1.limiter.release", g, "Out 1 limiter release", "10 ms", "50 ms", caution=protect),
        Action("out1.limiter.attack", g, "Out 1 limiter attack: try to change it",
               "Try to change the limiter ATT field. In the message, write whether it is editable and the values "
               "tried. Set it back if it changed.", caution=protect),
        _values("out2.limiter.threshold", g, "Out 2 limiter threshold", "0 dBu", "-6 dBu", "Gives the output selector.",
                caution=protect),
        _values("in1.limiter.threshold", g, "In 1 limiter threshold", "0 dBu", "-6 dBu", "Gives the input selector.",
                caution=protect),
    ]


def _compressor() -> list[Action]:
    g = "Compressor"
    band = "Out 1 compressor band 1"
    return [
        Action("out1.comp.open", g, "Open the Out 1 compressor",
               "Open the compressor of Out 1. Change nothing. In the message, write the number of bands, and any "
               "control beyond enable, filter, frequency, Q, threshold, attack, release and ratio. A screenshot helps."),
        _toggle("out1.comp.enable", g, band),
        _options("out1.comp.filter", g, f"{band} filter"),
        _values("out1.comp.freq", g, f"{band} frequency", "1000 Hz", "2000 Hz"),
        _values("out1.comp.q", g, f"{band} Q", "1", "2"),
        _values("out1.comp.threshold", g, f"{band} threshold", "0 dBu", "-10 dBu"),
        _values("out1.comp.attack", g, f"{band} attack", "10 ms", "20 ms"),
        _values("out1.comp.release", g, f"{band} release", "100 ms", "200 ms"),
        _values("out1.comp.ratio", g, f"{band} ratio", "2", "4"),
        _values("out1.comp.band2", g, "Out 1 compressor band 2 threshold", "0 dBu", "-10 dBu", "Gives the band selector."),
        Action("out1.comp.blc", g, "Click the BLC label twice",
               "Click BLC at the top left of the compressor, then click it again. In the message, write whether it "
               "switches anything."),
        _values("out2.comp.threshold", g, "Out 2 compressor band 1 threshold", "0 dBu", "-10 dBu",
                "Gives the output selector."),
        _values("in1.comp.threshold", g, "In 1 compressor band 1 threshold", "0 dBu", "-10 dBu",
                "Gives the input selector. If In 1 has no compressor, write so and skip."),
    ]


def _routing() -> list[Action]:
    g = "Routing"
    return [
        Action("out1.route.read", g, "Read the Out 1 mixer",
               "Open Out 1. In the message, write the levels of its 4 mixer faders, In 1 to In 4. Change nothing."),
        _values("out1.route.in1", g, "Out 1 mixer In 1 level", "-10 dB", "-20 dB", caution=SAFE),
        Action("out1.route.mute", g, "Out 1 mixer In 2: -20 dB, Mute, then back",
               "Set the In 2 fader of Out 1 to -20 dB, then to its lowest, Mute. Then type its previous level back. "
               "Settles whether Mute is a level or a switch.", caution=SAFE),
        _values("out2.route.in1", g, "Out 2 mixer In 1 level", "-10 dB", "-20 dB", "Gives the output selector.",
                caution=SAFE),
    ]


def _settings() -> list[Action]:
    g = "Channel settings"
    return [
        _options("in1.source", g, "In 1 source", "With one source only, write it and click Done.", caution=SAFE),
        Action("in1.name", g, "Rename In 1 to TEST, then back",
               "Write the name of In 1 in the message. Rename it TEST, then type its name back. "
               "Skip if names cannot be edited."),
        Action("out1.name", g, "Rename Out 1 to TEST, then back",
               "Write the name of Out 1 in the message. Rename it TEST, then type its name back. "
               "Skip if names cannot be edited."),
        Action("ui.delay.unit", g, "Delay unit: another one, then ms",
               "Switch the delay unit from ms to another unit, then back to ms. Shows whether the unit stores it."),
        Action("ui.eq.qbw", g, "EQ Q/BW header: switch, then switch back",
               "Click the Q/BW header of the EQ table, then click it again. Shows whether the unit stores it."),
    ]


def _fir() -> list[Action]:
    g = "FIR"
    skip = "Skip on a unit without FIR, such as the AD42."
    return [
        Action("out1.fir.open", g, "Open the Out 1 FIR",
               f"Open the FIR controls of Out 1. Change nothing. In the message, write what each field shows. {skip}"),
        Action("out1.fir.enable", g, "Out 1 FIR: switch, then switch back",
               f"If the FIR has an on/off switch, switch it, then switch it back. {skip}", caution=SAFE),
        Action("out1.fir.apply", g, "Apply the Out 1 FIR unchanged",
               f"Change no FIR setting. Click APPLY: it should send the current coefficients again. {skip}",
               caution=f"Change no FIR setting. {SAFE}"),
    ]


def _unit() -> list[Action]:
    g = "Unit"
    return [
        Action("unit.menus", g, "Open every menu, change nothing",
               "Open each menu and settings page of ALLControl in turn. Change nothing. In the message, list what this "
               "plan does not cover. Screenshots help.",
               caution="Never change network settings, the PIN, a password or the firmware."),
        Action("unit.name", g, "Rename the unit to TEST, then back",
               "Write the unit's name in the message. Rename it TEST, then type its name back."),
        Action("unit.standby", g, "Standby, then wake the unit",
               "Put the unit in standby. Wait 5 s. Wake it up.", caution=SAFE),
        _toggle("unit.autostandby", g, "Auto-standby", "Skip if absent."),
        Action("unit.poweron", g, "Power-on preset: CONFORM, then back",
               "Write the power-on preset in the message. Set it to preset CONFORM, then back to the previous one.",
               caution="The unit starts on this preset: set it back."),
        _toggle("unit.failover", g, "AES/analog failover", "Skip if absent.", caution=SAFE),
    ]


def _meters() -> list[Action]:
    g = "Meters"
    tone = f"{SAFE} Skip without a signal generator."
    return [
        Action("meters.tone", g, "Tone into In 1 for 30 s",
               "Make sure Out 1 takes In 1 in its mixer. Feed a steady 1 kHz tone into In 1. Wait 30 s, then stop it. "
               "In the message, write its level and what the In 1 and Out 1 meters showed. Poll replies may carry them.",
               caution=tone, wait_s=30),
        Action("meters.limit", g, "Tone above the Out 1 limiter for 10 s",
               "Feed the tone into In 1, loud enough for the Out 1 limiter to show gain reduction. Wait 10 s, then stop "
               "it. In the message, write the gain reduction shown.", caution=tone, wait_s=10),
    ]


def _open_questions() -> list[Action]:
    """Returns the tests of docs/wire-format.md, "What is still unknown", that need ALLControl."""
    g = "Open questions"
    return [
        Action("q.delay100", g, "In 1 delay: 100 ms, then 0 ms",
               "Set In 1 delay to 100 ms, then to 0 ms. Settles whether the delay is one 32-bit field.",
               ("in1 delay=100", "in1 delay=0")),
        Action("q.eqgain0", g, "Out 1 EQ band 1 gain: +1, 0, +1, 0 dB",
               "Set Out 1 EQ band 1 gain to +1 dB, 0 dB, +1 dB, then 0 dB. Explains the 24-byte EQ frames.",
               ("out1.eq1 gain=1", "out1.eq1 gain=0", "out1.eq1 gain=1", "out1.eq1 gain=0")),
        Action("q.freq.range", g, "Out 1 EQ band 1 frequency: 20 Hz, 20000 Hz, then back",
               "Set Out 1 EQ band 1 frequency to 20 Hz, then 20000 Hz, then type its previous value back. "
               "In the message, note any value ALLControl refused or changed.", ("out1.eq1 freq=20", "out1.eq1 freq=20000")),
        Action("q.q.range", g, "Out 1 EQ band 1 Q: lowest, highest, then back",
               "Set Out 1 EQ band 1 Q to the lowest value ALLControl accepts, then the highest, then its previous value. "
               "In the message, write both limits."),
        Action("q.eqgain.range", g, "Out 1 EQ band 1 gain: -18 dB, +18 dB, then 0 dB",
               "Set Out 1 EQ band 1 gain to -18 dB, then +18 dB, then 0 dB. In the message, note any value refused.",
               ("out1.eq1 gain=-18", "out1.eq1 gain=18"), caution=SAFE),
    ]


def _end() -> list[Action]:
    g = "End"
    return [
        Action("end.restore", g, "Restore the settings from the file",
               "Load conformance-before into the unit, to undo every change of this run.", caution=SAFE),
        Action("end.logout", g, "Log out of administrator mode", "Go back to user level."),
        Action("end.close", g, "Close ALLControl", "Close ALLControl. Records how it leaves the units."),
    ]
