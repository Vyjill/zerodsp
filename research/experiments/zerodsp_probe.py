#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = ["scapy"]
# ///
"""ADMARK PROTOCOL PROBE — baseline v0.1 (2026-09-19)

PURPOSE
    Collect evidence for reverse-engineering the Ethernet protocol used by an
    Admark AD42 and AD442 under control of their GUI. This version does NOT
    decode commands or send control packets.

DESIGN / MODULE BOUNDARIES
    PacketDecoder      Scapy frame -> small, protocol-agnostic PacketRecord.
    CaptureSession     Background live capture; PCAP recording; timed labels.
    NetworkInventory   Identify the PC by its selected NIC's MAC; discover
                       other MAC/IP pairs from observed Ethernet/IP/ARP.
    ExperimentAnalyzer Compare PC->device payloads across labeled GUI actions;
                       show candidate changed byte offsets and traffic counts.
    run_live / run_offline  Guided experiments / existing-PCAP inventory.

WORKFLOW
    1. Select the directly connected Ethernet NIC (--list-ifaces, --iface).
    2. Start the GUI. Run an idle baseline, then perform ONE GUI change at a
       time when prompted. The packet sniffer runs throughout the prompts.
    3. Compare application payloads by direction, transport ports and size.
       An AD42/AD442 label is only inferred when the corresponding GUI action
       clearly addresses a distinct MAC; APIPA alone cannot identify a model.
    4. Save complete traffic as PCAP, plus a JSON report for the next version.

IMPORTANT ASSUMPTIONS / LIMITATIONS
    APIPA is 169.254.0.0/16, not all 169.x.x.x addresses. The PC is identified
    by the chosen interface's actual MAC, not an assumed IP. For TCP, packet
    payloads are not necessarily complete application messages: stream
    reassembly, binary field decoding, and checksum inference are FUTURE work.
    Changed bytes are hints, not confirmed parameter fields. This version
    never sends packets and never changes DSP settings by itself.

SETUP / RUN
    Windows: install Npcap (with WinPcap-compatible API), then
             py -m pip install scapy
             py zerodsp_probe.py --list-ifaces
             py zerodsp_probe.py --iface "<Ethernet interface name>"
    Linux:   python3 -m pip install scapy
             sudo python3 zerodsp_probe.py --iface eth0
    Offline: python zerodsp_probe.py --read-pcap old_capture.pcapng
             (Scapy can read many pcapng files; no GUI-action labels offline.)

FUTURE BASELINE
    Preserve PacketRecord, labeled experiment boundaries, and saved PCAP/JSON
    when adding TCP stream reassembly, device identity fingerprints, parameter
    encoders, command dictionaries, and optional active device control.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from datetime import datetime
import ipaddress
import json
from pathlib import Path
import threading
import time
from typing import Any

try:
    from scapy.all import (
        ARP, Ether, IP, IPv6, TCP, UDP, AsyncSniffer, PcapReader, PcapWriter,
        conf, get_if_addr, get_if_hwaddr, show_interfaces,
    )
except ImportError as exc:
    raise SystemExit("Missing Scapy. Install it with: python -m pip install scapy") from exc


APIPA = ipaddress.ip_network("169.254.0.0/16")
MAX_EXAMPLES = 6


def normalize_mac(value: str) -> str:
    return value.strip().lower().replace("-", ":")


def apipa(value: str) -> bool:
    try:
        return ipaddress.ip_address(value) in APIPA
    except ValueError:
        return False


def unicast_mac(value: str) -> bool:
    try:
        first = int(normalize_mac(value).split(":")[0], 16)
        return not (first & 1)
    except (ValueError, IndexError):
        return False


@dataclass(frozen=True)
class PacketRecord:
    timestamp: float
    src_mac: str
    dst_mac: str
    src_ip: str = ""
    dst_ip: str = ""
    protocol: str = "OTHER"
    sport: int = 0
    dport: int = 0
    payload: bytes = b""
    frame_length: int = 0

    @property
    def flow(self) -> tuple[str, str, str, int, int]:
        return self.src_mac, self.dst_mac, self.protocol, self.sport, self.dport


class PacketDecoder:
    """Extract observable fields; do not guess the application's format."""

    @staticmethod
    def decode(pkt: Any) -> PacketRecord | None:
        if Ether not in pkt:
            return None
        eth = pkt[Ether]
        src_ip = dst_ip = ""
        protocol = "ETHERNET"
        sport = dport = 0
        payload = b""

        if ARP in pkt:
            arp = pkt[ARP]
            src_ip = str(arp.psrc)
            dst_ip = str(arp.pdst)
            protocol = "ARP"
        elif IP in pkt or IPv6 in pkt:
            layer = pkt[IP] if IP in pkt else pkt[IPv6]
            src_ip = str(layer.src)
            dst_ip = str(layer.dst)
            protocol = "IP" if IP in pkt else "IPv6"
            if TCP in pkt:
                l4 = pkt[TCP]
                protocol = "TCP"
                sport, dport = int(l4.sport), int(l4.dport)
                payload = bytes(l4.payload)
            elif UDP in pkt:
                l4 = pkt[UDP]
                protocol = "UDP"
                sport, dport = int(l4.sport), int(l4.dport)
                payload = bytes(l4.payload)

        return PacketRecord(
            timestamp=float(pkt.time),
            src_mac=normalize_mac(str(eth.src)),
            dst_mac=normalize_mac(str(eth.dst)),
            src_ip=src_ip,
            dst_ip=dst_ip,
            protocol=protocol,
            sport=sport,
            dport=dport,
            payload=payload,
            frame_length=len(pkt),
        )


