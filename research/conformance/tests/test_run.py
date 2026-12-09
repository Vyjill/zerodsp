"""A run: frames filed under the running action, checks, statuses, and a save that resumes."""

import tempfile
import unittest
from pathlib import Path

from zerodsp import Channel, Command, Param

from zerodsp_conformance.decode import Frame, Kind, read_request
from zerodsp_conformance.plan import Action, Plan
from zerodsp_conformance.run import Run, Status
from tests.support import UNIT

PLAN = Plan("test", (
    Action("gain", "G", "In 1 gain", "Set In 1 gain to -6 dB, then 0 dB.", ("in1 gain=-6", "in1 gain=0")),
    Action("look", "G", "Look", "Do something new.", caution="careful", wait_s=3),
))


def command(value: float, seq: int = 1) -> Frame:
    return read_request(10.0, UNIT, Command(Param.GAIN, Channel.IN1, value).encode(seq))


EA = "0027444aea2a6ff47b2a0914b583c69664584e2c31541e2b11e9d4b64f87032a1454fc0fea2d08fd00fffb02"


def unknown() -> Frame:
    """Returns the periodic 44-byte ea message, which libzerodsp does not read."""
    return read_request(11.0, UNIT, bytes.fromhex(EA))


class RunTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.run = Run(PLAN, Path(tmp.name) / "run1")

    def test_frames_go_to_the_running_action_and_the_check_passes(self) -> None:
        self.run.add(command(-3))
        self.run.start("gain", 1.0)
        for value in (-6, 0):
            self.run.add(command(value))
        self.run.add(Frame(12.0, Kind.POLL, UNIT, b"", "poll"))
        r = self.run.finish(2.0)
        self.assertEqual(r.status, Status.PASS, r.check)
        self.assertEqual((len(r.frames), r.counts["poll"]), (2, 1))
        self.assertEqual(len(self.run.between.frames), 1)
        self.assertEqual(self.run.next_pending("gain"), "look")

    def test_a_missing_command_fails_and_an_action_without_expectations_is_done(self) -> None:
        self.run.start("gain", 1.0)
        self.run.add(command(-6))
        self.assertEqual(self.run.finish(2.0).status, Status.FAIL)
        self.run.start("look", 3.0)
        self.run.add(unknown())
        r = self.run.finish(4.0)
        self.assertEqual((r.status, r.unknown), (Status.DONE, 1))
        self.assertEqual([s.actions for s in self.run.shapes.values()], [["look"]])

    def test_a_saved_run_resumes_with_its_results_and_a_running_action_comes_back_pending(self) -> None:
        self.run.start("gain", 1.0)
        self.run.add(command(-6))
        self.run.results["gain"].message = "typed -6"
        self.run.save()
        back = Run.load(self.run.path)
        self.assertEqual(back.plan, PLAN)
        r = back.results["gain"]
        self.assertEqual((r.status, r.message, [f.text for f in r.frames]), (Status.PENDING, "typed -6", ["in1 gain=-6"]))
        self.assertEqual(back.next_pending(), "gain")

    def test_skip_and_reset(self) -> None:
        self.run.skip("look", 1.0)
        self.assertEqual(self.run.results["look"].status, Status.SKIPPED)
        self.run.results["look"].message = "no such menu"
        self.run.reset("look")
        self.assertEqual((self.run.results["look"].status, self.run.results["look"].message), (Status.PENDING, "no such menu"))


if __name__ == "__main__":
    unittest.main()
