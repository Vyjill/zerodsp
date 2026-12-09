#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = ["scapy"]
# ///
"""ADMARK output 1/2 unlink/link diagnostic: PASSIVE PCAP capture only.

Requires zerodsp_probe.py and zerodsp_gain_sweep.py beside this script, plus
Scapy and Npcap (on Windows). Does not send packets or change the DSP itself.

Suggested Windows usage:
    py -m pip install scapy
    py zerodsp_output_link_probe.py --list-ifaces
    py zerodsp_output_link_probe.py --iface "Ethernet" --model AD42

Initial GUI setup, BEFORE starting the experiment:
    1. Select the intended ADMARK unit in ALLControl.
    2. Save your preset, mute audio/avoid playing sound.
    3. Disable the Output 1/2 link on the X-over screen. Check that it is OFF.
    4. Select milliseconds; set Output 1 AND Output 2 delays to 0 ms.

The 6 short steps (one Enter press after each GUI action):
    UNLINKED: Output 1 -> 1 ms, Output 2 -> 2 ms,
              Output 1 -> 0 ms, Output 2 -> 0 ms.
    LINKED:   Enable Output 1/2 link, then change Output 1 -> 1 ms.

's' skips a step without changing the GUI; 'q' saves and quits at any time.
You may quit after the four unlinked adjustments if you wish. GUI values in
reports are intended actions, not independently measured or authenticated.
The final linked test is informative only if both delays really read 0 ms
just before you enable linking. Observe whether the OTHER output changes.

Result files: .pcap, .session.json, .analysis.json, .report.txt.
Upload the last two; retain .pcap and .session.json locally.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime
import json
from pathlib import Path
import time

from zerodsp_probe import CaptureSession, apipa, show_interfaces
from zerodsp_gain_sweep import extract_requests

EXPECTED_MACS = {
    'AD42': 'b8:96:74:02:d0:7d',
    'AD442': 'b8:96:74:02:a1:58',
}
POLL = bytes.fromhex('00 04 44 4a fd 00 ff')
DELAY_MASK = 0x6317B284
SECONDARY_MASK = 0x1F2B

# The user does not need to enter any numeric values in the terminal.
PLAN = (
    {'phase': 'unlinked', 'control': 'output_1_delay', 'output': 1, 'delay_ms': 1,
     'instruction': 'Keep Output 1/2 UNLINKED. Set only OUTPUT 1 delay to 1 ms.\n'
                    'Notice whether Output 2 remains at 0 ms.'},
    {'phase': 'unlinked', 'control': 'output_2_delay', 'output': 2, 'delay_ms': 2,
     'instruction': 'Keep Output 1/2 UNLINKED. Set only OUTPUT 2 delay to 2 ms.\n'
                    'Notice whether Output 1 remains at 1 ms.'},
    {'phase': 'unlinked', 'control': 'output_1_delay', 'output': 1, 'delay_ms': 0,
     'instruction': 'Keep Output 1/2 UNLINKED. Reset only OUTPUT 1 delay to 0 ms.'},
    {'phase': 'unlinked', 'control': 'output_2_delay', 'output': 2, 'delay_ms': 0,
     'instruction': 'Keep Output 1/2 UNLINKED. Reset only OUTPUT 2 delay to 0 ms.\n'
                    'Verify BOTH output delays now read 0 ms before continuing.'},
    {'phase': 'link_change', 'control': 'output_1_2_link', 'output': None,
     'instruction': 'On the X-over page, ENABLE the Output 1/2 link.\n'
                    'Do not edit any delays in this step. Check both delays still read 0 ms.'},
    {'phase': 'linked', 'control': 'output_1_delay', 'output': 1, 'delay_ms': 1,
     'instruction': 'With Output 1/2 LINKED, set OUTPUT 1 delay to 1 ms.\n'
                    'Notice whether Output 2 changes to 1 ms as well.'},
)


def xor_all(raw: bytes) -> int:
    result = 0
    for b in raw:
        result ^= b
    return result


def paths_for(pcap: Path) -> dict[str, Path]:
    base = str(pcap.with_suffix(''))
    return {kind: Path(base + '.' + kind) for kind in
            ('pcap', 'session.json', 'analysis.json', 'report.txt')}


def select_target(doc: dict, override: str | None) -> tuple[str | None, str]:
    if override:
        return override, 'explicit --target-ip'
    if doc.get('target_ip_manual'):
        return doc['target_ip_manual'], 'operator-specified IP during capture'
    for peer in doc.get('inventory', []):
        if peer.get('mac', '').lower() == EXPECTED_MACS[doc['model']]:
            ips = [ip for ip in peer.get('ips', []) if apipa(ip)]
            if len(ips) == 1:
                return ips[0], 'prior device/MAC association; model label tentative'
    return None, 'MAC association unresolved; all destinations retained'


def decode_message(message) -> dict:
    raw = message.raw
    result = {
        'timestamp': message.timestamp,
        'frame_number': message.frame_number,
        'dst_ip': message.dst_ip,
        'dst_mac': message.dst_mac,
        'opcode': message.opcode,
        'length': len(raw),
        'hex': raw.hex(' '),
        'xor_all': f'{xor_all(raw):02x}',
        'matches_xor_aa': xor_all(raw) == 0xAA,
        'delay_candidate': len(raw) in (19, 29) and raw[:5] in
                           (bytes.fromhex('00 0e 44 4a ed'),
                            bytes.fromhex('00 18 44 4a ed')),
    }
    if result['delay_candidate']:
        result['selector_byte_8'] = f'{raw[8]:02x}'
        result['field_10_13'] = raw[10:14].hex(' ')
        decoded_us = int.from_bytes(raw[10:14], 'big') ^ DELAY_MASK
        result['decoded_delay_ms_candidate'] = decoded_us / 1000
        if len(raw) == 29:
            result['field_22_23'] = raw[22:24].hex(' ')
            result['decoded_secondary_ms_candidate'] = (
                int.from_bytes(raw[22:24], 'big') ^ SECONDARY_MASK
            ) / 1000
        else:
            result['field_22_23'] = None
            result['decoded_secondary_ms_candidate'] = None
        result['variable_trailer'] = raw[-2:].hex(' ')
    return result


def analyze(pcap: Path, doc: dict, override: str | None = None) -> tuple[dict, str]:
    messages, stats = extract_requests(pcap, doc['pc_mac'])
    target, basis = select_target(doc, override)
    steps = []
    for step in doc.get('steps', []):
        start, end = float(step['start_unix_s']), float(step['end_unix_s'])
        within = [m for m in messages if start <= m.timestamp <= end]
        nonpoll = [m for m in within if not m.is_poll]
        target_messages = [m for m in nonpoll if target is None or m.dst_ip == target]
        item = {
            **step,
            'poll_count_all_devices': len(within) - len(nonpoll),
            'nonpoll_by_ip': dict(Counter(m.dst_ip for m in nonpoll)),
            'target_nonpoll': [decode_message(m) for m in target_messages],
        }
        item['delay_candidates'] = [m for m in item['target_nonpoll']
                                    if m['delay_candidate']]
        # This is an observation, not proof of a particular output or GUI state.
        item['unique_delay_candidate'] = (item['delay_candidates'][0]
                                          if len(item['delay_candidates']) == 1 else None)
        steps.append(item)

    lines = [
        'ADMARK OUTPUT 1/2 LINK DIAGNOSTIC (passive capture)',
        f"Capture: {pcap.name}; frames={stats['ethernet_frames_read']}; "
        f"requests={stats['parsed_requests']}; polls={stats['poll_requests']}",
        f"Selected GUI model: {doc['model']}; DSP destination: {target or 'UNRESOLVED'}",
        f'Target basis: {basis}',
        'GUI values and link state are operator-intended, NOT read back from DSP.',
        'Offsets are zero-based. Known delay field @10:14 is BE microseconds XOR 0x6317B284.',
        'The secondary field @22:24, when present, is an UNVERIFIED semantic mapping.',
        '',
    ]
    for index, step in enumerate(steps):
        if step.get('baseline'):
            lines.append(f"BASELINE: {sum(step['nonpoll_by_ip'].values())} nonpoll "
                         f"messages; by IP: {step['nonpoll_by_ip']}")
            continue
        lines.append(f"{index}. [{step['phase']}] {step['control']}"
                     + (f" -> {step['delay_ms']} ms" if 'delay_ms' in step else ' -> ON')
                     + f" | performed={step['performed']} "
                       f"| candidate messages={len(step['delay_candidates'])} "
                       f"| nonpoll by IP={step['nonpoll_by_ip']}")
        if not step['performed']:
            lines.append('   NOTE: skipped/interrupted step; do not infer the intended GUI state.')
        if not step['target_nonpoll']:
            lines.append('   No non-poll commands to target in this window.')
        for m in step['target_nonpoll']:
            details = f" frame#{m['frame_number']} dst={m['dst_ip']} "
            details += f"type={m['opcode']} len={m['length']} xor={m['xor_all']}"
            if m['delay_candidate']:
                details += (f" selector[8]={m['selector_byte_8']} "
                            f"primary[10:14]={m['field_10_13']} "
                            f"primary_decoded={m['decoded_delay_ms_candidate']:g}ms")
                if m['field_22_23'] is not None:
                    details += (f" secondary[22:24]={m['field_22_23']} "
                                f"secondary_decoded={m['decoded_secondary_ms_candidate']:g}ms")
            lines.append(details)
            lines.append('    ' + m['hex'])
        if len(step['delay_candidates']) != 1 and step['performed'] and step['phase'] != 'link_change':
            lines.append('   AMBIGUOUS: zero or multiple delay candidates. See each packet above.')
        lines.append('')

    lines += [
        'INTERPRETATION CHECKLIST:',
        '- Compare 1 ms Output 1 with 2 ms Output 2 while explicitly UNLINKED.',
        '- For 29-byte packets, compare primary vs secondary decoded values.',
        '- Link-toggle packets may be structurally different; do not label them as delays.',
        '- Look for an output selector or bundle-size change after link is enabled.',
        '- An identical packet for both GUI outputs does not establish independent addressing.',
        '- Tell us if changing one unlinked output changed the OTHER GUI delay readout.',
        '- Upload .report.txt and .analysis.json; keep the .pcap for further investigation.',
    ]
    result = {
        'version': '0.7', 'experiment': 'output_1_2_link_unlink',
        'pcap': str(pcap), 'model_selected': doc['model'],
        'target_ip': target, 'target_basis': basis,
        'preflight': doc.get('preflight'), 'capture_stats': stats,
        'steps': steps,
        'uncertainties': [
            'GUI values and link state are user-intended, not automatically read back.',
            'The 29-byte packet secondary delay field has not been assigned to an output.',
            'An ED 19/29 command may encode a linked pair or independent outputs.',
        ],
    }
    return result, '\n'.join(lines).rstrip() + '\n'


def save_results(pcap: Path, doc: dict, target_ip: str | None = None) -> None:
    report_data, report_text = analyze(pcap, doc, target_ip)
    paths = paths_for(pcap)
    paths['analysis.json'].write_text(json.dumps(report_data, indent=2), encoding='utf-8')
    paths['report.txt'].write_text(report_text, encoding='utf-8')
    print('\nUpload these two files:')
    print(' ', paths['report.txt'])
    print(' ', paths['analysis.json'])
    print('Retain the .pcap and .session.json on your computer.')


def record_step(session: CaptureSession, name: str, settle: float,
                **metadata: object) -> tuple[dict, str]:
    print('\n' + '-' * 64)
    print(name)
    print("When done, press Enter once. 's' to SKIP, 'q' to QUIT.", flush=True)
    session.begin(name)
    try:
        reply = input('DONE [Enter] / SKIP [s] / QUIT [q]: ').strip().lower()
    except (KeyboardInterrupt, EOFError):
        reply = 'q'
    time.sleep(settle)
    event = session.end()
    status = 'performed' if reply == '' else ('skipped' if reply in ('s', 'skip') else 'quit')
    record = {
        **metadata,
        'name': event.name, 'start_unix_s': event.start, 'end_unix_s': event.end,
        'performed': status == 'performed', 'response': reply,
        'captured_frames': len(event.records),
        'dropped_from_memory': event.dropped_from_memory,
    }
    return record, status


def live(args: argparse.Namespace) -> None:
    if not args.iface:
        raise SystemExit('Supply --iface "Ethernet", or run --list-ifaces first.')
    pcap = Path(args.prefix or f'admark_output_link_{datetime.now():%Y%m%d_%H%M%S}.pcap')
    if pcap.suffix != '.pcap':
        pcap = Path(str(pcap) + '.pcap')
    paths = paths_for(pcap)
    existing = [p for p in paths.values() if p.exists()]
    if existing:
        raise SystemExit('Output already exists: ' + ', '.join(str(p) for p in existing))
    session = CaptureSession(args.iface, pcap)
    if not apipa(session.pc_ip):
        raise SystemExit(f'{args.iface!r} has IP {session.pc_ip}; select the 169.254.x.x DSP NIC.')

    print(f'Capturing on {args.iface}: PC {session.pc_ip} / {session.pc_mac}')
    print(f'Select {args.model} in the GUI; use its OUTPUT 1/2 delay controls.')
    print('Save preset and mute audio before starting. This program sends NO commands.')
    print('UNLINK Output 1/2; set BOTH output delays to 0 ms (milliseconds).')
    print('Verify Output 1/2 link indicator is OFF before starting.')
    input('Press Enter ONCE when setup is complete: ')

    steps: list[dict] = []
    preflight: dict = {}
    try:
        session.start()
        print('\nPreflight: listening for existing PC -> DSP polls ...', flush=True)
        session.begin('Network preflight')
        time.sleep(args.preflight)
        exp = session.end()
        pc_packets = [r for r in exp.records if r.src_mac == session.pc_mac and
                      r.protocol == 'TCP' and r.dport == 50675]
        polls = [r for r in pc_packets if len(r.payload) == 9 and
                 r.payload.startswith(POLL)]
        preflight = {
            'pc_to_dsp_frames': len(pc_packets), 'polls': len(polls),
            'dst_ips': dict(Counter(r.dst_ip for r in pc_packets)),
        }
        print('Preflight:', preflight)
        if not polls:
            print('No DSP polling seen: wrong interface, disconnected GUI, or inactive session.')
            print('No guided changes have been requested. Capture will be saved.')
            return
        if args.target_ip and args.target_ip not in preflight['dst_ips']:
            print('Specified target IP was not observed; no guided changes requested.')
            return

        session.begin('Idle baseline; no GUI actions')
        time.sleep(args.baseline)
        exp = session.end()
        steps.append({
            'name': exp.name, 'baseline': True,
            'start_unix_s': exp.start, 'end_unix_s': exp.end,
            'performed': False, 'captured_frames': len(exp.records),
        })

        for i, item in enumerate(PLAN, 1):
            text = f'STEP {i}/{len(PLAN)}: {item["instruction"]}'
            step, status = record_step(session, text, args.settle,
                                       step_index=i, **{
                                           key: value for key, value in item.items()
                                           if key != 'instruction'
                                       })
            steps.append(step)
            if status == 'quit':
                print('Finishing early and preserving results.')
                break
            if status == 'skipped':
                print('Step skipped. Keep GUI state as it was, or quit and restart if changed.')
                if i in (3, 4, 5):
                    print('WARNING: subsequent linked test assumes BOTH delays are 0 ms')
                    print('and link is ON. Quit if those assumptions are not true.')
        print('\nDone. You may restore the saved DSP preset if desired.')
        print('Please report if either OUTPUT 1 or 2 affected the other while UNLINKED,')
        print('and whether the LINKED change moved both output delay readouts.')
    except (KeyboardInterrupt, EOFError):
        print('\nInterrupted; preserving capture.')
    finally:
        if session.current is not None:
            session.end()
        session.stop()
        doc = {
            'version': '0.7', 'model': args.model, 'iface': args.iface,
            'pc_mac': session.pc_mac, 'pc_ip': session.pc_ip,
            'target_ip_manual': args.target_ip,
            'inventory': session.inventory.snapshot(),
            'preflight': preflight, 'steps': steps,
        }
        paths['session.json'].write_text(json.dumps(doc, indent=2), encoding='utf-8')
        if steps and preflight.get('polls'):
            try:
                save_results(pcap, doc, args.target_ip)
            except Exception as exc:
                print(f'Analysis failed: {exc!r}')
                print(f'Raw capture and session metadata still saved: {pcap}')
                print('Run --analyze later when the cause is resolved.')
        else:
            print(f'Saved diagnostics: {pcap} and {paths["session.json"]}')


def main() -> None:
    parser = argparse.ArgumentParser(description='Passive ADMARK Output 1/2 link probe')
    parser.add_argument('--iface', help='Windows Ethernet interface, e.g. "Ethernet"')
    parser.add_argument('--model', choices=tuple(EXPECTED_MACS), default='AD42')
    parser.add_argument('--target-ip', help='Explicit DSP IP, useful if MAC association changes')
    parser.add_argument('--prefix', help='Output capture prefix; .pcap appended if absent')
    parser.add_argument('--preflight', type=float, default=3.0)
    parser.add_argument('--baseline', type=float, default=2.0)
    parser.add_argument('--settle', type=float, default=0.7)
    parser.add_argument('--list-ifaces', action='store_true')
    parser.add_argument('--analyze', help='Re-analyze an existing .pcap with its session JSON')
    parser.add_argument('--session', help='Optional .session.json path for --analyze')
    args = parser.parse_args()
    if args.list_ifaces:
        show_interfaces()
        return
    if args.analyze:
        pcap = Path(args.analyze)
        docpath = Path(args.session or str(pcap.with_suffix('')) + '.session.json')
        if not pcap.is_file() or not docpath.is_file():
            parser.error(f'Missing {pcap} or {docpath}')
        doc = json.loads(docpath.read_text(encoding='utf-8'))
        save_results(pcap, doc, args.target_ip)
        return
    if args.preflight <= 0 or args.baseline <= 0 or args.settle < 0:
        parser.error('preflight and baseline must be positive; settle must be >= 0')
    live(args)


if __name__ == '__main__':
    main()
