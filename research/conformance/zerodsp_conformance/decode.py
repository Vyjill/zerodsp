"""What each captured packet means: control frames read with libzerodsp, everything else summarized.

Pure: no I/O, no threads. `Decoder.feed` takes packets in capture order and returns the frames they complete.
Requests go to TCP port 50675 and replies come from it, as docs/wire-format.md describes. Any other packet is
"other traffic": that is where device discovery shows.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from functools import reduce
from operator import xor

import zerodsp
from zerodsp import Channel, Command, Param, ZeroDSPError
from zerodsp_sim import words

PORT = 50675
"""TCP port of the units' control protocol."""
SIGNATURE = b"DJ"
"""Bytes 2-3 of every request."""
REPLY_MAGIC = b"DDW"
"""First bytes of every reply."""
REPLY_HEAD = 10
"""Bytes a reply needs before its length is known."""
FRAME_MAX = 1024
"""A length header above this means the framing is lost. The longest frame captured is 44 bytes."""
PENDING_S = 5.0
"""A request unanswered this long is forgotten. Sequence bytes repeat every 254 frames, about 16 s."""
ANNOUNCE_MAGIC = b"DDB"
"""First bytes of the UDP broadcast each unit sends about once a second, to port 50774, in every capture."""
ANNOUNCE_MAC = slice(5, 22)
"""Where an announcement carries the unit's MAC, in ASCII."""
WELL_KNOWN = {67: "DHCP", 68: "DHCP", 137: "NetBIOS", 138: "NetBIOS", 1900: "SSDP", 5353: "mDNS", 5355: "LLMNR"}
"""Ports of the usual LAN chatter, named in other traffic so that it reads as noise."""
DATA_MAX = 2048
"""Bytes of an other-traffic packet the run keeps. The pcap keeps them all."""


class Kind(Enum):
    """What a frame turned out to be."""

    COMMAND = "command"
    """A request libzerodsp reads."""
    POLL = "poll"
    REPLY = "reply"
    """The reply to a request other than a poll."""
    POLL_REPLY = "poll reply"
    UNKNOWN = "not understood"
    """A request libzerodsp cannot read, a reply without its request, or bytes outside any frame."""
    ANNOUNCE = "announcement"
    """A unit's UDP broadcast with its MAC. Constant: the run counts them, the pcap keeps them."""
    CONNECTION = "connection"
    """A TCP connection to port 50675 opening or closing."""
    OTHER = "other traffic"
    """Anything not on port 50675: ARP, UDP broadcasts, other ports."""


@dataclass(frozen=True, slots=True)
class Packet:
    """One captured packet, reduced to what the decoder reads. `capture.py` builds it from Scapy.

    `seq` is the TCP sequence number of the first payload byte, and `flags` the TCP flags as Scapy prints them
    ("S", "SA", "PA", "FA", "R"). `summary` is one line describing the packet, for other traffic.
    """

    t: float
    proto: str
    src: str
    dst: str
    sport: int = 0
    dport: int = 0
    payload: bytes = b""
    seq: int = 0
    flags: str = ""
    summary: str = ""


@dataclass(frozen=True, slots=True)
class Frame:
    """One frame, or one packet of other traffic, with what it means.

    `unit` is the unit's IP for port 50675 traffic, else "". `text` is the meaning: the command in the CLI's
    words, such as `out1 gain=-6`, or why it is not understood. `new` marks a command whose address no earlier
    capture showed: new evidence. `shape` groups frames that are not understood, such as `24 B ed 2a 67 cf`.
    """

    t: float
    kind: Kind
    unit: str
    data: bytes
    text: str
    command: Command | None = None
    new: bool = False
    shape: str = ""

    def to_json(self) -> dict:
        """Returns this frame as the run file stores it. `command` is not stored: `text` holds it."""
        out = {"t": round(self.t, 6), "kind": self.kind.value, "unit": self.unit, "text": self.text}
        out["hex"] = self.data.hex(" ")
        if self.new:
            out["new"] = True
        if self.shape:
            out["shape"] = self.shape
        return out

    @staticmethod
    def from_json(data: dict) -> Frame:
        """Reads a frame that `to_json` wrote. A command is decoded again from its bytes."""
        kind, raw = Kind(data["kind"]), bytes.fromhex(data["hex"])
        command = Command.decode(raw)[0] if kind is Kind.COMMAND else None
        return Frame(data["t"], kind, data["unit"], raw, data["text"], command, data.get("new", False), data.get("shape", ""))


