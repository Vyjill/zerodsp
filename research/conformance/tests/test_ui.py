"""The window, fed packets as a capture would. Skipped without Tkinter or a display."""

import tempfile
import unittest
from pathlib import Path

from zerodsp import Channel, Command, Param, poll

from zerodsp_conformance.plan import Action, Plan
from zerodsp_conformance.run import Run, Status
from tests.support import Wire, reply

try:
    import tkinter as tk

    from zerodsp_conformance.ui import Window

    ROOT = tk.Tk()
    ROOT.withdraw()
except Exception as e:  # noqa: BLE001: ImportError without Tkinter, TclError without a display
    ROOT, WHY = None, str(e)

PLAN = Plan("test", (
    Action("gain", "In 1", "In 1 gain", "Set In 1 gain to -6 dB, then 0 dB.", ("in1 gain=-6", "in1 gain=0")),
    Action("look", "Other", "Look", "Do something new."),
))


class Source:
    """Stands in for a capture: the test puts packets on the window's queue itself."""

    label = "test source"

    def start(self) -> None:
        pass

    def stop(self) -> None:
        pass


@unittest.skipIf(ROOT is None, f"no window: {ROOT is None and WHY}")
class WindowTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.run = Run(PLAN, Path(tmp.name) / "run")
        self.top = tk.Toplevel(ROOT)
        self.addCleanup(self.top.destroy)
        self.window = Window(self.top, self.run, lambda _iface, _sink: Source(), [])
        self.wire = Wire()

    def send(self, *commands: Command) -> None:
        for seq, cmd in enumerate(commands, start=10):
            self.window.packets.put(self.wire.send(poll(seq - 5) + cmd.encode(seq)))
            self.window.packets.put(self.wire.answer(reply(seq - 5) + reply(seq)))

    def test_start_then_done_files_the_frames_checks_them_and_moves_on(self) -> None:
        self.assertEqual(self.window.selected, "gain")
        self.window.start()
        self.window.message.set("typed in the field")
        self.send(Command(Param.GAIN, Channel.IN1, -6), Command(Param.GAIN, Channel.IN1, 0))
        self.window.done()
        r = self.run.results["gain"]
        self.assertEqual((r.status, r.message, r.counts["command"], r.counts["reply"]), (Status.PASS, "typed in the field", 2, 2))
        self.assertEqual(self.window.selected, "look")
        self.assertIn("pass", self.window.plan.item("gain", "values")[0])
        self.assertTrue(self.run.path.is_file())

    def test_a_skipped_action_is_marked_and_the_window_closes_cleanly(self) -> None:
        self.window.skip()
        self.assertEqual(self.run.results["gain"].status, Status.SKIPPED)
        self.window.close()


if __name__ == "__main__":
    unittest.main()
