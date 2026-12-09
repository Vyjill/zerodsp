"""The window, driven by a real client. Skipped without Tkinter or a display."""

import queue
import socket
import time
import unittest

from zerodsp import Channel, Command, FilterType, Param

from zerodsp_sim.core import Unit
from zerodsp_sim.server import Server

try:
    import tkinter as tk

    from zerodsp_sim.ui import Window

    ROOT = tk.Tk()
    ROOT.withdraw()
except Exception as e:  # noqa: BLE001: ImportError without Tkinter, TclError without a display
    ROOT, WHY = None, str(e)


@unittest.skipIf(ROOT is None, f"no window: {ROOT is None and WHY}")
class WindowTest(unittest.TestCase):
    def setUp(self) -> None:
        self.events: queue.Queue = queue.Queue()
        self.server = Server(Unit(), ("127.0.0.1", 0), self.events.put)
        self.server.start()
        self.addCleanup(self.server.close)
        self.top = tk.Toplevel(ROOT)
        self.addCleanup(self.top.destroy)
        self.window = Window(self.top, self.server, self.events)

    def send(self, *frames: bytes) -> None:
        """Sends `frames` from a new client, waits for every reply, then lets the window drain the events."""
        with socket.create_connection(self.server.address, timeout=5) as sock:
            sock.sendall(b"".join(frames))
            got = b""
            while len(got) < 41 * len(frames):
                got += sock.recv(4096)
        deadline = time.monotonic() + 5
        while self.events.qsize() < len(frames) + 2 and time.monotonic() < deadline:
            time.sleep(0.01)
        self.window._drain()

    def test_frames_update_the_tables_and_the_log(self) -> None:
        eq = Command.eq(Channel.OUT2, 3, FilterType.NOTCH, 100, 4, -6)
        self.send(Command(Param.MUTE, Channel.OUT1, 1).encode(1), *(c.encode(2 + i) for i, c in enumerate(eq)))

        self.assertEqual(self.window.channels.item("OUT1", "values")[3], "on")
        self.assertIn("changed", self.window.channels.item("OUT1", "tags"))
        self.assertEqual(self.window.eq_box.cget("text"), "EQ · out2")
        self.assertEqual(self.window.eq.item("3", "values")[1:], ("on", "notch", "100 Hz", "4", "-6 dB"))
        decoded = [self.window.log.set(i, "decoded") for i in self.window.log.get_children()]
        self.assertEqual(decoded[1:3], ["out1 mute=on", "out2.eq3 type=notch"])
        self.assertTrue(decoded[0].startswith("connected from") and decoded[-1].startswith("closed: 5 frames"))
        self.assertEqual(len(self.window.frame_hex(self.window.log.get_children())), 5, "notes are not frames")

    def test_a_pinned_channel_keeps_the_eq_pane(self) -> None:
        self.window.follow.set(False)
        self.send(Command(Param.EQ_GAIN, Channel.IN1, -3, 1).encode(1))
        self.assertEqual(self.window.eq_box.cget("text"), "EQ · out1 · pinned")


if __name__ == "__main__":
    unittest.main()
