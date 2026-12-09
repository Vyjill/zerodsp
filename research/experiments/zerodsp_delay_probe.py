#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = ["scapy"]
# ///
"""ADMARK INPUT DELAY PROBE v0.5 — PASSIVE ETHERNET CAPTURE.

Try a DIFFERENT numeric parameter to determine whether ADMARK's observed
16-bit gain transformation (round(gain_dB * 100) XOR 0x6317) is a general
serialization rule or a gain-specific one. This experiment changes the
INPUT CHANNEL DELAY, expressed in milliseconds, and DOES NOT send any packets
or automate the DSP GUI.

Put this script alongside zerodsp_probe.py and zerodsp_gain_sweep.py.
Windows requirements: Npcap, Scapy (py -m pip install scapy).

    py zerodsp_delay_probe.py --list-ifaces
    py zerodsp_delay_probe.py --iface "Ethernet" --model AD42
    py zerodsp_delay_probe.py --iface "Ethernet" --model AD42 --target-ip 169.254.107.75
    py zerodsp_delay_probe.py --analyze admark_delay_YYYYMMDD_HHMMSS.pcap

OPERATOR EXPERIENCE:
* Select the correct GUI device and UNLINK the two inputs.
* Set the delay unit to MILLISECONDS; start with 0 ms on BOTH inputs.
* For EACH displayed setting, change ONLY the requested delay, then press
  ENTER ONCE. No repeated numeric readback, no typing channel names.
* Enter 's' to SKIP a step you could not perform EXACTLY; 'q' to finish early.
* At the channel switch, select Input 2 and press ENTER once.
* Save DSP presets beforehand. Don't adjust gain, routing, or EQ while testing.
* If input delay is not available on your GUI, QUIT; do not silently substitute
  output delay or a different unit (they are a different experiment).

OUTPUTS: *.pcap (complete packet capture), *.session.json (time windows),
*.analysis.json (all non-poll PC->DSP requests), *.report.txt (short upload).
The recorded GUI settings are intended, NOT electronically verified.
Possible command format, channel addressing, and XOR-0xAA checksum remain
hypotheses subject to validation on the new parameter.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime
from decimal import Decimal
import json
from pathlib import Path
import sys
import time
from typing import Any

try:
    from zerodsp_probe import CaptureSession, apipa, print_inventory, show_interfaces
    from zerodsp_gain_sweep import extract_requests
except ImportError as exc:
    raise SystemExit("Place zerodsp_delay_probe.py alongside zerodsp_probe.py "
                     "and zerodsp_gain_sweep.py; install Scapy: py -m pip install scapy") from exc

DSP_PORT = 50675
POLL_PREFIX = bytes.fromhex("00 04 44 4a fd 00 ff")
# Tentative model associations from the user's earlier controlled gain captures.
PRIOR_DEVICE_MAC = {"AD42": "b8:96:74:02:d0:7d", "AD442": "b8:96:74:02:a1:58"}
INPUT1 = ("1", "2", "5", "10", "5", "2", "1", "0", "0.5", "1.5", "3", "0")
INPUT2 = ("1", "2", "5", "1", "0")


def paths_for(prefix: Path) -> dict[str, Path]:
    return {ext: Path(str(prefix) + "." + ext)
            for ext in ("pcap", "session.json", "analysis.json", "report.txt")}


def xor_bytes(blob: bytes) -> int:
    out = 0
    for b in blob:
        out ^= b
    return out


def is_request_frame(record: Any, pc_mac: str) -> bool:
    return (record.src_mac == pc_mac and record.protocol == "TCP"
            and record.dport == DSP_PORT and apipa(record.dst_ip)
            and bool(record.payload))


def preflight(records: list[Any], pc_mac: str) -> dict[str, Any]:
    messages = [r for r in records if is_request_frame(r, pc_mac)]
    return {"pc_to_dsp_frames": len(messages),
            "poll_candidate_frames": sum(r.payload.startswith(POLL_PREFIX) for r in messages),
            "dst_ips": dict(Counter(r.dst_ip for r in messages)),
            "passed": bool(messages)}


def family_key(message: Any) -> tuple[str, int, str]:
    return (message.opcode, len(message.raw), message.raw[:5].hex(" "))


def candidate_summary(m: Any) -> dict[str, Any]:
    data = m.as_dict()
    raw = m.raw
    data.update({"xor_all_hex": f"{xor_bytes(raw):02x}",
                 "xor_aa_matches": xor_bytes(raw) == 0xAA,
                 "bytes_5_to_penultimate_hex": raw[5:-2].hex(" "),
                 "last_two_bytes_hex": raw[-2:].hex(" ")})
    return data


def choose_target(steps: list[dict[str, Any]], inventory: list[dict[str, Any]],
                  model: str, explicit_ip: str | None) -> tuple[str | None, str]:
    observed_ips = {ip for r in inventory for ip in r.get("ips", [])}
    if explicit_ip:
        return explicit_ip, "explicit --target-ip (operator-selected)"
    known_mac = PRIOR_DEVICE_MAC.get(model)
    for row in inventory:
        if row.get("mac", "").lower() == known_mac:
            ips = [ip for ip in row.get("ips", []) if apipa(ip)]
            if len(ips) == 1:
                return ips[0], ("prior controlled-capture MAC association; "
                                "model association is tentative")
    # A generic fallback: prioritize rare messages absent from the idle baseline
    # over the frequent 44-byte background maintenance messages.
    idle = Counter((c["dst_ip"], c["opcode"], c["length"], c["hex"][:14])
                   for step in steps if step["channel"] is None
                   for c in step["all_nonpoll_requests"])
    votes: Counter[str] = Counter()
    for step in steps:
        if step["channel"] is None or not step["performed"]:
            continue
        for c in step["all_nonpoll_requests"]:
            identity = (c["dst_ip"], c["opcode"], c["length"], c["hex"][:14])
            if identity not in idle:
                votes[c["dst_ip"]] += 1
    if votes and (len(votes) == 1 or votes.most_common()[0][1] >=
                  2 * votes.most_common()[1][1]):
        return votes.most_common(1)[0][0], "inferred from non-poll messages during actions; tentative"
    return None, f"unresolved; observed IPs={sorted(observed_ips)}; votes={dict(votes)}"


def analyze(pcap: Path, doc: dict[str, Any], explicit_ip: str | None = None
            ) -> tuple[dict[str, Any], str]:
    messages, stats = extract_requests(pcap, doc["pc_mac"])
    steps: list[dict[str, Any]] = []
    for window in doc["experiment_windows"]:
        records = [m for m in messages
                   if window["start_unix_s"] <= m.timestamp <= window["end_unix_s"]]
        nonpoll = [m for m in records if not m.is_poll]
        steps.append({**window,
                      "poll_count": len(records) - len(nonpoll),
                      "all_nonpoll_requests": [candidate_summary(m) for m in nonpoll],
                      "nonpoll_by_ip": dict(Counter(m.dst_ip for m in nonpoll))})

    target, basis = choose_target(steps, doc.get("network_inventory", []),
                                  doc["gui_model_label"],
                                  explicit_ip or doc.get("target_ip_manual"))
    for row in steps:
        chosen = [m for m in row["all_nonpoll_requests"]
                  if target is None or m["dst_ip"] == target]
        row["target_nonpoll_requests"] = chosen
        row["target_nonpoll_count"] = len(chosen)

    performed = [s for s in steps if s.get("performed") and s.get("channel") in (1, 2)]
    idle_families = Counter(family_key_object(c) for s in steps if s.get("channel") is None
                            for c in s["target_nonpoll_requests"])
    family_stats: dict[tuple[str, int, str], dict[str, Any]] = {}
    for i, row in enumerate(performed):
        for c in row["target_nonpoll_requests"]:
            key = family_key_object(c)
            item = family_stats.setdefault(key, {"opcode": key[0], "length": key[1],
                                                 "header": key[2], "step_ids": set(),
                                                 "sample_count": 0,
                                                 "idle_count": idle_families[key]})
            item["step_ids"].add(i)
            item["sample_count"] += 1
    ranked_families = sorted(family_stats.values(),
                             key=lambda x: (len(x["step_ids"]),
                                            -x["idle_count"],
                                            -abs(x["sample_count"] - len(x["step_ids"]))),
                             reverse=True)
    family_rankings = [{**{k: v for k, v in d.items() if k != "step_ids"},
                        "steps_with_family": len(d["step_ids"]),
                        "coverage": f"{len(d['step_ids'])}/{len(performed)}"}
                       for d in ranked_families]

    value_tokens: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    varying_offsets: list[dict[str, Any]] = []
    if ranked_families:
        best = ranked_families[0]
        best_key = (best["opcode"], best["length"], best["header"])
        chosen: list[tuple[dict[str, Any], bytes]] = []
        for row in performed:
            matches = [c for c in row["target_nonpoll_requests"]
                       if family_key_object(c) == best_key]
            # Never force an ambiguous burst of commands into one parameter value.
            if len(matches) == 1:
                raw = bytes.fromhex(matches[0]["hex"])
                chosen.append((row, raw))
                value_tokens[str(row["channel"])][str(row["delay_ms"])].append(raw.hex(" "))
        if chosen:
            for pos in range(len(chosen[0][1])):
                tokens = sorted({raw[pos] for _, raw in chosen})
                if len(tokens) > 1:
                    varying_offsets.append({"byte_offset": pos,
                                             "distinct_values": len(tokens),
                                             "examples_hex": [f"{b:02x}" for b in tokens[:16]]})

    # Does the SAME 0x6317 mask from gain predict some field in a different
    # parameter? Check common integer scalings, but never assume a match.
    mask_tests: list[dict[str, Any]] = []
    if ranked_families and len(performed) >= 4:
        best = ranked_families[0]
        key = (best["opcode"], best["length"], best["header"])
        observations = []
        for row in performed:
            matches = [c for c in row["target_nonpoll_requests"]
                       if family_key_object(c) == key]
            if len(matches) == 1:
                observations.append((Decimal(str(row["delay_ms"])),
                                     bytes.fromhex(matches[0]["hex"])))
        if len(observations) >= 4 and len({x[0] for x in observations}) >= 4:
            size = min(len(blob) for _, blob in observations)
            for scale, unit in ((1, "ms"), (10, "0.1ms"), (100, "0.01ms"),
                                (1000, "us"), (48, "48kHz samples"),
                                (96, "96kHz samples")):
                if any((delay * scale) % 1 != 0 for delay, _ in observations):
                    continue
                numeric = [int(delay * scale) & 0xFFFF for delay, _ in observations]
                for offset in range(5, size - 3):  # exclude final 2 bytes
                    for order in ("big", "little"):
                        encoded = [int.from_bytes(blob[offset:offset + 2], order)
                                   for _, blob in observations]
                        keys = {n ^ e for n, e in zip(numeric, encoded)}
                        if len(keys) == 1:
                            mask = next(iter(keys))
                            mask_tests.append({"scale": scale, "interpretation": unit,
                                               "offset": offset, "byteorder": order,
                                               "xor_mask": f"0x{mask:04x}",
                                               "same_as_gain_mask": mask == 0x6317,
                                               "observations": len(observations),
                                               "unique_delays": len(set(d for d, _ in observations))})
    analysis = {"version": "0.5", "experiment": "input_delay_ms",
                "pcap": str(pcap), "gui_model_label": doc["gui_model_label"],
                "pc_mac": doc["pc_mac"], "pc_ip": doc.get("pc_ip"),
                "target_ip": target, "target_basis": basis,
                "preflight": doc.get("preflight", {}), "capture_stats": stats,
                "experiment_windows": steps,
                "family_rankings": family_rankings,
                "most_common_nonpoll_family_variable_offsets": varying_offsets,
                "single_command_by_channel_delay": dict(value_tokens),
                "exact_16bit_xor_mask_candidates": mask_tests,
                "disclaimer": "Intended GUI delay settings are user-recorded, not read back. "
                              "A match is correlation, not independent hardware validation."}
    lines = ["ADMARK INPUT DELAY PROBE v0.5 (PASSIVE)",
             f"Capture: {pcap.name}; frames={stats['ethernet_frames_read']} "
             f"parsed_PC_to_DSP={stats['parsed_requests']} polls={stats['poll_requests']}",
             f"GUI device: {doc['gui_model_label']}; selected IP: {target or 'UNRESOLVED'}",
             f"Selection basis: {basis}",
             f"NIC: {doc.get('selected_interface')} | PC: {doc.get('pc_ip')} / {doc['pc_mac']}",
             f"Preflight: {doc.get('preflight', {})}",
             "Settings are OPERATOR-INTENDED, not independently read from GUI.",
             "", "EACH DELAY CHANGE (target-device non-poll protocol messages):"]
    for row in steps:
        if row.get("channel") not in (1, 2):
            continue
        lines.append(f"{row['channel']}: {row.get('previous_delay_ms')} -> "
                     f"{row.get('delay_ms')} ms | performed={row['performed']} "
                     f"polls={row['poll_count']} "
                     f"nonpoll_by_ip={row['nonpoll_by_ip']} "
                     f"target_nonpoll={row['target_nonpoll_count']}")
        if not row["performed"]:
            lines.append("    SKIPPED: exclude from decoding")
            continue
        for c in row["target_nonpoll_requests"][:10]:
            lines.append(f"    frame#{c['frame_number']} {c['dst_ip']} "
                         f"type={c['opcode']} len={c['length']} "
                         f"xor_all={c['xor_all_hex']} "
                         f"last2={c['last_two_bytes_hex']}")
            lines.append(f"      {c['hex']}")
        if row["target_nonpoll_count"] > 10:
            lines.append(f"    ... {row['target_nonpoll_count'] - 10} more in analysis JSON")
    lines.extend(["", "NON-POLL MESSAGE FAMILIES (target device, ranked by action coverage):"])
    for fam in family_rankings[:8]:
        lines.append(f"  type={fam['opcode']} len={fam['length']} "
                     f"prefix={fam['header']} steps={fam['coverage']} "
                     f"idle={fam['idle_count']} count={fam['sample_count']}")
    if not family_rankings:
        lines.append("  NONE: check GUI connection, chosen NIC, or GUI operation.")
    lines += ["", "VARIABLE BYTE OFFSETS IN MOST FREQUENT ACTION FAMILY:",
              "  " + json.dumps(varying_offsets),
              "", "EXACT 16-BIT XOR ENCODING CANDIDATES:"]
    if mask_tests:
        for v in sorted(mask_tests, key=lambda z: (not z["same_as_gain_mask"],
                                                        z["offset"], z["scale"]))[:12]:
            lines.append("  " + json.dumps(v))
    else:
        lines.append("  None across >=4 distinct delays. Does NOT rule out 32-bit/float/lookup encodings.")
    lines.extend(["", "NEXT: Upload this .report.txt and .analysis.json. "
                  "Retain .pcap locally if deeper analysis is needed."])
    return analysis, "\n".join(lines) + "\n"


def family_key_object(row: dict[str, Any]) -> tuple[str, int, str]:
    raw = bytes.fromhex(row["hex"])
    return (row["opcode"], row["length"], raw[:5].hex(" "))


def process_capture(pcap: Path, doc: dict[str, Any], explicit_ip: str | None = None
                    ) -> tuple[Path, Path]:
    prefix = pcap.with_suffix("")
    outputs = paths_for(prefix)
    data, report = analyze(pcap, doc, explicit_ip)
    outputs["analysis.json"].write_text(json.dumps(data, indent=2), encoding="utf-8")
    outputs["report.txt"].write_text(report, encoding="utf-8")
    return outputs["report.txt"], outputs["analysis.json"]


def run_live(args: argparse.Namespace) -> None:
    if not args.iface:
        raise SystemExit("Specify --iface (use --list-ifaces to list interfaces).")
    prefix = Path(args.prefix or f"admark_delay_{datetime.now().strftime('%Y%m%d_%H%M%S')}")
    paths = paths_for(prefix)
    if any(p.exists() for p in paths.values()):
        raise SystemExit("Output filename already exists; supply --prefix with a new name.")
    paths["pcap"].parent.mkdir(parents=True, exist_ok=True)
    session = CaptureSession(args.iface, paths["pcap"], max_per_step=60000)
    print(f"Interface: {args.iface} | PC: {session.pc_ip} ({session.pc_mac})")
    if not apipa(session.pc_ip):
        raise SystemExit("Wrong adapter: select the Ethernet adapter with a 169.254.x.x IP.")
    print(f"GUI model: {args.model}. The script does not send packets or control the GUI.")
    print("Set INPUT 1 and INPUT 2 DELAY to 0 ms, select unit MILLISECONDS, "
          "and UNLINK the input channels. Do not change other settings.")
    print("If your GUI has no INPUT DELAY control, quit; do not substitute another parameter.")
    input("Open the GUI, select the chosen DSP, configure INPUT 1 and 2 as above, "
          "then press ENTER once to begin: ")
    steps: list[dict[str, Any]] = []
    health: dict[str, Any] = {}
    plan = ([(1, target) for target in INPUT1] +
            ([] if args.input1_only else [(2, target) for target in INPUT2]))
    state = {1: "0", 2: "0"}
    try:
        session.start()
        session.begin("PREFLIGHT idle")
        time.sleep(args.preflight)
        pre = session.end()
        health = preflight(pre.records, session.pc_mac)
        print(f"Preflight: {health['pc_to_dsp_frames']} PC->DSP payloads, "
              f"{health['poll_candidate_frames']} polls; DSP IPs={health['dst_ips']}")
        if not health["passed"]:
            print("WRONG INTERFACE OR NO DSP TRAFFIC — stopping before GUI experiments. "
                  "Check your Ethernet adapter.", file=sys.stderr)
            return
        if args.target_ip and args.target_ip not in health["dst_ips"]:
            print(f"Requested --target-ip {args.target_ip} was not seen. "
                  "Stopping before experiments.", file=sys.stderr)
            return
        session.begin("IDLE baseline; touch nothing")
        time.sleep(args.baseline)
        baseline = session.end()
        steps.append({"name": baseline.name, "channel": None,
                      "start_unix_s": baseline.start, "end_unix_s": baseline.end,
                      "performed": False, "captured_frames": len(baseline.records)})
        total = len(plan)
        for number, (channel, value) in enumerate(plan, 1):
            if channel == 2 and (number == 1 or plan[number - 2][0] != 2):
                print("\n=== SWITCH CHANNEL ONCE ===")
                input("Select INPUT 2 delay in the GUI (unlink channels; keep INPUT 1 "
                      "unchanged; INPUT 2 must start at 0 ms). Press ENTER when ready: ")
            old = state[channel]
            print(f"\n[{number}/{total}]  INPUT {channel}: SET DELAY TO {value} ms "
                  f"(currently expected {old} ms)", flush=True)
            print("Change ONLY the delay shown above; press ENTER when DONE. "
                  "Type 's' to SKIP (if unsupported/missed), 'q' to finish.", flush=True)
            label = f"{args.model} Input{channel} delay {old}->{value} ms"
            session.begin(label)   # capture starts BEFORE user changes GUI value
            reply = input("DONE [Enter] / SKIP [s] / QUIT [q]: ").strip().lower()
            completed_at = time.time()
            if reply not in ("", "s", "skip", "q", "quit"):
                print("Unexpected input: this step is marked unverified. "
                      "Use only Enter, s, or q.")
            time.sleep(args.settle)
            ended = session.end()
            performed = reply == ""
            steps.append({"name": label, "channel": channel, "delay_ms": value,
                          "previous_delay_ms": old, "performed": performed,
                          "user_input": reply, "start_unix_s": ended.start,
                          "user_finished_unix_s": completed_at,
                          "end_unix_s": ended.end,
                          "captured_frames": len(ended.records),
                          "dropped_from_memory": ended.dropped_from_memory})
            if performed:
                state[channel] = value
            elif reply in ("s", "skip"):
                print("Skipped: keep the actual GUI value unchanged, or quit and restart "
                      "if you accidentally changed it.")
            if reply in ("q", "quit"):
                break
    except (KeyboardInterrupt, EOFError):
        print("\nExperiment interrupted. Saving all completed steps.")
    finally:
        if session.current is not None:
            ended = session.end()
            steps.append({"name": ended.name, "channel": None, "performed": False,
                          "incomplete": True, "start_unix_s": ended.start,
                          "end_unix_s": ended.end})
        session.stop()
        doc = {"version": "0.5", "mode": "input_delay_probe",
               "pc_mac": session.pc_mac, "pc_ip": session.pc_ip,
               "selected_interface": str(args.iface),
               "gui_model_label": args.model, "target_ip_manual": args.target_ip,
               "preflight": health, "pcap": str(paths["pcap"]),
               "total_frames": session.total_packets,
               "network_inventory": session.inventory.snapshot(),
               "experiment_windows": steps}
        paths["session.json"].write_text(json.dumps(doc, indent=2), encoding="utf-8")
        if health.get("passed") and len(steps) > 1:
            print("\nAnalyzing protocol messages...", flush=True)
            try:
                report_path, json_path = process_capture(paths["pcap"], doc)
                print(f"\nUPLOAD THESE FILES:\n  {report_path}\n  {json_path}")
            except Exception as err:
                print(f"Analysis failed: {err}; the PCAP and session JSON are saved.",
                      file=sys.stderr)
                raise
        else:
            print(f"Saved capture diagnostics: {paths['pcap']} and {paths['session.json']}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Passive ADMARK input delay (ms) protocol probe")
    parser.add_argument("--list-ifaces", action="store_true", help="List capture interfaces")
    parser.add_argument("--iface", help='APIPA adapter name, e.g. "Ethernet"')
    parser.add_argument("--model", choices=("AD42", "AD442"), default="AD42")
    parser.add_argument("--target-ip", help="Optional known IP of the selected GUI DSP")
    parser.add_argument("--input1-only", action="store_true", help="Skip the Input 2 comparison")
    parser.add_argument("--preflight", type=float, default=3.0)
    parser.add_argument("--baseline", type=float, default=3.0)
    parser.add_argument("--settle", type=float, default=0.7,
                        help="Seconds of post-change capture (default: 0.7)")
    parser.add_argument("--prefix", help="Custom output prefix")
    parser.add_argument("--analyze", help="Reanalyze prior .pcap with matching .session.json")
    parser.add_argument("--session", help="Session JSON to use with --analyze")
    args = parser.parse_args()
    if args.list_ifaces:
        show_interfaces()
        return
    if args.preflight <= 0 or args.baseline <= 0 or args.settle < 0:
        parser.error("--preflight and --baseline must be > 0, --settle >= 0")
    if args.analyze:
        pcap = Path(args.analyze)
        docpath = Path(args.session or str(pcap.with_suffix("")) + ".session.json")
        if not pcap.is_file() or not docpath.is_file():
            parser.error(f"Need existing PCAP {pcap} and session JSON {docpath}")
        doc = json.loads(docpath.read_text(encoding="utf-8"))
        report_path, json_path = process_capture(pcap, doc, args.target_ip)
        print(f"REPORT: {report_path}\nJSON:   {json_path}")
    else:
        run_live(args)


if __name__ == "__main__":
    main()