@dataclass
class Experiment:
    name: str
    start: float
    end: float = 0.0
    records: list[PacketRecord] = field(default_factory=list)
    dropped_from_memory: int = 0


class CaptureSession:
    """Continuously sniff and save PCAP; label only selected time windows."""

    def __init__(self, iface: str, pcap_path: Path, max_per_step: int = 100_000):
        self.iface = iface
        self.pc_mac = normalize_mac(get_if_hwaddr(iface))
        self.pc_ip = str(get_if_addr(iface))
        self.pcap_path = pcap_path
        self.max_per_step = max_per_step
        self.experiments: list[Experiment] = []
        self.inventory = NetworkInventory(self.pc_mac, self.pc_ip)
        self.total_packets = 0
        self.current: Experiment | None = None
        self.lock = threading.Lock()
        self.writer: Any = None
        self.sniffer: Any = None

    def _on_packet(self, pkt: Any) -> None:
        record = PacketDecoder.decode(pkt)
        with self.lock:
            self.total_packets += 1
            if self.writer is not None:
                self.writer.write(pkt)  # retains complete packets, not just examples
            if record is None:
                return
            self.inventory.observe(record)
            if self.current is not None:
                if len(self.current.records) < self.max_per_step:
                    self.current.records.append(record)
                else:
                    self.current.dropped_from_memory += 1

    def start(self) -> None:
        self.pcap_path.parent.mkdir(parents=True, exist_ok=True)
        self.writer = PcapWriter(str(self.pcap_path), sync=False)
        try:
            # No BPF filter: proprietary EtherTypes and discovery frames matter.
            self.sniffer = AsyncSniffer(iface=self.iface, prn=self._on_packet, store=False)
            self.sniffer.start()
            time.sleep(0.3)
            if not self.sniffer.running:
                raise RuntimeError("Sniffer did not start")
        except Exception:
            self.writer.close()
            self.writer = None
            raise

    def begin(self, name: str) -> Experiment:
        with self.lock:
            if self.current is not None:
                raise RuntimeError("An experiment is already running")
            exp = Experiment(name=name, start=time.time())
            self.experiments.append(exp)
            self.current = exp
            return exp

    def end(self) -> Experiment:
        with self.lock:
            if self.current is None:
                raise RuntimeError("No experiment is running")
            self.current.end = time.time()
            result = self.current
            self.current = None
            return result

    def stop(self) -> None:
        # Stop the capture BEFORE closing the writer (the callback uses it).
        if self.sniffer is not None and self.sniffer.running:
            self.sniffer.stop()
        if self.writer is not None:
            self.writer.close()
            self.writer = None


