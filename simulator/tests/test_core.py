"""The unit's state, what it does with each kind of frame, its reply, and the state as text."""

import unittest

import zerodsp
from zerodsp import Channel, Command, FilterType, Param

from zerodsp_sim.core import Kind, Model, Unit, channel_row, handle, render, reply

OUT1_MUTE_ON = Command(Param.MUTE, Channel.OUT1, 1).encode(1)
# The 24-byte EQ message of docs/wire-format.md, "Messages not decoded yet".
EQ_24 = bytes.fromhex("0013444aed2a67cffb2a6313ba81c81664324dfd00ff60e5")


class Frames(unittest.TestCase):
    def test_a_set_frame_changes_the_state_and_is_answered(self) -> None:
        unit = Unit()
        out = handle(unit, OUT1_MUTE_ON, None)
        self.assertEqual((out.kind, out.text, out.effect, out.reply), (Kind.SET, "out1 mute=on", "was off", reply(1)))
        self.assertEqual(out.command, Command(Param.MUTE, Channel.OUT1, 1.0))
        self.assertEqual(unit.values[(Param.MUTE, Channel.OUT1, 0)], 1.0)
        self.assertEqual(handle(unit, OUT1_MUTE_ON, None).effect, "unchanged")

    def test_a_poll_is_answered_and_changes_nothing(self) -> None:
        unit = Unit()
        out = handle(unit, zerodsp.poll(0x8B), None)
        self.assertEqual((out.kind, out.text, out.effect), (Kind.POLL, "poll", ""))
        self.assertEqual(zerodsp.reply_seq(out.reply), 0x8B)
        self.assertEqual(unit, Unit())

    def test_a_frame_the_library_does_not_read_is_answered(self) -> None:
        out = handle(Unit(), EQ_24, None)
        self.assertEqual((out.kind, out.text), (Kind.UNREAD, "frame form not supported by this library"))
        self.assertEqual(zerodsp.reply_seq(out.reply), 0x60)

    def test_a_malformed_frame_gets_no_reply(self) -> None:
        bad = OUT1_MUTE_ON[:-1] + bytes([OUT1_MUTE_ON[-1] ^ 1])
        out = handle(Unit(), bad, None)
        self.assertEqual((out.kind, out.text, out.effect, out.reply), (Kind.MALFORMED, "malformed frame", "no reply", None))

    def test_a_sequence_jump_is_reported_and_answered(self) -> None:
        out = handle(Unit(), zerodsp.poll(5), 2)
        self.assertEqual((out.expected, out.seq), (3, 5))
        self.assertIsNotNone(out.reply)
        self.assertIsNone(handle(Unit(), zerodsp.poll(1), 0xFE).expected, "fe wraps to 01")
        self.assertIsNone(handle(Unit(), zerodsp.poll(9), None).expected, "first frame")

    def test_reply_has_the_captured_header(self) -> None:
        r = reply(0x20)
        self.assertEqual((len(r), zerodsp.reply_len(r), zerodsp.reply_seq(r)), (41, 41, 0x20))


class State(unittest.TestCase):
    def test_a_link_frame_sets_its_pair(self) -> None:
        unit = Unit()
        handle(unit, Command(Param.LINK, Channel.IN2, 1).encode(1), None)
        links = [channel_row(unit.values, ch)[-1] for ch in Channel]
        self.assertEqual(links, ["on", "on", "off", "off", "off", "off", "off", "off"])

    def test_render_lists_each_channel_and_the_bands_off_their_start_value(self) -> None:
        unit = Unit(Model.AD442)
        self.assertTrue(render(unit).endswith("EQ: every band at its start value\n\n"))
        for cmd in (
            Command(Param.GAIN, Channel.OUT1, -6.5),
            Command(Param.POLARITY, Channel.OUT1, 1),
            *Command.eq(Channel.OUT3, 2, FilterType.LOW_SHELF, 40, 1, -3),
        ):
            unit.apply(cmd)
        text = render(unit)
        self.assertTrue(text.startswith("AD442 state\n"), text)
        self.assertIn("\nin1        0 dB      0 ms  off   -         off\n", text)
        self.assertIn("\nout1    -6.5 dB      0 ms  off   inverted  off\n", text)
        self.assertTrue(text.endswith(":\n  out3.eq2 type=lowshelf gain=-3\n\n"), text)

    def test_reset_puts_every_control_back(self) -> None:
        unit = Unit()
        unit.apply(Command(Param.DELAY, Channel.IN3, 12.5))
        unit.reset()
        self.assertEqual(unit, Unit())


if __name__ == "__main__":
    unittest.main()
