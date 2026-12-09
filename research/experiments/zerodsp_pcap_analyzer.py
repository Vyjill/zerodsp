#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = ["scapy"]
# ///
"""ADMARK PCAP ANALYZER — baseline v0.2 (passive, offline)

PURPOSE
    Analyze saved Wireshark/Scapy .pcap or .pcapng traffic between a Windows
    PC and two Admark DSPs (AD42 / AD442) on an APIPA (169.254/16) network.
    Generate a concise, shareable TEXT report plus structured JSON evidence.
    This script DOES NOT send network packets or change DSP settings.

INPUTS
    PCAP from zerodsp_probe.py v0.1 (or any Ethernet PCAP/PCAPNG); optional
    v0.1 session JSON with PC MAC and labeled action/idle time windows.

MODULES / EXTENSION POINTS
    CaptureReader       -> immutable Frame records, including TCP seq.
    NetworkInventory    -> PC/DSP candidates and per-direction traffic.
    PayloadFamilies     -> stable packet signatures, recurring polling and
                           counter/XOR relationships; never treats a changing
                           checksum or counter alone as a GUI command.
    ExperimentCorrelator -> action-window statistics vs time-normalized idle;
                            prints non-recurring candidate payloads.
    TCPReassembler      -> conservative one-direction byte-stream reconstruction
                            and gap/overlap diagnostics (no assumed framing).
    ReportBuilder       -> self-contained report.txt and analysis.json.

CURRENT EVIDENCE / HYPOTHESIS (from v0.1 JSON, NOT proof)
    PC:   02:00:00:00:00:01 / 169.254.90.203
    DSP?: b8:96:74:02:a1:58 / 169.254.247.227
    DSP?: b8:96:74:02:d0:7d / 169.254.107.75
    Frequent PC->DSP TCP:50675 payloads start "00 04 44 4a fd 00 ff";
    their last two bytes appear to satisfy byte7 XOR byte8 == 0xA2,
    and byte7 often increments. They MAY be periodic polls; we do NOT know
    whether either byte is a checksum, nor which MAC is AD42/AD442.

RUN (Windows PowerShell)
    py -m pip install scapy
    py zerodsp_pcap_analyzer.py admark_20260919_130720.pcap \
        --session admark_20260919_130720.json
    # Optional, when session JSON is unavailable:
    py zerodsp_pcap_analyzer.py capture.pcapng --pc-mac 02:00:00:00:00:01

OUTPUT
    <capture>.report.txt: concise, ready to upload to ChatGPT.
    <capture>.analysis.json: bounded machine-readable evidence for later versions.

LIMITATIONS / NEXT STEP
    TCP packets do NOT necessarily equal application protocol messages. Raw
    packet-family results are heuristics; TCP stream excerpts and gaps are
    reported separately. A GUI action may trigger settings synchronization on
    BOTH devices, so traffic volume alone cannot identify AD42 vs AD442.
    Next: infer message framing and correlate identified command frames with
    repeatable gain values and isolated device selections.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import ipaddress
import json
from pathlib import Path
import statistics
import sys
from typing import Any, Iterable

try:
    from scapy.all import ARP, Ether, IP, IPv6, TCP, UDP, PcapReader
except ImportError as exc:
    raise SystemExit("Missing Scapy. Install with: py -m pip install scapy") from exc

APIPA = ipaddress.ip_network("169.254.0.0/16")
REPORT_VERSION = "0.2"
MAX_HEX_BYTES = 80
MAX_STREAM_BYTES_PER_DIRECTION = 4 * 1024 * 1024


def mac_norm(value: str | None) -> str:
    return (value or "").strip().lower().replace("-", ":")


def is_unicast(mac: str) -> bool:
    try:
        return (int(mac.split(":")[0], 16) & 1) == 0 and mac != "00:00:00:00:00:00"
    except (ValueError, IndexError):
        return False


def is_apipa(ip: str) -> bool:
    try:
        return ipaddress.ip_address(ip) in APIPA
    except ValueError:
        return False


def iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="milliseconds")


def hx(data: bytes, limit: int = MAX_HEX_BYTES) -> str:
    shown = data[:limit].hex(" ")
    return shown + (f" ... (+{len(data)-limit} bytes)" if len(data) > limit else "")


@dataclass(frozen=True)
class Frame:
    number: int
    timestamp: float
    src_mac: str
    dst_mac: str
    src_ip: str
    dst_ip: str
    transport: str
    sport: int
    dport: int
    payload: bytes
    tcp_seq: int | None
    frame_bytes: int


class CaptureReader:
    """Read PCAP/PCAPNG, retaining original packet boundaries and timestamps."""

    @staticmethod
    def read(path: Path) -> list[Frame]:
        frames: list[Frame] = []
        with PcapReader(str(path)) as pcap:
            for n, pkt in enumerate(pcap, 1):
                # Ethernet capture is required to identify devices by MAC.
                if Ether not in pkt:
                    continue
                eth = pkt[Ether]
                sip = dip = ""
                sport = dport = 0
                payload = b""
                seq = None
                transport = "ETHER"
                if ARP in pkt:
                    arp = pkt[ARP]
                    sip, dip = str(arp.psrc), str(arp.pdst)
                    transport = "ARP"
                elif IP in pkt or IPv6 in pkt:
                    layer = pkt[IP] if IP in pkt else pkt[IPv6]
                    sip, dip = str(layer.src), str(layer.dst)
                    transport = "IP"
                    if TCP in pkt:
                        tcp = pkt[TCP]
                        transport = "TCP"
                        sport, dport = int(tcp.sport), int(tcp.dport)
                        seq = int(tcp.seq)
                        payload = bytes(tcp.payload)
                    elif UDP in pkt:
                        udp = pkt[UDP]
                        transport = "UDP"
                        sport, dport = int(udp.sport), int(udp.dport)
                        payload = bytes(udp.payload)
                frames.append(Frame(
                    n, float(pkt.time), mac_norm(str(eth.src)),
                    mac_norm(str(eth.dst)), sip, dip, transport,
                    sport, dport, payload, seq, len(pkt),
                ))
        return frames


@dataclass(frozen=True)
class Window:
    name: str
    start: float
    end: float

    @property
    def seconds(self) -> float:
        return max(0.001, self.end - self.start)


class SessionMetadata:
    """Support v0.1 experiment_windows and future session JSON formats."""

    @staticmethod
    def read(path: Path | None) -> tuple[str, list[Window], str]:
        if not path:
            return "", [], "No session JSON: experiment correlation unavailable."
        content = json.loads(path.read_text(encoding="utf-8-sig"))
        pc_mac = mac_norm(content.get("pc_mac", ""))
        raw = content.get("experiment_windows") or content.get("experiments") or []
        windows: list[Window] = []
        for item in raw:
            name = str(item.get("step", item.get("name", "unnamed")))
            start = item.get("start_unix_s", item.get("start"))
            end = item.get("end_unix_s", item.get("end"))
            if start is None or end is None or float(end) <= float(start):
                continue
            windows.append(Window(name, float(start), float(end)))
        windows.sort(key=lambda w: w.start)
        note = f"Loaded {len(windows)} labeled windows from {path.name}."
        return pc_mac, windows, note


class NetworkInventory:
    """Infer PC only when not explicitly known; DO NOT infer DSP model by traffic volume."""

    def __init__(self, frames: list[Frame], pc_mac: str):
        self.frames = frames
        self.ips: dict[str, Counter[str]] = defaultdict(Counter)
        self.tx: Counter[str] = Counter()
        self.rx: Counter[str] = Counter()
        peers: dict[str, set[str]] = defaultdict(set)
        outbound_ports: dict[str, Counter[int]] = defaultdict(Counter)
        for f in frames:
            self.tx[f.src_mac] += 1
            self.rx[f.dst_mac] += 1
            if f.src_ip and f.src_ip not in ("0.0.0.0", "::"):
                self.ips[f.src_mac][f.src_ip] += 1
            if f.dst_ip and f.dst_ip not in ("255.255.255.255", "0.0.0.0", "::") and is_unicast(f.dst_mac):
                self.ips[f.dst_mac][f.dst_ip] += 1
            if f.payload and is_unicast(f.dst_mac) and is_unicast(f.src_mac):
                peers[f.src_mac].add(f.dst_mac)
                if f.transport == "TCP":
                    outbound_ports[f.src_mac][f.sport] += 1
        self.pc_mac = mac_norm(pc_mac)
        self.pc_note = "Provided by session JSON or --pc-mac."
        if not self.pc_mac:
            candidates = sorted(
                (m for m in self.tx if is_unicast(m)),
                key=lambda m: (len(peers[m]), sum(p >= 49152 for p in outbound_ports[m]), self.tx[m]),
                reverse=True,
            )
            if candidates:
                self.pc_mac = candidates[0]
                self.pc_note = "HEURISTIC (most peers/ephemeral sources); verify manually."
            else:
                self.pc_note = "Unknown; PC->DSP direction cannot be trusted."
        self.device_macs = sorted(
            (m for m in set(self.tx) | set(self.rx)
             if m != self.pc_mac and is_unicast(m) and
             (self.tx[m] + self.rx[m] >= 3)),
            key=lambda m: -(self.tx[m] + self.rx[m]),
        )

    def device(self, f: Frame) -> tuple[str, str] | None:
        if f.src_mac == self.pc_mac and f.dst_mac in self.device_macs:
            return f.dst_mac, "PC->DSP"
        if f.dst_mac == self.pc_mac and f.src_mac in self.device_macs:
            return f.src_mac, "DSP->PC"
        return None

    def export(self) -> dict[str, Any]:
        return {
            "pc_mac": self.pc_mac, "pc_mac_basis": self.pc_note,
            "pc_ips": self.ips.get(self.pc_mac, Counter()).most_common(),
            "devices": [{
                "mac": m, "observed_ips": self.ips.get(m, Counter()).most_common(),
                "tx_frames": self.tx[m], "rx_frames": self.rx[m],
            } for m in self.device_macs],
            "model_assignment": "Unknown: no model-identification response decoded.",
        }


@dataclass(frozen=True)
class FamilyKey:
    device_mac: str
    direction: str
    transport: str
    device_port: int
    payload_length: int
    prefix_hex: str

    def description(self) -> str:
        return (f"{self.direction} {self.transport}:{self.device_port} "
                f"len={self.payload_length} prefix={self.prefix_hex}")


class PayloadFamilies:
    """Group packet payloads by direction, device port, length and first 5 bytes."""

    def __init__(self, frames: list[Frame], inventory: NetworkInventory, windows: list[Window]):
        self.frames = frames
        self.inventory = inventory
        self.windows = windows
        self.members: dict[FamilyKey, list[int]] = defaultdict(list)
        self.frame_family: dict[int, FamilyKey] = {}
        self.retransmissions = 0
        seen_seq: set[tuple[str, str, str, int, int, int, bytes]] = set()
        for idx, f in enumerate(frames):
            link = inventory.device(f)
            if not link or not f.payload or f.transport not in ("TCP", "UDP"):
                continue
            if f.transport == "TCP" and f.tcp_seq is not None:
                k = (f.src_ip, f.dst_ip, f.transport, f.sport, f.dport,
                     f.tcp_seq, f.payload)
                if k in seen_seq:
                    self.retransmissions += 1
                    continue
                seen_seq.add(k)
            device, direction = link
            device_port = f.dport if direction == "PC->DSP" else f.sport
            prefix = f.payload[:5].hex(" ")
            key = FamilyKey(device, direction, f.transport,
                            device_port, len(f.payload), prefix)
            self.members[key].append(idx)
            self.frame_family[idx] = key
        self.baseline = next((w for w in windows if "baseline" in w.name.lower()
                              or "idle" in w.name.lower()), None)
        self.stats = {key: self._describe(key, indexes)
                      for key, indexes in self.members.items()}

    def _describe(self, key: FamilyKey, indexes: list[int]) -> dict[str, Any]:
        events = [self.frames[i] for i in indexes]
        payloads = [f.payload for f in events]
        n = len(events)
        counts = [sum(w.start <= f.timestamp <= w.end for f in events)
                  for w in self.windows]
        baseline_count = (sum(self.baseline.start <= f.timestamp <= self.baseline.end
                              for f in events) if self.baseline else None)
        baseline_rate = ((baseline_count / self.baseline.seconds)
                         if self.baseline else None)
        p_len = key.payload_length
        variable = [i for i in range(p_len) if len({p[i] for p in payloads}) > 1]
        xor_data: dict[str, Any] | None = None
        # A changing last two bytes with fixed XOR is a relationship, NOT
        # evidence by itself of any specific checksum algorithm.
        if p_len == 9 and n >= 8:
            head, head_count = Counter(p[:7] for p in payloads).most_common(1)[0]
            xval, xcount = Counter(p[7] ^ p[8] for p in payloads).most_common(1)[0]
            ordered = sorted(events, key=lambda f: (f.timestamp, f.number))
            transitions = [((b.payload[7] - a.payload[7]) & 255)
                           for a, b in zip(ordered, ordered[1:])]
            ratio = transitions.count(1) / len(transitions) if transitions else 0.0
            if head_count / n >= 0.95 and xcount / n >= 0.95:
                xor_data = {
                    "first_7_bytes": head.hex(" "),
                    "xor_constant": f"0x{xval:02x}",
                    "xor_support": [xcount, n],
                    "plus_one_counter_transition_fraction": round(ratio, 3),
                    "counter_candidate_byte_offset": 7,
                    "xor_related_byte_offset": 8,
                }
        if n >= 2:
            periods = [b.timestamp - a.timestamp for a, b in zip(events, events[1:])]
            median_gap = statistics.median(periods)
        else:
            median_gap = None
        span = (events[-1].timestamp - events[0].timestamp) if n > 1 else 0.0
        capture_duration = max(0.001, self.frames[-1].timestamp - self.frames[0].timestamp)
        repeats_across_windows = sum(c > 0 for c in counts)
        # Only mark a family as recurring if evidence supports persistence
        # across the idle/action windows. No labels -> cautious fallback.
        if self.baseline is not None:
            recurring = bool(
                baseline_count is not None and baseline_count >= 5 and
                baseline_rate is not None and baseline_rate >= 0.7 and
                (not self.windows or repeats_across_windows >= min(2, len(self.windows)))
            )
        else:
            recurring = bool(n >= 30 and span >= capture_duration * 0.35 and
                             median_gap is not None and median_gap < 1.5)
        return {
            "count": n, "unique_payloads": len(set(payloads)),
            "baseline_count": baseline_count, "baseline_rate_per_s":
                round(baseline_rate, 4) if baseline_rate is not None else None,
            "window_counts": counts, "recurring_candidate": recurring,
            "variable_byte_offsets": variable[:80],
            "median_interarrival_s": round(median_gap, 4) if median_gap is not None else None,
            "counter_xor_candidate": xor_data,
            "first_hex": hx(payloads[0], 48),
            "first_timestamp": events[0].timestamp,
        }

    def recurring(self) -> list[tuple[FamilyKey, dict[str, Any]]]:
        return sorted(((k, s) for k, s in self.stats.items()
                       if s["recurring_candidate"]),
                      key=lambda x: -x[1]["count"])

    def candidate_families(self, window: Window, device: str,
                           direction: str = "PC->DSP") -> list[dict[str, Any]]:
        ranked: list[dict[str, Any]] = []
        for key, indexes in self.members.items():
            if key.device_mac != device or key.direction != direction:
                continue
            stat = self.stats[key]
            if stat["recurring_candidate"]:
                continue
            actual = [self.frames[i] for i in indexes
                      if window.start <= self.frames[i].timestamp <= window.end]
            if not actual:
                continue
            baseline_rate = stat["baseline_rate_per_s"]
            expected = baseline_rate * window.seconds if baseline_rate is not None else None
            excess = len(actual) - expected if expected is not None else None
            # Prioritize packets absent in baseline but do not claim causality.
            novelty = 2.0 if self.baseline and stat["baseline_count"] == 0 else 0.0
            score = (novelty + len(actual) / ((expected or 0.0) + 1.0))
            if expected is not None and excess <= 0:
                score *= 0.25
            # Sample different payloads, rather than a sequence of near-identical
            # TCP segments. Preserve time offsets so a human can cross-check GUI.
            seen: set[bytes] = set()
            sample = []
            for f in actual:
                if f.payload in seen:
                    continue
                seen.add(f.payload)
                sample.append({"t_after_step_s": round(f.timestamp - window.start, 3),
                               "frame_number": f.number,
                               "hex": hx(f.payload), "length": len(f.payload)})
                if len(sample) == 3:
                    break
            ranked.append({
                "device_mac": device, "signature": key.description(),
                "count_in_step": len(actual), "baseline_count": stat["baseline_count"],
                "baseline_expected_for_step": round(expected, 2) if expected is not None else None,
                "score": round(score, 4), "examples": sample,
                "variable_byte_offsets_familywide": stat["variable_byte_offsets"],
            })
        ranked.sort(key=lambda c: (-c["score"], -c["count_in_step"], c["signature"]))
        return ranked

    def export_summary(self, limit: int = 30) -> dict[str, Any]:
        main = sorted(self.stats.items(), key=lambda x: -x[1]["count"])
        result = []
        for key, stat in main[:limit]:
            result.append({"device_mac": key.device_mac,
                           "signature": key.description(), **stat})
        return {"families_total": len(self.stats),
                "tcp_retransmission_segments_skipped": self.retransmissions,
                "most_frequent_families": result}


class TCPReassembler:
    """Conservative direction-specific TCP reconstruction: no guessed messages.

    Can trim exact overlapping retransmitted bytes and count sequence gaps.
    Connection reuse / sequence wrap within a capture are not fully supported.
    The reconstructed bytes are for inspecting stream framing, not for declaring
    that original TCP segment boundaries are application message boundaries.
    """

    @staticmethod
    def summarize(frames: list[Frame], inventory: NetworkInventory,
                  max_bytes: int = MAX_STREAM_BYTES_PER_DIRECTION) -> list[dict[str, Any]]:
        groups: dict[tuple[str, str, int, int, str], list[Frame]] = defaultdict(list)
        for f in frames:
            link = inventory.device(f)
            if not link or f.transport != "TCP" or not f.payload or f.tcp_seq is None:
                continue
            dev, direction = link
            k = (f.src_ip, f.dst_ip, f.sport, f.dport, direction)
            groups[k].append(f)
        out = []
        for key, group in groups.items():
            group.sort(key=lambda f: (f.tcp_seq, f.number))
            chunks: list[bytes] = []
            contiguous_runs: list[list[bytes]] = [[]]
            next_seq: int | None = None
            gap_bytes = overlaps = 0
            total_bytes = 0
            first_payload_time = min(f.timestamp for f in group)
            for f in group:
                if total_bytes >= max_bytes:
                    break
                seq = f.tcp_seq
                assert seq is not None
                end = seq + len(f.payload)
                if next_seq is None:
                    next_seq = seq
                if end <= next_seq:
                    overlaps += 1
                    continue
                if seq > next_seq:
                    gap_bytes += seq - next_seq
                    # Keep disjoint runs separate so a marker cannot be
                    # detected across a missing section of TCP data.
                    contiguous_runs.append([])
                    next_seq = seq
                start = max(0, next_seq - seq)
                added = f.payload[start:start + max_bytes - total_bytes]
                if start:
                    overlaps += 1
                chunks.append(added)
                contiguous_runs[-1].append(added)
                total_bytes += len(added)
                next_seq = end
            data = b"".join(chunks)
            runs = [b"".join(items) for items in contiguous_runs if items]
            first_run = runs[0] if runs else b""
            marker = bytes.fromhex("00 04 44 4a fd")
            out.append({
                "src_ip": key[0], "dst_ip": key[1], "src_port": key[2],
                "dst_port": key[3], "direction": key[4],
                "segments": len(group), "reassembled_bytes": len(data),
                "sequence_gap_bytes": gap_bytes, "overlapping_segments": overlaps,
                "stream_truncated_at_bytes": max_bytes if total_bytes >= max_bytes else None,
                "first_payload_utc": iso(first_payload_time),
                "first_64_bytes_hex": hx(first_run[:64], 64),
                "contiguous_runs": len(runs),
                "candidate_marker_0004444afd_count": sum(run.count(marker) for run in runs),
                "first_128_bytes_printable": "".join(chr(c) if 32 <= c <= 126 else "."
                                                       for c in first_run[:128]),
            })
        return sorted(out, key=lambda item: -item["reassembled_bytes"])


class ReportBuilder:
    """Write a bounded, human-readable report and machine-readable sidecar."""

    @staticmethod
    def build(frames: list[Frame], inventory: NetworkInventory,
              families: PayloadFamilies, streams: list[dict[str, Any]],
              windows: list[Window], session_note: str, pcap: Path,
              top: int) -> tuple[str, dict[str, Any]]:
        start = frames[0].timestamp
        end = frames[-1].timestamp
        lines: list[str] = [
            f"ADMARK PCAP ANALYSIS v{REPORT_VERSION}",
            f"Capture: {pcap.name} | {len(frames)} Ethernet frames | "
            f"{max(0, end-start):.1f} s | UTC {iso(start)} to {iso(end)}",
            f"Session: {session_note}",
            "IMPORTANT: Candidate fields/polls/GUI-command correlations are hypotheses, not decoded commands.",
            "",
            "[1] NETWORK / DEVICE INVENTORY",
            f"PC: {inventory.pc_mac or 'UNKNOWN'} | IP(s): "
            f"{', '.join(inventory.ips.get(inventory.pc_mac, {})) or 'unknown'} "
            f"| basis: {inventory.pc_note}",
        ]
        if windows and not any(w.start <= end and w.end >= start for w in windows):
            lines.append("WARNING: No labeled experiment window overlaps capture timestamps. "
                         "Check --session matches this PCAP.")
        if not inventory.device_macs:
            lines.append("No distinct unicast device MAC found. Check --pc-mac and Ethernet capture format.")
        for i, m in enumerate(inventory.device_macs, 1):
            iplist = ", ".join(inventory.ips.get(m, {})) or "unknown"
            counters = Counter((d, f.transport, f.dport if d == "PC->DSP" else f.sport)
                               for f in frames if (link := inventory.device(f))
                               and link[0] == m and (d := link[1]) and f.payload)
            detail = ", ".join(f"{d} {proto}:{port}={n}"
                               for (d, proto, port), n in counters.most_common(4))
            lines.append(f"Device {i}: {m} | IP(s) {iplist} | model UNCONFIRMED "
                         f"| frames tx/rx {inventory.tx[m]}/{inventory.rx[m]}")
            lines.append(f"  Application payload traffic: {detail or 'none'}")
        lines += ["", "[2] RECURRING TRAFFIC / COUNTER-XOR HYPOTHESIS"]
        rec = families.recurring()
        if not rec:
            lines.append("No recurring family confidently identified (requires idle window or sustained traffic).")
        for key, stat in rec[:max(4, top)]:
            info = stat["counter_xor_candidate"]
            lines.append(f"{key.device_mac} | {key.description()} | "
                         f"n={stat['count']} | idle={stat['baseline_count']} "
                         f"| idle_rate/s={stat['baseline_rate_per_s']} "
                         f"| median_gap/s={stat['median_interarrival_s']}")
            lines.append(f"  example: {stat['first_hex']}")
            if info:
                lines.append(f"  9-byte relationship: header={info['first_7_bytes']} "
                             f"| byte[7] XOR byte[8]={info['xor_constant']} "
                             f"({info['xor_support'][0]}/{info['xor_support'][1]}); "
                             f"byte[7] +1 transition fraction="
                             f"{info['plus_one_counter_transition_fraction']}")
        # Also show XOR family if too few idle packets to meet recurring threshold.
        hinted = [(k, s) for k, s in families.stats.items()
                  if s["counter_xor_candidate"] and not s["recurring_candidate"]]
        for key, stat in sorted(hinted, key=lambda x: -x[1]["count"])[:2]:
            x = stat["counter_xor_candidate"]
            lines.append(f"NOT CLASSIFIED RECURRING: {key.device_mac} | "
                         f"{key.description()} | n={stat['count']} "
                         f"| byte[7] XOR byte[8]={x['xor_constant']} "
                         f"({x['xor_support'][0]}/{x['xor_support'][1]})")
        lines += ["", "[3] ACTION-WINDOW CANDIDATES (PC->DSP; recurring families excluded)"]
        if not windows:
            lines.append("No action timestamps: supply --session <v0.1 JSON> to correlate GUI modifications.")
        elif not families.baseline:
            lines.append("No IDLE baseline found: candidates cannot be checked against normal traffic.")
        action_evidence = []
        for w in windows:
            if w is families.baseline:
                continue
            lines.append(f"ACTION: {w.name} | start={iso(w.start)} | duration={w.seconds:.2f}s")
            per_device: dict[str, list[dict[str, Any]]] = {}
            for m in inventory.device_macs:
                selected = families.candidate_families(w, m)[:top]
                responses = families.candidate_families(w, m, "DSP->PC")[:1]
                per_device[m] = {"requests": selected, "responses": responses}
                lines.append(f"  {m}: {len(selected)} PC->DSP candidate families"
                             + (" (none observed)" if not selected else ""))
                for c in selected:
                    ex = c["examples"][0]
                    lines.append(f"    count={c['count_in_step']} idle={c['baseline_count']} "
                                 f"expected_idle={c['baseline_expected_for_step']} "
                                 f"| {c['signature']}")
                    lines.append(f"      t+{ex['t_after_step_s']}s frame#{ex['frame_number']}: {ex['hex']}")
                    if len(c["examples"]) >= 2:
                        nxt = c["examples"][1]
                        lines.append(f"      t+{nxt['t_after_step_s']}s frame#{nxt['frame_number']}: {nxt['hex']}")
                if responses:
                    reply = responses[0]
                    ex = reply["examples"][0]
                    lines.append(f"    DSP->PC candidate: count={reply['count_in_step']} "
                                 f"idle={reply['baseline_count']} | {reply['signature']}")
                    lines.append(f"      t+{ex['t_after_step_s']}s frame#{ex['frame_number']}: {ex['hex']}")
            action_evidence.append({"name": w.name, "start": w.start,
                                    "end": w.end, "duration_seconds": w.seconds,
                                    "candidates_by_device": per_device})
        # An action-associated family seen at several different gain values
        # is more informative than an unrelated one-off burst; show its raw
        # representatives without asserting which byte encodes gain.
        common: list[tuple[FamilyKey, dict[str, Any]]] = []
        action_indices = [i for i, w in enumerate(windows) if w is not families.baseline]
        for key, stat in families.stats.items():
            if key.direction != "PC->DSP" or stat["recurring_candidate"]:
                continue
            matching = sum(stat["window_counts"][i] > 0 for i in action_indices)
            if matching >= 2 and (stat["baseline_count"] in (0, None)):
                common.append((key, stat))
        common.sort(key=lambda item: (-sum(item[1]["window_counts"]),
                                      -item[1]["count"]))
        lines += ["", "[4] CROSS-STEP FAMILIES (absent during idle; repeated in GUI-action windows)"]
        if not common:
            lines.append("None confidently identified at packet-family level.")
        for key, stat in common[:max(3, top)]:
            affected = ", ".join(f"{windows[i].name}={stat['window_counts'][i]}"
                                  for i in action_indices if stat["window_counts"][i])
            lines.append(f"{key.device_mac} {key.description()} | "
                         f"variable offsets across family={stat['variable_byte_offsets']}")
            lines.append(f"  step counts: {affected}")
            for i in action_indices:
                sample_idx = next((idx for idx in families.members[key]
                                   if windows[i].start <= frames[idx].timestamp <= windows[i].end),
                                  None)
                if sample_idx is not None:
                    f = frames[sample_idx]
                    lines.append(f"  {windows[i].name}: t+{f.timestamp - windows[i].start:.3f}s "
                                 f"frame#{f.number} {hx(f.payload)}")
        lines += ["", "[5] TCP STREAMS (directional; original TCP segments are NOT messages)"]
        if not streams:
            lines.append("No TCP payload streams found.")
        for item in streams[:max(4, top)]:
            lines.append(f"{item['direction']} {item['src_ip']}:{item['src_port']} -> "
                         f"{item['dst_ip']}:{item['dst_port']} | "
                         f"{item['reassembled_bytes']} bytes / {item['segments']} segments "
                         f"| seq_gaps={item['sequence_gap_bytes']} "
                         f"| overlaps={item['overlapping_segments']} "
                         f"| 00 04 44 4a fd occurrences={item['candidate_marker_0004444afd_count']}")
            lines.append(f"  stream starts: {item['first_64_bytes_hex']}")
        lines += ["", "[6] INTERPRETATION / NEXT INPUT", 
                  "- Both device model labels remain UNKNOWN until model-specific traffic or independent identification is found.",
                  "- A recurring 9-byte family and XOR relation may be status polling, sequence tagging, or something else.",
                  "- Compare action candidates with idle; an action window includes normal GUI synchronization.",
                  "- Upload THIS .report.txt (and optionally .analysis.json) for protocol decoding; retain the PCAP locally.",
                  "- No commands were sent to either DSP by this script."]
        summary = {
            "version": REPORT_VERSION, "pcap_name": pcap.name,
            "capture_start_utc": iso(start), "capture_end_utc": iso(end),
            "ethernet_frames": len(frames),
            "session_note": session_note,
            "network": inventory.export(), "windows": [asdict(w) for w in windows],
            "payload_families": families.export_summary(),
            "actions": action_evidence,
            "tcp_streams": streams[:max(4, top)],
            "limitations": ["Passive, offline only.",
                            "TCP segment boundaries are not application message boundaries.",
                            "Reported counter/XOR relationship does not establish checksum semantics.",
                            "GUI actions can generate unrelated synchronization traffic on both devices.",
                            "Model assignments are unconfirmed."],
        }
        return "\n".join(lines) + "\n", summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Offline Admark DSP PCAP analyzer; produces uploadable TXT + JSON reports.")
    parser.add_argument("pcap", type=Path, help="Wireshark/Scapy .pcap or .pcapng")
    parser.add_argument("--session", type=Path,
                        help="Optional JSON generated by zerodsp_probe.py v0.1 (action timestamps + PC MAC)")
    parser.add_argument("--pc-mac", type=str, default="",
                        help="Override auto-identified PC MAC (recommended if no session JSON)")
    parser.add_argument("--out-dir", type=Path, default=None,
                        help="Output directory (default: same as PCAP)")
    parser.add_argument("--top", type=int, default=3,
                        help="Max candidate families per device per action (default: 3)")
    args = parser.parse_args(argv)
    if not args.pcap.is_file():
        parser.error(f"PCAP not found: {args.pcap}")
    if args.session and not args.session.is_file():
        parser.error(f"Session JSON not found: {args.session}")
    if args.top < 1 or args.top > 30:
        parser.error("--top must be between 1 and 30")
    try:
        session_mac, windows, note = SessionMetadata.read(args.session)
        pc_mac = mac_norm(args.pc_mac) or session_mac
        print(f"Reading {args.pcap} ...", flush=True)
        frames = CaptureReader.read(args.pcap)
        if not frames:
            raise ValueError("No Ethernet frames found. Supply an Ethernet capture.")
        print(f"Loaded {len(frames):,} Ethernet frames; analyzing payloads ...", flush=True)
        inventory = NetworkInventory(frames, pc_mac)
        families = PayloadFamilies(frames, inventory, windows)
        streams = TCPReassembler.summarize(frames, inventory)
        report, evidence = ReportBuilder.build(
            frames, inventory, families, streams, windows, note, args.pcap, args.top)
        out_dir = args.out_dir or args.pcap.parent
        out_dir.mkdir(parents=True, exist_ok=True)
        txt_path = out_dir / (args.pcap.stem + ".report.txt")
        json_path = out_dir / (args.pcap.stem + ".analysis.json")
        txt_path.write_text(report, encoding="utf-8")
        json_path.write_text(json.dumps(evidence, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"Report:   {txt_path}")
        print(f"Evidence: {json_path}")
        print(f"PC: {inventory.pc_mac or 'UNKNOWN'}; other unicast devices: "
              f"{', '.join(inventory.device_macs) or 'none'}")
        print("Upload the .report.txt here; keep the PCAP for further investigation.")
        return 0
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