@dataclass(slots=True)
class _Stream:
    """The bytes of one direction of one TCP connection, not yet cut into frames."""

    buf: bytearray = field(default_factory=bytearray)
    next: int | None = None
    """TCP sequence number of the next byte expected. None before the first byte."""

    def add(self, seq: int, data: bytes) -> int:
        """Appends the bytes of `data` not seen yet. `data` starts at TCP sequence number `seq`.

        Drops the part of a retransmission already seen. If bytes are missing before `data`, empties the buffer:
        the framing restarts with `data`. Returns the number of bytes missing, or 0.
        """
        if not data:
            return 0
        if self.next is None:
            self.next = seq
        ahead = ((seq - self.next + 2**31) % 2**32) - 2**31
        end = (seq + len(data)) % 2**32
        if ahead < 0:
            if len(data) <= -ahead:
                return 0
            data = data[-ahead:]
        elif ahead > 0:
            self.buf.clear()
        self.buf += data
        self.next = end
        return max(ahead, 0)


class Decoder:
    """Cuts the streams of port 50675 into frames, reads each one, and pairs replies with their requests."""

    def __init__(self) -> None:
        self._streams: dict[tuple[str, int, str, int], _Stream] = {}
        self._pending: dict[tuple[str, int], tuple[float, Kind, str]] = {}

    def feed(self, p: Packet) -> list[Frame]:
        """Returns the frames packet `p` completes, in order. Other traffic gives one frame per packet."""
        if p.proto != "TCP" or PORT not in (p.sport, p.dport):
            return [other(p)]
        to_unit = p.dport == PORT
        unit = p.dst if to_unit else p.src
        out = connection(p, unit, to_unit)
        if "S" in p.flags:
            self._streams.pop((p.src, p.sport, p.dst, p.dport), None)
            self._pending = {k: v for k, v in self._pending.items() if k[0] != unit}
        stream = self._streams.setdefault((p.src, p.sport, p.dst, p.dport), _Stream())
        if "S" in p.flags:
            stream.next = (p.seq + 1) % 2**32
        if missed := stream.add(p.seq, p.payload):
            text = f"the capture missed {missed} bytes: framing restarts"
            out.append(Frame(p.t, Kind.UNKNOWN, unit, b"", text, shape="capture gap"))
        out += self._requests(p.t, unit, stream.buf) if to_unit else self._replies(p.t, unit, stream.buf)
        return out

    def _requests(self, t: float, unit: str, buf: bytearray) -> list[Frame]:
        """Cuts every whole request off `buf`, reads each, and remembers it until its reply."""
        out = []
        while len(buf) >= 4:
            n = zerodsp.frame_len(buf[:2]) or 0
            if buf[2:4] != SIGNATURE or n > FRAME_MAX:
                out.append(outside(t, unit, buf, resync_request(buf)))
                continue
            if len(buf) < n:
                break
            frame = bytes(buf[:n])
            del buf[:n]
            out.append(read_request(t, unit, frame))
            seq = frame[-2]
            if 1 <= seq <= 0xFE:
                self._pending[(unit, seq)] = (t, out[-1].kind, out[-1].text)
        if len(self._pending) > 512:
            self._pending = {k: v for k, v in self._pending.items() if v[0] > t - PENDING_S}
        return out

    def _replies(self, t: float, unit: str, buf: bytearray) -> list[Frame]:
        """Cuts every whole reply off `buf`, and pairs each with the request it answers."""
        out = []
        while len(buf) >= REPLY_HEAD:
            if not buf.startswith(REPLY_MAGIC):
                out.append(outside(t, unit, buf, resync_reply(buf)))
                continue
            n = zerodsp.reply_len(buf[:REPLY_HEAD]) or 0
            if n > FRAME_MAX:
                out.append(outside(t, unit, buf, resync_reply(buf)))
                continue
            if len(buf) < n:
                break
            reply = bytes(buf[:n])
            del buf[:n]
            out.append(self._reply(t, unit, reply))
        return out

    def _reply(self, t: float, unit: str, reply: bytes) -> Frame:
        """Reads `reply`, which `unit` sent at `t`, and pairs it with its request."""
        try:
            seq = zerodsp.reply_seq(reply)
        except ZeroDSPError as e:
            return Frame(t, Kind.UNKNOWN, unit, reply, f"reply not read: {e}", shape=f"reply, {len(reply)} B")
        request = self._pending.pop((unit, seq), None)
        if request is None or request[0] < t - PENDING_S:
            text = f"reply to sequence {seq:02x}, whose request the capture does not hold"
            return Frame(t, Kind.UNKNOWN, unit, reply, text, shape="reply without request")
        sent, kind, what = request
        if kind is Kind.POLL:
            return Frame(t, Kind.POLL_REPLY, unit, reply, f"{len(reply)} B")
        return Frame(t, Kind.REPLY, unit, reply, f"to {what} · {(t - sent) * 1000:.0f} ms · {len(reply)} B")


