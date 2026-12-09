#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = []
# ///
"""Offline-first ADMARK protocol prototype.

Reads classic Ethernet PCAP files using only the Python standard library. The
prototype inventories IPv4/TCP traffic, conservatively reassembles directional
TCP streams, and reports candidate framed messages and observed gain fields.
It never opens a live network connection or sends packets.

Usage:
    py zerodsp_prototype.py ..\\captures\\admark_gain_20260919_133924.pcap
    py zerodsp_prototype.py capture.pcap --json report.json
"""

from __future__ import annotations

import argparse
from bisect import bisect_right
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from decimal import Decimal
import ipaddress
import json
from pathlib import Path
import struct
import sys
from typing import BinaryIO, Iterable


DSP_TCP_PORT = 50675
GAIN_PREFIX = bytes.fromhex("00 0c 44 4a ed")
POLL_PREFIX = bytes.fromhex("00 04 44 4a fd 00 ff")
GAIN_XOR_MASK = 0x6317
MAX_CANDIDATE_BODY_LENGTH = 8192
PCAP_MAGICS = {
    b"\xd4\xc3\xb2\xa1": ("<", 1_000_000),
    b"\xa1\xb2\xc3\xd4": (">", 1_000_000),
    b"\x4d\x3c\xb2\xa1": ("<", 1_000_000_000),
    b"\xa1\xb2\x3c\x4d": (">", 1_000_000_000),
}


@dataclass(frozen=True)
class TcpSegment:
    frame_number: int
    timestamp: float
    src_mac: str
    dst_mac: str
    src_ip: str
    dst_ip: str
    src_port: int
    dst_port: int
    sequence: int
    payload: bytes

    @property
    def flow(self) -> tuple[str, int, str, int]:
        return (self.src_ip, self.src_port, self.dst_ip, self.dst_port)


@dataclass(frozen=True)
class StreamSpan:
    flow: tuple[str, int, str, int]
    data: bytes
    first_timestamp: float
    first_frame: int
    segment_count: int
    overlap_bytes: int
    anchors: tuple[tuple[int, float, int], ...]


@dataclass(frozen=True)
class CandidateMessage:
    flow: str
    timestamp: float
    first_frame: int
    raw_hex: str
    classification: str
    gain_db: str | None = None
    channel_candidate: str | None = None
    observed_xor_aa_matches: bool | None = None
    validation: str = "candidate; interpretation is evidence-based, not official"


def _read_exact(stream: BinaryIO, size: int) -> bytes:
    data = stream.read(size)
    if len(data) != size:
        raise ValueError("Truncated PCAP file")
    return data


