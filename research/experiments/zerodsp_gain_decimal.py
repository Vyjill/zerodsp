#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = ["scapy"]
# ///
"""ADMARK DECIMAL GAIN PROBE — v0.4; companion to zerodsp_probe.py.

GOAL
    Collect controlled, manually labeled input-gain changes from AD42/AD442
    GUI to test the observed gain-dependent field (PC->DSP 17-byte ED message,
    bytes 10..11), input-channel selection and possible end-point codes:
    -48 dB -> 00 00? and +12 dB -> ff ff? THESE ARE HYPOTHESES.

DEPENDENCIES / FILES
    Keep zerodsp_probe.py (original capture tool), zerodsp_gain_sweep.py (v0.3
    stream parser) and THIS script in one directory. Requires Scapy + Npcap.
    Never writes to DSP or manipulates the GUI; captures Ethernet passively.

RUN
    py zerodsp_gain_decimal.py --list-ifaces
    py zerodsp_gain_decimal.py --iface "Ethernet" --model AD42
    py zerodsp_gain_decimal.py --iface "Ethernet" --model AD42 --quick
    py zerodsp_gain_decimal.py --iface "Ethernet" --model AD42 --target-ip 169.254.x.y
    py zerodsp_gain_decimal.py --analyze admark_decimal_YYYYMMDD_HHMMSS.pcap

METHOD
    - Preflight: refuse to start GUI experiments unless the selected NIC sees
      PC->APIPA DSP TCP:50675 application traffic. Avoids the wrong-NIC run.
    - Enter an exact numeric gain in the GUI, NEVER drag a fader. Type back the
      gain actually shown in the GUI after applying it; mark mismatches invalid.
      At each input switch, explicitly type INPUT 1 or INPUT 2 to confirm.
    - Preserve continuous raw PCAP and per-action timestamps. Reuse v0.3 TCP
      reconstruction and PC->DSP protocol framing; ignore periodic 9-byte FD.
    - Report ALL nonpoll commands in action windows, not just the 17-byte ED
      candidate; group confirmed exact gain values separately by input.
    - For each 17-byte ED frame, save 10:12 field, 15:17 trailer, and request
      XOR-all-bytes test == 0xaa (observed hypothesis, not a generic truth).
      Compare -48 to 0000 and +12 to ffff rather than assuming either.

OUTPUTS
    *.pcap         Complete capture (keep locally; contains any incidental
                   network traffic present on the selected NIC).
    *.session.json GUI action boundaries, manual confirmations, NIC, peers.
    *.analysis.json All correlated candidate messages and tables.
    *.report.txt   Concise human-readable report to upload to ChatGPT.

LIMITATIONS
    Channel is confirmed by HUMAN typed input, not observed automatically;
    gain read-back is user reported. A 17-byte ED command may encode other
    properties too. No DSP responses decoded; no active protocol replay.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
import sys
import time
from typing import Any

try:
    from zerodsp_probe import CaptureSession, apipa, conf, print_inventory, show_interfaces
    from zerodsp_gain_sweep import extract_requests, likely_target
except ImportError as exc:
    raise SystemExit(
        "Keep zerodsp_gain_decimal.py, zerodsp_probe.py, and zerodsp_gain_sweep.py "
        "together; install Scapy: py -m pip install scapy"
    ) from exc

DSP_PORT = 50675  # empirically observed on the tested ADMARK devices
POLL_PREFIX = bytes.fromhex("00 04 44 4a fd 00 ff")

# No redundant no-op steps: both inputs begin at -10.0 dB.
INPUT1_FULL = (
    "-11", "-11.1", "-11.2", "-11.5", "-12",
    "-10.5", "-10.1", "-10", "-11",  # repeat -11 with a different history
    "-48", "-47.9", "-47.5", "0", "0.1", "11.9", "12", "-10",
)
INPUT2_FULL = ("-11", "-11.1", "-11.5", "-10", "-48", "12", "-10")
INPUT1_QUICK = ("-11", "-11.1", "-11.5", "-10", "-48", "-47.9", "11.9", "12", "-10")
INPUT2_QUICK = ("-11", "-11.1", "-10", "-48", "12", "-10")


def gain_key(value: str | float | int | Decimal) -> str:
    """Canonicalize manually entered numbers without binary-float noise."""
    number = Decimal(str(value))
    if not number.is_finite():
        raise ValueError("Gain must be finite")
    return format(number.normalize(), "f")


def make_plan(*, quick: bool, input1_only: bool) -> list[tuple[int, str]]:
    input1 = INPUT1_QUICK if quick else INPUT1_FULL
    input2 = () if input1_only else (INPUT2_QUICK if quick else INPUT2_FULL)
    return [(1, value) for value in input1] + [(2, value) for value in input2]


def is_dsp_request(record: Any, pc_mac: str) -> bool:
    return (record.src_mac == pc_mac and record.protocol == "TCP"
            and record.dport == DSP_PORT and apipa(record.dst_ip)
            and bool(record.payload))


def preflight_summary(records: list[Any], pc_mac: str) -> dict[str, Any]:
    requests = [r for r in records if is_dsp_request(r, pc_mac)]
    ips = dict(Counter(r.dst_ip for r in requests))
    polls = sum(r.payload.startswith(POLL_PREFIX) for r in requests)
    return {"pc_to_apipa_dsp_tcp_payload_frames": len(requests),
            "poll_candidate_frames": polls, "dst_ip_counts": ips,
            "passed": bool(requests)}


def xor_all(raw: bytes) -> int:
    result = 0
    for byte in raw:
        result ^= byte
    return result


def checksum_info(raw: bytes) -> dict[str, Any]:
    return {"xor_all_hex": f"{xor_all(raw):02x}",
            "xor_aa_hypothesis_matches": xor_all(raw) == 0xAA,
            "calculated_last_byte_hex": f"{xor_all(raw[:-1]) ^ 0xAA:02x}",
            "observed_last_byte_hex": f"{raw[-1]:02x}"}


def candidate_row(message: Any) -> dict[str, Any]:
    item = message.as_dict()
    item["xor_checksum_test"] = checksum_info(message.raw)
    return item


def correlate(windows: list[dict[str, Any]], messages: list[Any], target_ip: str | None) -> dict[str, Any]:
    """Keep unfiltered device-level evidence separate from target-only tables."""
    per_action = []
    for window in windows:
        if window.get("gain_db") is None:
            continue
        records = [m for m in messages
                   if window["start_unix_s"] <= m.timestamp <= window["end_unix_s"]
                   and (target_ip is None or m.dst_ip == target_ip)]
        nonpoll = [m for m in records if not m.is_poll]
        gain = [m for m in nonpoll if m.is_gain_candidate]
        per_action.append({
            "label": window["name"], "channel": window["channel"],
            "gain_db": window["gain_db"],
            "channel_confirmed_by_user": window.get("channel_confirmed_by_user", False),
            "gain_readback": window.get("gain_readback"),
            "valid_action": window.get("valid_action", False),
            "skip_reason": window.get("skip_reason"),
            "poll_count": len(records) - len(nonpoll),
            "other_request_count": len(nonpoll) - len(gain),
            "gain_candidate_count": len(gain),
            "gain_candidates": [candidate_row(m) for m in gain],
            "other_requests": [candidate_row(m) for m in nonpoll if not m.is_gain_candidate],
        })

    # Only trusted, distinct single-command actions are used for interpretation.
    usable = [s for s in per_action if s["valid_action"]
              and s["channel_confirmed_by_user"]
              and s["gain_candidate_count"] == 1]
    grouped: dict[tuple[int, str], list[dict[str, Any]]] = defaultdict(list)
    for step in usable:
        grouped[(step["channel"], step["gain_db"])].append(step["gain_candidates"][0])

    gain_table = []
    for (channel, gain), items in sorted(grouped.items(), key=lambda e: (e[0][0], Decimal(e[0][1]))):
        tokens = sorted({i["value_bytes_10_11"] for i in items})
        gain_table.append({"channel": channel, "gain_db": gain,
                           "observations": len(items), "tokens": tokens,
                           "stable_across_repeats": len(tokens) == 1,
                           "trailers": [i["trailer_15_16"] for i in items]})

    endpoint_checks = []
    for channel in (1, 2):
        for gain, proposed in (("-48", "00 00"), ("12", "ff ff")):
            rows = [r for r in gain_table if r["channel"] == channel and r["gain_db"] == gain]
            actual = rows[0]["tokens"] if rows else []
            endpoint_checks.append({"channel": channel, "gain_db": gain,
                                    "proposed_bytes": proposed,
                                    "observed_bytes": actual,
                                    "result": ("MATCH" if actual == [proposed]
                                               else "DIFFERENT" if actual else "NO_VALID_OBSERVATION")})

    cross_channel = []
    by_value: dict[str, dict[int, list[str]]] = defaultdict(dict)
    for row in gain_table:
        by_value[row["gain_db"]][row["channel"]] = row["tokens"]
    for gain in sorted(by_value, key=Decimal):
        channels = by_value[gain]
        if 1 in channels and 2 in channels:
            cross_channel.append({"gain_db": gain,
                                  "input1_tokens": channels[1],
                                  "input2_tokens": channels[2],
                                  "identical": channels[1] == channels[2]})

    return {"actions": per_action, "gain_table": gain_table,
            "endpoint_checks": endpoint_checks,
            "cross_channel": cross_channel}


def output_paths(prefix: Path) -> dict[str, Path]:
    return {suffix: Path(str(prefix) + "." + suffix)
            for suffix in ("pcap", "session.json", "analysis.json", "report.txt")}


def write_report(pcap: Path, session_doc: dict[str, Any], report_path: Path,
                 analysis_path: Path, explicit_target: str | None = None) -> dict[str, Any]:
    pc_mac = session_doc["pc_mac"]
    messages, stats = extract_requests(pcap, pc_mac)
    windows = session_doc["experiment_windows"]
    all_data = correlate(windows, messages, None)
    observed_candidates = []
    for row in all_data["actions"]:
        if row["valid_action"]:
            observed_candidates.append({"gain_candidates": row["gain_candidates"]})
    selected_ip, basis = likely_target(observed_candidates, explicit_target or session_doc.get("target_ip_manual"))
    data = correlate(windows, messages, selected_ip)
    analysis = {"version": "0.4", "pcap": str(pcap), "selected_interface": session_doc.get("selected_interface"),
                "pc_mac": pc_mac, "pc_ip": session_doc.get("pc_ip"),
                "model_selected_in_gui": session_doc.get("gui_model_label"),
                "model_identity_verified": False, "selected_target_ip": selected_ip,
                "target_selection_basis": basis, "capture_stats": stats,
                "preflight": session_doc.get("preflight", {}),
                "experiment_windows": windows, "network_inventory": session_doc.get("network_inventory", []),
                "all_devices_action_summaries": all_data["actions"],
                **data}
    analysis_path.write_text(json.dumps(analysis, indent=2), encoding="utf-8")

    lines = ["ADMARK DECIMAL GAIN / CHANNEL / ENDPOINT REPORT v0.4",
             f"PCAP: {pcap.name} | frames={stats['ethernet_frames_read']} | "
             f"PC->DSP messages={stats['parsed_requests']} | polls={stats['poll_requests']}",
             f"PC: {pc_mac} ({session_doc.get('pc_ip')}) | NIC: {session_doc.get('selected_interface')}",
             f"GUI device label: {session_doc.get('gui_model_label')} (human-selected, not independently verified)",
             f"Target: {selected_ip or 'UNRESOLVED'} | {basis}",
             "Note: channel and read-back confirmation are USER-REPORTED, not independently sensed.",
             "", "PREFLIGHT / STREAM HEALTH:",
             f"  {json.dumps(session_doc.get('preflight', {}), sort_keys=True)}"]
    for flow in stats.get("flows", []):
        lines.append(f"  {flow['dst_ip']} tcp srcport={flow['source_port']} "
                     f"parsed={flow['parsed_messages']} gaps={flow['tcp_gap_events']} "
                     f"overlaps={flow['overlap_bytes']}")
    lines += ["", "EACH ACTION — full candidate 17-byte ED hex; other commands included when present:"]
    for idx, step in enumerate(data["actions"], 1):
        tag = "OK" if step["valid_action"] and step["channel_confirmed_by_user"] else "UNVERIFIED/SKIPPED"
        lines.append(f"{idx:02}. [{tag}] IN{step['channel']} {step['gain_db']:>5} dB "
                     f"readback={step['gain_readback']} polls={step['poll_count']} "
                     f"ED={step['gain_candidate_count']} other={step['other_request_count']}")
        if step["skip_reason"]:
            lines.append(f"    note: {step['skip_reason']}")
        for item in step["gain_candidates"]:
            ck = item["xor_checksum_test"]
            lines.append(f"    {item['dst_ip']} frame#{item['frame_number']} "
                         f"bytes10:11={item['value_bytes_10_11']} "
                         f"trailer={item['trailer_15_16']} XOR={ck['xor_all_hex']} "
                         f"xorAA={ck['xor_aa_hypothesis_matches']}")
            lines.append(f"      {item['hex']}")
        for item in step["other_requests"][:3]:
            lines.append(f"    OTHER {item['dst_ip']} type={item['opcode']} len={item['length']} "
                         f"frame#{item['frame_number']} {item['hex']}")
        if step["other_request_count"] > 3:
            lines.append(f"    ... {step['other_request_count'] - 3} other messages in analysis JSON")
    lines += ["", "GAIN FIELD TABLE (ONLY VALID USER-CONFIRMED SINGLE-ED ACTIONS):"]
    if not data["gain_table"]:
        lines.append("  NO VALID MEASUREMENTS — check interface, device selection, action confirmations.")
    for row in data["gain_table"]:
        lines.append(f"  Input{row['channel']} {row['gain_db']:>5} dB -> "
                     f"{', '.join(row['tokens'])} "
                     f"(n={row['observations']}; repeat-stable={row['stable_across_repeats']}; "
                     f"trailers={','.join(row['trailers'])})")
    lines += ["", "ENDPOINT HYPOTHESIS (-48=0000, +12=ffff):"]
    for item in data["endpoint_checks"]:
        lines.append(f"  Input{item['channel']} {item['gain_db']:>3} dB -> "
                     f"{item['observed_bytes'] or 'NOT CAPTURED'} | "
                     f"proposed={item['proposed_bytes']} | {item['result']}")
    lines += ["", "CROSS-CHANNEL COMPARISON (USER-CONFIRMED CHANNELS):"]
    for item in data["cross_channel"]:
        lines.append(f"  {item['gain_db']:>5} dB: Input1={item['input1_tokens']} "
                     f"Input2={item['input2_tokens']} identical={item['identical']}")
    if not data["cross_channel"]:
        lines.append("  No overlapping valid measurements for both inputs.")
    lines += ["", "INTERPRETATION NOTES:",
              "  ED gain field 10:11 is a hypothesis based on previous captures; additional",
              "  nonpoll request(s), including channel-selection commands, may be relevant.",
              "  Trailers can contain session/channel/counter information; never assume",
              "  that equality of bytes 10:11 proves identical channel addressing.",
              "  Upload this report and, if possible, the analysis JSON; keep PCAP locally."]
    report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return analysis


def get_gui_readback(channel: int, target: str) -> tuple[str | None, str | None]:
    """Obtain an operator confirmation AFTER acting; avoid inventing GUI state."""
    while True:
        entered = input(f"INPUT {channel}: after APPLYING gain {target} dB, "
                        "type the value SHOWN in the GUI, or S if unsupported (nan tape entrée c'est marre): ").strip()
        return target, None
        if entered.lower() in {"s", "skip"}:
            return None, "Value unsupported or step skipped by user"
        try:
            actual = gain_key(entered)
        except (InvalidOperation, ValueError):
            print("  Enter a numeric readback (e.g. -11.1), or S to skip.")
            continue
        if actual != target:
            print(f"  WARNING: GUI readback {actual} differs from requested {target} dB; "
                  "the action will be excluded from gain encoding conclusions.")
            return actual, "GUI value did not match requested value"
        return actual, None


def validate_channel(channel: int) -> None:
    print(f"\n=== SWITCH TO INPUT {channel} ===")
    print("Confirm channel linking is OFF; change ONLY this input's gain.")
    phrase = f"INPUT {channel}"
    while True:
        answer = input(f"Select Input {channel} in GUI and type '{phrase}' to confirm: ").strip().upper()
        if answer == phrase:
            return
        print(f"  Not confirmed. Select Input {channel} and enter {phrase} exactly.")


def run_live(args: argparse.Namespace) -> None:
    if not args.iface:
        raise SystemExit("Supply --iface with the name of the APIPA Ethernet adapter; "
                         "use --list-ifaces to see all NICs.")
    prefix = Path(args.prefix or f"admark_decimal_{datetime.now().strftime('%Y%m%d_%H%M%S')}")
    paths = output_paths(prefix)
    if any(p.exists() for p in paths.values()):
        raise SystemExit(f"Output with prefix {prefix} already exists; use --prefix to choose a new one.")
    paths["pcap"].parent.mkdir(parents=True, exist_ok=True)
    session = CaptureSession(args.iface, paths["pcap"], max_per_step=50000)
    print(f"Interface: {args.iface} | PC MAC: {session.pc_mac} | PC IP: {session.pc_ip}")
    if not apipa(session.pc_ip):
        raise SystemExit("Selected NIC does not have an APIPA address (169.254.x.x). "
                         "Check your interface with ipconfig, then retry.")
    print(f"Model selected in GUI: {args.model}; APIPA address alone does NOT identify model.")
    print("SAFETY: Save presets; disconnect loudspeakers/audio feed before testing +12 dB.")
    print("Use numeric gain ENTRY, not dragging. Every channel and displayed value must be confirmed.")
    input("Open GUI, connect to selected device, un-link inputs, set Input 1 AND Input 2 "
          "to -10 dB. Press ENTER when ready to test capture interface. ")
    windows: list[dict[str, Any]] = []
    preflight: dict[str, Any] = {}
    channel_confirmed: set[int] = set()
    state = {1: "-10", 2: "-10"}
    plan = make_plan(quick=args.quick, input1_only=args.input1_only)
    try:
        session.start()
        print(f"Recording continuously to {paths['pcap']}.")
        session.begin("PREFLIGHT idle: no GUI modifications")
        time.sleep(args.preflight)
        ended = session.end()
        preflight = preflight_summary(ended.records, session.pc_mac)
        print(f"Preflight: {preflight['pc_to_apipa_dsp_tcp_payload_frames']} PC->DSP payloads, "
              f"{preflight['poll_candidate_frames']} possible polls, "
              f"destinations={preflight['dst_ip_counts']}")
        print_inventory(session.inventory.snapshot())
        if not preflight["passed"]:
            print("ERROR: Wrong interface, GUI disconnected, or no traffic to TCP 50675. "
                  "STOPPING BEFORE GAIN EXPERIMENTS. Saved PCAP for troubleshooting.", file=sys.stderr)
            return
        if args.target_ip and args.target_ip not in preflight["dst_ip_counts"]:
            print(f"ERROR: --target-ip {args.target_ip} not observed in preflight. "
                  "STOPPING BEFORE GAIN EXPERIMENTS.", file=sys.stderr)
            return
        session.begin("IDLE baseline: no GUI modifications")
        time.sleep(args.baseline)
        ended = session.end()
        windows.append({"name": ended.name, "channel": None, "gain_db": None,
                        "start_unix_s": ended.start, "end_unix_s": ended.end,
                        "captured_frames": len(ended.records),
                        "dropped_from_memory": ended.dropped_from_memory})
        print(f"Baseline completed: {len(ended.records)} frames.")
        for i, (channel, target) in enumerate(plan, 1):
            if channel not in channel_confirmed:
                validate_channel(channel)
                channel_confirmed.add(channel)
                # Before switching to Input 2, require correct starting value;
                # Input 1 may now be -10 or any earlier value, tracked in state.
                current = state[channel]
                answer = get_gui_readback(channel, current)
                if answer[1] or answer[0] != current:
                    print("  The expected start gain was not confirmed. "
                          "Re-set this input to -10 dB before continuing.")
                    while True:
                        fix = get_gui_readback(channel, "-10")
                        if fix[0] == "-10" and fix[1] is None:
                            state[channel] = "-10"
                            break
                else:
                    state[channel] = current
            old = state[channel]
            label = f"{args.model} Input{channel} {old} -> {target} dB"
            print(f"\n[{i}/{len(plan)}] {label}")
            input("Press ENTER BEFORE performing this one change. ")
            session.begin(label)
            print(f"NOW change ONLY INPUT {channel} to {target} dB numerically; "
                  "then confirm GUI readback below.", flush=True)
            readback, error = get_gui_readback(channel, target)
            applied_time = time.time()
            time.sleep(args.settle)
            ended = session.end()
            windows.append({"name": label, "channel": channel, "gain_db": target,
                            "previous_gain_db": old, "channel_confirmed_by_user": True,
                            "gain_readback": readback, "valid_action": error is None,
                            "skip_reason": error,
                            "start_unix_s": ended.start,
                            "gui_applied_unix_s": applied_time,
                            "end_unix_s": ended.end,
                            "captured_frames": len(ended.records),
                            "dropped_from_memory": ended.dropped_from_memory})
            if readback is not None:
                state[channel] = readback
            print(f"  Captured {len(ended.records)} frames; "
                  f"{'VALID' if error is None else 'SKIPPED/UNVERIFIED'} action.")
    except (KeyboardInterrupt, EOFError):
        print("\nCapture interrupted; saving completed actions.")
    finally:
        if session.current is not None:
            ended = session.end()
            windows.append({"name": ended.name, "channel": None,
                            "gain_db": None, "valid_action": False,
                            "start_unix_s": ended.start, "end_unix_s": ended.end,
                            "incomplete": True})
        session.stop()
        doc = {"version": "0.4", "mode": "decimal_gain_probe",
               "selected_interface": str(args.iface), "pc_mac": session.pc_mac,
               "pc_ip": session.pc_ip, "gui_model_label": args.model,
               "target_ip_manual": args.target_ip,
               "preflight": preflight,
               "pcap": str(paths["pcap"]), "total_frames": session.total_packets,
               "network_inventory": session.inventory.snapshot(),
               "experiment_windows": windows}
        paths["session.json"].write_text(json.dumps(doc, indent=2), encoding="utf-8")
        if preflight.get("passed") and windows:
            print("Analyzing TCP streams and writing report...", flush=True)
            try:
                write_report(paths["pcap"], doc, paths["report.txt"],
                             paths["analysis.json"])
                print(f"\nUPLOAD: {paths['report.txt']}\nOptional: {paths['analysis.json']}")
            except Exception as exc:
                print(f"Analysis error: {exc}. PCAP and session JSON are preserved.", file=sys.stderr)
                raise
        else:
            print(f"Saved PCAP + diagnostics: {paths['pcap']}, {paths['session.json']}")


def run_offline(args: argparse.Namespace) -> None:
    pcap = Path(args.analyze)
    session_path = Path(args.session or str(pcap.with_suffix("")) + ".session.json")
    if not pcap.is_file() or not session_path.is_file():
        raise SystemExit(f"Need PCAP ({pcap}) and session JSON ({session_path})")
    doc = json.loads(session_path.read_text(encoding="utf-8"))
    prefix = pcap.with_suffix("")
    paths = output_paths(prefix)
    write_report(pcap, doc, paths["report.txt"], paths["analysis.json"], args.target_ip)
    print(f"UPLOAD: {paths['report.txt']}\nOptional: {paths['analysis.json']}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Controlled Admark decimal gain and two-input probe")
    parser.add_argument("--list-ifaces", action="store_true")
    parser.add_argument("--iface", help="Exact name of APIPA Ethernet NIC connected to the DSPs")
    parser.add_argument("--model", choices=("AD42", "AD442"), default="AD42")
    parser.add_argument("--target-ip", help="Optional known IP for selected GUI device")
    parser.add_argument("--quick", action="store_true", help="15-step instead of 24-step sweep")
    parser.add_argument("--input1-only", action="store_true", help="Omit channel comparison")
    parser.add_argument("--preflight", type=float, default=3.0)
    parser.add_argument("--baseline", type=float, default=3.0)
    parser.add_argument("--settle", type=float, default=1.0)
    parser.add_argument("--prefix", help="Output path prefix (default timestamped)")
    parser.add_argument("--analyze", help="Re-analyze existing PCAP; requires matching session JSON")
    parser.add_argument("--session", help="Existing .session.json used with --analyze")
    args = parser.parse_args()
    if args.list_ifaces:
        show_interfaces()
        return
    if args.preflight <= 0 or args.baseline <= 0 or args.settle < 0:
        parser.error("--preflight and --baseline must be positive; --settle must be >= 0")
    if args.analyze:
        run_offline(args)
    else:
        run_live(args)


if __name__ == "__main__":
    main()