def read_request(t: float, unit: str, frame: bytes) -> Frame:
    """Reads request `frame`, sent to `unit` at `t`: a poll, a command libzerodsp reads, or a frame not understood."""
    seq = frame[-2]
    if 1 <= seq <= 0xFE and frame == zerodsp.poll(seq):
        return Frame(t, Kind.POLL, unit, frame, "poll")
    try:
        cmd, _ = Command.decode(frame)
    except ZeroDSPError as e:
        return Frame(t, Kind.UNKNOWN, unit, frame, hint(frame, e), shape=shape(frame))
    new = not cmd.verified()
    text = words.show(cmd) + (" · address never captured before" if new else "")
    return Frame(t, Kind.COMMAND, unit, frame, text, cmd, new)


def shape(frame: bytes) -> str:
    """Returns what groups frames like `frame`: its length and the bytes after the signature, such as `24 B ed 2a 67 cf`."""
    head = frame[4:7] if len(frame) <= 9 else frame[4:8]
    return f"{len(frame)} B {head.hex(' ')}"


def hint(frame: bytes, error: ZeroDSPError) -> str:
    """Returns what the research knows of `frame`, which libzerodsp could not read with `error`."""
    if frame[4:7] == b"\xfd\x01\xff":
        return "poll variant fd 01 ff: seen once, right after linking outputs 1/2. Meaning unknown."
    if frame[4:5] == b"\xea":
        return "ea message: comes about every 30 s, body never changed. Meaning unknown."
    known = IDS.get(frame[5:8]) if frame[4:5] == b"\xed" else None
    if known is None:
        return f"not read: {error}"
    param, size = known
    name = param.name.lower().replace("_", " ")
    if len(frame) <= size:
        return f"{name} ID, not read: {error}"
    text = f"{name} ID, {len(frame)} bytes instead of {size}: the bytes after the value are not read"
    if param is Param.DELAY and len(frame) == 29:
        text += ". Outputs 1/2 linked delay form, with a 2nd delay field at [22:24]"
    if lead := leading(frame, size):
        text += f". The leading fields read as {words.show(lead)}"
    return text


