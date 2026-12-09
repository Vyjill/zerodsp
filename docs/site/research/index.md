# Research

For an operator who re-runs or extends a capture experiment, and for anyone checking where a finding came from. It covers the capture setup, the scripts, and what each run writes.

Every finding comes from passive captures. No script in this project sends anything to a unit.

## Where things are

| Path | Holds |
|:--|:--|
| `research/experiments/` | Live capture scripts, GUI inventory, experiment plans |
| `research/conformance/` | Checks libzerodsp against ALLControl, one action at a time |
| `research/scripts/` | Offline analyzers |
| `research/captures/` | `.pcap`, `.session.json`, mapper `.progress.json` and `.mapping.json` |
| `research/reports/` | `.report.txt` and `.analysis.json`, one pair per capture |
| `docs/notes/` | Original findings notes, superseded by the protocol reference |
| `docs/figures/` | GUI screenshots |

## Set up the capture PC

- A Windows PC running ALLControl, wired to the units on APIPA, 169.254.0.0/16.
- Npcap in WinPcap-compatible mode.
- [uv](https://docs.astral.sh/uv/): `uv run script.py` installs each script's packages from its PEP 723 header. Or `py -m pip install scapy`.
- Keep `zerodsp_probe.py` and `zerodsp_gain_sweep.py` beside the other live scripts. They import both.
- Pick the wired NIC with `--list-ifaces`. The preflight refuses a NIC that sees no traffic on port 50675.

## Follow the operator rules

- Save the preset first. Play no audio. Keep amplifiers safe.
- Never sweep firmware, network settings, PIN, access rights, preset load or save, limiter protection, high output gain, or unmuting high-power outputs.
- One GUI change per step, then press Enter once. `s` skips a step, `q` saves and quits.
- Type exact values. Never drag a fader.
- Unlink pairs unless the link is the subject. Note the link state anyway.
- Go baseline → one edit → back to baseline. Touch nothing else during a step.

## Pick a live script

All live scripts take `--iface`, `--model {AD42,AD442}` and `--target-ip`. All re-analyze offline with `--analyze <pcap> [--session <json>]`.

| Script | Purpose |
|:--|:--|
| `zerodsp_probe.py` | Guided capture and device inventory |
| `zerodsp_gain_sweep.py` | Input gain sweep. Holds the TCP reassembly the others reuse. |
| `zerodsp_gain_decimal.py` | Decimal gain sweep with typed readback |
| `zerodsp_delay_probe.py` | Input delay sweep |
| `zerodsp_output_delay_probe.py` | 1, 2, 0 ms on outputs 1–4 |
| `zerodsp_output_link_probe.py` | Output 1/2 delay, unlinked then linked |
| `zerodsp_inventory_mapper.py` | Any inventory parameter, from a group or a plan file |
| `research/conformance/` | Window that asks for each ALLControl action of a plan, decodes its frames live with libzerodsp, and checks them. Its options differ: see {repo}`research/conformance/README.md`. |

```bash
py zerodsp_inventory_mapper.py --list-parameters
py zerodsp_inventory_mapper.py --iface "Ethernet" --model AD42 --group basic --output 1
py zerodsp_inventory_mapper.py --iface "Ethernet" --model AD42 \
    --plan admark_eq_filter_types_sweep.plan.json
py zerodsp_inventory_mapper.py --resume admark_map_AD42_output1_basic.progress.json
```

- Groups: `basic` (gain, mute, polarity), `eq` (one band, `--band`), `pilot` (both).
- A plan file lists the setup and one action per GUI edit. Examples: `research/experiments/*.plan.json`.

## Analyze a capture offline

| Script | Needs | Output |
|:--|:--|:--|
| `research/scripts/zerodsp_prototype.py` | Stdlib; classic PCAP only | Console report, `--json` |
| `research/experiments/zerodsp_pcap_analyzer.py` | Scapy | `.report.txt`, `.analysis.json` |
| `research/scripts/zerodsp_protocol_analyzer_v2.py` | Scapy | Generic explorer |
| `research/scripts/zerodsp_analyzer_gpt6.py` | TShark | `report.md`, `analysis.json`, `packets.csv`, `streams/*.bin` |

```bash
python3 research/scripts/zerodsp_prototype.py \
    research/captures/admark_20260919_130720.pcap \
    --target-ip 169.254.107.75 --json out.json
```

## Know what each run writes

| File | Content | Share? |
|:--|:--|:--|
| `.pcap` | Full capture, including unrelated traffic on the NIC | No |
| `.session.json` | NIC, PC MAC and IP, inventory, step windows, operator answers | No |
| `.analysis.json` | Non-poll messages per step, decoded candidate fields | Yes |
| `.report.txt` | Human summary | Yes |
| `.progress.json` | Mapper resume state | No |
| `.mapping.json` | Mapper evidence per parameter path, across runs | Yes |

- `.mapping.json` files hold absolute Windows paths of the original machine.
- Git ignores `.pcap` files and the session and progress files.

Source: {repo}`docs/wire-format.md`, "How to run a capture experiment".

```{toctree}
:hidden:

evidence
devices
unknowns
```
