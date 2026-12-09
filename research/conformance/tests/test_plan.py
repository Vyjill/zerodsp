"""Plan files, expectations in the CLI's words, and the check of captured commands."""

import json
import unittest

from zerodsp import Channel, Command, FilterType, Param
from zerodsp_sim import words

from zerodsp_conformance.plan import Action, Plan, check, default, parse


class ParseTest(unittest.TestCase):
    def test_parse_reads_back_what_the_cli_words_show(self) -> None:
        for ch in Channel:
            commands = [Command(Param.GAIN, ch, -6.5), Command(Param.MUTE, ch, 1), Command(Param.DELAY, ch, 2.25)]
            commands += [Command(Param.EQ_TYPE, ch, float(t), 3) for t in FilterType]
            commands += [Command(Param.EQ_GAIN, ch, 1.5, 10), Command(Param.EQ_ENABLE, ch, 0, 2), Command(Param.EQ_Q, ch, 1.4, 1)]
            for cmd in commands:
                self.assertEqual(parse(words.show(cmd)), cmd)

    def test_parse_refuses_what_the_cli_refuses(self) -> None:
        for text in ("in5 gain=1", "out1 gain", "out1 freq=100", "out1.eq1 mute=on", "in1 mute=yes", "out1.eq1 type=peak"):
            with self.assertRaises(ValueError, msg=text):
                parse(text)


class CheckTest(unittest.TestCase):
    def test_expected_commands_must_come_in_order_others_may_come_between(self) -> None:
        expected = [parse("in1 gain=-6"), parse("in1 gain=0")]
        ok, lines = check(expected, [parse("in1 gain=-3"), parse("in1 gain=-6"), parse("out1 mute=on"), parse("in1 gain=0")])
        self.assertTrue(ok, lines)
        ok, lines = check(expected, [parse("in1 gain=0"), parse("in1 gain=-6")])
        self.assertFalse(ok)
        self.assertEqual(lines[-1], "missing  in1 gain=0: last seen in1 gain=-6")

    def test_a_missing_command_does_not_hide_the_next_ones(self) -> None:
        expected = [parse("out1.eq1 type=notch"), parse("out1.eq1 type=bell")]
        ok, lines = check(expected, [parse("out1.eq1 type=bell")])
        self.assertFalse(ok)
        self.assertEqual(lines, ["missing  out1.eq1 type=notch: last seen out1.eq1 type=bell", "ok       out1.eq1 type=bell"])

    def test_values_match_within_half_a_step(self) -> None:
        self.assertTrue(check([parse("in1 delay=100")], [Command(Param.DELAY, Channel.IN1, 100.0004)])[0])
        self.assertFalse(check([parse("in1 delay=100")], [Command(Param.DELAY, Channel.IN1, 99.998)])[0])

    def test_a_missing_control_says_so(self) -> None:
        self.assertEqual(check([parse("out1.eq3 freq=1200")], [])[1], ["missing  out1.eq3 freq=1200: no command for this control"])


class PlanTest(unittest.TestCase):
    def test_the_default_plan_is_valid_and_survives_its_file(self) -> None:
        plan = default()
        plan.validate()
        self.assertEqual(Plan.from_json(json.loads(json.dumps(plan.to_json()))), plan)

    def test_the_default_plan_covers_what_was_asked(self) -> None:
        groups = {a.group for a in default().actions}
        for group in ("Discovery", "Access", "Files", "Presets", "EQ bands", "Links", "HPF and LPF", "Limiter",
                      "Compressor", "Routing", "FIR", "Unit", "Open questions"):
            self.assertIn(group, groups)
        expected = [c for a in default().actions for c in a.commands()]
        for param in Param:
            for ch in Channel:
                if param is Param.POLARITY and ch < Channel.OUT1 or param is Param.LINK:
                    continue
                self.assertTrue(any(c.param is param and c.channel is ch for c in expected), f"{param.name} {ch.name}")

    def test_the_default_plan_is_ascii(self) -> None:
        for a in default().actions:
            for text in (a.title, a.instruction, a.caution):
                self.assertTrue(text.isascii(), f"{a.id}: Tk's default font shows other characters as boxes")

    def test_a_plan_with_a_repeated_id_or_a_bad_expectation_is_refused(self) -> None:
        a = Action("x", "g", "t", "i")
        with self.assertRaises(ValueError):
            Plan("p", (a, a)).validate()
        with self.assertRaises(ValueError):
            Plan.from_json(Plan("p", (Action("y", "g", "t", "i", ("out9 gain=1",)),)).to_json())


if __name__ == "__main__":
    unittest.main()