class CaptureReader:
    """Read classic PCAP with Ethernet link-layer records."""

    @staticmethod
    def read(path: Path) -> tuple[list[TcpSegment], dict[str, object]]:
        segments: list[TcpSegment] = []
        inventory: dict[str, set[str]] = defaultdict(set)
        protocol_counts: Counter[str] = Counter()
        frame_count = 0

        with path.open("rb") as capture:
            magic = _read_exact(capture, 4)
            if magic not in PCAP_MAGICS:
                raise ValueError(
                    "Unsupported capture format; expected classic PCAP "
                    "(PCAPNG is not supported by this prototype)"
                )
            endian, timestamp_scale = PCAP_MAGICS[magic]
            global_header = _read_exact(capture, 20)
            _, _, _, _, _, link_type = struct.unpack(endian + "HHIIII", global_header)
            if link_type != 1:
                raise ValueError(
                    f"Unsupported PCAP link type {link_type}; Ethernet is required"
                )

            while True:
                record_header = capture.read(16)
                if not record_header:
                    break
                if len(record_header) != 16:
                    raise ValueError("Truncated PCAP packet header")
                seconds, fraction, captured_length, _ = struct.unpack(
                    endian + "IIII", record_header
                )
                packet = _read_exact(capture, captured_length)
                frame_count += 1
                timestamp = seconds + fraction / timestamp_scale
                parsed = CaptureReader._parse_ethernet_ipv4_tcp(packet)
                if parsed is None:
                    protocol_counts[CaptureReader._classify_packet(packet)] += 1
                    continue
                segment = TcpSegment(
                    frame_number=frame_count,
                    timestamp=timestamp,
                    src_mac=parsed[0],
                    dst_mac=parsed[1],
                    src_ip=parsed[2],
                    dst_ip=parsed[3],
                    src_port=parsed[4],
                    dst_port=parsed[5],
                    sequence=parsed[6],
                    payload=parsed[7],
                )
                inventory[segment.src_mac].add(segment.src_ip)
                inventory[segment.dst_mac].add(segment.dst_ip)
                protocol_counts["TCP"] += 1
                if segment.payload:
                    segments.append(segment)

        metadata: dict[str, object] = {
            "capture": str(path),
            "frames_total": frame_count,
            "tcp_frames": protocol_counts["TCP"],
            "other_frame_types": dict(protocol_counts - Counter({"TCP": protocol_counts["TCP"]})),
            "ip_by_mac": {
                mac: sorted(ips) for mac, ips in sorted(inventory.items())
            },
            "tcp_payload_segments": len(segments),
        }
        return segments, metadata

    @staticmethod
    def _classify_packet(packet: bytes) -> str:
        if len(packet) < 14:
            return "truncated_or_non_ethernet"
        ether_type = int.from_bytes(packet[12:14], "big")
        if ether_type == 0x0806:
            return "ARP"
        if ether_type == 0x0800:
            if len(packet) < 34:
                return "truncated_ipv4"
            protocol = packet[23]
            return {6: "TCP", 17: "UDP"}.get(protocol, "other_IP")
        if ether_type == 0x86DD:
            return "IPv6"
        return "other_ethernet"

    @staticmethod
    def _parse_ethernet_ipv4_tcp(
        packet: bytes,
    ) -> tuple[str, str, str, str, int, int, int, bytes] | None:
        if len(packet) < 14:
            return None
        dst_mac = ":".join(f"{byte:02x}" for byte in packet[0:6])
        src_mac = ":".join(f"{byte:02x}" for byte in packet[6:12])
        ether_type = int.from_bytes(packet[12:14], "big")
        offset = 14
        while ether_type in (0x8100, 0x88A8, 0x9100):
            if len(packet) < offset + 4:
                return None
            ether_type = int.from_bytes(packet[offset + 2:offset + 4], "big")
            offset += 4
        if ether_type != 0x0800 or len(packet) < offset + 20:
            return None

        version_and_ihl = packet[offset]
        if version_and_ihl >> 4 != 4:
            return None
        ip_header_length = (version_and_ihl & 0x0F) * 4
        if ip_header_length < 20 or len(packet) < offset + ip_header_length:
            return None
        total_length = int.from_bytes(packet[offset + 2:offset + 4], "big")
        if total_length < ip_header_length + 20:
            return None
        if packet[offset + 9] != 6:
            return None
        fragment = int.from_bytes(packet[offset + 6:offset + 8], "big")
        if fragment & 0x1FFF:
            return None

        ip_start = offset
        tcp_start = ip_start + ip_header_length
        if len(packet) < tcp_start + 20:
            return None
        tcp_header_length = (packet[tcp_start + 12] >> 4) * 4
        if tcp_header_length < 20 or total_length < ip_header_length + tcp_header_length:
            return None
        payload_start = tcp_start + tcp_header_length
        payload_end = min(ip_start + total_length, len(packet))
        src_ip = str(ipaddress.IPv4Address(packet[ip_start + 12:ip_start + 16]))
        dst_ip = str(ipaddress.IPv4Address(packet[ip_start + 16:ip_start + 20]))
        return (
            src_mac,
            dst_mac,
            src_ip,
            dst_ip,
            int.from_bytes(packet[tcp_start:tcp_start + 2], "big"),
            int.from_bytes(packet[tcp_start + 2:tcp_start + 4], "big"),
            int.from_bytes(packet[tcp_start + 4:tcp_start + 8], "big"),
            packet[payload_start:payload_end],
        )


class TcpReassembler:
    """Reassemble one-direction TCP streams, retaining gaps as separate spans."""

    @staticmethod
    def reassemble(segments: Iterable[TcpSegment]) -> list[StreamSpan]:
        flows: dict[tuple[str, int, str, int], list[TcpSegment]] = defaultdict(list)
        for segment in segments:
            flows[segment.flow].append(segment)

        spans: list[StreamSpan] = []
        for flow, items in flows.items():
            if not items:
                continue
            base_sequence = min(items, key=lambda item: item.timestamp).sequence
            unwrapped = [
                (
                    ((item.sequence - base_sequence + 0x80000000) % 0x100000000)
                    - 0x80000000,
                    item,
                )
                for item in items
            ]
            unwrapped.sort(key=lambda pair: (pair[0], pair[1].timestamp))
            chunk = bytearray()
            chunk_items: list[TcpSegment] = []
            chunk_anchors: list[tuple[int, float, int]] = []
            chunk_end: int | None = None
            overlap_bytes = 0

            def flush() -> None:
                nonlocal chunk_start, chunk_end, overlap_bytes
                if chunk and chunk_items:
                    first = min(chunk_items, key=lambda item: item.timestamp)
                    spans.append(StreamSpan(
                        flow=flow,
                        data=bytes(chunk),
                        first_timestamp=first.timestamp,
                        first_frame=first.frame_number,
                        segment_count=len(chunk_items),
                        overlap_bytes=overlap_bytes,
                        anchors=tuple(chunk_anchors),
                    ))
                chunk.clear()
                chunk_items.clear()
                chunk_anchors.clear()
                chunk_end = None
                overlap_bytes = 0

            for sequence, item in unwrapped:
                if not item.payload:
                    continue
                if chunk_end is None:
                    chunk_start = sequence
                    chunk_end = sequence
                if sequence > chunk_end:
                    flush()
                    chunk_end = sequence
                overlap = max(0, chunk_end - sequence)
                if overlap >= len(item.payload):
                    overlap_bytes += len(item.payload)
                    continue
                if overlap:
                    overlap_bytes += overlap
                chunk_anchors.append((len(chunk), item.timestamp, item.frame_number))
                chunk.extend(item.payload[overlap:])
                chunk_items.append(item)
                chunk_end += len(item.payload) - overlap
            flush()
        return sorted(spans, key=lambda span: span.first_timestamp)


