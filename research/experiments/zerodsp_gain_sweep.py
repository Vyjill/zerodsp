#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = ["scapy"]
# ///
"""ADMARK GAIN SWEEP — experiment collector v0.3 (companion to zerodsp_probe.py)

PURPOSE
    Collect reproducible Ethernet evidence for decoding the INPUT gain setting
    of one AD42 or AD442. Captures an idle baseline and labeled, numeric gain
    changes on Input 1 (optionally Input 2). Saves a complete PCAP, experiment
    timestamps, and a concise human-readable report for sharing with ChatGPT.

REQUIRES
    Place THIS file beside the original zerodsp_probe.py (v0.1); both use Scapy.
    Windows: Npcap installed; py -m pip install scapy

RUN
    py zerodsp_gain_sweep.py --iface "Ethernet" --model AD42
    py zerodsp_gain_sweep.py --iface "Ethernet" --model AD442 --skip-input2
    py zerodsp_gain_sweep.py --iface "Ethernet" --model AD42 --target-ip 169.254.x.y
    py zerodsp_gain_sweep.py --analyze admark_gain_YYYYMMDD_HHMMSS.pcap \
       --session admark_gain_YYYYMMDD_HHMMSS.session.json

HOW IT WORKS
    1. User selects the device in the OEM GUI and sets Input 1 to -10 dB BEFORE
       starting. The script never controls the GUI or sends DSP commands.
    2. Capture ALL Ethernet traffic continuously while collecting a quiet idle
       baseline and individually timestamped GUI actions.
    3. Rebuild PC->DSP TCP byte streams (ordered by TCP sequence number), ignore
       retransmissions, and extract candidate protocol frames using the observed
       [2-byte BE length][44 4a][1-byte type][N payload bytes] structure.
    4. Exclude the frequent 9-byte 'fd' polling family from gain candidates;
       report ALL unusual requests, especially 17-byte 'ed' requests, with
       complete hex, alleged value bytes [10:12], device IP, and action label.
    5. Cross-tabulate same gain across repetitions/channels/devices, without
       claiming that any unverified two-byte field actually encodes gain.

OUTPUT / NEXT-SESSION BASELINE
    *.pcap           Raw capture (retain locally).
    *.session.json   Full action windows, device inventory, extracted frames.
    *.report.txt     Short report to upload for the next decoding iteration.

LIMITATIONS
    The GUI action is bracketed by TWO Enter presses; it is not externally
    instrumented. Any unrelated GUI actions inside a window can contaminate
    correlations. Model identity and 'gain bytes' are hypotheses. TCP stream
    reconstruction detects gaps; no automatic device control or replay.
"""

from __future__ import annotations

import argparse
from bisect import bisect_right
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import time
from typing import Any

# Reuse the baseline capture/inventory and Scapy imports rather than duplicate them.
try:
    from zerodsp_probe import (CaptureSession, PcapReader, Ether, IP, IPv6, TCP,
                              conf, get_if_addr, get_if_hwaddr, normalize_mac,
                              apipa, print_inventory, show_interfaces)
except ImportError as exc:
    raise SystemExit("Place zerodsp_gain_sweep.py beside zerodsp_probe.py and install Scapy: "
                     "py -m pip install scapy") from exc

DSP_TCP_PORT = 50675  # Observed on BOTH devices, not claimed to be universal.
MAX_MESSAGE = 8192
DEFAULT_INPUT1 = [-11, -12, -13, -14, -15, -10, -11, -10, 0, -10]
DEFAULT_INPUT2 = [-11, -12, -10, -11, -10]


@dataclass(frozen=True)
class Segment:
    timestamp: float
    number: int
    seq: int
    data: bytes


