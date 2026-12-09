"""The Python bindings against libzerodsp: golden frames, every captured frame, errors, and the codes of zerodsp.h."""

import re
import unittest
from pathlib import Path

import zerodsp
from zerodsp import ZeroDSPError, Channel, Command, Error, FilterType, Param

PROTOCOL = Path(__file__).resolve().parents[2]
GAIN_IN1_M11 = bytes.fromhex("000c444aed2562d77b2a98a3fd00ff1ca1")
POLL_8B = bytes.fromhex("0004444afd00ff8b29")


def reply(seq: int) -> bytes:
    """Returns a 41-byte reply to sequence byte `seq`, with the header of the most common reply in the captures."""
    return bytes([0x44, 0x44, 0x57, 0, 0, 0, 0, seq, 0x00, 0x1F]).ljust(41, b"\x5a")


class Frames(unittest.TestCase):
    def test_encode_and_decode_the_golden_frame(self) -> None:
        cmd = Command(Param.GAIN, Channel.IN1, -11)
        self.assertEqual(cmd.encode(0x1C), GAIN_IN1_M11)
        self.assertEqual(Command.decode(GAIN_IN1_M11), (cmd, 0x1C))
        self.assertTrue(cmd.verified())

    def test_captured_frames_decode_and_encode_back(self) -> None:
        lines = (PROTOCOL / "tests/data/frames.hex").read_text().splitlines()
        decoded, unsupported = 0, {}
        for frame in (bytes.fromhex(l) for l in lines if l and not l.startswith("#")):
            try:
                cmd, seq = Command.decode(frame)
            except ZeroDSPError as e:
                self.assertEqual(e.error, Error.UNSUPPORTED, frame.hex(" "))
                unsupported[len(frame)] = unsupported.get(len(frame), 0) + 1
                continue
            self.assertEqual(cmd.encode(seq), frame, cmd)
            decoded += 1
        self.assertEqual(decoded, 114)
        self.assertEqual(unsupported, {9: 1, 24: 2, 25: 1, 29: 7, 44: 47}, "same counts as tests/captured.rs")

    def test_eq_gives_the_four_frames_of_zerodsp_set_eq(self) -> None:
        cmds = Command.eq(Channel.OUT1, 1, FilterType.BELL, 440, 1.7, -3)
        frames = b"".join(cmd.encode(seq) for cmd, seq in zip(cmds, (0xFD, 0xFE, 0x01, 0x02)))
        buf, seq = zerodsp.ctypes.create_string_buffer(4 * zerodsp.FRAME_MAX), zerodsp.ctypes.c_uint8(0xFD)
        n = zerodsp._lib.zerodsp_set_eq(5, 1, 0, 440, 1.7, -3, zerodsp.ctypes.byref(seq), buf, len(buf))
        self.assertEqual((frames, seq.value), (buf.raw[:n], 0x03))
        self.assertEqual([Command.decode(f)[0] for f in zerodsp.split(frames)[0]], cmds)

    def test_poll_split_and_sequence_bytes(self) -> None:
        self.assertEqual(zerodsp.poll(0x8B), POLL_8B)
        self.assertEqual(zerodsp.split(POLL_8B + GAIN_IN1_M11 + POLL_8B[:4]), ([POLL_8B, GAIN_IN1_M11], POLL_8B[:4]))
        self.assertEqual(zerodsp.split(b"\x00"), ([], b"\x00"))
        self.assertEqual((zerodsp.frame_len(POLL_8B[:2]), zerodsp.frame_len(b"\x00")), (9, None))
        self.assertEqual([zerodsp.seq_next(s) for s in (0x00, 0x01, 0xFE, 0xFF)], [0x01, 0x02, 0x01, 0x01])

    def test_replies(self) -> None:
        r = reply(0x8B)
        self.assertEqual((zerodsp.reply_len(r[:9]), zerodsp.reply_len(r[:10])), (None, 41))
        self.assertEqual(zerodsp.reply_seq(r), 0x8B)
        with self.assertRaises(ZeroDSPError) as ctx:
            zerodsp.reply_seq(r[:40])
        self.assertEqual(ctx.exception.error, Error.FRAME)

    def test_ranges_and_eq_flag(self) -> None:
        self.assertEqual(Param.GAIN.range(), zerodsp.Range(-48.0, 12.0, 0.01, True))
        self.assertFalse(Param.EQ_FREQ.range().verified)
        self.assertEqual([p for p in Param if p.is_eq], list(Param)[5:])


class Errors(unittest.TestCase):
    def assert_error(self, error: Error, call, *args) -> None:
        with self.assertRaises(ZeroDSPError) as ctx:
            call(*args)
        self.assertEqual(ctx.exception.error, error)
        self.assertIsInstance(ctx.exception, ValueError)
        self.assertTrue(str(ctx.exception))

    def test_each_invalid_input_raises_its_error(self) -> None:
        encode = lambda *a: Command(*a).encode(1)  # noqa: E731
        encode_seq = lambda seq: Command(Param.GAIN, Channel.OUT1, -6).encode(seq)  # noqa: E731
        self.assert_error(Error.CHANNEL, encode, Param.GAIN, 0, -6)
        self.assert_error(Error.CHANNEL, encode, Param.GAIN, 300, -6)
        self.assert_error(Error.BAND, encode, Param.EQ_FREQ, Channel.OUT1, 440, 11)
        self.assert_error(Error.VALUE, encode, Param.GAIN, Channel.OUT1, 13)
        self.assert_error(Error.VALUE, encode, Param.EQ_TYPE, Channel.OUT1, 7, 1)
        self.assert_error(Error.ABSENT, encode, Param.POLARITY, Channel.IN1, 1)
        self.assert_error(Error.UNKNOWN, encode, Param.LINK, Channel.OUT3, 1)
        self.assert_error(Error.SEQ, encode_seq, 0xFF)
        self.assert_error(Error.SEQ, encode_seq, 0x101)
        self.assert_error(Error.SEQ, zerodsp.poll, 0)
        self.assert_error(Error.PARAM, encode, 42, Channel.OUT1, 0)
        self.assert_error(Error.FRAME, Command.decode, GAIN_IN1_M11[:-1])
        self.assert_error(Error.FRAME, Command.decode, b"")
        self.assert_error(Error.UNSUPPORTED, Command.decode, POLL_8B)


class Header(unittest.TestCase):
    def test_codes_match_zerodsp_h(self) -> None:
        header = (PROTOCOL / "include/zerodsp.h").read_text()
        defines = {k: int(v) for k, v in re.findall(r"#define ZERODSP_(\w+) (-?\d+)", header)}
        enums = {k: int(v) for k, v in re.findall(r"ZERODSP_(\w+) = (-?\d+)", header)}
        sizes = {"FRAME_MAX": zerodsp.FRAME_MAX, "CHANNELS": zerodsp.CHANNELS, "BANDS": zerodsp.BANDS}
        self.assertEqual(defines, sizes | {c.name: c.value for c in Channel})
        prefixed = {"PARAM": Param, "FILTER": FilterType, "ERROR": Error}
        self.assertEqual(enums, {f"{p}_{m.name}": m.value for p, e in prefixed.items() for m in e})

    def test_version_matches_the_library(self) -> None:
        pyproject = (PROTOCOL / "python/pyproject.toml").read_text()
        crate = (PROTOCOL / "Cargo.toml").read_text()
        pattern = re.compile(r'^version = "(.+)"$', re.M)
        self.assertEqual(pattern.search(pyproject)[1], zerodsp.version())
        self.assertEqual(pattern.search(crate)[1], zerodsp.version())


if __name__ == "__main__":
    unittest.main()
