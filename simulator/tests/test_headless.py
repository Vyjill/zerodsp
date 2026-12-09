"""`python3 -m zerodsp_sim --headless` as a process: its lines, and the zerodsp CLI against it."""

import socket
import subprocess
import sys
import unittest

from zerodsp import Channel, Command, Param

from zerodsp_sim.core import Kind, Outcome
from zerodsp_sim.headless import lines
from zerodsp_sim.server import Closed, Connected, Received

from .support import zerodsp_bin, env


class Lines(unittest.TestCase):
    def test_each_event_gives_its_lines(self) -> None:
        frame = Command(Param.MUTE, Channel.OUT1, 1).encode(1)
        out = Outcome(Kind.SET, "out1 mute=on", "was off", 1, 3, b"DDW")
        self.assertEqual(lines(Connected(1, "127.0.0.1:9"), False), ["c1 connected from 127.0.0.1:9"])
        self.assertEqual(lines(Closed(2, "closed", 1, 0, 3), False), ["c2 closed: 1 frame, 0 polls, 3 bytes left over"])
        [shown] = lines(Received(1, 0.0, frame, out), False)
        self.assertTrue(shown.startswith("c1 > 00 0b 44 4a ed 2a 65 d9 fb 2a 62 fd 00 ff 01 64 "), shown)
        self.assertTrue(shown.endswith("   out1 mute=on   (was off)   sequence jump: expected 03"), shown)
        poll = Outcome(Kind.POLL, "poll", "", 1, None, b"DDW")
        self.assertEqual(lines(Received(1, 0.0, b"\x00", poll), False), [])
        self.assertEqual(len(lines(Received(1, 0.0, b"\x00", poll), True)), 2, "the poll and its reply")


class Process(unittest.TestCase):
    def start(self, *args: str) -> subprocess.Popen:
        sim = subprocess.Popen(
            [sys.executable, "-m", "zerodsp_sim", "--headless", *args],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env(),
        )
        self.addCleanup(lambda: (sim.kill(), sim.wait(), sim.stdin.close(), sim.stdout.close(), sim.stderr.close()))
        return sim

    def state(self, sim: subprocess.Popen) -> list[str]:
        """Asks for the state. Returns every line printed up to its end, which is a blank line."""
        sim.stdin.write("\n")
        sim.stdin.flush()
        return list(iter(lambda: sim.stdout.readline().rstrip("\n"), ""))

    @unittest.skipUnless(zerodsp_bin(), "the zerodsp CLI is not built: cargo build -p zerodsp-cli")
    def test_the_cli_sets_and_polls_through_the_simulator(self) -> None:
        sim = self.start("-l", "127.0.0.1:0")
        host = sim.stdout.readline().split()[-1]
        cli = lambda *a: subprocess.run([zerodsp_bin(), "-H", host, *a], capture_output=True, text=True)  # noqa: E731
        for args in (("set", "out1", "mute=on", "gain=-6"), ("set", "--unverified", "out3.eq4", "type=lowshelf", "freq=120")):
            self.assertEqual(cli(*args).returncode, 0, args)
        polled = cli("-t", "200", "poll", "-c", "2", "-i", "10")
        self.assertEqual(polled.returncode, 0, polled.stderr)
        self.assertTrue(polled.stdout.startswith("01  41 bytes"), polled.stdout)

        lines_ = self.state(sim)
        mute = next(line for line in lines_ if "out1 mute=on" in line)
        self.assertTrue(mute.startswith("c1 > 00 0b 44 4a ed 2a 65 d9 fb 2a 62 fd 00 ff 01 64 "), mute)
        self.assertIn("out3.eq4 freq=120   (was 160)", "\n".join(lines_))
        self.assertNotIn("poll", "\n".join(line for line in lines_ if line.startswith("c3 >")))
        self.assertIn("out1      -6 dB      0 ms  on    normal    off", lines_)
        self.assertEqual(lines_[-2:], ["EQ bands off their start value:", "  out3.eq4 type=lowshelf freq=120"])

    def test_it_exits_2_if_it_cannot_listen(self) -> None:
        with socket.create_server(("127.0.0.1", 0)) as taken:
            host, port = taken.getsockname()
            sim = self.start("-l", f"{host}:{port}")
            self.assertEqual(sim.wait(10), 2)
            self.assertTrue(sim.stderr.read().startswith(f"zerodsp-sim: {host}:{port}: "))


if __name__ == "__main__":
    unittest.main()
