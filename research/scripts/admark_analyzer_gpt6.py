#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = []
# ///
"""
Offline DSP protocol explorer. Python 3.9+, TShark required.

Outputs:
    report.md       Human-readable findings
    analysis.json   Structured findings
    packets.csv     TCP/UDP packet metadata and complete payload hex
    streams/*.bin   Reassembled TCP spans; capture gaps are NOT filled

Important:
    UDP datagrams are natural analysis units, not necessarily application messages.
    TCP segments are NOT application messages.
    Proposed TCP framing and field meanings are hypotheses, not a decoder.

Memory use scales with captured TCP/UDP payload size.
"""
import argparse
import collections as C
import csv
import ipaddress
import json
import math
import re
import shutil
import statistics
import subprocess
import tempfile
from pathlib import Path


FIELDS = [
    "frame.number", "frame.time_epoch", "frame.len", "frame.cap_len",
    "frame.protocols", "eth.src", "eth.dst",
    "ip.src", "ip.dst", "ipv6.src", "ipv6.dst",
    "arp.src.proto_ipv4", "arp.src.hw_mac",
    "udp.srcport", "udp.dstport", "udp.payload",
    "tcp.srcport", "tcp.dstport", "tcp.stream", "tcp.seq_raw",
    "tcp.flags.syn", "tcp.flags.ack", "tcp.payload",
    "tcp.analysis.retransmission",
    "tcp.analysis.fast_retransmission", "tcp.analysis.out_of_order",
]
SAMPLE_LIMIT = 3000


def top(counter, n=10):
    return [{"value": str(k), "count": v} for k, v in counter.most_common(n)]


def preview(data, n=48):
    return data[:n].hex(" ") + (" ..." if len(data) > n else "")


def strings(data):
    # ASCII and a simple UTF-16LE approximation.
    found = re.findall(rb"[\x20-\x7e]{5,}", data)
    found += [
        x.replace(b"\0", b"")
        for x in re.findall(rb"(?:[\x20-\x7e]\x00){5,}", data)
    ]
    return [x.decode("ascii")[:200] for x in found]


def model_clues(data):
    text = data.replace(b"\0", b"").decode("latin1")
    return sorted(set(
        m.group(0).upper()
        for m in re.finditer(
            r"(?<![A-Za-z0-9])(?:ADMARK|AD[\s_-]*442|AD[\s_-]*42)"
            r"(?![A-Za-z0-9])", text, re.I
        )
    ))


def ip_kind(ip):
    try:
        a = ipaddress.ip_address(ip)
        if a.version == 4 and a in ipaddress.ip_network("169.254.0.0/16"):
            return "APIPA / IPv4 link-local"
        if a.is_multicast:
            return "multicast"
        if ip == "255.255.255.255":
            return "limited broadcast"
        if a.is_link_local:
            return "link-local"
        if a.is_private:
            return "private"
        return "other"
    except ValueError:
        return "unknown"


def individual_mac(mac):
    try:
        return bool(mac) and not (int(mac.split(":")[0], 16) & 1)
    except ValueError:
        return False


def is_group_destination(ip, mac):
    try:
        multicast = ipaddress.ip_address(ip).is_multicast
    except ValueError:
        multicast = False
    return multicast or ip in {
        "255.255.255.255", "169.254.255.255"
    } or (bool(mac) and not individual_mac(mac))


def percentile(values, fraction):
    if not values:
        return None
    return sorted(values)[int((len(values) - 1) * fraction)]


def numeric_views(data):
    """Alternative interpretations only; not claims about field meaning."""
    if len(data) not in (1, 2, 4):
        return {}
    out = {"unsigned_LE": int.from_bytes(data, "little")}
    if len(data) > 1:
        out["unsigned_BE"] = int.from_bytes(data, "big")
    return out


