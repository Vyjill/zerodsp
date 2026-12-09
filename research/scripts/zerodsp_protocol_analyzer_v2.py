#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = ["scapy"]
# ///
"""Offline, read-only protocol exploration for ADMARK (or other) Ethernet DSPs.

Usage:
    python -m pip install scapy
    python zerodsp_protocol_analyzer_v2.py capture.pcapng --device AD442=192.168.1.10 \
        --device AD42=192.168.1.11 --out analysis
    python zerodsp_protocol_analyzer_v2.py capture.pcapng --events events.csv

Optional events.csv (times are seconds since FIRST captured frame):
    offset_s,label
    12.4,AD442 output gain to -6 dB
    20.1,AD42 mute on

This script NEVER transmits packets. UDP payloads are datagrams, but TCP payloads
here are individual captured segments: TCP application messages may span or
share segments. No inferred field is a verified device command.
"""
from __future__ import annotations

import argparse
from bisect import bisect_left, bisect_right
import collections
import csv
import ipaddress
import json
import math
import statistics
import struct
import time
from dataclasses import dataclass
from pathlib import Path

from scapy.all import ARP, Ether, IP, IPv6, PcapReader, TCP, UDP


@dataclass
class Message:
    frame: int
    t: float
    protocol: str
    src: str
    dst: str
    sport: int
    dport: int
    smac: str
    dmac: str
    data: bytes
    tcp_seq: int | None = None

    def endpoint(self) -> str:
        return f"{self.src}:{self.sport} -> {self.dst}:{self.dport}"

    def key(self, prefix_len: int) -> tuple:
        # A heuristic family, not a confirmed message type.
        return (self.protocol, self.src, self.dst, self.sport, self.dport,
                len(self.data), self.data[:prefix_len])


def hx(data: bytes, limit: int = 96) -> str:
    return data[:limit].hex(' ') + (f" ... (+{len(data)-limit} bytes)" if len(data) > limit else '')


def ascii_preview(data: bytes, limit: int = 96) -> str:
    return ''.join(chr(x) if 32 <= x <= 126 else '.' for x in data[:limit])


def role(ip: str, devices: dict[str, str]) -> str:
    return f"{devices[ip]} ({ip})" if ip in devices else ip


def group_title(key: tuple, devices: dict[str, str]) -> str:
    proto, src, dst, sport, dport, length, prefix = key
    return (f"{proto} {role(src, devices)}:{sport} -> {role(dst, devices)}:{dport} "
            f"len={length} first_bytes={prefix.hex() or '(none)'}")