class NetworkInventory:
    """Observe EVERY frame with bounded per-peer state; never infer model by IP order."""

    def __init__(self, pc_mac: str, pc_ip: str):
        self.pc_mac, self.pc_ip = pc_mac, pc_ip
        self.peers: dict[str, dict[str, Any]] = {}

    def observe(self, record: PacketRecord) -> None:
        for mac, ip in ((record.src_mac, record.src_ip),
                        (record.dst_mac, record.dst_ip)):
            if mac == self.pc_mac or not unicast_mac(mac):
                continue
            peer = self.peers.setdefault(mac, {"mac": mac, "ips": set(),
                                               "tx_frames": 0, "rx_frames": 0})
            if ip and ip not in ("0.0.0.0", "255.255.255.255"):
                if not ipaddress.ip_address(ip).is_multicast:
                    peer["ips"].add(ip)
            if record.src_mac == mac:
                peer["tx_frames"] += 1
            if record.dst_mac == mac:
                peer["rx_frames"] += 1

    def snapshot(self) -> list[dict[str, Any]]:
        return [
            {"mac": peer["mac"], "ips": sorted(peer["ips"]),
             "has_apipa": any(apipa(ip) for ip in peer["ips"]),
             "tx_frames": peer["tx_frames"], "rx_frames": peer["rx_frames"]}
            for peer in sorted(self.peers.values(), key=lambda p: p["mac"])
        ]


class ExperimentAnalyzer:
    """Look for command candidates, never claim to have decoded a command."""

    def __init__(self, pc_mac: str):
        self.pc_mac = pc_mac

    def outgoing(self, experiment: Experiment) -> list[PacketRecord]:
        return [r for r in experiment.records
                if r.src_mac == self.pc_mac and r.protocol in ("TCP", "UDP")
                and r.payload and unicast_mac(r.dst_mac)]

    @staticmethod
    def grouped(records: list[PacketRecord]) -> dict[tuple[Any, ...], list[bytes]]:
        result: dict[tuple[Any, ...], list[bytes]] = defaultdict(list)
        observed: dict[tuple[Any, ...], set[bytes]] = defaultdict(set)
        for r in records:
            if r.payload and r.payload not in observed[r.flow]:
                observed[r.flow].add(r.payload)
                result[r.flow].append(r.payload)
        return result

    @staticmethod
    def changed_offsets(a: bytes, b: bytes) -> list[int]:
        if len(a) != len(b):
            return []
        return [i for i, (x, y) in enumerate(zip(a, b)) if x != y]

    def analyze(self, current: Experiment, baseline: Experiment | None,
                previous: Experiment | None) -> dict[str, Any]:
        packets = self.outgoing(current)
        base = self.grouped(self.outgoing(baseline)) if baseline else {}
        prev = self.grouped(self.outgoing(previous)) if previous else {}
        per_target: Counter[str] = Counter(r.dst_mac for r in packets)
        novel_per_target: Counter[str] = Counter()
        examples: list[dict[str, Any]] = []
        seen: set[tuple[Any, ...]] = set()

        for r in packets:
            identity = (r.flow, r.payload)
            if identity in seen:
                continue
            seen.add(identity)
            # A novel payload is only different from observed baseline bytes;
            # this is not proof that it represents the GUI action.
            novel = r.payload not in base.get(r.flow, ())
            if novel:
                novel_per_target[r.dst_mac] += 1
            if not novel or len(examples) >= MAX_EXAMPLES:
                continue
            comparisons = [b for b in prev.get(r.flow, ()) if len(b) == len(r.payload)]
            same_length = min(comparisons,
                              key=lambda b: len(self.changed_offsets(b, r.payload)),
                              default=None)
            diff = self.changed_offsets(same_length, r.payload) if same_length is not None else []
            examples.append({
                "dst_mac": r.dst_mac, "dst_ip": r.dst_ip,
                "transport": r.protocol, "src_port": r.sport, "dst_port": r.dport,
                "payload_length": len(r.payload),
                "payload_hex_prefix": r.payload[:96].hex(" "),
                "payload_truncated": len(r.payload) > 96,
                "relative_to_previous_step": (
                    {"changed_byte_offsets": diff[:32], "total_changed_bytes": len(diff)}
                    if same_length is not None else None
                ),
            })
        return {
            "step": current.name,
            "start_unix_s": current.start,
            "end_unix_s": current.end,
            "duration_seconds": round(current.end - current.start, 2),
            "packets_in_step": len(current.records) + current.dropped_from_memory,
            "packets_held_in_memory": len(current.records),
            "dropped_from_memory": current.dropped_from_memory,
            "outgoing_payload_packets_by_mac": dict(per_target),
            "distinct_payloads_not_in_baseline_by_mac": dict(novel_per_target),
            "samples": examples,
        }


