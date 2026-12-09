"""Packets and frames shared by the tests. No Scapy: packets are built as `decode.Packet`s."""

from __future__ import annotations

from pathlib import Path

from zerodsp_conformance.decode import PORT, Packet

REPO = Path(__file__).resolve().parents[3]
FRAMES_HEX = REPO / "protocol/tests/data/frames.hex"
PC, UNIT = "169.254.90.203", "169.254.107.75"
REPLY_BODY = bytes(31)


def captured_frames() -> list[bytes]:
    """Returns every frame of protocol/tests/data/frames.hex: each non-poll request of the captures."""
    lines = FRAMES_HEX.read_text().splitlines()
    return [bytes.fromhex(line) for line in lines if line and not line.startswith("#")]


def reply(seq: int, body: bytes = REPLY_BODY) -> bytes:
    """Returns a reply to the request with sequence byte `seq`, shaped as docs/wire-format.md describes."""
    return b"DDW" + bytes(4) + bytes([seq]) + len(body).to_bytes(2, "big") + body


class Wire:
    """One TCP connection to a unit, both directions, with consistent sequence numbers and times."""

    def __init__(self, unit: str = UNIT, port: int = 51000) -> None:
        self.unit, self.port, self.t = unit, port, 1000.0
        self.out = self.back = 0

    def tick(self, dt: float = 0.002) -> float:
        self.t += dt
        return self.t

    def send(self, data: bytes, flags: str = "PA") -> Packet:
        """Returns the packet that carries `data` from the PC to the unit."""
        p = Packet(self.tick(), "TCP", PC, self.unit, self.port, PORT, data, self.out, flags)
        self.out = (self.out + len(data)) % 2**32
        return p

    def answer(self, data: bytes, flags: str = "PA") -> Packet:
        """Returns the packet that carries `data` from the unit to the PC."""
        p = Packet(self.tick(), "TCP", self.unit, PC, PORT, self.port, data, self.back, flags)
        self.back = (self.back + len(data)) % 2**32
        return p