@dataclass(frozen=True)
class ProtocolMessage:
    timestamp: float
    frame_number: int
    dst_ip: str
    dst_mac: str
    src_port: int
    opcode: str
    raw: bytes

    @property
    def is_poll(self) -> bool:
        return self.raw.startswith(bytes.fromhex("00 04 44 4a fd 00 ff")) and len(self.raw) == 9

    @property
    def is_gain_candidate(self) -> bool:
        return len(self.raw) == 17 and self.raw[:5] == bytes.fromhex("00 0c 44 4a ed")

    def as_dict(self) -> dict[str, Any]:
        return {"timestamp": round(self.timestamp, 6),
                "frame_number": self.frame_number,
                "dst_ip": self.dst_ip, "dst_mac": self.dst_mac,
                "src_port": self.src_port, "opcode": self.opcode,
                "length": len(self.raw), "hex": self.raw.hex(" "),
                "is_poll": self.is_poll,
                "is_17byte_ed_candidate": self.is_gain_candidate,
                "value_bytes_10_11": self.raw[10:12].hex(" ") if self.is_gain_candidate else None,
                "fixed_prefix_0_9": self.raw[:10].hex(" ") if self.is_gain_candidate else None,
                "trailer_15_16": self.raw[15:17].hex(" ") if self.is_gain_candidate else None}


def parse_stream_chunk(data: bytes, anchors: list[tuple[int, float, int]],
                       dst_ip: str, dst_mac: str, src_port: int) -> list[ProtocolMessage]:
    """Parse a contiguous TCP byte span; timestamp each message by its first byte."""
    if not anchors:
        return []
    starts = [a[0] for a in anchors]
    found: list[ProtocolMessage] = []
    offset = 0
    while offset + 5 <= len(data):
        if data[offset + 2:offset + 4] != b"DJ":
            offset += 1
            continue
        body_length = int.from_bytes(data[offset:offset + 2], "big")
        frame_length = body_length + 5
        if not (4 <= body_length <= MAX_MESSAGE) or offset + frame_length > len(data):
            offset += 1
            continue
        # Require a known header but keep ALL opcodes, including those not yet decoded.
        message = data[offset:offset + frame_length]
        anchor = anchors[max(0, bisect_right(starts, offset) - 1)]
        found.append(ProtocolMessage(anchor[1], anchor[2], dst_ip,
                                     dst_mac, src_port,
                                     f"0x{message[4]:02x}", message))
        offset += frame_length
    return found


def reassemble_and_parse(segments: list[Segment], dst_ip: str,
                         dst_mac: str, src_port: int) -> tuple[list[ProtocolMessage], dict[str, int]]:
    """Sort by sequence, remove overlapping retransmissions, split at gaps."""
    stats = {"tcp_segments": len(segments), "overlap_bytes": 0,
             "tcp_gap_events": 0, "parsed_messages": 0}
    if not segments:
        return [], stats
    output: list[ProtocolMessage] = []
    chunk = bytearray()
    anchors: list[tuple[int, float, int]] = []
    next_seq: int | None = None

    def flush() -> None:
        if chunk:
            output.extend(parse_stream_chunk(bytes(chunk), anchors, dst_ip, dst_mac, src_port))

    for item in sorted(segments, key=lambda x: (x.seq, x.timestamp)):
        if next_seq is None:
            next_seq = item.seq
        if item.seq > next_seq:
            stats["tcp_gap_events"] += 1
            flush()
            chunk.clear()
            anchors.clear()
            next_seq = item.seq
        overlap = max(0, next_seq - item.seq)
        stats["overlap_bytes"] += min(overlap, len(item.data))
        if overlap >= len(item.data):
            continue
        anchors.append((len(chunk), item.timestamp, item.number))
        new_bytes = item.data[overlap:]
        chunk.extend(new_bytes)
        next_seq += len(new_bytes)
    flush()
    stats["parsed_messages"] = len(output)
    # TCP sequence order is the wire order within a connection; sort globally
    # later to correlate extracted messages with experiment clock windows.
    return output, stats