def load_capture(path: Path, hosts: set[str], progress_every: int = 10000) -> tuple[list[Message], dict]:
    messages: list[Message] = []
    frames = 0
    started = time.monotonic()
    in_scope = 0
    first = last = None
    proto_counts = collections.Counter()
    arp_pairs = collections.Counter()
    macs = collections.defaultdict(set)
    ip_bytes = collections.Counter()
    endpoint_bytes = collections.Counter()
    l2_addresses = collections.Counter()
    payload_lengths = collections.Counter()
    payload_by_host = collections.Counter()
    group_destination = collections.Counter()
    with PcapReader(str(path)) as reader:
        for frame, packet in enumerate(reader, 1):
            frames += 1
            if progress_every and frames % progress_every == 0:
                elapsed = max(time.monotonic() - started, 1e-9)
                print(f"\r  Read {frames:,} frames | {len(messages):,} payloads | "
                      f"{frames / elapsed:,.0f} frames/s", end="", flush=True)
            t = float(packet.time)
            if first is None:
                first = t
            last = t
            eth = packet.getlayer(Ether)
            smac = str(eth.src).lower() if eth else ''
            dmac = str(eth.dst).lower() if eth else ''
            arp = packet.getlayer(ARP)
            ip = packet.getlayer(IP) or packet.getlayer(IPv6)
            if arp:
                a, b = str(arp.psrc), str(arp.pdst)
                if not hosts or a in hosts or b in hosts:
                    arp_pairs[(a, b, int(arp.op))] += 1
                    if a and a != '0.0.0.0' and smac:
                        macs[a].add(smac)
            if not ip:
                proto_counts['non-IP'] += 1
                continue
            src, dst = str(ip.src), str(ip.dst)
            if hosts and src not in hosts and dst not in hosts:
                continue
            in_scope += 1
            if smac:
                macs[src].add(smac)
            if dmac:
                l2_addresses[dmac] += 1
            try:
                addr = ipaddress.ip_address(dst)
                if addr.is_multicast:
                    group_destination['multicast'] += 1
                elif addr.version == 4 and (dst == '255.255.255.255' or dmac == 'ff:ff:ff:ff:ff:ff'):
                    group_destination['broadcast'] += 1
                else:
                    group_destination['unicast_or_other'] += 1
            except ValueError:
                group_destination['unknown'] += 1
            ip_bytes[(src, dst)] += len(bytes(packet))
            tcp = packet.getlayer(TCP)
            udp = packet.getlayer(UDP)
            layer = udp if udp is not None else tcp
            if layer is None:
                proto_counts['other-IP'] += 1
                continue
            protocol = 'UDP' if udp is not None else 'TCP'
            proto_counts[protocol] += 1
            payload = bytes(layer.payload)
            if not payload:
                continue
            sport, dport = int(layer.sport), int(layer.dport)
            endpoint_bytes[(protocol, src, sport, dst, dport)] += len(payload)
            payload_lengths[(protocol, len(payload))] += 1
            payload_by_host[(src, protocol)] += len(payload)
            messages.append(Message(frame, t, protocol, src, dst, sport, dport,
                                    smac, dmac, payload,
                                    int(tcp.seq) if tcp is not None else None))
    elapsed = time.monotonic() - started
    print(f"\r  Finished reading {frames:,} frames; extracted {len(messages):,} "
          f"payloads in {elapsed:.1f} s.{' ' * 16}", flush=True)
    return messages, {
        'frames_total': frames,
        'frames_in_scope_ip': in_scope,
        'capture_start_epoch': first,
        'capture_duration_s': round(last - first, 6) if first is not None else 0,
        'protocol_frame_counts': dict(proto_counts),
        'arp': [{'src': x[0], 'dst': x[1], 'opcode': x[2], 'count': n}
                for x, n in arp_pairs.most_common()],
        'ip_to_observed_macs': {ip: sorted(v) for ip, v in sorted(macs.items())},
        'destination_macs': l2_addresses.most_common(20),
        'destination_types': dict(group_destination),
        'app_payload_length_distribution': [
            {'protocol': p, 'length': length, 'packets': n}
            for (p, length), n in payload_lengths.most_common(50)],
        'application_payload_bytes_by_sender': [
            {'ip': src, 'protocol': p, 'bytes': n}
            for (src, p), n in payload_by_host.most_common()],
        'ip_conversations_by_frame_bytes': [
            {'src': s, 'dst': d, 'bytes': n}
            for (s, d), n in ip_bytes.most_common(30)],
        'app_flows_by_payload_bytes': [
            {'protocol': p, 'src': s, 'sport': sp, 'dst': d, 'dport': dp, 'bytes': n}
            for (p, s, sp, d, dp), n in endpoint_bytes.most_common(30)],
    }


