#!/usr/bin/env python3
"""Extract the PC → DSP request frames of classic PCAP captures, polls excluded.

Prints one frame per line in hex, under a `# <capture>` line per file. The Rust test
`tests/captured.rs` reads the result from `tests/data/frames.hex`.

Usage:
    python3 -I tests/extract_frames.py ../research/captures/*.pcap > tests/data/frames.hex
"""

from __future__ import annotations

import struct
import sys
from collections import defaultdict
from collections.abc import Iterator
from pathlib import Path

DSP_PORT = 50675
POLL_PREFIX = bytes.fromhex("0004444afd00ff")
PCAP_MAGICS = {b"\xd4\xc3\xb2\xa1": "<", b"\xa1\xb2\xc3\xd4": ">", b"\x4d\x3c\xb2\xa1": "<", b"\xa1\xb2\x3c\x4d": ">"}
ETHERTYPE_IPV4 = 0x0800
PROTO_TCP = 6

Flow = tuple[bytes, int, bytes, int]


def packets(path: Path) -> Iterator[bytes]:
    """Yield the link-layer bytes of each packet in the classic PCAP file `path`."""
    data = path.read_bytes()
    endian = PCAP_MAGICS.get(data[:4])
    if endian is None:
        raise ValueError(f"{path}: not a classic PCAP file")
    i = 24
    while i + 16 <= len(data):
        incl = struct.unpack_from(endian + "I", data, i + 8)[0]
        yield data[i + 16 : i + 16 + incl]
        i += 16 + incl


def tcp_segment(pkt: bytes) -> tuple[Flow, int, bytes] | None:
    """Return (flow, sequence number, payload) of the Ethernet/IPv4/TCP packet `pkt`, or None for anything else."""
    if len(pkt) < 14 or struct.unpack_from("!H", pkt, 12)[0] != ETHERTYPE_IPV4:
        return None
    ip = pkt[14:]
    ihl = (ip[0] & 0x0F) * 4
    if ip[9] != PROTO_TCP:
        return None
    # Windows captures of offloaded segments carry a total length of 0.
    total = struct.unpack_from("!H", ip, 2)[0] or len(ip)
    tcp = ip[ihl:total]
    if len(tcp) < 20:
        return None
    sport, dport, seq = struct.unpack_from("!HHI", tcp, 0)
    payload = tcp[(tcp[12] >> 4) * 4 :]
    return (ip[12:16], sport, ip[16:20], dport), seq, payload


def streams(path: Path, to_dsp: bool = True) -> dict[Flow, bytes]:
    """Reassemble the TCP streams of `path` that go to the DSP port, or come from it if `to_dsp` is False.

    Segments are ordered by sequence number and retransmitted bytes are dropped. A gap is reported on
    stderr and the stream continues after it, so frames may be lost there.
    """
    segments: dict[Flow, list[tuple[int, bytes]]] = defaultdict(list)
    for pkt in packets(path):
        seg = tcp_segment(pkt)
        if seg is None or not seg[2]:
            continue
        flow, seq, payload = seg
        if (flow[3] if to_dsp else flow[1]) == DSP_PORT:
            segments[flow].append((seq, payload))
    out = {}
    for flow, segs in segments.items():
        base = min(s for s, _ in segs)
        stream, nxt = bytearray(), 0
        for seq, payload in sorted(((s - base) % 2**32, p) for s, p in segs):
            if seq > nxt:
                print(f"{path.name}: {seq - nxt} bytes missing in {flow}", file=sys.stderr)
                nxt = seq
            stream += payload[nxt - seq :]
            nxt = max(nxt, seq + len(payload))
        out[flow] = bytes(stream)
    return out


def split(stream: bytes) -> list[bytes]:
    """Split a reassembled request `stream` into frames on the length header. Drops an incomplete tail."""
    out, i = [], 0
    while i + 2 <= len(stream):
        n = int.from_bytes(stream[i : i + 2], "big") + 5
        if i + n > len(stream):
            break
        out.append(stream[i : i + n])
        i += n
    return out


def main(paths: list[str]) -> None:
    for path in map(Path, paths):
        print(f"# {path.name}")
        for stream in streams(path).values():
            for frame in split(stream):
                if not frame.startswith(POLL_PREFIX):
                    print(frame.hex())


if __name__ == "__main__":
    main(sys.argv[1:])