def print_step(report: dict[str, Any]) -> None:
    print(f"\n[{report['step']}] {report['packets_in_step']} frames / "
          f"{report['duration_seconds']} s")
    print("  PC -> peer payload frames:",
          report["outgoing_payload_packets_by_mac"] or "none detected")
    print("  Distinct payloads not seen in idle baseline:",
          report["distinct_payloads_not_in_baseline_by_mac"] or "none detected")
    for sample in report["samples"]:
        target = f"{sample['dst_mac']} ({sample['dst_ip']})"
        print(f"  {sample['transport']} {sample['src_port']} -> "
              f"{sample['dst_port']} | {target} | {sample['payload_length']} bytes")
        print("    hex:", sample["payload_hex_prefix"],
              "..." if sample["payload_truncated"] else "")
        if sample["relative_to_previous_step"] is not None:
            comparison = sample["relative_to_previous_step"]
            print("    closest previous same-flow/same-length payload:",
                  comparison["total_changed_bytes"], "different bytes; offsets",
                  comparison["changed_byte_offsets"])
    if report["dropped_from_memory"]:
        print("  WARNING: step reached memory cap; complete traffic is still in PCAP.")


def model_hints(step_reports: list[dict[str, Any]]) -> dict[str, Any]:
    """Infer tentative model mapping ONLY from distinct unicast step targets."""
    result: dict[str, Any] = {}
    for model in ("AD42", "AD442"):
        candidates = Counter()
        for report in step_reports:
            if report["step"].startswith(model + " "):
                candidates.update(report["distinct_payloads_not_in_baseline_by_mac"])
        if len(candidates) == 1:
            result[model] = {"candidate_mac": next(iter(candidates)),
                             "basis": "sole peer with baseline-novel PC payloads during labeled actions",
                             "certainty": "tentative; verify against GUI or additional captures"}
        else:
            result[model] = {"candidate_mac": None,
                             "basis": "no unique destination in labeled actions",
                             "observed_targets": dict(candidates)}
    if (result["AD42"]["candidate_mac"] and
        result["AD42"]["candidate_mac"] == result["AD442"]["candidate_mac"]):
        result["warning"] = "Both model labels point to one MAC; mapping is not established."
    return result


def print_inventory(peers: list[dict[str, Any]]) -> None:
    print("\nObserved non-PC MAC addresses (not necessarily all DSPs):")
    if not peers:
        print("  None. Check NIC selection, cable, capture permissions, and GUI activity.")
    for peer in peers:
        print(f"  {peer['mac']} IPs={peer['ips']} APIPA={peer['has_apipa']} "
              f"sent={peer['tx_frames']} received={peer['rx_frames']}")


def guided_action(session: CaptureSession, title: str, instruction: str,
                  analyzer: ExperimentAnalyzer, baseline: Experiment,
                  previous: Experiment | None) -> tuple[Experiment, dict[str, Any]]:
    print(f"\nNEXT: {title}\n{instruction}")
    input("Press ENTER to START recording this action; then perform the GUI change. ")
    session.begin(title)
    input("Perform the change now. Press ENTER when complete (after ~2 s of idle). ")
    step = session.end()
    report = analyzer.analyze(step, baseline, previous)
    print_step(report)
    return step, report