def extract_requests(pcap: Path, pc_mac: str) -> tuple[list[ProtocolMessage], dict[str, Any]]:
    """Reconstruct PC->DSP TCP connections, preserving timestamps and destinations."""
    flows: dict[tuple[str, int, str, int, str], list[Segment]] = defaultdict(list)
    frames = 0
    payload_frames = 0
    for packet in PcapReader(str(pcap)):
        frames += 1
        if Ether not in packet or IP not in packet or TCP not in packet:
            continue
        if normalize_mac(str(packet[Ether].src)) != pc_mac:
            continue
        tcp = packet[TCP]
        if int(tcp.dport) != DSP_TCP_PORT:
            continue
        data = bytes(tcp.payload)
        if not data:
            continue
        payload_frames += 1
        ip = packet[IP]
        identity = (str(ip.src), int(tcp.sport), str(ip.dst), int(tcp.dport),
                    normalize_mac(str(packet[Ether].dst)))
        flows[identity].append(Segment(float(packet.time), frames, int(tcp.seq), data))
        if frames % 100_000 == 0:
            print(f"  Read {frames:,} frames...", flush=True)

    messages: list[ProtocolMessage] = []
    stats: dict[str, Any] = {"ethernet_frames_read": frames,
                            "pc_to_dsp_payload_frames": payload_frames,
                            "flows": []}
    for identity, segments in flows.items():
        _, source_port, target, _, mac = identity
        parsed, flow_stats = reassemble_and_parse(segments, target, mac, source_port)
        messages.extend(parsed)
        stats["flows"].append({"dst_ip": target, "dst_mac": mac,
                               "source_port": source_port, **flow_stats})
    messages.sort(key=lambda msg: (msg.timestamp, msg.frame_number))
    stats["parsed_requests"] = len(messages)
    stats["poll_requests"] = sum(m.is_poll for m in messages)
    stats["other_requests"] = sum(not m.is_poll for m in messages)
    return messages, stats


def step_messages(messages: list[ProtocolMessage], window: dict[str, Any],
                  target_ip: str | None) -> list[ProtocolMessage]:
    return [m for m in messages
            if float(window["start_unix_s"]) <= m.timestamp <= float(window["end_unix_s"])
            and (target_ip is None or m.dst_ip == target_ip)]


def summarize_window(window: dict[str, Any], records: list[ProtocolMessage]) -> dict[str, Any]:
    nonpoll = [m for m in records if not m.is_poll]
    gain = [m for m in nonpoll if m.is_gain_candidate]
    other = [m for m in nonpoll if not m.is_gain_candidate]
    return {"channel": window.get("channel"), "gain_db": window.get("gain_db"),
            "name": window["name"], "start_unix_s": window["start_unix_s"],
            "end_unix_s": window["end_unix_s"],
            "poll_count": len(records) - len(nonpoll),
            "unusual_requests": len(nonpoll),
            "gain_candidate_count": len(gain),
            "gain_candidates": [m.as_dict() for m in gain],
            "other_requests": [m.as_dict() for m in other]}


def likely_target(steps: list[dict[str, Any]], known_ip: str | None) -> tuple[str | None, str]:
    if known_ip:
        return known_ip, "explicitly supplied by user; model label not independently verified"
    votes: Counter[str] = Counter()
    for step in steps:
        hits = {m["dst_ip"] for m in step["gain_candidates"]}
        for ip in hits:
            votes[ip] += 1
    if not votes:
        return None, "no 17-byte ED candidates during labeled changes"
    best = votes.most_common()
    if len(best) == 1 or (best[0][1] >= 2 and best[0][1] >= 2 * best[1][1]):
        return best[0][0], f"17-byte ED candidates during {best[0][1]} labeled actions; tentative"
    return None, f"ambiguous destinations: {dict(votes)}; rerun with --target-ip"



