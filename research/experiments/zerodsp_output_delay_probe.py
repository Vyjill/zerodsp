#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = ["scapy"]
# ///
"""ADMARK OUTPUT delay mini-probe (passive; three edits on each of 4 outputs).

Place beside zerodsp_probe.py and zerodsp_gain_sweep.py. Requires Scapy and Npcap.
    py zerodsp_output_delay_probe.py --iface "Ethernet" --model AD42
    py zerodsp_output_delay_probe.py --analyze admark_output_delay_YYYYMMDD_HHMMSS.pcap

In the OEM GUI: select the desired DSP; unlink the FOUR OUTPUT channels;
select OUTPUT delay in milliseconds, and set all four to 0 ms beforehand.
Each output: set 1 ms, then 2 ms, then 0 ms. Press Enter ONCE after each
change; 's' skips a step and 'q' ends early. Nothing is sent to the DSP.
The script captures all traffic, saves the PCAP, and compares non-poll commands.
All GUI settings in the report are *operator intended*, not independently read.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime
import json
from pathlib import Path
import sys
import time

from zerodsp_probe import CaptureSession, apipa, show_interfaces
from zerodsp_gain_sweep import extract_requests

PORT = 50675
POLL_PREFIX = bytes.fromhex('00 04 44 4a fd 00 ff')
MODEL_MAC = {'AD42': 'b8:96:74:02:d0:7d', 'AD442': 'b8:96:74:02:a1:58'}
SCALES = {1: 'milliseconds', 1000: 'microseconds', 48: '48 kHz samples',
          96: '96 kHz samples'}


def xor_all(blob: bytes) -> int:
    result = 0
    for byte in blob:
        result ^= byte
    return result


def outputs_for(pcap: Path) -> dict[str, Path]:
    base = pcap.with_suffix('')
    return {suffix: Path(f'{base}.{suffix}')
            for suffix in ('pcap', 'session.json', 'analysis.json', 'report.txt')}


def choose_target(doc: dict, override: str | None) -> tuple[str | None, str]:
    if override:
        return override, 'operator-specified IP'
    expected_mac = MODEL_MAC.get(doc['model'], '')
    for device in doc.get('inventory', []):
        if device.get('mac', '').lower() == expected_mac:
            aps = [ip for ip in device.get('ips', []) if apipa(ip)]
            if len(aps) == 1:
                return aps[0], 'previous capture MAC association (tentative)'
    return None, 'no unique known DSP MAC; examine all observed destinations'


def normalize_message(m) -> dict:
    raw = m.raw
    return {'timestamp': m.timestamp, 'frame_number': m.frame_number,
            'dst_ip': m.dst_ip, 'opcode': m.opcode, 'length': len(raw),
            'hex': raw.hex(' '), 'xor_all': f'{xor_all(raw):02x}'}


def action_candidate(step: dict) -> dict | None:
    """Prefer one 19-byte ED, otherwise one non-periodic non-maintenance request.

    Do not force an ambiguous burst into a parameter/setting pair.
    """
    messages = step['target_nonpoll']
    ed19 = [m for m in messages if m['opcode'] == '0xed' and m['length'] == 19]
    if len(ed19) == 1:
        return ed19[0]
    unusual = [m for m in messages if not (m['opcode'] == '0xea' and m['length'] == 44)]
    return unusual[0] if len(unusual) == 1 else None


def find_exact_masks(observations: list[dict]) -> list[dict]:
    """Find XOR(field, scaled_ms) constants shared by all four output channels.

    This is discovery, NOT proof: with only 0, 1 and 2 ms, several fields or
    scalings can fit by coincidence. Inspect individual output consistency too.
    """
    eligible = [s for s in observations if s.get('performed') and s.get('candidate')]
    if not eligible:
        return []
    min_length = min(c['candidate']['length'] for c in eligible)
    results = []
    for nbytes in (4, 2):
        for offset in range(5, min_length - 2 - nbytes + 1):
            for order in ('big', 'little'):
                for scale, interpretation in SCALES.items():
                    if any(int(s['delay_ms']) * scale >= (1 << (nbytes * 8)) for s in eligible):
                        continue
                    items = []
                    for s in eligible:
                        packet = bytes.fromhex(s['candidate']['hex'])
                        num = int.from_bytes(packet[offset:offset + nbytes], order)
                        mask = num ^ (int(s['delay_ms']) * scale)
                        items.append((s['channel'], s['delay_ms'], mask))
                    by_channel = defaultdict(set)
                    for channel, delay, mask in items:
                        by_channel[channel].add((int(delay), mask))
                    channel_masks = {}
                    for ch, pairs in by_channel.items():
                        # Insist on all three distinct values for that channel.
                        if {v for v, _ in pairs} == {0, 1, 2}:
                            masks = {mask for _, mask in pairs}
                            if len(masks) == 1:
                                channel_masks[ch] = next(iter(masks))
                    if not channel_masks:
                        continue
                    shared = len(channel_masks) == 4 and len(set(channel_masks.values())) == 1
                    if not shared and len(channel_masks) < 2:
                        continue
                    results.append({'width_bytes': nbytes, 'offset': offset,
                                    'byteorder': order, 'unit': interpretation, 'scale': scale,
                                    'per_output_masks': {str(k): f'0x{v:0{nbytes*2}x}'
                                                         for k, v in sorted(channel_masks.items())},
                                    'same_mask_all_4_outputs': shared,
                                    'matches_input_delay_mask': bool(shared and scale == 1000 and
                                        ((nbytes == 4 and next(iter(channel_masks.values())) == 0x6317B284)
                                         or (nbytes == 2 and next(iter(channel_masks.values())) == 0xB284)))})
    results.sort(key=lambda r: (not r['same_mask_all_4_outputs'],
                                 not r['matches_input_delay_mask'],
                                 r['scale'] != 1000, r['offset'] != 10,
                                 r['width_bytes'] != 4, r['offset']))
    return results


def analyze(pcap: Path, doc: dict, target_override: str | None = None) -> tuple[dict, str]:
    parsed, stats = extract_requests(pcap, doc['pc_mac'])
    target, basis = choose_target(doc, target_override or doc.get('target_ip_manual'))
    steps = []
    for step in doc['steps']:
        relevant = [m for m in parsed if step['start_unix_s'] <= m.timestamp <= step['end_unix_s']]
        nonpoll = [m for m in relevant if not m.is_poll]
        candidates = [normalize_message(m) for m in nonpoll
                      if target is None or m.dst_ip == target]
        row = {**step, 'poll_count_all_devices': len(relevant) - len(nonpoll),
               'nonpoll_by_ip': dict(Counter(m.dst_ip for m in nonpoll)),
               'target_nonpoll': candidates}
        row['candidate'] = action_candidate(row) if row.get('performed') else None
        steps.append(row)

    obs = [s for s in steps if s.get('channel') in (1, 2, 3, 4)]
    masks = find_exact_masks(obs)
    by_channel = defaultdict(list)
    report = [f'ADMARK OUTPUT DELAY mini-probe: {pcap.name}',
              f"Model selected in GUI: {doc['model']} | selected DSP IP: {target} ({basis})",
              f"Capture: {stats['ethernet_frames_read']} frames; "
              f"{stats['parsed_requests']} parsed requests; {stats['poll_requests']} polls",
              'GUI settings are operator-intended, not measured by the script.',
              '', 'PER OUTPUT (three adjustments each: 1, 2, 0 ms):']
    for step in obs:
        ch, delay = step['channel'], step['delay_ms']
        c = step['candidate']
        status = 'SKIPPED' if not step.get('performed') else ('FOUND' if c else 'NO UNIQUE COMMAND')
        report.append(f'  OUT{ch} -> {delay} ms: {status}; nonpoll_by_ip={step["nonpoll_by_ip"]}')
        if c:
            data = bytes.fromhex(c['hex'])
            report.append(f"    type={c['opcode']} len={c['length']} "
                          f"frame#{c['frame_number']} XOR(all)={c['xor_all']}")
            report.append(f"    payload: {c['hex']}")
            if len(data) >= 17:
                report.append(f"    bytes[8]={data[8]:02x} "
                              f"bytes[10:14]={data[10:14].hex(' ')}")
            by_channel[ch].append(c)
        if step.get('performed') and not c and step['target_nonpoll']:
            report.extend(f"    OTHER: {m['hex']}" for m in step['target_nonpoll'][:5])
    report.extend(['', 'EXACT XOR MASK CANDIDATES (0/1/2 ms):'])
    if not masks:
        report.append('  None with all 3 settings on at least 2 outputs; inspect packet hex above.')
    else:
        for entry in masks[:16]:
            report.append('  ' + json.dumps(entry, sort_keys=True))
        if len(masks) > 16:
            report.append(f'  ... {len(masks)-16} more in analysis JSON')
    report.extend(['', 'IMPORTANT: A 0/1/2 ms sweep CANNOT prove 32-bit integer encoding '
                   '(upper 16 bits may be constant). It does compare output IDs and possible XOR masks.',
                   'Upload .report.txt and .analysis.json; keep .pcap locally.'])
    result = {'version': '0.6', 'experiment': 'output_delay_ms', 'pcap': str(pcap),
              'model_selected': doc['model'], 'target_ip': target, 'target_basis': basis,
              'preflight': doc.get('preflight'), 'capture_stats': stats,
              'steps': steps, 'exact_mask_candidates': masks}
    return result, '\n'.join(report) + '\n'


def save_analysis(pcap: Path, doc: dict, target_ip: str | None = None) -> None:
    result, report = analyze(pcap, doc, target_ip)
    paths = outputs_for(pcap)
    paths['analysis.json'].write_text(json.dumps(result, indent=2), encoding='utf-8')
    paths['report.txt'].write_text(report, encoding='utf-8')
    print(f"\nUPLOAD THESE TWO FILES:\n  {paths['report.txt']}\n  {paths['analysis.json']}")


def live(args: argparse.Namespace) -> None:
    if not args.iface:
        raise SystemExit('Specify --iface "Ethernet" or run --list-ifaces.')
    pcap = Path(args.prefix or f"admark_output_delay_{datetime.now():%Y%m%d_%H%M%S}")
    if pcap.suffix != '.pcap':
        pcap = Path(str(pcap) + '.pcap')
    paths = outputs_for(pcap)
    if any(p.exists() for p in paths.values()):
        raise SystemExit('Output already exists; supply a different --prefix.')
    paths['pcap'].parent.mkdir(parents=True, exist_ok=True)
    session = CaptureSession(args.iface, pcap)
    print(f'Interface: {args.iface}, PC IP: {session.pc_ip}, MAC: {session.pc_mac}')
    if not apipa(session.pc_ip):
        raise SystemExit('Wrong network adapter: choose the 169.254.x.x interface.')
    print(f'Select {args.model} in the GUI. UNLINK all four OUTPUT channels.')
    print('Set all FOUR OUTPUT DELAYS to 0 ms (unit MILLISECONDS).')
    print('No commands are sent to the DSP. Save your preset first; test with audio muted.')
    input('When all four outputs are at 0 ms, press ENTER once to start: ')
    steps = []
    preflight = {}
    try:
        session.start()
        session.begin('PREFLIGHT idle')
        time.sleep(args.preflight)
        rec = session.end().records
        pc_packets = [r for r in rec if r.src_mac == session.pc_mac and r.protocol == 'TCP'
                      and r.dport == PORT and apipa(r.dst_ip) and r.payload]
        preflight = {'pc_to_dsp_frames': len(pc_packets),
                     'polls': sum(r.payload.startswith(POLL_PREFIX) for r in pc_packets),
                     'ip_counts': dict(Counter(r.dst_ip for r in pc_packets))}
        print('Preflight:', preflight)
        if not preflight['polls']:
            print('No Admark polling detected. Wrong interface or GUI disconnected: stopping.')
            return
        if args.target_ip and args.target_ip not in preflight['ip_counts']:
            print(f"Target {args.target_ip} absent from capture. Stopping.")
            return
        session.begin('IDLE baseline')
        time.sleep(args.baseline)
        exp = session.end()
        steps.append({'name': exp.name, 'start_unix_s': exp.start,
                      'end_unix_s': exp.end, 'performed': False, 'channel': None})
        for ch in range(1, 5):
            if ch > 1:
                input(f'\nSelect OUTPUT {ch} delay in the GUI (currently 0 ms). '
                      'Press ENTER when selected: ')
            current = '0'
            for value in ('1', '2', '0'):
                print(f'\nOUTPUT {ch}: {current} -> {value} ms. Change only OUTPUT {ch} delay.')
                print("Press ENTER when done, 's' to skip, 'q' to quit.", flush=True)
                session.begin(f'Output {ch} delay {current} -> {value} ms')
                response = input('DONE [Enter] / SKIP [s] / QUIT [q]: ').strip().lower()
                time.sleep(args.settle)
                exp = session.end()
                good = response == ''
                steps.append({'name': exp.name, 'channel': ch, 'delay_ms': value,
                              'previous_delay_ms': current, 'performed': good,
                              'reply': response, 'start_unix_s': exp.start,
                              'end_unix_s': exp.end,
                              'captured_frames': len(exp.records),
                              'dropped_from_memory': exp.dropped_from_memory})
                if good:
                    current = value
                if response in ('q', 'quit'):
                    raise StopIteration
                if response not in ('', 's', 'skip'):
                    print('Unexpected reply: step excluded from analysis.')
                if not good:
                    print('Skipped: leave current GUI delay unchanged. If it changed, quit and restart.')
    except StopIteration:
        print('Finishing early.')
    except (KeyboardInterrupt, EOFError):
        print('Interrupted; saving capture.')
    finally:
        if session.current is not None:
            session.end()
        session.stop()
        document = {'version': '0.6', 'model': args.model, 'pc_mac': session.pc_mac,
                    'pc_ip': session.pc_ip, 'iface': args.iface,
                    'target_ip_manual': args.target_ip, 'preflight': preflight,
                    'inventory': session.inventory.snapshot(), 'steps': steps}
        paths['session.json'].write_text(json.dumps(document, indent=2), encoding='utf-8')
        if len(steps) > 1 and preflight.get('polls'):
            save_analysis(pcap, document, args.target_ip)
        else:
            print(f"Saved diagnostics: {pcap} and {paths['session.json']}")


def main() -> None:
    p = argparse.ArgumentParser(description='Passive short Admark output delay capture')
    p.add_argument('--iface', help='APIPA network interface, e.g. "Ethernet"')
    p.add_argument('--model', choices=('AD42', 'AD442'), default='AD42')
    p.add_argument('--target-ip', help='Optional IP of device selected in GUI')
    p.add_argument('--list-ifaces', action='store_true')
    p.add_argument('--analyze', help='Offline re-analysis of matching PCAP + session JSON')
    p.add_argument('--session', help='Override .session.json path for --analyze')
    p.add_argument('--prefix', help='Custom output prefix (.pcap optional)')
    p.add_argument('--preflight', type=float, default=3.0)
    p.add_argument('--baseline', type=float, default=2.0)
    p.add_argument('--settle', type=float, default=0.7)
    args = p.parse_args()
    if args.list_ifaces:
        show_interfaces()
    elif args.analyze:
        pcap = Path(args.analyze)
        session_json = Path(args.session or str(pcap.with_suffix('')) + '.session.json')
        if not pcap.is_file() or not session_json.is_file():
            p.error(f'Missing {pcap} or {session_json}')
        doc = json.loads(session_json.read_text(encoding='utf-8'))
        save_analysis(pcap, doc, args.target_ip)
    else:
        if args.preflight <= 0 or args.baseline <= 0 or args.settle < 0:
            p.error('preflight and baseline must be > 0; settle must be >= 0')
        live(args)


if __name__ == '__main__':
    main()