def guess_device_roles(messages: list[Message], capture_stats: dict,
                       devices: dict[str, str]) -> dict:
    """Heuristic topology inventory; never identify a model solely by its IP."""
    def link_local_ipv4(value: str) -> bool:
        try:
            address = ipaddress.ip_address(value)
            return address.version == 4 and address.is_link_local
        except ValueError:
            return False

    # Include silent devices known from ARP as well as hosts with app payloads.
    hosts = {ip for ip in capture_stats['ip_to_observed_macs']
             if link_local_ipv4(ip)}
    for m in messages:
        for ip in (m.src, m.dst):
            if link_local_ipv4(ip):
                hosts.add(ip)

    peers = collections.defaultdict(set)
    sent = collections.Counter()
    received = collections.Counter()
    destinations = collections.defaultdict(collections.Counter)
    discovery = collections.Counter()
    for m in messages:
        if m.src not in hosts:
            continue
        sent[m.src] += 1
        destinations[m.src][m.dport] += 1
        if m.dst in hosts and m.src != m.dst:
            peers[m.src].add(m.dst)
            peers[m.dst].add(m.src)
            received[m.dst] += 1
        if m.dst == '255.255.255.255' or m.dmac == 'ff:ff:ff:ff:ff:ff':
            discovery[m.src] += 1

    inventory = []
    for ip in sorted(hosts):
        inventory.append({
            'ip': ip, 'label': devices.get(ip),
            'macs': capture_stats['ip_to_observed_macs'].get(ip, []),
            'sent_payloads': sent[ip], 'received_payloads': received[ip],
            'peers': sorted(peers[ip]), 'broadcast_payloads_sent': discovery[ip],
            'most_common_destination_ports': destinations[ip].most_common(8),
        })

    candidate = None
    evidence = 'No unique controller candidate can be identified from topology alone.'
    if len(hosts) >= 3:
        ranked = sorted(hosts, key=lambda ip: (len(peers[ip]), discovery[ip]), reverse=True)
        top, second = ranked[0], ranked[1]
        if len(peers[top]) >= 2 and len(peers[top]) > len(peers[second]):
            candidate = top
            evidence = 'Only this host communicates with the greatest number of distinct link-local peers.'
        elif (len(peers[top]) >= 2 and discovery[top] > 0 and
              discovery[top] > max(discovery[ip] for ip in ranked[1:])):
            candidate = top
            evidence = 'This host talks to multiple peers and sends more broadcast application payloads.'
    elif len(hosts) < 3:
        evidence = 'Fewer than three link-local hosts observed; controller/DSP roles are not identifiable.'
    return {
        'link_local_hosts': inventory,
        'tentative_pc_ip': candidate,
        'tentative_dsp_ips': sorted(hosts - {candidate}) if candidate else [],
        'reason': evidence,
        'warning': ('An address in 169.254.0.0/16 is automatically configured; '
                    'its IP alone does not identify a PC or either DSP. '
                    'ARP-only, multicast, or missing traffic can make this guess wrong.'),
    }


def print_device_roles(result: dict) -> None:
    print('\n  LINK-LOCAL DEVICE INVENTORY', flush=True)
    for item in result['link_local_hosts']:
        print(f"  {item['ip']}  MAC={','.join(item['macs']) or 'unknown'} "
              f"sent={item['sent_payloads']:,} recv={item['received_payloads']:,} "
              f"peers={','.join(item['peers']) or '-'} "
              f"broadcasts={item['broadcast_payloads_sent']:,}")
    print(f"  Tentative PC: {result['tentative_pc_ip'] or 'unknown'}")
    if result['tentative_dsp_ips']:
        print(f"  Other hosts / possible DSPs: {', '.join(result['tentative_dsp_ips'])}")
    print(f"  Reason: {result['reason']}", flush=True)