def infer_candidate_fields(steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Rank candidate byte windows by repeatability and gain-specific variation.

    Work only on actions with EXACTLY one 17-byte ED request to the selected
    destination, so a slider burst or unrelated background messages cannot
    masquerade as multiple measurements of the same numerical gain.
    """
    clean: list[tuple[int, float, bytes]] = []
    for step in steps:
        candidates = step["gain_candidates"]
        if len(candidates) == 1 and step["channel"] is not None:
            clean.append((int(step["channel"]), float(step["gain_db"]),
                          bytes.fromhex(candidates[0]["hex"])))
    results: list[dict[str, Any]] = []
    for channel in sorted({c for c, _, _ in clean}):
        by_gain: dict[float, list[bytes]] = defaultdict(list)
        for c, gain, raw in clean:
            if c == channel:
                by_gain[gain].append(raw)
        if len(by_gain) < 3:
            continue
        for width in (1, 2, 4):
            # Do not include the probable footer at offsets 15-16; report
            # it separately per step. Include an unknown field anywhere in body.
            for pos in range(5, 15 - width + 1):
                tokens = {gain: {raw[pos:pos + width] for raw in raws}
                          for gain, raws in by_gain.items()}
                stable_repeats = all(len(values) == 1 for values in tokens.values())
                distinct = len(set().union(*tokens.values()))
                if not stable_repeats or distinct < 3:
                    continue
                representative = {gain: next(iter(values)) for gain, values in tokens.items()}
                values_be = [int.from_bytes(representative[gain], 'big', signed=False)
                             for gain in sorted(representative)]
                values_le = [int.from_bytes(representative[gain], 'little', signed=False)
                             for gain in sorted(representative)]
                monotonic_be = (values_be == sorted(values_be) or
                                values_be == sorted(values_be, reverse=True))
                monotonic_le = (values_le == sorted(values_le) or
                                values_le == sorted(values_le, reverse=True))
                results.append({"channel": channel, "offset": pos, "width": width,
                                "distinct_tokens": distinct,
                                "gain_to_hex": {f"{g:g}": representative[g].hex(' ')
                                                for g in sorted(representative)},
                                "monotonic_unsigned_be": monotonic_be,
                                "monotonic_unsigned_le": monotonic_le})
    return sorted(results, key=lambda f: (-f["distinct_tokens"], f["width"], f["offset"]))


def create_report(pcap: Path, windows: list[dict[str, Any]], pc_mac: str,
                  model: str, target_ip: str | None, inventory: list[dict[str, Any]],
                  report_path: Path, json_path: Path) -> dict[str, Any]:
    messages, capture_stats = extract_requests(pcap, pc_mac)
    all_steps = [summarize_window(w, step_messages(messages, w, None)) for w in windows]
    action_steps = [s for s in all_steps if s["gain_db"] is not None]
    detected_ip, basis = likely_target(action_steps, target_ip)
    display_target = target_ip or detected_ip
    selected_steps = ([summarize_window(w, step_messages(messages, w, display_target))
                       for w in windows] if display_target else all_steps)
    steps = [s for s in selected_steps if s["gain_db"] is not None]
    other = [s for s in selected_steps if s["gain_db"] is None]

    field_clues = infer_candidate_fields(steps)
    details = {"version": "0.3", "model_selected_in_gui": model,
               "model_identity_verified": False, "pc_mac": pc_mac,
               "target_ip": display_target, "target_selection_basis": basis,
               "pcap": str(pcap), "capture_statistics": capture_stats,
               "network_inventory": inventory,
               "experiment_windows": windows,
               "all_devices_action_summaries": all_steps,
               "selected_device_action_summaries": selected_steps,
               "candidate_field_clues": field_clues,
               "hypotheses": ["00 0c 44 4a ed ... is a candidate gain command, not established.",
                              "Bytes 10-11 are a candidate gain field, not established.",
                              "Bytes 15-16 may contain validation, sequence, or a checksum."]}
    json_path.write_text(json.dumps(details, indent=2), encoding="utf-8")

    lines = ["ADMARK GAIN SWEEP — EXPERIMENT REPORT v0.3",
             f"PCAP: {pcap.name} | frames={capture_stats['ethernet_frames_read']} | "
             f"parsed_PC_to_DSP={capture_stats['parsed_requests']}",
             f"GUI model label (user): {model} | PC MAC: {pc_mac}",
             f"Selected target IP: {display_target or 'UNRESOLVED'} | basis: {basis}",
             "Note: model and gain-byte decoding remain UNVERIFIED.", "",
             "DEVICES (MAC -> observed IP):"]
    for item in inventory:
        lines.append(f"  {item['mac']} -> {', '.join(item['ips']) or '?'}")
    if display_target is None:
        lines.append("  WARNING: more than one destination may be involved; each message below includes its IP.")
    lines += ["", "EXPERIMENTS (unusual requests exclude 9-byte FD periodic polling):"]
    for i, step in enumerate(steps, 1):
        lines.append(f"{i:02d}. Input {step['channel']} gain={step['gain_db']:g} dB | "
                     f"polls={step['poll_count']} | nonpoll={step['unusual_requests']} | "
                     f"17-byte ED={step['gain_candidate_count']}")
        for item in step["gain_candidates"][:12]:
            lines.append(f"    {item['dst_ip']} t={item['timestamp']:.3f} "
                         f"frame#{item['frame_number']} VALUE?={item['value_bytes_10_11']} "
                         f"TRAILER={item['trailer_15_16']}")
            lines.append(f"      {item['hex']}")
        if len(step["gain_candidates"]) > 12:
            lines.append(f"    ... {len(step['gain_candidates']) - 12} more in session JSON")
        for item in step["other_requests"][:4]:
            lines.append(f"    OTHER {item['dst_ip']} len={item['length']} type={item['opcode']} "
                         f"frame#{item['frame_number']} {item['hex'][:170]}")
        if len(step["other_requests"]) > 4:
            lines.append(f"    ... {len(step['other_requests']) - 4} more OTHER requests in session JSON")
        if step["gain_candidate_count"] == 0 and step["unusual_requests"] == 0:
            lines.append("    (No non-poll request identified within action timestamps.)")

    lines += ["", "SAME SETTING REPEATED — candidate field at absolute offsets 10-11:"]
    grouped: dict[tuple[int, float, str], list[str]] = defaultdict(list)
    for step in steps:
        for item in step["gain_candidates"]:
            grouped[(int(step["channel"]), float(step["gain_db"]), item["dst_ip"])].append(
                item["value_bytes_10_11"])
    if grouped:
        for (channel, gain, target), tokens in sorted(grouped.items()):
            lines.append(f"  IP={target} Input{channel} {gain:g} dB: "
                         f"tokens={dict(Counter(tokens))}")
        lines.append("  Same token at repeated gain is a correlation clue, NOT proof of decoding.")
    else:
        lines.append("  No 17-byte ED candidates; examine OTHER requests and upload PCAP if possible.")
    lines += ["", "CANDIDATE FIELD SEARCH (single-command steps only):"]
    if field_clues:
        for field in field_clues[:12]:
            lines.append(f"  Input{field['channel']} offset={field['offset']} "
                         f"width={field['width']} distinct={field['distinct_tokens']} "
                         f"monotonic BE/LE={field['monotonic_unsigned_be']}/"
                         f"{field['monotonic_unsigned_le']} "
                         f"gain->hex={field['gain_to_hex']}")
        if len(field_clues) > 12:
            lines.append(f"  ... {len(field_clues)-12} more in analysis JSON")
    else:
        lines.append("  Insufficient repeatable single-command observations; do not infer encoding.")
    lines += ["", "CAPTURE HEALTH:"]
    for flow in capture_stats["flows"]:
        lines.append(f"  {flow['dst_ip']} source_port={flow['source_port']}: "
                     f"TCP_gaps={flow['tcp_gap_events']} retransmitted_overlap_bytes="
                     f"{flow['overlap_bytes']} parsed={flow['parsed_messages']}")
    lines += ["", "NEXT: Upload this .report.txt and, if needed, the matching .session.json.",
              "Retain .pcap for inspection of exact timings and DSP->PC responses."]
    report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return details


def make_plan(skip_input2: bool) -> list[tuple[int, float]]:
    plan = [(1, float(v)) for v in DEFAULT_INPUT1]
    if not skip_input2:
        plan += [(2, float(v)) for v in DEFAULT_INPUT2]
    return plan


def run_live(args: argparse.Namespace) -> None:
    iface = args.iface or conf.iface
    prefix = Path(args.prefix or f"admark_gain_{datetime.now().strftime('%Y%m%d_%H%M%S')}")
    prefix.parent.mkdir(parents=True, exist_ok=True)
    pcap, session_json = Path(str(prefix) + ".pcap"), Path(str(prefix) + ".session.json")
    report, analysis_json = Path(str(prefix) + ".report.txt"), Path(str(prefix) + ".analysis.json")
    if any(p.exists() for p in (pcap, session_json, report, analysis_json)):
        raise SystemExit("Output already exists; use a different --prefix to avoid overwriting it.")
    session = CaptureSession(str(iface), pcap, max_per_step=50000)
    windows: list[dict[str, Any]] = []
    gain_state = {1: -10.0, 2: -10.0}
    print(f"NIC={iface} | PC MAC={session.pc_mac} | IP={session.pc_ip} "
          f"(APIPA={apipa(session.pc_ip)})")
    print(f"Chosen GUI model={args.model}; device identity will remain tentative.")
    print("SAFETY: Save DSP presets; disconnect speakers/amplifier outputs or mute audio.")
    print("Use exact NUMERIC gain entry; no mouse drags, no other GUI changes during a step.")
    input(f"Open the GUI, SELECT ONLY {args.model}, disable linked channels, "
          "set Input 1 to -10 dB "
          + ("and Input 2 to -10 dB" if not args.skip_input2 else "")
          + ". Press ENTER when ready. ")

    try:
        session.start()
        print(f"\nContinuous Ethernet capture started -> {pcap}")
        baseline = session.begin("IDLE baseline")
        print(f"Do not touch the GUI during the {args.baseline:g}s baseline...", flush=True)
        time.sleep(args.baseline)
        end = session.end()
        windows.append({"name": end.name, "channel": None, "gain_db": None,
                        "start_unix_s": end.start, "end_unix_s": end.end,
                        "captured_frames": len(end.records),
                        "dropped_from_memory": end.dropped_from_memory})
        print(f"Baseline: {len(end.records)} frames. Detected peers:")
        print_inventory(session.inventory.snapshot())
        for i, (channel, new_gain) in enumerate(make_plan(args.skip_input2), 1):
            old = gain_state[channel]
            name = f"{args.model} Input{channel} {old:g} -> {new_gain:g} dB"
            print(f"\n[{i}/{len(make_plan(args.skip_input2))}] {name}")
            input("Press ENTER when ready to START this one controlled action. ")
            experiment = session.begin(name)
            print(f"CHANGE Input {channel} gain to {new_gain:g} dB NOW; "
                  "press ENTER immediately after applying it.", flush=True)
            input()
            applied = time.time()
            print(f"Capturing {args.settle:g}s of response traffic...", flush=True)
            time.sleep(args.settle)
            ended = session.end()
            windows.append({"name": name, "channel": channel, "gain_db": new_gain,
                            "previous_gain_db": old,
                            "start_unix_s": ended.start,
                            "gui_applied_unix_s": applied,
                            "end_unix_s": ended.end,
                            "captured_frames": len(ended.records),
                            "dropped_from_memory": ended.dropped_from_memory})
            gain_state[channel] = new_gain
            print(f"  Captured {len(ended.records)} frames. Action timestamp saved.")
            time.sleep(0.5)
    except (KeyboardInterrupt, EOFError):
        print("\nInterrupted; saving completed experiments.")
    finally:
        if session.current is not None:
            ended = session.end()
            windows.append({"name": ended.name, "channel": None,
                            "gain_db": None, "start_unix_s": ended.start,
                            "end_unix_s": ended.end,
                            "captured_frames": len(ended.records),
                            "dropped_from_memory": ended.dropped_from_memory,
                            "incomplete": True})
        session.stop()
        inventory = session.inventory.snapshot()
        session_doc = {"version": "0.3", "mode": "gain_sweep",
                       "selected_interface": str(iface), "pc_mac": session.pc_mac,
                       "pc_ip": session.pc_ip, "gui_model_label": args.model,
                       "target_ip_manual": args.target_ip, "pcap": str(pcap),
                       "total_frames": session.total_packets,
                       "network_inventory": inventory,
                       "experiment_windows": windows}
        session_json.write_text(json.dumps(session_doc, indent=2), encoding="utf-8")
        print(f"\nSaved raw PCAP and time labels: {pcap}, {session_json}")
        if session.total_packets == 0:
            print("WARNING: zero frames captured. Check interface/Npcap/permissions.")
        print("Analyzing TCP streams...", flush=True)
        try:
            create_report(pcap, windows, session.pc_mac, args.model,
                          args.target_ip, inventory, report, analysis_json)
            print(f"\nUPLOAD THIS REPORT: {report}\nOptional detailed JSON: {analysis_json}")
        except Exception as exc:
            print(f"Analysis failed: {exc}\nRaw PCAP and session JSON are preserved.",
                  file=sys.stderr)
            raise


def run_offline(args: argparse.Namespace) -> None:
    pcap = Path(args.analyze)
    session_path = Path(args.session or str(pcap.with_suffix("")) + ".session.json")
    if not pcap.is_file() or not session_path.is_file():
        raise SystemExit(f"Need both PCAP ({pcap}) and session JSON ({session_path}).")
    doc = json.loads(session_path.read_text(encoding="utf-8"))
    prefix = Path(str(pcap.with_suffix("")))
    report, analysis_json = Path(str(prefix) + ".report.txt"), Path(str(prefix) + ".analysis.json")
    windows = doc["experiment_windows"]
    create_report(pcap, windows, doc["pc_mac"], doc.get("gui_model_label", "unspecified"),
                  args.target_ip or doc.get("target_ip_manual"),
                  doc.get("network_inventory", []), report, analysis_json)
    print(f"UPLOAD THIS REPORT: {report}\nOptional detailed JSON: {analysis_json}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Guided Admark input gain protocol capture")
    parser.add_argument("--list-ifaces", action="store_true")
    parser.add_argument("--iface", help="Ethernet interface connected to the DSPs")
    parser.add_argument("--model", choices=["AD42", "AD442"], default="AD42",
                        help="Model that YOU selected in the GUI, not inferred from APIPA")
    parser.add_argument("--target-ip", help="Optional known IP of the selected DSP")
    parser.add_argument("--skip-input2", action="store_true", help="Capture Input 1 only")
    parser.add_argument("--baseline", type=float, default=5.0)
    parser.add_argument("--settle", type=float, default=1.5)
    parser.add_argument("--prefix", help="Output file prefix, default date-stamped")
    parser.add_argument("--analyze", help="Re-analyze an existing sweep PCAP without new capture")
    parser.add_argument("--session", help="Matching sweep session JSON for --analyze")
    args = parser.parse_args()
    if args.list_ifaces:
        show_interfaces()
        return
    if args.baseline <= 0 or args.settle < 0:
        parser.error("--baseline must be positive and --settle must be non-negative")
    if args.analyze:
        run_offline(args)
    else:
        run_live(args)


if __name__ == "__main__":
    main()