def analyze_units(units):
    """
    Analyze UDP datagrams or tentatively framed TCP messages.
    Sample only the beginning to keep computation/report size manageable.
    """
    sample = units[:SAMPLE_LIMIT]
    if not sample:
        return {}
    sizes = C.Counter(map(len, units))
    out = {
        "unit_count": len(units),
        "units_examined_for_structure": len(sample),
        "size_distribution": top(sizes),
        "leading_4_bytes": top(C.Counter(x[:4].hex(" ") for x in sample)),
        "unique_sample_units": len(set(sample)),
        "examples_hex": [preview(x) for x in list(dict.fromkeys(sample))[:4]],
    }

    byte_counts = C.Counter()
    for x in sample:
        byte_counts.update(x[:4096])
    total = sum(byte_counts.values())
    out["sample_byte_entropy_bits"] = round(
        -sum((n / total) * math.log2(n / total)
             for n in byte_counts.values()), 3
    ) if total else 0

    out["readable_strings"] = top(C.Counter(
        s for x in sample for s in strings(x)
    ), 20)
    out["model_clues"] = sorted({
        clue for x in sample for clue in model_clues(x)
    })

    if len(sample) < 2:
        return out

    shortest = min(map(len, sample))
    header_size = min(24, shortest)
    prefix = bytearray()
    for offset in range(min(shortest, 64)):
        values = {x[offset] for x in sample}
        if len(values) != 1:
            break
        prefix.append(next(iter(values)))
    out["common_prefix_up_to_64_bytes"] = bytes(prefix).hex(" ")
    out["first_bytes"] = []
    for offset in range(header_size):
        counts = C.Counter(x[offset] for x in sample)
        value, count = counts.most_common(1)[0]
        out["first_bytes"].append({
            "offset": offset,
            "distinct_values": len(counts),
            "most_common_hex": f"{value:02x}",
            "most_common_percent": round(100 * count / len(sample), 1),
        })

    # Test field hypotheses, avoiding constant-length "length" coincidences.
    length_fields = []
    counters = []
    for offset in range(min(16, shortest)):
        for width in (1, 2, 4):
            if offset + width > shortest:
                continue
            for endian in (("little",) if width == 1 else ("little", "big")):
                values = [
                    int.from_bytes(x[offset:offset + width], endian)
                    for x in sample
                ]
                base = {"offset": offset, "width": width, "endian": endian}
                if len(sample) >= 5 and len({len(x) for x in sample}) >= 2:
                    for name, adjustment in (
                        ("total_unit_length", 0),
                        ("bytes_after_this_field", offset + width),
                    ):
                        matches = sum(
                            v == len(x) - adjustment
                            for v, x in zip(values, sample)
                        )
                        ratio = matches / len(sample)
                        if ratio >= .9:
                            length_fields.append({
                                **base, "meaning": name,
                                "match_percent": round(ratio * 100, 1),
                            })
                if len(sample) >= 6 and len(set(values)) >= 4:
                    modulus = 1 << (8 * width)
                    steps = C.Counter(
                        (b - a) % modulus for a, b in zip(values, values[1:])
                    )
                    step, count = steps.most_common(1)[0]
                    ratio = count / (len(values) - 1)
                    if step and ratio >= .85:
                        counters.append({
                            **base, "step_modulo_field_width": step,
                            "match_percent": round(100 * ratio, 1),
                        })
    out["possible_length_fields"] = sorted(
        length_fields, key=lambda x: -x["match_percent"]
    )[:12]
    out["possible_counters"] = sorted(
        counters, key=lambda x: -x["match_percent"]
    )[:8]

    # Compare each unit with the previous unit of the same length.
    previous = {}
    changes = []
    changed_offsets = C.Counter()
    for index, data in enumerate(sample):
        old = previous.get(len(data))
        previous[len(data)] = (index, data)
        if old is None or old[1] == data:
            continue
        old_index, before = old
        offsets = [i for i, (a, b) in enumerate(zip(before, data)) if a != b]
        changed_offsets.update(offsets)
        if len(offsets) <= 12 and len(changes) < 10:
            lo, hi = offsets[0], offsets[-1] + 1
            item = {
                "unit_indices_0_based": [old_index, index],
                "unit_length": len(data),
                "changed_offsets": offsets,
                "before": preview(before[lo:hi], 32),
                "after": preview(data[lo:hi], 32),
            }
            if hi - lo in (1, 2, 4):
                item["before_as_integers"] = numeric_views(before[lo:hi])
                item["after_as_integers"] = numeric_views(data[lo:hi])
            changes.append(item)
    out["frequently_changed_offsets_same_length"] = top(changed_offsets, 16)
    out["small_change_examples"] = changes
    return out