def families(messages: list[Message], prefix_len: int,
             devices: dict[str, str], max_samples: int,
             progress_every: int = 10000) -> list[dict]:
    groups = collections.defaultdict(list)
    for index, m in enumerate(messages, 1):
        groups[m.key(prefix_len)].append(m)
        if progress_every and index % progress_every == 0:
            print(f"\r  Grouped {index:,}/{len(messages):,} payloads", end="", flush=True)
    if progress_every:
        print()
    result = []
    for key, ms in sorted(groups.items(), key=lambda kv: (-len(kv[1]), str(kv[0]))):
        size = len(ms[0].data)
        values = [set(m.data[i] for m in ms) for i in range(size)]
        # ?? means observed differences, NOT necessarily a parameter field.
        template = ' '.join(f'{next(iter(v)):02x}' if len(v) == 1 else '??'
                            for v in values)
        variable = [i for i, v in enumerate(values) if len(v) > 1]
        counts = collections.Counter(m.data for m in ms)
        times = [m.t for m in ms]
        intervals = [b.t - a.t for a, b in zip(ms, ms[1:]) if b.t >= a.t]
        result.append({
            'id': len(result) + 1,
            'title': group_title(key, devices),
            'protocol': key[0], 'src': key[1], 'dst': key[2],
            'sport': key[3], 'dport': key[4], 'length': key[5],
            'prefix_hex': key[6].hex(), 'count': len(ms),
            'first_offset_s': round(min(times) - messages[0].t, 6),
            'last_offset_s': round(max(times) - messages[0].t, 6),
            'median_interval_s': round(statistics.median(intervals), 6) if intervals else None,
            'distinct_payloads': len(counts),
            'variable_offsets_zero_based': variable,
            'observed_byte_template': template,
            'payload_examples': [
                {'count': n, 'hex': hx(raw), 'ascii': ascii_preview(raw)}
                for raw, n in counts.most_common(max_samples)],
            'sample_frames': [m.frame for m in ms[:max_samples]],
        })
        if progress_every and len(result) % 100 == 0:
            print(f"\r  Analyzed {len(result):,}/{len(groups):,} families", end="", flush=True)
    if progress_every:
        print()
    return result


def changed_offsets(a: bytes, b: bytes) -> list[int]:
    return [i for i, (x, y) in enumerate(zip(a, b)) if x != y]


def candidate_decodes(a: bytes, b: bytes, offsets: list[int]) -> list[dict]:
    """Only mechanically interprets bytes near a difference; does not infer semantics."""
    if len(a) != len(b) or not offsets:
        return []
    candidates = []
    tested = set()
    # Try every potentially affected 1-, 2-, or 4-byte window; cap output.
    for width in (1, 2, 4):
        for changed in offsets[:16]:
            for pos in range(max(0, changed - width + 1), min(changed, len(a) - width) + 1):
                if (pos, width) in tested:
                    continue
                tested.add((pos, width))
                x, y = a[pos:pos + width], b[pos:pos + width]
                if x == y:
                    continue
                for byteorder in ('little', 'big'):
                    if width == 1 and byteorder == 'big':
                        continue
                    before = int.from_bytes(x, byteorder, signed=True)
                    after = int.from_bytes(y, byteorder, signed=True)
                    candidates.append({
                        'offset': pos, 'type': f'i{width*8}',
                        'byteorder': byteorder, 'before': before, 'after': after,
                    })
                    if width == 4:
                        f = '<f' if byteorder == 'little' else '>f'
                        fa, fb = struct.unpack(f, x)[0], struct.unpack(f, y)[0]
                        if all(math.isfinite(z) and 1e-8 <= abs(z) <= 1e6 for z in (fa, fb)):
                            candidates.append({
                                'offset': pos, 'type': 'float32',
                                'byteorder': byteorder,
                                'before': round(fa, 6), 'after': round(fb, 6),
                            })
    # The shortest window often explains counter/flags; float matches are shown too.
    return candidates[:24]


def diff_record(a: Message, b: Message, origin: float,
                devices: dict[str, str]) -> dict:
    offsets = changed_offsets(a.data, b.data)
    return {
        'previous_frame': a.frame, 'current_frame': b.frame,
        'offset_s': round(b.t - origin, 6),
        'gap_s': round(b.t - a.t, 6),
        'flow': f'{b.protocol} {role(b.src, devices)}:{b.sport} -> '
                f'{role(b.dst, devices)}:{b.dport}',
        'payload_length': len(b.data),
        'changed_byte_count': len(offsets),
        'changed_offsets_zero_based': offsets,
        'before_hex': hx(a.data), 'after_hex': hx(b.data),
        'candidate_interpretations_UNVERIFIED': candidate_decodes(a.data, b.data, offsets),
    }