class GainCodec:
    """Codec for the observed two-byte input gain field only."""

    MIN_CENTIDB = -4800
    MAX_CENTIDB = 1200

    @classmethod
    def decode(cls, encoded: bytes) -> Decimal:
        if len(encoded) != 2:
            raise ValueError("Gain field must be exactly two bytes")
        centidb = int.from_bytes(encoded, "big") ^ GAIN_XOR_MASK
        if centidb & 0x8000:
            centidb -= 0x10000
        if not cls.MIN_CENTIDB <= centidb <= cls.MAX_CENTIDB:
            raise ValueError("Decoded gain is outside the observed GUI range")
        return Decimal(centidb) / 100


class MessageFramer:
    """Find candidate DJ-prefixed messages in reassembled stream spans."""

    @staticmethod
    def candidates(spans: Iterable[StreamSpan]) -> list[CandidateMessage]:
        found: list[CandidateMessage] = []
        for span in spans:
            data = span.data
            anchor_offsets = [anchor[0] for anchor in span.anchors]
            offset = 0
            while offset + 5 <= len(data):
                if data[offset + 2:offset + 4] != b"DJ":
                    offset += 1
                    continue
                body_length = int.from_bytes(data[offset:offset + 2], "big")
                message_length = body_length + 5
                if not 4 <= body_length <= MAX_CANDIDATE_BODY_LENGTH:
                    offset += 1
                    continue
                if offset + message_length > len(data):
                    offset += 1
                    continue
                message = data[offset:offset + message_length]
                classification = f"candidate type 0x{message[4]:02x}"
                gain_db = None
                channel = None
                observed_xor_matches = None
                if len(message) == 17 and message.startswith(GAIN_PREFIX):
                    classification = "17-byte input-gain candidate"
                    marker = message[8]
                    channel = {0x7B: "input 1 candidate", 0x7A: "input 2 candidate"}.get(
                        marker, f"unknown channel marker 0x{marker:02x}"
                    )
                    try:
                        gain_db = str(GainCodec.decode(message[10:12]))
                    except ValueError:
                        classification += " (gain field outside observed range)"
                    observed_xor_matches = _xor_bytes(message) == 0xAA
                elif len(message) == 9 and message.startswith(POLL_PREFIX):
                    classification = "recurring 9-byte poll-like candidate"

                anchor_index = max(0, bisect_right(anchor_offsets, offset) - 1)
                _, timestamp, frame_number = span.anchors[anchor_index]
                flow_name = (
                    f"{span.flow[0]}:{span.flow[1]} -> "
                    f"{span.flow[2]}:{span.flow[3]}"
                )
                found.append(CandidateMessage(
                    flow=flow_name,
                    timestamp=timestamp,
                    first_frame=frame_number,
                    raw_hex=message.hex(" "),
                    classification=classification,
                    gain_db=gain_db,
                    channel_candidate=channel,
                    observed_xor_aa_matches=observed_xor_matches,
                ))
                offset += message_length
        return found