def reassemble(records):
    """
    Reassemble one TCP direction using raw sequence numbers.
    Handles duplicate/overlapping data and preserves gaps as separate spans.
    Assumes the direction covers less than 2 GiB of sequence space.
    """
    if not records:
        return [], {"gap_count": 0, "missing_bytes": 0,
                    "overlap_bytes": 0, "conflicting_overlap_bytes": 0}
    anchor = records[0]["seq"]
    segments = sorted(
        (
            ((r["seq"] - anchor + 2**31) % 2**32) - 2**31,
            r["frame"], r["data"]
        )
        for r in records
    )
    stats = {"gap_count": 0, "missing_bytes": 0,
             "overlap_bytes": 0, "conflicting_overlap_bytes": 0}
    spans = []
    start = None
    buf = bytearray()
    for offset, _, data in segments:
        if start is None:
            start, buf = offset, bytearray(data)
            continue
        end = start + len(buf)
        if offset > end:
            spans.append(bytes(buf))
            stats["gap_count"] += 1
            stats["missing_bytes"] += offset - end
            start, buf = offset, bytearray(data)
            continue
        overlap = min(len(data), end - offset)
        if overlap:
            existing = buf[offset - start:offset - start + overlap]
            stats["overlap_bytes"] += overlap
            stats["conflicting_overlap_bytes"] += sum(
                a != b for a, b in zip(existing, data[:overlap])
            )
        buf.extend(data[overlap:])
    if start is not None:
        spans.append(bytes(buf))
    return spans, stats


def framing_candidates(data):
    """
    Try a small set of length-prefixed framing schemes from span offset zero.
    Require >=4 complete messages and >=95% coverage.
    These are candidates, even if coverage is 100%.
    """
    candidates = []
    for offset in range(9):
        for width in (1, 2, 4):
            for endian in (("little",) if width == 1 else ("little", "big")):
                for mode in ("total_length", "bytes_after_field"):
                    pos = 0
                    messages = []
                    while pos + offset + width <= len(data):
                        value = int.from_bytes(
                            data[pos + offset:pos + offset + width], endian
                        )
                        length = value + (
                            offset + width if mode == "bytes_after_field" else 0
                        )
                        if not (offset + width <= length <= 1024 * 1024):
                            break
                        if pos + length > len(data):
                            break
                        messages.append(data[pos:pos + length])
                        pos += length
                    coverage = pos / len(data) if data else 0
                    if len(messages) >= 4 and coverage >= .95:
                        candidates.append({
                            "offset": offset, "width": width,
                            "endian": endian, "meaning": mode,
                            "message_count": len(messages),
                            "coverage_percent": round(100 * coverage, 2),
                            "_messages": messages,
                        })
    candidates.sort(
        key=lambda x: (-x["coverage_percent"], x["width"], x["offset"])
    )
    return candidates[:3]