def sequential_changes(messages: list[Message], prefix_len: int,
                       origin: float, devices: dict[str, str], limit: int,
                       progress_every: int = 10000) -> tuple[list[dict], int]:
    previous = {}
    results = []
    total = 0
    for index, m in enumerate(messages, 1):
        if progress_every and index % progress_every == 0:
            print(f"\r  Compared {index:,}/{len(messages):,} payloads", end="", flush=True)
        key = m.key(prefix_len)
        p = previous.get(key)
        if p and p.data != m.data:
            total += 1
            if len(results) < limit:
                results.append(diff_record(p, m, origin, devices))
        previous[key] = m
    if progress_every:
        print()
    return results, total


def candidate_replies(messages: list[Message], origin: float,
                      devices: dict[str, str], timeout_s: float,
                      progress_every: int = 10000,
                      max_replies: int = 5000) -> tuple[list[dict], int]:
    """Greedy UDP reverse-five-tuple timing associations. Only candidates."""
    outstanding = collections.defaultdict(collections.deque)
    replies = []
    total_replies = 0
    for index, m in enumerate(messages, 1):
        if progress_every and index % progress_every == 0:
            print(f"\r  Inspected {index:,}/{len(messages):,} payloads for replies", end="", flush=True)
        if m.protocol != 'UDP':
            continue
        # Match an earlier datagram addressed back to the same port pair.
        reverse = (m.dst, m.dport, m.src, m.sport)
        waiting = outstanding[reverse]
        while waiting and m.t - waiting[0].t > timeout_s:
            waiting.popleft()
        if waiting:
            a = waiting.popleft()
            total_replies += 1
            if len(replies) < max_replies:
                replies.append({
                'request_frame': a.frame, 'response_frame': m.frame,
                'request_time_s': round(a.t - origin, 6),
                'latency_ms': round((m.t - a.t) * 1000, 3),
                'from': role(a.src, devices), 'to': role(a.dst, devices),
                'request_hex': hx(a.data), 'response_hex': hx(m.data),
            })
        else:
            outstanding[(m.src, m.sport, m.dst, m.dport)].append(m)
    if progress_every:
        print()
    return replies, total_replies


def read_events(path: Path | None) -> list[tuple[float, str]]:
    if path is None:
        return []
    with path.open(newline='', encoding='utf-8-sig') as f:
        rows = csv.DictReader(f)
        if not rows.fieldnames or not {'offset_s', 'label'} <= set(rows.fieldnames):
            raise ValueError('events.csv must have columns: offset_s,label')
        return sorted((float(r['offset_s']), r['label']) for r in rows if r['offset_s'])


def event_analysis(messages: list[Message], events: list[tuple[float, str]],
                   origin: float, prefix_len: int, before_s: float, after_s: float,
                   devices: dict[str, str], limit: int) -> list[dict]:
    # O(N) timestamp index once, then only inspect the window around each event.
    timestamps = [m.t for m in messages]
    results = []
    for number, (offset, label) in enumerate(events, 1):
        start = origin + offset
        earlier = bisect_left(timestamps, start - before_s)
        first = bisect_left(timestamps, start)
        last = bisect_right(timestamps, start + after_s)
        prev = {}
        for i in range(earlier, first):
            m = messages[i]
            prev[m.key(prefix_len)] = m
        matches = []
        total_changes = 0
        neighborhood = []
        for i in range(first, last):
            m = messages[i]
            if len(neighborhood) < limit:
                neighborhood.append({
                    'frame': m.frame, 'offset_s': round(m.t - origin, 6),
                    'flow': m.endpoint(), 'hex': hx(m.data),
                })
            p = prev.get(m.key(prefix_len))
            if p is not None and p.data != m.data:
                total_changes += 1
                if len(matches) < limit:
                    matches.append(diff_record(p, m, origin, devices))
            prev[m.key(prefix_len)] = m
        results.append({
            'event_offset_s': offset, 'label': label,
            'comparison_window_before_s': before_s,
            'traffic_window_after_s': after_s,
            'observed_changes_count': total_changes,
            'observed_changes': matches,
            'first_packets_after_event': neighborhood,
            'truncated': total_changes > limit or last - first > limit,
        })
        print(f"\r  Analyzed events: {number:,}/{len(events):,}", end="", flush=True)
    if events:
        print()
    return results