def run_live(args: argparse.Namespace) -> None:
    iface = args.iface or conf.iface
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    pcap_path = Path(args.output or f"admark_{stamp}.pcap")
    report_path = pcap_path.with_suffix(".json")
    session = CaptureSession(iface, pcap_path, max_per_step=args.max_per_step)
    print(f"Selected NIC: {iface}\nPC MAC: {session.pc_mac}\n"
          f"PC IPv4: {session.pc_ip} (APIPA: {apipa(session.pc_ip)})")
    print("WARNING: Disconnect/mute audio outputs and save your DSP configuration "
          "before testing gain changes.")
    print("If the PC MAC/IP is wrong, exit and choose another --iface.")
    input("Open the GUI and select AD42. Prepare Input 1 at -10 dB, then ENTER. ")

    analyzer = ExperimentAnalyzer(session.pc_mac)
    reports: list[dict[str, Any]] = []
    try:
        session.start()
        print(f"\nRecording ALL Ethernet traffic to {pcap_path}")
        print(f"Idle baseline: do not touch the GUI for {args.baseline_seconds} seconds.")
        baseline = session.begin("IDLE baseline")
        time.sleep(args.baseline_seconds)
        session.end()
        print(f"Baseline captured: {len(baseline.records)} frames")

        previous: Experiment | None = baseline
        plan = [
            ("AD42 input1 -10 to -11 dB",
             "In the AD42 window, change ONLY Input 1 gain: -10 -> -11 dB."),
            ("AD42 input1 -11 to -12 dB",
             "In the AD42 window, change ONLY Input 1 gain: -11 -> -12 dB."),
            ("AD42 input1 -12 to -10 dB",
             "In the AD42 window, restore ONLY Input 1 gain: -12 -> -10 dB."),
            ("AD442 input1 -10 to -11 dB",
             "Select AD442. Prepare Input 1 at -10 dB BEFORE starting this step; "
             "then change ONLY its Input 1 gain: -10 -> -11 dB."),
        ]
        for title, instruction in plan:
            previous, report = guided_action(session, title, instruction,
                                              analyzer, baseline, previous)
            reports.append(report)
    except KeyboardInterrupt:
        print("\nInterrupted: saving all captured traffic and available results.")
    finally:
        if session.current is not None:
            session.end()
        session.stop()

        peers = session.inventory.snapshot()
        hints = model_hints(reports)
        print_inventory(peers)
        print("\nTentative model mapping:", json.dumps(hints, indent=2))
        report_doc = {
            "version": "0.1", "mode": "live", "selected_interface": str(iface),
            "pc_mac": session.pc_mac, "pc_ip": session.pc_ip,
            "pc_apipa": apipa(session.pc_ip), "total_frames": session.total_packets,
            "pcap": str(pcap_path), "devices": peers, "experiments": reports,
            "experiment_windows": [
                {"step": exp.name, "start_unix_s": exp.start,
                 "end_unix_s": exp.end, "packets_held_in_memory": len(exp.records),
                 "dropped_from_memory": exp.dropped_from_memory}
                for exp in session.experiments
            ],
            "tentative_model_mapping": hints,
            "limitations": [
                "Only unicast TCP/UDP packet payloads are compared, not TCP streams.",
                "Baseline-novel payload bytes are correlation clues, not decoded commands.",
                "Device model assignments must be verified independently.",
                "In-memory packet caps may truncate statistics; PCAP retains full traffic.",
            ],
        }
        report_path.write_text(json.dumps(report_doc, indent=2), encoding="utf-8")
        print(f"\nSaved: {pcap_path} and {report_path}")


def run_offline(args: argparse.Namespace) -> None:
    # Offline captures do not contain GUI-action labels; inventory only.
    if not args.pc_mac:
        raise SystemExit("Offline mode requires --pc-mac (your PC's Ethernet MAC).")
    pc_mac = normalize_mac(args.pc_mac)
    inventory = NetworkInventory(pc_mac, "")
    count = 0
    with PcapReader(args.read_pcap) as reader:
        for pkt in reader:
            count += 1
            rec = PacketDecoder.decode(pkt)
            if rec is not None:
                inventory.observe(rec)
            if count % 100_000 == 0:
                print(f"Read {count:,} frames...", flush=True)
    print(f"Read {count:,} frames for inventory")
    print_inventory(inventory.snapshot())
    print("For timestamp-labeled GUI comparisons, use live guided mode in v0.1.")


def main() -> None:
    parser = argparse.ArgumentParser(description="AD42/AD442 Ethernet protocol probe")
    parser.add_argument("--list-ifaces", action="store_true", help="List interfaces and exit")
    parser.add_argument("--iface", help="Directly connected Ethernet interface name")
    parser.add_argument("--output", help="Output PCAP path; JSON report uses the same stem")
    parser.add_argument("--baseline-seconds", type=float, default=8.0)
    parser.add_argument("--max-per-step", type=int, default=100_000)
    parser.add_argument("--read-pcap", help="Read an existing PCAP/PCAPNG (inventory only)")
    parser.add_argument("--pc-mac", help="PC Ethernet MAC for offline inventory")
    args = parser.parse_args()
    if args.list_ifaces:
        show_interfaces()
    elif args.read_pcap:
        run_offline(args)
    else:
        if args.baseline_seconds <= 0 or args.max_per_step < 1:
            parser.error("--baseline-seconds and --max-per-step must be positive")
        run_live(args)


if __name__ == "__main__":
    main()
