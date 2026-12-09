#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = ["scapy"]
# ///
"""ADMARK inventory-driven PASSIVE protocol mapper, v1.0.

Live capture: requires the two existing helper scripts zerodsp_probe.py and
zerodsp_gain_sweep.py (unchanged), plus Scapy and Npcap on Windows.

Example:
 py zerodsp_inventory_mapper.py --list-parameters --inventory admark_parameter_inventory_screenshots_v2.json
 py zerodsp_inventory_mapper.py --iface "Ethernet" --model AD42 --inventory admark_parameter_inventory_screenshots_v2.json --group basic --output 1
 py zerodsp_inventory_mapper.py --resume admark_map_AD42_output1_basic.progress.json

ONLY CAPTURES traffic. Does NOT send packets, connect to a device, change a GUI
control, or reproduce control commands. All labels refer to OPERATOR-INTENDED
GUI actions, not to readback from the DSP. Never run while amplifying audio.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime
import hashlib
import json
from pathlib import Path
import sys
import time
from typing import Any

VERSION = '1.0'
EXPECTED_MACS = {'AD42': 'b8:96:74:02:d0:7d', 'AD442': 'b8:96:74:02:a1:58'}
POLL_PREFIX = bytes.fromhex('00 04 44 4a fd 00 ff')
DELAY_MASK = 0x6317B284
GAIN_MASK = 0x6317
SECONDARY_DELAY_MASK = 0x1F2B


def write_json_atomic(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.tmp')
    temp.write_text(json.dumps(value, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    temp.replace(path)


def read_json(path: Path) -> dict:
    value = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(value, dict):
        raise ValueError(f'{path} must contain a JSON object')
    return value


def inventory_paths(doc: dict) -> dict[str, dict]:
    """Expand actual inventory schema, including repeated channels, EQ bands
    and nested object fields. No claimed DSP address is inferred here."""
    paths: dict[str, dict] = {}

    def members(prefix: str, items: list[dict]) -> None:
        for p in items:
            name = prefix + '.' + p['id']
            repetition = p.get('repeats', {})
            if 'count' in repetition:
                count, index = int(repetition['count']), int(repetition.get('index_base', 1))
                if not 0 <= count <= 1000:
                    raise ValueError(f'Invalid repeat count at {name}: {count}')
                for n in range(index, index + count):
                    nested(f'{name}.{n}', p)
            else:
                nested(name, p)

    def nested(name: str, p: dict) -> None:
        children = p.get('parameters') or p.get('fields')
        if children:
            members(name, children)
        else:
            paths[name] = p

    for scope in doc['scopes']:
        scope_id = scope['id']
        repetition = scope.get('repeats', {})
        if 'count' in repetition:
            first = int(repetition.get('index_base', 1))
            for index in range(first, first + int(repetition['count'])):
                members(f'{scope_id}.{index}', scope.get('parameters', []))
        elif 'pairs' in repetition:
            for pair in repetition['pairs']:
                members(f'{scope_id}.{pair[0]}_{pair[1]}', scope.get('parameters', []))
        elif scope_id == 'routing_matrix':
            for out in range(1, int(repetition['outputs']) + 1):
                for inp in range(1, int(repetition['inputs_per_output']) + 1):
                    members(f'{scope_id}.output_{out}.input_{inp}', scope.get('parameters', []))
        elif scope_id == 'banded_compressor':
            # The screen has four bands per selected channel. Availability
            # of that window on every channel remains unverified.
            for direction in ('inputs', 'outputs'):
                channel_scope = next((s for s in doc['scopes'] if s['id'] == direction), None)
                if not channel_scope:
                    continue
                for chan in range(1, int(channel_scope['repeats']['count']) + 1):
                    for param in scope.get('parameters', []):
                        if param['id'] == 'band':
                            for band in range(1, int(repetition['band_count']) + 1):
                                members(f'{scope_id}.{direction}.{chan}.band.{band}', param.get('fields', []))
                        else:
                            members(f'{scope_id}.{direction}.{chan}', [param])
        else:
            members(scope_id, scope.get('parameters', []))
    return paths


def load_inventory(path: Path) -> tuple[dict, dict[str, dict], str]:
    raw = path.read_bytes()
    doc = json.loads(raw)
    if not isinstance(doc, dict) or not isinstance(doc.get('scopes'), list):
        raise ValueError(f'Not a supported parameter-inventory JSON: {path}')
    return doc, inventory_paths(doc), hashlib.sha256(raw).hexdigest()


def make_step(path: str, instruction: str, expected: Any, *, link: str,
              observed_type: str = 'numeric_or_enum', note: str = '') -> dict:
    return {'parameter_path': path, 'instruction': instruction,
            'intended_value': expected, 'link_state_intended': link,
            'value_kind': observed_type, 'note': note}


def generate_plan(group: str, out: int, band: int, alt_type: str) -> dict:
    base = f'outputs.{out}'
    peq = f'{base}.peq.{band}'
    u = 'Outputs must remain UNLINKED during this pilot.'
    setup = (
        f'Select the intended DSP and Output {out}. Save its preset.\n'
        'Disable ALL output links (and input links, if changing input controls).\n'
        'Stop audio sources; disconnect downstream amplification or speakers where practical.\n'
        f'Set Output {out} gain to -12 dB, MUTE=ON, polarity NORMAL.\n'
        f'Set Output {out} EQ Band {band} to ON, type Bell, frequency 1000 Hz, gain 0 dB, Q 1.0.\n'
        'Select Q (not bandwidth) in the GUI if it offers a display toggle.\n'
        'Leave all other GUI controls untouched during each capture step.\n'
        'Do NOT open/save/recall presets or change network settings during capture.'
    )
    basic = [
        make_step(f'{base}.gain', f'Set Output {out} GAIN to -11 dB (from -12 dB).', -11, link=u),
        make_step(f'{base}.gain', f'Set Output {out} GAIN back to -12 dB.', -12, link=u),
        make_step(f'{base}.mute', f'UNMUTE Output {out}. ONLY if audio source is stopped and amplification is disconnected/safe.', False, link=u, observed_type='boolean'),
        make_step(f'{base}.mute', f'MUTE Output {out} again.', True, link=u, observed_type='boolean'),
        make_step(f'{base}.phase_invert', f'Set Output {out} polarity to INVERTED.', True, link=u, observed_type='boolean'),
        make_step(f'{base}.phase_invert', f'Set Output {out} polarity back to NORMAL.', False, link=u, observed_type='boolean'),
    ]
    type_instruction = (f'On Output {out} EQ Band {band}, switch filter type from Bell to '
                        + (alt_type if alt_type else 'ONE OTHER available type; note its name for me'))
    eq = [
        make_step(f'{peq}.frequency', f'Set Output {out} EQ Band {band} frequency to 1200 Hz.', 1200, link=u),
        make_step(f'{peq}.frequency', f'Reset Output {out} EQ Band {band} frequency to 1000 Hz.', 1000, link=u),
        make_step(f'{peq}.gain', f'Set Output {out} EQ Band {band} gain to +1 dB.', 1, link=u),
        make_step(f'{peq}.gain', f'Reset Output {out} EQ Band {band} gain to 0 dB.', 0, link=u),
        make_step(f'{peq}.q_or_bandwidth', f'Set Output {out} EQ Band {band} Q to 1.4 (Q display mode).', 1.4, link=u),
        make_step(f'{peq}.q_or_bandwidth', f'Reset Output {out} EQ Band {band} Q to 1.0.', 1.0, link=u),
        make_step(f'{peq}.enabled', f'DISABLE Output {out} EQ Band {band}.', False, link=u, observed_type='boolean'),
        make_step(f'{peq}.enabled', f'ENABLE Output {out} EQ Band {band} again.', True, link=u, observed_type='boolean'),
        make_step(f'{peq}.type', type_instruction, alt_type or 'OTHER_TYPE_NAME_UNRECORDED', link=u, observed_type='enum',
                  note='If --alt-eq-type was omitted, tell the analyst which dropdown option you chose.'),
        make_step(f'{peq}.type', f'Set Output {out} EQ Band {band} filter type back to Bell.', 'Bell', link=u, observed_type='enum'),
    ]
    if group not in ('pilot', 'basic', 'eq'):
        raise ValueError(f'Unknown group: {group}')
    return {'plan_version': 1, 'label': f'{group}_output{out}_eqband{band}',
            'setup': setup, 'actions': basic + eq if group == 'pilot' else basic if group == 'basic' else eq,
            'notes': ['One GUI action per step. Press Enter once after it; never type numeric settings into this script.',
                      'GUI state is not automatically verified; skip a step if its requested setting is unavailable.',
                      'For EQ-only runs use the full setup instructions, including muting the output.']}


def validate_plan(plan: dict, known_paths: dict[str, dict]) -> None:
    if not isinstance(plan.get('actions'), list) or not plan['actions']:
        raise ValueError('Plan needs a non-empty "actions" list')
    for i, action in enumerate(plan['actions'], 1):
        path = action.get('parameter_path')
        if path not in known_paths:
            raise ValueError(f'Action {i}: {path!r} is not a leaf in the loaded inventory; use --list-parameters')
        if not isinstance(action.get('instruction'), str) or not action['instruction'].strip():
            raise ValueError(f'Action {i} needs a human-readable "instruction"')
        if action.get('intended_value', None) is None:
            raise ValueError(f'Action {i} needs an explicit "intended_value" (not GUI readback)')
        if known_paths[path].get('mapping_safety') in ('manual_only', 'exclude_from_auto_sweep'):
            raise ValueError(f'Action {i} is excluded from guided sweeps: {path}')
        if any(part in path for part in ('.limiter.', '.compressor.', '.fir.', 'network_', 'pin_')):
            raise ValueError(f'Action {i} is a sensitive control, omitted from v1 pilot: {path}')


def new_progress(path: Path, inventory_file: Path, inventory_hash: str,
                 model: str, iface: str, target_ip: str | None, plan: dict,
                 out: int, band: int) -> dict:
    return {'version': VERSION, 'inventory_file': str(inventory_file.resolve()),
            'inventory_sha256': inventory_hash, 'model': model, 'iface': iface,
            'target_ip_manual': target_ip, 'plan': plan,
            'output': out, 'band': band, 'next_index': 0,
            'completed_steps': [], 'runs': [], 'created_unix_s': time.time(),
            'progress_file': str(path.resolve()),
            'status': 'ready'}


def unique_run_files(progress_path: Path) -> dict[str, Path]:
    stamp = datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    prefix = progress_path.name.removesuffix('.progress.json')
    base = progress_path.parent / f'{prefix}_{stamp}'
    return {ext: Path(str(base) + '.' + ext)
            for ext in ('pcap', 'session.json', 'analysis.json', 'report.txt')}


def capture_libraries():
    # Lazy import permits --list-parameters and plan validation without Scapy.
    try:
        from zerodsp_probe import CaptureSession, apipa, show_interfaces
        from zerodsp_gain_sweep import extract_requests
    except (ImportError, SystemExit) as exc:
        raise SystemExit('Live/offline analysis requires zerodsp_probe.py, '
                         'zerodsp_gain_sweep.py and Scapy in the same environment. '
                         'Install Scapy: py -m pip install scapy') from exc
    return CaptureSession, apipa, show_interfaces, extract_requests


def xor_all(raw: bytes) -> int:
    result = 0
    for val in raw:
        result ^= val
    return result


def decode_message(m) -> dict:
    raw = m.raw
    entry: dict[str, Any] = {'timestamp': m.timestamp, 'frame_number': m.frame_number,
            'dst_ip': m.dst_ip, 'dst_mac': m.dst_mac, 'opcode': m.opcode,
            'length': len(raw), 'hex': raw.hex(' '),
            'selector_byte_8': f'{raw[8]:02x}' if len(raw) > 8 else None,
            'xor_all': f'{xor_all(raw):02x}', 'xor_aa_matches': xor_all(raw) == 0xAA,
            'is_poll': m.is_poll}
    if len(raw) >= 14 and raw[4] == 0xED:
        entry['value_10_11_hex'] = raw[10:12].hex(' ')
        entry['value_10_13_hex'] = raw[10:14].hex(' ')
        entry['gain_centidb_candidate'] = int.from_bytes(raw[10:12], 'big') ^ GAIN_MASK
        signed = entry['gain_centidb_candidate']
        entry['gain_db_candidate'] = (signed - 65536 if signed >= 32768 else signed) / 100
        entry['delay_ms_candidate'] = (int.from_bytes(raw[10:14], 'big') ^ DELAY_MASK) / 1000
        if len(raw) >= 26:
            entry['secondary_delay_ms_candidate'] = ((int.from_bytes(raw[22:24], 'big')
                ^ SECONDARY_DELAY_MASK) / 1000)
    return entry


def choose_target(doc: dict, all_messages: list, override: str | None) -> tuple[str | None, str | None, str]:
    expected_mac = EXPECTED_MACS[doc['model']]
    if override:
        known = {m.dst_mac.lower() for m in all_messages if m.dst_ip == override}
        if known and expected_mac not in known:
            return override, next(iter(known)), 'explicit IP; WARNING MAC differs from prior model association'
        return override, expected_mac, 'explicit IP; matching previously observed MAC if present'
    inventory = doc.get('inventory', [])
    by_mac = next((p for p in inventory if p.get('mac', '').lower() == expected_mac), None)
    if by_mac:
        ips = [ip for ip in by_mac.get('ips', [])
               if any(m.dst_ip == ip and m.dst_mac.lower() == expected_mac for m in all_messages)]
        if len(ips) == 1:
            return ips[0], expected_mac, 'previous controlled-capture MAC association (model tentative)'
    peers = {(m.dst_ip, m.dst_mac.lower()) for m in all_messages if m.dst_mac.lower() == expected_mac}
    if len(peers) == 1:
        ip, mac = next(iter(peers))
        return ip, mac, 'previous controlled-capture MAC association (model tentative)'
    return None, None, 'unresolved: provide --target-ip and inspect MAC/IP peers'


def candidate_changes(entries: list[dict]) -> list[dict]:
    """Conservative cross-step byte-difference clues, never automatic mappings.

    Only single-command observations of the same parameter and wire family are
    compared. Final 2 bytes excluded (known to vary without control changes).
    """
    groups: dict[tuple[str, int, str, str], list[tuple[Any, bytes]]] = defaultdict(list)
    for step in entries:
        if not step.get('performed') or step.get('baseline'):
            continue
        commands = step.get('target_nonpoll', [])
        if len(commands) != 1:
            continue
        raw = bytes.fromhex(commands[0]['hex'])
        key = (step['parameter_path'], len(raw), commands[0]['opcode'],
               commands[0].get('selector_byte_8') or '')
        groups[key].append((step['intended_value'], raw))
    results = []
    for (path, length, opcode, selector), obs in sorted(groups.items()):
        # Need different intended settings; if two packets have different length,
        # they belong to different families and are NOT directly byte-diffed.
        if len(obs) < 2 or len({str(value) for value, _ in obs}) < 2:
            continue
        varied = [i for i in range(0, length - 2)
                  if len({raw[i] for _, raw in obs}) > 1]
        results.append({'parameter_path': path, 'length': length,
                        'opcode': opcode, 'selector_byte_8': selector,
                        'candidate_varying_offsets': varied,
                        'observations': [{'intended_value': v, 'hex': raw.hex(' ')} for v, raw in obs],
                        'confidence': 'candidate_only',
                        'warning': 'Correlation is not an established semantic field; EQ changes may send coefficient bundles.'})
    return results


def analyze_capture(pcap: Path, doc: dict, override: str | None = None) -> tuple[dict, str]:
    _, _, _, extract_requests = capture_libraries()
    messages, stats = extract_requests(pcap, doc['pc_mac'])
    target_ip, target_mac, basis = choose_target(doc, messages, override or doc.get('target_ip_manual'))
    steps: list[dict] = []
    for step in doc.get('steps', []):
        within = [m for m in messages if step['start_unix_s'] <= m.timestamp <= step['end_unix_s']]
        nonpoll = [m for m in within if not m.is_poll]
        target = [m for m in nonpoll if target_ip is not None and m.dst_ip == target_ip
                  and (target_mac is None or m.dst_mac.lower() == target_mac)]
        item = dict(step)
        item['polls_all_devices'] = len(within) - len(nonpoll)
        item['nonpoll_by_ip'] = dict(Counter(m.dst_ip for m in nonpoll))
        item['target_nonpoll'] = [decode_message(m) for m in target]
        item['target_message_count'] = len(target)
        item['target_poll_count'] = sum(m.dst_ip == target_ip and m.is_poll for m in within)
        item['target_missing_warning'] = (target_ip is None)
        steps.append(item)
    clues = candidate_changes(steps)
    out: dict[str, Any] = {'mapper_version': VERSION, 'experiment': 'inventory_guided_passive',
                          'pcap': str(pcap), 'model_selected': doc['model'],
                          'target_ip': target_ip, 'target_mac': target_mac,
                          'target_selection_basis': basis, 'preflight': doc.get('preflight', {}),
                          'capture_stats': stats, 'steps': steps,
                          'candidate_changes': clues,
                          'caveats': [
                              'All GUI settings and link states are operator-intended, not DSP readback.',
                              'Candidate values at bytes 10..13 are shown for recognition only, not assigned to unknown parameters.',
                              'Variable final two bytes are excluded from candidate parameter offset comparisons.',
                              'Byte-difference clues from a packet with embedded coefficients need independent verification.',
                              'This tool is passive: the PC GUI, not this tool, made any control changes.']}
    lines = [f'ADMARK INVENTORY MAPPER v{VERSION} -- PASSIVE',
             f'PCAP: {pcap.name}; frames: {stats["ethernet_frames_read"]}; '
             f'parsed PC->DSP: {stats["parsed_requests"]}; polls: {stats["poll_requests"]}',
             f'Model selected: {doc["model"]}; target {target_ip or "UNRESOLVED"} '
             f'MAC {target_mac or "UNRESOLVED"} ({basis})',
             'IMPORTANT: values, setup and link states are operator-intended, NOT GUI/DSP readback.',
             'Offsets are ZERO-BASED. Raw non-poll request bytes are in .analysis.json.', '']
    for s in steps:
        if s.get('baseline'):
            lines.append(f'BASELINE: target non-poll={s["target_message_count"]}; by IP={s["nonpoll_by_ip"]}')
            continue
        lines.append(f'{s["step_index"]:02d}. {s["parameter_path"]} -> '
                     f'{s["intended_value"]!r}; status={s["status"]}; '
                     f'target non-poll={s["target_message_count"]}; all non-poll IPs={s["nonpoll_by_ip"]}')
        if s['status'] != 'performed':
            lines.append('    SKIPPED: intended setting is NOT evidence that the GUI changed.')
        if s['target_missing_warning']:
            lines.append('    WARNING: target unresolved. Full PCAP and all-device counts retained.')
        if not s['target_nonpoll']:
            lines.append('    No target-device non-poll commands in this time window.')
        for m in s['target_nonpoll']:
            lines.append(f'    frame#{m["frame_number"]} opcode={m["opcode"]} '
                         f'len={m["length"]} selector[8]={m["selector_byte_8"]} xor={m["xor_all"]}')
            lines.append('      ' + m['hex'])
        lines.append('')
    lines.append('CANDIDATE BYTE-DIFFERENCE HINTS (single-command steps only; NOT proven mappings):')
    for clue in clues:
        lines.append(f'  {clue["parameter_path"]}: len={clue["length"]} '
                     f'opcode={clue["opcode"]} selector[8]={clue["selector_byte_8"]} '
                     f'varying offsets (excluding final 2)={clue["candidate_varying_offsets"]}')
    lines.extend(['', 'NEXT: Upload this .report.txt and .analysis.json; keep the .pcap and .session.json locally.',
                  'For pauses or resumed sessions, each run has its own PCAP; the .mapping.json groups all runs.'])
    return out, '\n'.join(lines) + '\n'


def save_analysis(paths: dict[str, Path], doc: dict, override: str | None) -> dict:
    data, report = analyze_capture(paths['pcap'], doc, override)
    write_json_atomic(paths['analysis.json'], data)
    paths['report.txt'].write_text(report, encoding='utf-8')
    print('\nUpload:', paths['report.txt'], '\n        ', paths['analysis.json'])
    return data


def update_mapping(progress_file: Path, progress: dict) -> Path:
    """Append-only evidence index across runs: no packet generated or asserted."""
    mapping_file = progress_file.with_name(progress_file.name.removesuffix('.progress.json') + '.mapping.json')
    by_path: dict[str, list[dict]] = defaultdict(list)
    clues: list[dict] = []
    combined_steps: list[dict] = []
    for run in progress['runs']:
        analysis_name = run.get('analysis.json', run.get('analysis'))
        if not analysis_name:
            continue
        analysis_path = Path(analysis_name)
        if not analysis_path.is_file():
            continue
        data = read_json(analysis_path)
        for step in data.get('steps', []):
            if step.get('baseline'):
                continue
            combined_steps.append(step)
            by_path[step['parameter_path']].append({
                'run': str(analysis_path), 'status': step['status'],
                'intended_value': step['intended_value'],
                'link_state_intended': step.get('link_state_intended'),
                'nonpoll_requests': step['target_nonpoll'],
                'other_device_nonpoll_counts': step['nonpoll_by_ip']})
        for item in data.get('candidate_changes', []):
            clues.append({'run': str(analysis_path), **item})
    # A deliberate pause may split two comparison settings across PCAPs.
    # Recompute correlation hints from all completed run steps, not just each run.
    cross_run_clues = candidate_changes(combined_steps)
    write_json_atomic(mapping_file, {
        'mapper_version': VERSION, 'inventory_file': progress['inventory_file'],
        'inventory_sha256': progress['inventory_sha256'],
        'model_selected': progress['model'],
        'parameters': dict(by_path), 'per_run_candidates': clues,
        'cross_run_candidates': cross_run_clues,
        'status': 'evidence_only; not a validated device-control library',
        'notes': ['Intended GUI values are not independent DSP readback.',
                  'All observed non-poll requests are retained, even if several appear during one action.',
                  'Link states and value encodings must be validated before transmission.']})
    return mapping_file


def perform_step(session, action: dict, i: int, total: int, settle: float) -> tuple[dict, str]:
    print('\n' + '=' * 70)
    print(f'STEP {i + 1}/{total} | {action["parameter_path"]}')
    print(action['instruction'])
    print('ONE GUI change only. [Enter] done | s skip | q save and quit', flush=True)
    session.begin(f'action {i+1}: {action["parameter_path"]}')
    try:
        reply = input('> ').strip().lower()
    except (KeyboardInterrupt, EOFError):
        reply = 'q'
    if reply not in ('', 's', 'q'):
        print('Unrecognized reply; treating as SKIP, not as a confirmed change.')
        reply = 's'
    if reply == '':
        time.sleep(settle)
    exp = session.end()
    result = {'step_index': i + 1, **action, 'name': exp.name,
              'start_unix_s': exp.start, 'end_unix_s': exp.end,
              'captured_frames': len(exp.records),
              'dropped_from_memory': exp.dropped_from_memory,
              'performed': reply == '',
              'status': 'performed' if reply == '' else 'skipped' if reply == 's' else 'interrupted'}
    return result, reply


def live(args, inventory: dict, known: dict[str, dict], inventory_hash: str,
         progress_file: Path, progress: dict) -> None:
    CaptureSession, apipa, _, _ = capture_libraries()
    iface = args.iface or progress.get('iface')
    if not iface:
        raise SystemExit('Choose --iface "Ethernet" (or specify it in initial run).')
    progress['iface'] = iface
    all_actions = progress['plan']['actions']
    if progress['next_index'] >= len(all_actions):
        print('All planned actions are already completed/skipped. No new capture needed.')
        print('To capture new controls, start a new --group or --plan run.')
        return
    paths = unique_run_files(progress_file)
    if any(p.exists() for p in paths.values()):
        raise SystemExit('Refusing to overwrite existing run: ' + str(paths['pcap']))
    session = CaptureSession(iface, paths['pcap'])
    if not apipa(session.pc_ip):
        raise SystemExit(f'{iface!r} has IP {session.pc_ip}; expected the DSP Ethernet 169.254.x.x NIC.')
    print(f'PC: {session.pc_ip} / {session.pc_mac}; interface={iface}')
    print(f'Model selected: {progress["model"]}; known MAC association: {EXPECTED_MACS[progress["model"]]} (tentative).')
    print('\nPREPARE GUI (this script will NOT change it):\n' + progress['plan']['setup'])
    if progress['next_index']:
        print(f'\nRESUMING at step {progress["next_index"]+1}/{len(all_actions)}.')
        print('Before continuing, restore the GUI state expected by the next step.')
        print('The script cannot read back the GUI; confirm it manually before capture.')
    print('\nNo DSP packets are transmitted by this program. Stop ALL audio sources.')
    try:
        input('When ready, press Enter ONCE to start passive capture: ')
    except (EOFError, KeyboardInterrupt):
        print('\nCanceled; nothing captured.')
        return

    steps: list[dict] = []
    preflight: dict = {}
    target_ip: str | None = progress.get('target_ip_manual')
    running = False
    try:
        session.start()
        running = True
        session.begin('preflight existing PC->DSP polls')
        time.sleep(args.preflight)
        pre = session.end()
        pc = [r for r in pre.records if r.src_mac == session.pc_mac
              and r.protocol == 'TCP' and r.dport == 50675]
        polls = [r for r in pc if len(r.payload) == 9 and r.payload.startswith(POLL_PREFIX)]
        mac_expected = EXPECTED_MACS[progress['model']]
        peers = {r.dst_ip: r.dst_mac.lower() for r in polls}
        preflight = {'pc_to_dsp_frames': len(pc), 'polls': len(polls),
                     'polling_peers': peers,
                     'dropped_from_memory': pre.dropped_from_memory}
        print('Preflight polling peers:', peers)
        if pre.dropped_from_memory:
            print('WARNING: memory cap hit; reduce activity or extend --preflight.')
        if not polls:
            print('STOP: no DSP polling; check the interface, GUI connection and Npcap.')
            return
        if target_ip:
            if target_ip not in peers:
                print(f'STOP: requested IP {target_ip} not in observed polling peers.')
                return
            if peers[target_ip] != mac_expected:
                print('WARNING: explicit target IP has a different MAC than previous captures.')
                answer = input('Confirm you selected the correct unit (type YES, anything else stops): ').strip()
                if answer != 'YES':
                    return
        else:
            match = [ip for ip, mac in peers.items() if mac == mac_expected]
            if len(match) != 1:
                print('STOP: target MAC was not uniquely observed. Supply --target-ip after checking GUI.')
                return
            target_ip = match[0]
        print('Selected target DSP IP:', target_ip, '(MAC association provisional).')
        session.begin('Idle baseline; do not touch GUI')
        time.sleep(args.baseline)
        exp = session.end()
        steps.append({'baseline': True, 'name': exp.name, 'start_unix_s': exp.start,
                      'end_unix_s': exp.end, 'captured_frames': len(exp.records),
                      'dropped_from_memory': exp.dropped_from_memory, 'performed': False})
        progress['status'] = 'capturing'
        write_json_atomic(progress_file, progress)
        for i in range(progress['next_index'], len(all_actions)):
            result, reply = perform_step(session, all_actions[i], i, len(all_actions), args.settle)
            steps.append(result)
            if reply == 'q':
                print('Stopping early; the interrupted step will be offered again on resume.')
                break
            progress['completed_steps'].append({'step_index': i + 1,
                'status': result['status'], 'timestamp': result['end_unix_s']})
            progress['next_index'] = i + 1
            write_json_atomic(progress_file, progress)
            write_json_atomic(paths['session.json'], {
                'mapper_version': VERSION, 'model': progress['model'], 'iface': iface,
                'pc_mac': session.pc_mac, 'pc_ip': session.pc_ip,
                'target_ip_manual': target_ip, 'inventory': session.inventory.snapshot(),
                'preflight': preflight, 'steps': steps,
                'plan_label': progress['plan']['label'],
                'progress_file': str(progress_file)})
        print('\nCapture complete for this run. Restore your saved preset when appropriate.')
    except (KeyboardInterrupt, EOFError):
        print('\nInterrupted; retaining captured evidence and progress.')
    finally:
        if session.current is not None:
            session.end()
        if running:
            session.stop()
        if paths['pcap'].exists():
            doc = {'mapper_version': VERSION, 'model': progress['model'], 'iface': iface,
                   'pc_mac': session.pc_mac, 'pc_ip': session.pc_ip,
                   'target_ip_manual': target_ip,
                   'inventory': session.inventory.snapshot(), 'preflight': preflight,
                   'plan_label': progress['plan']['label'], 'steps': steps,
                   'progress_file': str(progress_file)}
            write_json_atomic(paths['session.json'], doc)
            progress['runs'].append({name: str(file.resolve()) for name, file in paths.items()})
            progress['status'] = ('done' if progress['next_index'] >= len(all_actions) else 'paused')
            write_json_atomic(progress_file, progress)
            if steps and target_ip:
                try:
                    save_analysis(paths, doc, target_ip)
                    mapping_file = update_mapping(progress_file, progress)
                    print('Combined mapping evidence:', mapping_file)
                except Exception as exc:
                    print(f'Offline analysis failed: {exc!r}')
                    print('Your PCAP, session JSON and progress JSON are retained.')
                    print('Run --analyze <run.pcap> --session <run.session.json> later.')
            print('Session progress:', progress_file)
            if progress['status'] != 'done':
                print('Resume with: py zerodsp_inventory_mapper.py --resume "' + str(progress_file) + '"')


def make_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description='Passive, inventory-driven ADMARK protocol mapping; no transmission')
    p.add_argument('--inventory', type=Path, default=Path(__file__).with_name('admark_parameter_inventory_screenshots_v2.json'))
    p.add_argument('--list-parameters', action='store_true', help='List all expanded inventory leaf paths')
    p.add_argument('--iface', help='Ethernet interface, e.g. "Ethernet"')
    p.add_argument('--list-ifaces', action='store_true')
    p.add_argument('--model', choices=tuple(EXPECTED_MACS), default='AD42')
    p.add_argument('--target-ip', help='Optional explicit target IP; otherwise use prior captured MAC association')
    p.add_argument('--group', choices=('pilot', 'basic', 'eq'), default='pilot')
    p.add_argument('--output', type=int, default=1, help='Output index in inventory (default: 1)')
    p.add_argument('--band', type=int, default=1, help='EQ band index in inventory (default: 1)')
    p.add_argument('--alt-eq-type', default='', help='Name of the other filter type you will select, if known')
    p.add_argument('--plan', type=Path, help='Alternative inventory-referenced JSON plan with setup and actions')
    p.add_argument('--progress', type=Path, help='New persistent progress filename (default derived from group/model/output)')
    p.add_argument('--resume', type=Path, help='Resume a saved .progress.json, writing a NEW per-run PCAP')
    p.add_argument('--analyze', type=Path, help='Analyze a previously captured run .pcap')
    p.add_argument('--session', type=Path, help='Session metadata JSON for --analyze')
    p.add_argument('--preflight', type=float, default=3.0)
    p.add_argument('--baseline', type=float, default=2.0)
    p.add_argument('--settle', type=float, default=0.7)
    return p


def main() -> None:
    parser = make_parser()
    args = parser.parse_args()
    if args.list_ifaces:
        _, _, show_interfaces, _ = capture_libraries()
        show_interfaces()
        return
    if args.analyze:
        pcap = args.analyze.resolve()
        session_file = (args.session or Path(str(pcap.with_suffix('')) + '.session.json')).resolve()
        if not pcap.is_file() or not session_file.is_file():
            parser.error(f'Need an existing PCAP and session JSON: {pcap}; {session_file}')
        doc = read_json(session_file)
        base = str(pcap.with_suffix(''))
        save_analysis({'pcap': pcap, 'analysis.json': Path(base + '.analysis.json'),
                       'report.txt': Path(base + '.report.txt')}, doc, args.target_ip)
        if doc.get('progress_file') and Path(doc['progress_file']).is_file():
            progress_file = Path(doc['progress_file'])
            print('Combined mapping evidence:', update_mapping(progress_file, read_json(progress_file)))
        return
    if args.resume:
        progress_file = args.resume.resolve()
        progress = read_json(progress_file)
        inventory_path = Path(progress['inventory_file'])
        inventory, known, checksum = load_inventory(inventory_path)
        if checksum != progress['inventory_sha256']:
            parser.error('Inventory content changed since first run; restore original or start a new plan')
        validate_plan(progress['plan'], known)
        if args.target_ip:
            progress['target_ip_manual'] = args.target_ip
        if args.iface:
            progress['iface'] = args.iface
        live(args, inventory, known, checksum, progress_file, progress)
        return
    inventory_path = args.inventory.resolve()
    inventory, known, checksum = load_inventory(inventory_path)
    if args.list_parameters:
        for path, item in sorted(known.items()):
            print(f'{path}  [{item.get("kind", "untyped")}]')
        print(f'\n{len(known)} leaf parameters in inventory (availability is NOT verified on your device).')
        return
    if args.output < 1 or args.band < 1:
        parser.error('--output and --band must be positive')
    plan = read_json(args.plan) if args.plan else generate_plan(args.group, args.output, args.band, args.alt_eq_type)
    validate_plan(plan, known)
    if not args.iface:
        parser.error('Live capture needs --iface "Ethernet" (use --list-ifaces if needed)')
    suffix = ''.join(c if c.isalnum() or c in '-_' else '_' for c in plan.get('label', 'custom'))
    progress_file = (args.progress or Path(f'admark_map_{args.model}_{suffix}.progress.json')).resolve()
    if progress_file.exists():
        parser.error(f'{progress_file} exists: use --resume, --progress NEW_FILENAME, or choose another plan')
    progress = new_progress(progress_file, inventory_path, checksum, args.model, args.iface,
                            args.target_ip, plan, args.output, args.band)
    write_json_atomic(progress_file, progress)
    live(args, inventory, known, checksum, progress_file, progress)


if __name__ == '__main__':
    main()