def write_csv(path: Path, headers: list[str], rows,
              progress_every: int = 10000) -> None:
    with path.open('w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=headers, extrasaction='ignore')
        w.writeheader()
        for index, row in enumerate(rows, 1):
            w.writerow({k: json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v
                        for k, v in row.items()})
            if progress_every and index % progress_every == 0:
                print(f"\r  Wrote {index:,} rows to {path.name}", end="", flush=True)
    if progress_every:
        print(f"\r  Finished {path.name}{' ' * 32}", flush=True)


def report_text(s: dict, devices: dict[str, str], max_families: int) -> str:
    cap, fs, ds, replies, events = (s['capture'], s['families'], s['changes'],
                                    s['reply_candidates'], s['events'])
    lines = [
        '# Ethernet DSP protocol exploration', '',
        '**Status:** observational hypotheses only; do not send inferred commands to devices.',
        '**Important:** UDP boundaries are datagrams; TCP entries are segments, not reconstructed messages.',
        f"**Capture:** {cap['frames_total']} frames; {cap['frames_in_scope_ip']} in-scope IP frames; "
        f"{s['application_payload_packets']} nonempty TCP/UDP payloads; "
        f"{cap['capture_duration_s']:.3f} s.",
        f"**Protocol frames in scope:** {cap['protocol_frame_counts']}",
        f"**Destinations in scope:** {cap['destination_types']}",
        '', '## IP / MAC observations', '',
    ]
    for ip, macs in cap['ip_to_observed_macs'].items():
        lines.append(f'- {role(ip, devices)}: {", ".join(macs)}')
    roles = s['role_guess']
    lines.extend(['', '## Link-local network inventory and tentative device roles', '',
                  f"Tentative PC: {roles['tentative_pc_ip'] or 'unknown'}.",
                  f"Reason: {roles['reason']}",
                  f"Warning: {roles['warning']}", ''])
    for item in roles['link_local_hosts']:
        lines.append(f"- {item['ip']} MAC={','.join(item['macs']) or 'unknown'}; "
                     f"sent={item['sent_payloads']}, received={item['received_payloads']}; "
                     f"peers={item['peers']}; broadcasts sent={item['broadcast_payloads_sent']}; "
                     f"destination ports={item['most_common_destination_ports']}")
    lines.extend(['', '## Application flows (payload bytes)', ''])
    for item in cap['app_flows_by_payload_bytes'][:20]:
        lines.append(f"- {item['protocol']} {role(item['src'], devices)}:{item['sport']} -> "
                     f"{role(item['dst'], devices)}:{item['dport']}: {item['bytes']} B")
    lines.extend(['', '## Top application payload sizes', ''])
    for item in cap['app_payload_length_distribution'][:15]:
        lines.append(f"- {item['protocol']} {item['length']} B: {item['packets']} packet(s)")
    lines.extend(['', '## Observed message families', '',
                  'A family means same direction, ports, length and chosen initial bytes; '
                  '`??` is a variable byte at zero-based offset, not a decoded protocol field.', ''])
    for f in fs[:max_families]:
        lines.extend([
            f"### Family {f['id']}: {f['title']}",
            f"Count={f['count']}; distinct payloads={f['distinct_payloads']}; "
            f"median interval={f['median_interval_s']} s; "
            f"variable offsets={f['variable_offsets_zero_based']}",
            f"Template: `{f['observed_byte_template']}`",
        ])
        for ex in f['payload_examples']:
            lines.append(f"- {ex['count']}x `{ex['hex']}` | `{ex['ascii']}`")
        lines.append('')
    lines.extend([
        '## Changes between consecutive payloads in the same family', '',
        f"Observed changes: {s['total_sequential_changes']}; detailed records saved: {len(ds)}.",
        'A changed byte can be a counter, timestamp, checksum, parameter ID, or parameter value.',
        'See `changes.csv` for frame numbers, changed offsets, before/after hex and speculative decodes.',
        '', '## UDP response candidates', '',
        f"{s['total_reply_candidates']} timing-and-reversed-port associations; "
        f"saved {len(replies)} examples (not verified ACKs).",
    ])
    for r in replies[:10]:
        lines.append(f"- Frame {r['request_frame']} -> {r['response_frame']}: "
                     f"{r['latency_ms']} ms, {r['from']} -> {r['to']}")
    lines.extend(['', '## Annotated setting changes', ''])
    if events:
        for e in events:
            lines.append(f"- t={e['event_offset_s']} s, {e['label']}: "
                         f"{e['observed_changes_count']} comparable payload changes "
                         f"in the chosen time window. See `analysis.json` for details.")
    else:
        lines.append('No events CSV supplied. See the example in the script header to associate '
                     'traffic with settings changes using Wireshark relative times.')
    lines.extend(['', '## How to verify a proposed field', '',
                  '1. Capture one isolated control action at a time, including a few seconds before and after.',
                  '2. Repeat the same action at two or three known values on **one DSP**; check for one '
                  'consistent changed payload field, not just a single coincidental byte.',
                  '3. Repeat the same operation on the other DSP; separate target IDs and packet counters '
                  'from actual parameter values.',
                  '4. Keep background polling, TCP segmentation and possible checksums in mind.', ''])
    return '\n'.join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('capture', type=Path, help='Wireshark .pcap or .pcapng file')
    ap.add_argument('--device', action='append', default=[], metavar='NAME=IP',
                    help='Label a DSP (repeat for both); does not filter broadcast/discovery packets')
    ap.add_argument('--host', action='append', default=[], metavar='IP',
                    help='Restrict analysis to traffic involving this IP (repeatable)')
    ap.add_argument('--events', type=Path, help='CSV columns offset_s,label; relative to first frame')
    ap.add_argument('--out', type=Path, default=Path('dsp_analysis'))
    ap.add_argument('--prefix', type=int, default=2,
                    help='Initial bytes used to separate families (default 2; try 0 or 1 too)')
    ap.add_argument('--reply-ms', type=float, default=500.0)
    ap.add_argument('--before-s', type=float, default=2.0)
    ap.add_argument('--after-s', type=float, default=1.0)
    ap.add_argument('--max-changes', type=int, default=2000)
    ap.add_argument('--max-examples', type=int, default=3)
    ap.add_argument('--max-event-items', type=int, default=50)
    ap.add_argument('--max-replies', type=int, default=5000)
    ap.add_argument('--progress-every', type=int, default=10000,
                    help='Print reading/writing progress every N packets (0 disables)')
    args = ap.parse_args()
    if not args.capture.is_file():
        ap.error(f'capture not found: {args.capture}')
    if args.prefix < 0 or args.reply_ms < 0 or args.before_s < 0 or args.after_s < 0:
        ap.error('prefix and time windows must be nonnegative')
    if args.progress_every < 0:
        ap.error('--progress-every must be >= 0')
    if min(args.max_changes, args.max_examples, args.max_event_items, args.max_replies) < 1:
        ap.error('max-changes, max-examples, max-event-items and max-replies must be positive')
    devices = {}
    for definition in args.device:
        if '=' not in definition:
            ap.error('--device requires NAME=IP')
        name, ip = definition.split('=', 1)
        try:
            ipaddress.ip_address(ip)
        except ValueError:
            ap.error(f'invalid device IP: {ip}')
        if not name:
            ap.error('--device requires nonempty NAME')
        devices[ip] = name
    hosts = set(args.host)
    events = read_events(args.events)
    print('[1/7] Reading capture...', flush=True)
    messages, capture_stats = load_capture(args.capture, hosts, args.progress_every)
    if not messages:
        print('No TCP/UDP application payloads found for selected hosts. '
              'Check --host/--device IPs or inspect report without filtering.')
        return
    print('[2/7] Sorting packets...', flush=True)
    messages.sort(key=lambda m: (m.t, m.frame))
    origin = capture_stats['capture_start_epoch']
    print('[3/7] Guessing devices (tentative)...', flush=True)
    role_guess = guess_device_roles(messages, capture_stats, devices)
    print_device_roles(role_guess)
    print('[4/7] Finding packet families...', flush=True)
    fs = families(messages, args.prefix, devices, args.max_examples, args.progress_every)
    print(f'  Found {len(fs):,} families.', flush=True)
    print('[5/7] Comparing consecutive payloads...', flush=True)
    changes, total_changes = sequential_changes(messages, args.prefix, origin,
                                                 devices, args.max_changes, args.progress_every)
    print(f'  Found {total_changes:,} payload changes.', flush=True)
    print('[6/7] Looking for UDP replies and annotated changes...', flush=True)
    replies, total_replies = candidate_replies(messages, origin, devices, args.reply_ms / 1000,
                                                args.progress_every, args.max_replies)
    event_results = event_analysis(messages, events, origin, args.prefix,
                                   args.before_s, args.after_s, devices,
                                   args.max_event_items)
    print('[7/7] Writing report and CSV files...', flush=True)
    s = {'capture': capture_stats, 'devices': devices, 'role_guess': role_guess, 'family_prefix_bytes': args.prefix,
         'application_payload_packets': len(messages),
         'total_sequential_changes': total_changes, 'families': fs,
         'changes': changes, 'reply_candidates': replies, 'total_reply_candidates': total_replies, 'events': event_results,
         'notes': [
             'Heuristic grouping is not a verified message grammar.',
             'TCP segment boundaries need not be application-message boundaries.',
             'Reply matching is timing-based and may be wrong for unsolicited traffic.',
             'A missing packet can result from capture topology, filters or packet loss.',
         ]}
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / 'analysis.json').write_text(json.dumps(s, indent=2, ensure_ascii=False),
                                           encoding='utf-8')
    (args.out / 'report.md').write_text(report_text(s, devices, 30), encoding='utf-8')
    write_csv(args.out / 'changes.csv',
              ['previous_frame', 'current_frame', 'offset_s', 'gap_s', 'flow',
               'payload_length', 'changed_byte_count', 'changed_offsets_zero_based',
               'before_hex', 'after_hex', 'candidate_interpretations_UNVERIFIED'], changes, args.progress_every)
    write_csv(args.out / 'messages.csv',
              ['frame', 'offset_s', 'protocol', 'src', 'dst', 'sport', 'dport',
               'src_mac', 'dst_mac', 'tcp_seq', 'length', 'payload_hex', 'payload_ascii'], (
                   {'frame': m.frame, 'offset_s': round(m.t - origin, 6),
                    'protocol': m.protocol, 'src': m.src, 'dst': m.dst,
                    'sport': m.sport, 'dport': m.dport,
                    'src_mac': m.smac, 'dst_mac': m.dmac,
                    'tcp_seq': m.tcp_seq, 'length': len(m.data),
                    'payload_hex': m.data.hex(' '), 'payload_ascii': ascii_preview(m.data, 256)}
                   for m in messages), args.progress_every)
    print(f'Frames: {capture_stats["frames_total"]}; application payloads: {len(messages)}')
    print(f'Families: {len(fs)}; sequential changes: {total_changes}; '
          f'candidate UDP replies: {total_replies}')
    for f in fs[:5]:
        print(f'  {f["count"]:5d}x {f["title"]} | variable={f["variable_offsets_zero_based"][:15]}')
    print(f'Written to: {args.out.resolve()}')


if __name__ == '__main__':
    main()