def leading(frame: bytes, size: int) -> Command | None:
    """Reads the first fields of long `frame` as the `size`-byte frame of the same ID. None if they do not read.

    A guess, not a decoding: it assumes the long form starts like the short one. It rebuilds the short frame with
    the framing rules of docs/wire-format.md: length header, signature, trailer, sequence, check byte.
    """
    if len(frame) <= size:
        return None
    head = (size - 5).to_bytes(2, "big") + SIGNATURE + frame[4 : size - 5] + b"\xfd\x00\xff" + frame[-2:-1]
    try:
        return Command.decode(head + bytes([reduce(xor, head) ^ 0xAA]))[0]
    except ZeroDSPError:
        return None


def _ids() -> dict[bytes, tuple[Param, int]]:
    """Returns each parameter ID libzerodsp builds, with its parameter and frame length, from frames it encodes."""
    ids = {}
    for param in Param:
        frame = Command(param, Channel.OUT1, param.range().min, 1 if param.is_eq else 0).encode(1)
        ids[frame[5:8]] = (param, len(frame))
    return ids


IDS = _ids()
"""Parameter ID → its parameter and the length of its frame, as libzerodsp builds them."""


def resync_request(buf: bytearray) -> int:
    """Returns where the next request may start in `buf`: before the next signature. Never 0."""
    i = buf.find(SIGNATURE, 3)
    return i - 2 if i > 0 else max(1, len(buf) - 3)


def resync_reply(buf: bytearray) -> int:
    """Returns where the next reply may start in `buf`: at the next "DDW". Never 0."""
    i = buf.find(REPLY_MAGIC, 1)
    return i if i > 0 else max(1, len(buf) - 2)


def outside(t: float, unit: str, buf: bytearray, n: int) -> Frame:
    """Takes the first `n` bytes off `buf`, which are outside any frame, and returns them as a frame not understood."""
    data = bytes(buf[:n])
    del buf[:n]
    return Frame(t, Kind.UNKNOWN, unit, data, f"{n} bytes outside any frame", shape="bytes outside frames")


def connection(p: Packet, unit: str, to_unit: bool) -> list[Frame]:
    """Returns a connection frame if TCP packet `p` opens, accepts, closes or resets a connection to `unit`."""
    who = "the PC" if to_unit else "the unit"
    for flag, what in (("R", f"reset by {who}"), ("F", f"closed by {who}")):
        if flag in p.flags:
            return [Frame(p.t, Kind.CONNECTION, unit, b"", f"connection {what}")]
    if "S" in p.flags:
        what = "accepted by the unit" if "A" in p.flags else f"opened by the PC, port {p.sport}"
        return [Frame(p.t, Kind.CONNECTION, unit, b"", f"connection {what}")]
    return []


def other(p: Packet) -> Frame:
    """Returns packet `p`, not on port 50675, as an announcement or as an other-traffic frame."""
    ports = f" {p.sport}->{p.dport}" if p.sport or p.dport else ""
    if p.proto == "UDP" and p.payload.startswith(ANNOUNCE_MAGIC) and len(p.payload) >= ANNOUNCE_MAC.stop:
        mac = p.payload[ANNOUNCE_MAC].decode("ascii", "replace")
        text = f"announcement of {mac}, to {p.dst}:{p.dport}. The bytes after the MAC are not read"
        return Frame(p.t, Kind.ANNOUNCE, p.src, p.payload, text)
    if p.sport or p.dport:
        name = WELL_KNOWN.get(p.sport) or WELL_KNOWN.get(p.dport)
        text = f"{name + ' · ' if name else ''}{p.proto} {p.src}:{p.sport} -> {p.dst}:{p.dport} · {len(p.payload)} B"
    else:
        text = p.summary or f"{p.proto} {p.src} -> {p.dst}"
    return Frame(p.t, Kind.OTHER, "", p.payload[:DATA_MAX], text, shape=f"{p.proto}{ports}")
