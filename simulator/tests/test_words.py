"""The set words of words.py, against `zerodsp decode`, which owns them."""

import subprocess
import unittest

from zerodsp import ZeroDSPError, Channel, Command, Param

from zerodsp_sim import words

from .support import FRAMES_HEX, zerodsp_bin, captured_frames


class Words(unittest.TestCase):
    def test_numbers_print_as_rust_prints_them(self) -> None:
        cases = {-6.0: "-6", -11.1: "-11.1", 0.001: "0.001", 1.7: "1.7", 20000.0: "20000", 0.0: "0"}
        self.assertEqual({v: words.number(v) for v in cases}, cases)

    def test_show(self) -> None:
        self.assertEqual(words.show(Command(Param.POLARITY, Channel.OUT2, 1)), "out2 polarity=inverted")
        self.assertEqual(words.show(Command(Param.EQ_FREQ, Channel.IN1, 1200, 10)), "in1.eq10 freq=1200")
        self.assertEqual(words.with_unit(Param.DELAY, 0.25), "0.25 ms")

    @unittest.skipUnless(zerodsp_bin(), "the zerodsp CLI is not built: cargo build -p zerodsp-cli")
    def test_every_captured_frame_reads_as_zerodsp_decode_prints_it(self) -> None:
        mine = []
        for frame in captured_frames():
            try:
                mine.append(words.show(Command.decode(frame)[0]))
            except ZeroDSPError:
                pass
        with FRAMES_HEX.open() as stdin:
            cli = subprocess.run([zerodsp_bin(), "decode"], stdin=stdin, capture_output=True, text=True, check=False)
        self.assertEqual(len(mine), 114)
        self.assertEqual(mine, cli.stdout.splitlines())


if __name__ == "__main__":
    unittest.main()