class AnalysisEngine:
    """Coordinate passive capture inventory, stream reassembly, and reporting."""

    @staticmethod
    def analyze(
        path: Path,
        target_ip: str | None = None,
        top_count: int = 15,
    ) -> dict[str, object]:
        if target_ip:
            target_ip = str(ipaddress.IPv4Address(target_ip))
        segments, metadata = CaptureReader.read(path)
        if target_ip:
            segments = [
                segment for segment in segments
                if segment.src_ip == target_ip or segment.dst_ip == target_ip
            ]
        spans = TcpReassembler.reassemble(segments)
        candidates = MessageFramer.candidates(spans)
        payload_sizes = Counter(len(segment.payload) for segment in segments)
        flow_payloads = Counter()
        for segment in segments:
            flow_payloads[segment.flow] += len(segment.payload)

        metadata["target_ip_filter"] = target_ip
        metadata["tcp_payload_segments_in_scope"] = len(segments)
        metadata["directional_stream_spans"] = len(spans)
        metadata["stream_overlap_bytes"] = sum(span.overlap_bytes for span in spans)
        return {
            "metadata": metadata,
            "top_payload_sizes": [
                {"bytes": size, "segments": count}
                for size, count in payload_sizes.most_common(top_count)
            ],
            "top_flows_by_payload_bytes": [
                {
                    "src_ip": flow[0],
                    "src_port": flow[1],
                    "dst_ip": flow[2],
                    "dst_port": flow[3],
                    "payload_bytes": byte_count,
                }
                for flow, byte_count in flow_payloads.most_common(top_count)
            ],
            "candidate_messages": [
                asdict(candidate) for candidate in candidates
            ],
            "caveats": [
                "Offline read-only prototype; it never sends network packets.",
                "Only classic Ethernet PCAP with IPv4/TCP is parsed.",
                "Candidate framing and field meanings are hypotheses, not official protocol definitions.",
                "Gain decoding is limited to the observed 17-byte input-gain candidate format.",
            ],
        }


def _xor_bytes(data: bytes) -> int:
    result = 0
    for byte in data:
        result ^= byte
    return result


def _print_report(report: dict[str, object], max_candidates: int) -> None:
    metadata = report["metadata"]
    assert isinstance(metadata, dict)
    print("ADMARK offline prototype - observational candidates only")
    print(f"Capture: {metadata['capture']}")
    print(f"Frames: {metadata['frames_total']}; TCP frames: {metadata['tcp_frames']}")
    print(
        f"TCP payload segments: {metadata['tcp_payload_segments_in_scope']}; "
        f"reassembled spans: {metadata['directional_stream_spans']}; "
        f"overlap bytes: {metadata['stream_overlap_bytes']}"
    )
    print("\nObserved IPv4 addresses by MAC:")
    for mac, addresses in metadata["ip_by_mac"].items():
        print(f"  {mac}: {', '.join(addresses)}")
    print("\nMost common TCP payload sizes:")
    for item in report["top_payload_sizes"]:
        print(f"  {item['bytes']} bytes: {item['segments']} segment(s)")
    print("\nCandidate messages:")
    candidates = report["candidate_messages"]
    if not candidates:
        print("  None found.")
    else:
        counts = Counter(item["classification"] for item in candidates)
        for classification, count in counts.most_common():
            print(f"  {classification}: {count}")
    for item in candidates[:max_candidates]:
        detail = f"  frame~{item['first_frame']} {item['flow']} {item['classification']}"
        if item["gain_db"] is not None:
            detail += f", gain={item['gain_db']} dB, {item['channel_candidate']}"
        if item["observed_xor_aa_matches"] is not None:
            detail += f", XOR(all bytes)==0xAA: {item['observed_xor_aa_matches']}"
        print(detail)
        print(f"    {item['raw_hex']}")
    if len(candidates) > max_candidates:
        print(f"  ... {len(candidates) - max_candidates} more candidate(s); see JSON output.")
    print("\nCaveats:")
    for caveat in report["caveats"]:
        print(f"  - {caveat}")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Passively inspect an ADMARK classic Ethernet PCAP capture."
    )
    parser.add_argument("capture", type=Path, help="classic Ethernet .pcap file")
    parser.add_argument(
        "--target-ip",
        help="only include TCP traffic to or from this IPv4 address",
    )
    parser.add_argument(
        "--top",
        type=int,
        default=15,
        help="number of top payload sizes/flows to show (default: 15)",
    )
    parser.add_argument(
        "--max-candidates",
        type=int,
        default=20,
        help="maximum candidate messages to print (default: 20)",
    )
    parser.add_argument(
        "--json",
        type=Path,
        dest="json_path",
        help="also save the full report as JSON",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.top < 1 or args.max_candidates < 0:
        parser.error("--top must be positive and --max-candidates cannot be negative")
    if not args.capture.is_file():
        parser.error(f"capture does not exist: {args.capture}")
    try:
        report = AnalysisEngine.analyze(args.capture, args.target_ip, args.top)
    except (OSError, ValueError, struct.error) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    _print_report(report, args.max_candidates)
    if args.json_path:
        try:
            args.json_path.parent.mkdir(parents=True, exist_ok=True)
            args.json_path.write_text(
                json.dumps(report, indent=2) + "\n",
                encoding="utf-8",
            )
        except OSError as exc:
            print(f"error writing JSON report: {exc}", file=sys.stderr)
            return 2
        print(f"\nJSON report written to {args.json_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
