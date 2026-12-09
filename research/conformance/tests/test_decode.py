"""The decoder on streams built with libzerodsp, and on every frame the captures hold."""

import unittest

from zerodsp import Channel, Command, Param, poll

from zerodsp_conformance.decode import Decoder, Kind, Packet, leading, read_request
from tests.support import PC, UNIT, Wire, captured_frames, reply

GAIN = Command(Param.GAIN, Channel.IN1, -11)
LINKED_DELAY = bytes.fromhex("0018444aed2760dffb2a6317b16ccc9c663acc2b365a1cc3fd00ffae45")


def kinds(frames) -> list[str]:
    return [f.kind.value for f in frames]


class StreamTest(unittest.TestCase):
    def setUp(self) -> None:
        self.decoder, self.wire = Decoder(), Wire()

    def feed(self, *packets: Packet) -> list:
        return [f for p in packets for f in self.decoder.feed(p)]

    def test_a_command_split_across_segments_reads_whole_and_its_reply_names_it(self) -> None:
        frame = GAIN.encode(0x1C)
        got = self.feed(self.wire.send(poll(0x1B) + frame[:5]), self.wire.send(frame[5:]))
        self.assertEqual(kinds(got), ["poll", "command"])
        self.assertEqual(got[1].text, "in1 gain=-11")
        self.assertEqual(got[1].command, GAIN)
        got = self.feed(self.wire.answer(reply(0x1B) + reply(0x1C)))
        self.assertEqual(kinds(got), ["poll reply", "reply"])
        self.assertTrue(got[1].text.startswith("to in1 gain=-11 · "), got[1].text)

    def test_a_retransmission_is_read_once(self) -> None:
        frame = GAIN.encode(5)
        first = self.wire.send(frame)
        again = Packet(first.t + 0.2, "TCP", PC, UNIT, first.sport, first.dport, frame, first.seq, "PA")
        self.assertEqual(kinds(self.feed(first, again)), ["command"])

    def test_a_gap_is_reported_and_framing_restarts_at_the_next_signature(self) -> None:
        self.feed(self.wire.send(poll(1)))
        self.wire.out += 7  # bytes the capture missed
        got = self.feed(self.wire.send(GAIN.encode(2)[3:] + poll(3)))
        self.assertEqual(kinds(got), ["not understood", "not understood", "poll"])
        self.assertEqual((got[0].shape, got[1].shape), ("capture gap", "bytes outside frames"))

    def test_a_reply_without_its_request_is_not_understood(self) -> None:
        got = self.feed(self.wire.answer(reply(0x42)))
        self.assertEqual((got[0].kind, got[0].shape), (Kind.UNKNOWN, "reply without request"))

    def test_connections_and_other_traffic_are_reported(self) -> None:
        syn = Packet(1.0, "TCP", PC, UNIT, 51000, 50675, flags="S", seq=99)
        dhcp = Packet(2.0, "UDP", "0.0.0.0", "255.255.255.255", 68, 67, b"\x01", summary="DHCP discover")
        got = self.feed(syn, dhcp)
        self.assertEqual(kinds(got), ["connection", "other traffic"])
        self.assertEqual((got[1].text, got[1].shape), ("DHCP · UDP 0.0.0.0:68 -> 255.255.255.255:67 · 1 B", "UDP 68->67"))

    def test_a_unit_announcement_is_recognized(self) -> None:
        payload = bytes.fromhex("4444423330") + b"b8:96:74:02:d0:7d" + bytes(20)
        got = self.feed(Packet(1.0, "UDP", UNIT, "255.255.255.255", 1026, 50774, payload))
        self.assertEqual((got[0].kind, got[0].unit), (Kind.ANNOUNCE, UNIT))
        self.assertIn("b8:96:74:02:d0:7d", got[0].text)


class RequestTest(unittest.TestCase):
    def test_every_captured_frame_is_read_or_explained(self) -> None:
        """Each frame of the captures is a command, or not understood with what the research knows of it."""
        explained = ("poll variant", "ea message", "ID, ")
        for frame in captured_frames():
            f = read_request(0.0, UNIT, frame)
            if f.kind is Kind.UNKNOWN:
                self.assertTrue(any(e in f.text for e in explained), f"{frame.hex(' ')}: {f.text}")
            else:
                self.assertEqual(f.kind, Kind.COMMAND, frame.hex(" "))

    def test_an_unverified_address_is_new_evidence(self) -> None:
        f = read_request(0.0, UNIT, Command(Param.EQ_FREQ, Channel.IN3, 1200, 5).encode(9))
        self.assertTrue(f.new)
        self.assertIn("never captured", f.text)

    def test_the_linked_delay_shows_its_leading_field(self) -> None:
        self.assertEqual(leading(LINKED_DELAY, 19), Command(Param.DELAY, Channel.OUT1, 1.0))
        f = read_request(0.0, UNIT, LINKED_DELAY)
        self.assertEqual((f.kind, f.shape), (Kind.UNKNOWN, "29 B ed 27 60 df"))
        self.assertIn("linked delay", f.text)
        self.assertIn("out1 delay=1", f.text)

    def test_frames_survive_the_run_file(self) -> None:
        from zerodsp_conformance.decode import Frame

        for frame in (GAIN.encode(3), LINKED_DELAY):
            f = read_request(5.5, UNIT, frame)
            self.assertEqual(Frame.from_json(f.to_json()), f)


if __name__ == "__main__":
    unittest.main()