def find_tshark(explicit):
    candidates = [
        explicit, shutil.which("tshark"),
        r"C:\Program Files\Wireshark\tshark.exe",
        "/Applications/Wireshark.app/Contents/MacOS/tshark",
    ]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return str(candidate)
    raise SystemExit("TShark not found. Install it or supply --tshark PATH.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("-o", "--output", type=Path, default=Path("admark_analysis"))
    parser.add_argument("--tshark")
    args = parser.parse_args()
    if not args.capture.is_file():
        parser.error("Capture does not exist.")
    tshark = find_tshark(args.tshark)
    args.output.mkdir(parents=True, exist_ok=True)
    stream_dir = args.output / "streams"
    stream_dir.mkdir(exist_ok=True)

    hosts = {}
    conversations = {}
    protocols = C.Counter()
    totals = C.Counter()
    first_time = last_time = None

    def host(ip):
        if ip not in hosts:
            hosts[ip] = {
                "ip": ip, "address_type": ip_kind(ip), "macs": set(),
                "tx_packets": 0, "rx_packets": 0,
                "tx_wire_bytes": 0, "rx_wire_bytes": 0,
                "initial_tcp_syns": 0, "tcp_synack_packets": 0,
                "destination_ports": C.Counter(),
                "source_ports": C.Counter(), "model_text_sent": set(),
                "arp_announcements": 0,
            }
        return hosts[ip]

    command = [
        tshark, "-n", "-l", "-r", str(args.capture),
        "-T", "fields", "-E", "separator=/t",
        "-E", "quote=d", "-E", "occurrence=f",
    ]
    for field in FIELDS:
        command += ["-e", field]

    with tempfile.TemporaryFile(mode="w+t", encoding="utf-8") as error_log:
        proc = subprocess.Popen(
            command, stdout=subprocess.PIPE, stderr=error_log,
            text=True, encoding="utf-8", errors="replace",
        )
        with (args.output / "packets.csv").open(
            "w", newline="", encoding="utf-8"
        ) as packet_file:
            writer = csv.writer(packet_file)
            writer.writerow([
                "frame", "time_epoch", "relative_seconds", "conversation",
                "transport", "source_ip", "source_port",
                "destination_ip", "destination_port", "wire_length",
                "payload_length", "tcp_seq_raw", "retransmission",
                "out_of_order", "payload_hex",
            ])
            for row in csv.reader(proc.stdout, delimiter="\t", quotechar='"'):
                if len(row) != len(FIELDS):
                    totals["unparsed_rows"] += 1
                    continue
                f = dict(zip(FIELDS, row))
                number = int(f["frame.number"])
                timestamp = float(f["frame.time_epoch"])
                wire_length = int(f["frame.len"])
                captured_length = int(f["frame.cap_len"])
                first_time = timestamp if first_time is None else min(first_time, timestamp)
                last_time = timestamp if last_time is None else max(last_time, timestamp)
                totals["frames"] += 1
                totals["wire_bytes"] += wire_length
                totals["truncated_frames"] += captured_length < wire_length
                protocols[f["frame.protocols"].split(":")[-1]] += 1

                arp_ip, arp_mac = f["arp.src.proto_ipv4"], f["arp.src.hw_mac"]
                if arp_ip and arp_ip != "0.0.0.0":
                    h = host(arp_ip)
                    if individual_mac(arp_mac):
                        h["macs"].add(arp_mac)
                    h["arp_announcements"] += 1

                src = f["ip.src"] or f["ipv6.src"]
                dst = f["ip.dst"] or f["ipv6.dst"]
                if not src or not dst:
                    continue
                hs, hd = host(src), host(dst)
                hs["tx_packets"] += 1
                hs["tx_wire_bytes"] += wire_length
                hd["rx_packets"] += 1
                hd["rx_wire_bytes"] += wire_length
                for h, mac in ((hs, f["eth.src"]), (hd, f["eth.dst"])):
                    if individual_mac(mac):
                        h["macs"].add(mac)

                if f["tcp.srcport"]:
                    transport = "TCP"
                    sport, dport = int(f["tcp.srcport"]), int(f["tcp.dstport"])
                    stream = f["tcp.stream"]
                    key = ("TCP", stream)
                    raw_hex = f["tcp.payload"]
                    syn = f["tcp.flags.syn"] == "1"
                    ack = f["tcp.flags.ack"] == "1"
                    hs["initial_tcp_syns"] += syn and not ack
                    hs["tcp_synack_packets"] += syn and ack
                elif f["udp.srcport"]:
                    transport = "UDP"
                    sport, dport = int(f["udp.srcport"]), int(f["udp.dstport"])
                    key = ("UDP", tuple(sorted(((src, sport), (dst, dport)))))
                    raw_hex = f["udp.payload"]
                    syn = ack = False
                else:
                    continue

                try:
                    payload = bytes.fromhex(raw_hex.replace(":", ""))
                except ValueError:
                    totals["payload_decode_errors"] += 1
                    payload = b""
                retransmission = bool(
                    f["tcp.analysis.retransmission"]
                    or f["tcp.analysis.fast_retransmission"]
                )
                out_of_order = bool(f["tcp.analysis.out_of_order"])
                totals["tcp_retransmission_flags"] += retransmission
                totals["tcp_out_of_order_flags"] += out_of_order
                hs["source_ports"][f"{transport}/{sport}"] += 1
                hd["destination_ports"][f"{transport}/{dport}"] += 1
                hs["model_text_sent"].update(model_clues(payload))

                if key not in conversations:
                    conversations[key] = {
                        "id": f"c{len(conversations) + 1:03d}",
                        "transport": transport,
                        "tcp_stream": f["tcp.stream"] if transport == "TCP" else None,
                        "frames": 0, "wire_bytes": 0,
                        "first_time": timestamp, "last_time": timestamp,
                        "group_destination_frames": 0,
                        "initiators": set(),
                        "directions": C.defaultdict(list),
                    }
                conv = conversations[key]
                conv["frames"] += 1
                conv["wire_bytes"] += wire_length
                conv["first_time"] = min(conv["first_time"], timestamp)
                conv["last_time"] = max(conv["last_time"], timestamp)
                conv["group_destination_frames"] += is_group_destination(
                    dst, f["eth.dst"]
                )
                direction = (src, sport, dst, dport)
                # Retain directions even if they carry only ACKs/handshakes.
                records = conv["directions"][direction]
                if transport == "TCP" and syn and not ack:
                    conv["initiators"].add(src)
                if payload:
                    seq = int(f["tcp.seq_raw"] or 0)
                    if transport == "TCP" and syn:
                        seq = (seq + 1) % 2**32
                    records.append({
                        "frame": number, "time": timestamp,
                        "seq": seq, "data": payload,
                        "retransmission": retransmission,
                    })
                writer.writerow([
                    number, f"{timestamp:.6f}",
                    f"{timestamp - first_time:.6f}", conv["id"], transport,
                    src, sport, dst, dport, wire_length, len(payload),
                    f["tcp.seq_raw"], int(retransmission), int(out_of_order),
                    payload.hex(),
                ])

        returncode = proc.wait()
        error_log.seek(0)
        diagnostic = error_log.read()
        if returncode:
            raise SystemExit(f"TShark failed:\n{diagnostic}")

    results = {
        "capture": str(args.capture),
        "duration_seconds": round((last_time - first_time), 6)
        if first_time is not None else 0,
        "statistics": dict(totals),
        "dissector_protocol_counts": top(protocols, 30),
        "hosts": [],
        "conversations": [],
    }
    shared_signatures = C.defaultdict(set)

    for conv in conversations.values():
        summary = {k: v for k, v in conv.items() if k != "directions"}
        summary["initiators"] = sorted(summary["initiators"])
        summary["duration_seconds"] = round(
            conv["last_time"] - conv["first_time"], 6
        )
        summary["directions"] = []
        timeline = []
        for direction_index, (direction, records) in enumerate(conv["directions"].items()):
            src, sport, dst, dport = direction
            label = f"{src}:{sport} -> {dst}:{dport}"
            detail = {
                "label": label,
                "source_ip": src, "destination_ip": dst,
                "payload_packets": len(records),
                "captured_payload_bytes_including_retransmissions":
                    sum(len(r["data"]) for r in records),
            }
            for r in records:
                if not r["retransmission"]:
                    timeline.append((r["time"], r["frame"], direction_index))
                if conv["transport"] == "UDP":
                    shared_signatures[(len(r["data"]), r["data"][:4].hex())].add(src)

            if conv["transport"] == "UDP":
                detail["analysis_unit"] = "UDP datagram"
                detail["structure"] = analyze_units([r["data"] for r in records])
                detail["unit_frames"] = [r["frame"] for r in records[:SAMPLE_LIMIT]]
            else:
                spans, stats = reassemble(records)
                detail["tcp_reassembly"] = stats
                detail["analysis_unit"] = "TCP byte stream; framing unconfirmed"
                detail["spans"] = []
                for span_index, span in enumerate(spans):
                    filename = (
                        f"{conv['id']}_d{direction_index}_span{span_index}.bin"
                    )
                    (stream_dir / filename).write_bytes(span)
                    hosts[src]["model_text_sent"].update(model_clues(span))
                    candidates = framing_candidates(span)
                    span_result = {
                        "file": f"streams/{filename}",
                        "length": len(span),
                        "leading_bytes": preview(span),
                        "readable_strings": top(C.Counter(strings(span)), 15),
                        "model_clues": model_clues(span),
                        "framing_candidates": [
                            {k: v for k, v in candidate.items() if k != "_messages"}
                            for candidate in candidates
                        ],
                    }
                    # Do not call conflicting data a reliable inferred structure.
                    if candidates and not stats["conflicting_overlap_bytes"]:
                        span_result["TENTATIVE_structure_using_first_candidate"] = (
                            analyze_units(candidates[0]["_messages"])
                        )
                    detail["spans"].append(span_result)
            summary["directions"].append(detail)

        timeline.sort()
        delays = [
            1000 * (b[0] - a[0])
            for a, b in zip(timeline, timeline[1:])
            if a[2] != b[2] and 0 <= b[0] - a[0] <= 2
        ]
        if delays:
            summary["direction_change_delays_NOT_RTT_ms"] = {
                "count": len(delays),
                "median": round(statistics.median(delays), 3),
                "p95": round(percentile(delays, .95), 3),
            }
        results["conversations"].append(summary)

    for h in hosts.values():
        item = dict(h)
        for name in ("macs", "model_text_sent"):
            item[name] = sorted(item[name])
        for name in ("source_ports", "destination_ports"):
            item[name] = top(item[name])
        roles = []
        if h["initial_tcp_syns"]:
            roles.append("controller/client candidate: sends initial TCP SYNs")
        if h["tcp_synack_packets"]:
            roles.append("device/service candidate: sends TCP SYN+ACKs")
        if h["model_text_sent"]:
            roles.append("model/brand text present in data SENT by this address")
        item["role_evidence"] = roles or ["insufficient evidence to assign a role"]
        results["hosts"].append(item)

    results["shared_UDP_size_prefix_signatures"] = [
        {"length": length, "first_4_bytes_hex": prefix,
         "source_ips": sorted(sources)}
        for (length, prefix), sources in shared_signatures.items()
        if len(sources) > 1 and length > 0
    ][:30]
    if diagnostic.strip():
        results["tshark_diagnostics"] = diagnostic.strip()

    (args.output / "analysis.json").write_text(
        json.dumps(results, indent=2), encoding="utf-8"
    )

    lines = [
        "# DSP capture analysis", "",
        f"- Capture: `{args.capture.name}`",
        f"- Duration: {results['duration_seconds']:.3f} seconds",
        f"- Frames: {totals['frames']:,}",
        f"- Wire bytes: {totals['wire_bytes']:,}",
        f"- Truncated frames: {totals['truncated_frames']}",
        f"- TCP retransmission flags: {totals['tcp_retransmission_flags']}",
        f"- TCP/UDP conversations: {len(conversations)}", "",
        "## Interpretation limits", "",
        "- Client/server roles are evidence, not proof of controller/DSP identity.",
        "- AD442 versus AD42 cannot reliably be assigned without explicit model "
        "identification, known MAC/IP information, or a device-specific capture.",
        "- Model text sent by a host could describe another device.",
        "- MAC-to-IP associations assume a directly connected network; routers, "
        "proxy ARP, tunnels, and duplicate IPs can complicate them.",
        "- An APIPA address does not imply a particular discovery protocol.",
        "- Length fields, counters, and TCP framing are heuristic candidates.",
        "- UDP datagrams may contain multiple messages or fragments.",
        "- Direction-change timing is not matched request/response latency or RTT.",
        "- TCP gaps may reflect capture loss or starting mid-session. Conflicting "
        "overlaps make the extracted data ambiguous.",
        "- TCP sequence unwrapping assumes less than 2 GiB per direction.",
        "- No checksum, encryption, command meaning, or parameter scaling is "
        "inferred merely from byte patterns.",
        "- Payloads and readable strings can contain private configuration data.", "",
        "## Network inventory", "",
        "| IP | Type | MAC address(es) | TX / RX frames | Evidence |",
        "|---|---|---|---:|---|",
    ]
    for h in sorted(results["hosts"], key=lambda x: -x["tx_packets"]):
        evidence = "; ".join(h["role_evidence"])
        if h["model_text_sent"]:
            evidence += ": " + ", ".join(h["model_text_sent"])
        lines.append(
            f"| {h['ip']} | {h['address_type']} | "
            f"{', '.join(h['macs']) or 'unknown'} | "
            f"{h['tx_packets']} / {h['rx_packets']} | {evidence} |"
        )

    lines += ["", "## Protocol counts", "", "```json",
              json.dumps(results["dissector_protocol_counts"], indent=2), "```"]

    def add_structure(structure):
        if not structure:
            return
        lines.extend([
            f"- Units: {structure['unit_count']}; "
            f"examined: {structure['units_examined_for_structure']}",
            "- Lengths: " + ", ".join(
                f"{x['value']} B × {x['count']}"
                for x in structure["size_distribution"]
            ),
            f"- Common prefix: "
            f"`{structure.get('common_prefix_up_to_64_bytes') or '(none/insufficient data)'}`",
        ])
        if structure.get("first_bytes"):
            mask = " ".join(
                b["most_common_hex"] if b["distinct_values"] == 1 else "??"
                for b in structure["first_bytes"]
            )
            lines.append(f"- First-byte invariant mask, from offset 0: `{mask}`")
        for key in (
            "possible_length_fields", "possible_counters", "small_change_examples",
            "readable_strings", "model_clues",
        ):
            if structure.get(key):
                lines.extend([
                    "", f"**{key.replace('_', ' ')}**", "", "```json",
                    json.dumps(structure[key], indent=2), "```",
                ])
        lines.extend(["", "Payload examples:", "```"])
        lines.extend(structure["examples_hex"])
        lines.append("```")

    lines += ["", "## Conversations"]
    for conv in results["conversations"]:
        lines += [
            "", f"### {conv['id']} — {conv['transport']}", "",
            f"- Frames: {conv['frames']}; wire bytes: {conv['wire_bytes']}; "
            f"duration: {conv['duration_seconds']:.3f} s",
            f"- Initial SYN source(s): {', '.join(conv['initiators']) or 'not observed / UDP'}",
            f"- Broadcast/multicast destination frames: "
            f"{conv['group_destination_frames']}",
        ]
        if conv.get("direction_change_delays_NOT_RTT_ms"):
            lines.append(
                "- Direction-change delays, **not RTT**: "
                + json.dumps(conv["direction_change_delays_NOT_RTT_ms"])
            )
        for detail in conv["directions"]:
            lines += [
                "", f"#### `{detail['label']}`", "",
                f"- Payload-bearing packets: {detail['payload_packets']}",
                f"- Analysis unit: {detail['analysis_unit']}",
            ]
            if "structure" in detail:
                add_structure(detail["structure"])
            else:
                lines.append("- Reassembly: " + json.dumps(detail["tcp_reassembly"]))
                for span in detail["spans"]:
                    lines += [
                        "", f"**`{span['file']}` — {span['length']} bytes**", "",
                        f"- Leading bytes: `{span['leading_bytes']}`",
                    ]
                    if span["readable_strings"]:
                        lines += ["", "```json",
                                  json.dumps(span["readable_strings"], indent=2), "```"]
                    if span["framing_candidates"]:
                        lines += [
                            "", "**Possible TCP framing — unconfirmed:**", "",
                            "```json", json.dumps(span["framing_candidates"], indent=2),
                            "```",
                        ]
                        tentative = span.get("TENTATIVE_structure_using_first_candidate")
                        if tentative:
                            lines.append("\nStructure under the first hypothesis:")
                            add_structure(tentative)
                    else:
                        lines.append(
                            "- No convincing simple length-prefix framing found. "
                            "Inspect the stream for fixed-size, delimiter-based, "
                            "text, or other framing."
                        )

    lines += [
        "", "## Shared UDP fingerprints", "",
        "Matching size and first four bytes can suggest a shared protocol, "
        "but are not proof.", "",
        "```json",
        json.dumps(results["shared_UDP_size_prefix_signatures"], indent=2),
        "```", "",
        "## Next steps", "",
        "1. Find the controller/DSP conversations using the inventory and ports.",
        "2. Look for model names in discovery replies and readable stream text.",
        "3. Filter `packets.csv` by conversation and direction. UDP analysis unit "
        "indices map to frame numbers through `analysis.json` → `unit_frames`.",
        "4. Compare captures where exactly ONE known parameter changes.",
        "5. Validate candidate framing against both directions and new captures.",
        "6. Check whether changed bytes represent channel, parameter, value, "
        "sequence number, or checksum. A changing byte alone cannot decide this.",
    ]
    (args.output / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Report:  {(args.output / 'report.md').resolve()}")
    print(f"Details: {(args.output / 'analysis.json').resolve()}")
    print(f"Packets: {(args.output / 'packets.csv').resolve()}")
    print(f"Streams: {stream_dir.resolve()}")


if __name__ == "__main__":
    main()