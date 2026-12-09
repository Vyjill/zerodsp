"""Scapy packets to `Packet`s, and the replay of a pcap. Skipped without Scapy."""

import tempfile
import threading
import unittest
from pathlib import Path

try:
    from scapy.layers.inet import IP, TCP, UDP
    from scapy.layers.l2 import Ether
    from scapy.utils import wrpcap

    from zerodsp_conformance.capture import Replay, to_packet
except ImportError as e:
    WHY = str(e)
else:
    WHY = ""

from zerodsp import poll

from tests.support import PC, UNIT

MAC = "02:00:00:00:00:01"


@unittest.skipIf(WHY, f"no Scapy: {WHY}")
class CaptureTest(unittest.TestCase):
    def test_tcp_payload_stops_at_the_ip_length_not_at_the_ethernet_padding(self) -> None:
        ack = Ether(bytes(Ether(src=MAC, dst=MAC) / IP(src=UNIT, dst=PC) / TCP(sport=50675, dport=51000, flags="A")) + bytes(6))
        self.assertEqual(to_packet(ack).payload, b"")
        frame = Ether(bytes(Ether(src=MAC, dst=MAC) / IP(src=PC, dst=UNIT) / TCP(sport=51000, dport=50675, seq=7, flags="PA") / poll(1)))
        p = to_packet(frame)
        self.assertEqual((p.proto, p.dport, p.seq, p.flags, p.payload), ("TCP", 50675, 7, "PA", poll(1)))

    def test_a_replay_plays_every_packet_in_order(self) -> None:
        packets = [Ether(src=MAC, dst="ff:ff:ff:ff:ff:ff") / IP(src=UNIT, dst="255.255.255.255") / UDP(sport=1026, dport=50774) / bytes([i]) for i in range(5)]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "x.pcap"
            wrpcap(str(path), packets)
            got, finished = [], threading.Event()
            replay = Replay(path, lambda p: (got.append(p.payload), len(got) == 5 and finished.set()), speed=0)
            replay.start()
            self.assertTrue(finished.wait(5))
        self.assertEqual(got, [bytes([i]) for i in range(5)])


if __name__ == "__main__":
    unittest.main()
