# Who this document is for

For a developer who must decode or log ADMARK AD42/AD442 control traffic, and for an operator re-running a capture. It merges every note, report, script and data file in this project into one place.

- All findings come from passive captures of the OEM GUI (ALLControl). No vendor specification was used.
- Settings in the evidence are what the operator intended. Scripts did not read them back from the DSP, unless stated.
- Byte offsets are zero-based. `[10:12]` is a Python slice: bytes 10 and 11.
- No script in this project sends anything to a DSP.

## What is decoded so far

| Control | Status | Section |
|:----------------------------|:---------------------------------------|:-----------|
| Message framing, checksum, sequence byte | Confirmed | [Framing](#how-a-pc--dsp-message-is-built) |
| Input and output gain | Confirmed on 17 values | [Values](#how-values-are-encoded) |
| Input and output delay | Strong, tested up to 10 ms only | [Values](#how-values-are-encoded) |
| EQ frequency, gain, Q | Two values each | [Values](#how-values-are-encoded) |
| Mute, polarity, EQ enable | Both states confirmed | [Values](#how-values-are-encoded) |
| EQ filter type | All 8 GUI options | [Values](#how-values-are-encoded) |
| Channel selector | Inputs 1–2, outputs 1–4 | [Addressing](#how-channels-bands-and-links-are-addressed) |
| EQ band selector | Bands 1, 2, 10 | [Addressing](#how-channels-bands-and-links-are-addressed) |
| Output 1/2 link | Partial | [Addressing](#how-channels-bands-and-links-are-addressed) |
| Unit announcement, UDP port 50774 | MAC only | [Network](#network) |
| HPF/LPF, limiter, compressor, routing, FIR, presets, input EQ | Not captured | [Unknowns](#what-is-still-unknown) |

## Where things are in the folder

| Path | Content |
|:---------------------------------------|:---------------------------------------------|
| `docs/notes/` | Original findings notes; this document supersedes them |
| `research/experiments/` | Live capture scripts, GUI inventory, experiment plans |
| `research/conformance/` | Checks libzerodsp against ALLControl, one action at a time |
| `research/scripts/` | Offline analyzers |
| `research/captures/` | `.pcap`, `.session.json`, mapper `.progress.json` and `.mapping.json` |
| `research/reports/` | `.report.txt` and `.analysis.json`, one pair per capture |
| `docs/figures/` | GUI screenshots |

# How a PC → DSP message is built

For anyone parsing the request stream. It covers the frame shared by every request. Value fields are in the next section.

The GUI talks TCP to port **50675** on each DSP, one connection per DSP. A TCP segment is not a message: reassemble the stream, then split it on the length header.

## Read a request

```text
offset   0-1    2-3    4       5-7       8        9      10..     -5..-3    -2   -1
field    len    sig    opcode  param ID  channel  index  value    trailer   seq  check
example  00 0c  44 4a  ed      25 62 d7  7b       2a     98 a3    fd 00 ff  1c   a1
```

The example sets Input 1 gain to −11 dB.

| Field | Bytes | Rule |
|:-----------|:--------------|:---------------------------------------------------|
| Length | 0–1 | Big-endian. Total length minus 5. |
| Signature | 2–3 | `44 4a` ("DJ") on every request. |
| Opcode | 4 | `ed` sets a parameter. `fd` is the poll. `ea` is not decoded. |
| Parameter ID | 5–7 | Which control. See [the ID table](#which-command-ids-are-known). |
| Channel | 8 | Input or output selector. |
| Index | 9 | EQ band selector. `2a` for controls without a band. |
| Value | 10 onward | 1, 2 or 4 bytes. Longer messages carry extra fields. |
| Trailer | last 5 to 3 | Always `fd 00 ff` in `ed` commands. |
| Sequence | second to last | Counter, +1 per message on the connection, `01` to `fe` then back to `01`. Polls and commands share it. |
| Check | last | Makes the XOR of all bytes equal `0xaa`. |

The sequence rule was checked while writing this document. The source notes list this byte as unknown. Evidence: [Sequence byte](#sequence-byte).

```python
from functools import reduce
from operator import xor

def split_messages(stream: bytes) -> list[bytes]:
    """Split a reassembled PC→DSP `stream` into messages on the length header."""
    out, i = [], 0
    while i + 2 <= len(stream):
        n = int.from_bytes(stream[i:i + 2], "big") + 5
        out.append(stream[i:i + n])
        i += n
    return out

def check_ok(msg: bytes) -> bool:
    """Return True if the XOR of every byte of `msg` is 0xAA."""
    return reduce(xor, msg) == 0xAA
```

## Recognize the poll

The GUI sends a 9-byte `fd` message to each DSP about 16 times per second (median gap 61 ms):

```text
00 04 44 4a fd 00 ff 8b 29
```

- Bytes 7–8 are the sequence byte and the check. The old observation "byte 7 XOR byte 8 = `0xa2`" is the check rule applied to this fixed header.
- Every script drops polls by the prefix `00 04 44 4a fd 00 ff` (`POLL_PREFIX`).
- Enabling the Output 1/2 link sent one variant, `00 04 44 4a fd 01 ff d1 72`. Its meaning is unknown.

## What the DSP sends back

Only the header is decoded. These rules hold on all 13 captures, 31,089 requests:

- Replies come from port 50675 and start with `44 44 57` ("DDW").
- Bytes 8–9 are the reply length minus 10.
- Byte 7 is the sequence byte of the request it answers.
- Each request gets at most one reply. Replies come in request order.

| Request | Answered | Latency, median / max |
|:--|:--|:--|
| Set frame | 172 of 172 | 2 ms / 63 ms |
| Poll | 30,905 of 30,917 | 2 ms / 249 ms |

- 5 unanswered polls are the last frame of a capture. The other 7 got no reply mid-stream.
- ALLControl does not retry a missed poll. Its next poll leaves about 60 ms later, with the next sequence byte.

```text
request  00 0c 44 4a ed 25 62 d7 7b 2a 9f 0f fd 00 ff 20 36
reply    44 44 57 00 00 00 00 20 00 27 e8 2b c0 78 d5 85 61 11 26 10 ...   (49 bytes)
```

# How values are encoded

For anyone decoding or predicting value bytes. Every numeric value is big-endian and XORed with a constant. The constant depends on the field width, not on the control.

| Value | Bytes | Wire value | Used by |
|:----------------|:------|:-----------------------------------------|:----------------------|
| Gain (dB) | 2 | `(round(dB·100) & 0xFFFF) ^ 0x6317`, signed | Input, output and EQ gain |
| Frequency (Hz) | 2 | `int(Hz) ^ 0x6317` | EQ frequency |
| Q | 2 | `round(Q·10) ^ 0x6317` | EQ Q |
| Delay (ms) | 4 | `round(ms·1000) ^ 0x6317B284` | Input and output delay |
| Linked delay, 2nd field | 2 | `round(ms·1000) ^ 0x1F2B` | 29-byte linked output delay |
| Boolean | 1 | `int(active) ^ 0x63` | Mute, polarity invert, EQ enable, link |
| Filter type | 1 | `code ^ 0xE3` | EQ filter type |

```python
"""ADMARK value codecs, as observed in captures. Not a vendor specification."""

MASK16, MASK32 = 0x6317, 0x6317B284
FILTER_TYPES = {"Bell": 0, "Notch": 1, "AllPass": 2, "Low Shelf": 3,
                "High Shelf": 4, "Band Pass": 5, "High Pass": 6, "Low Pass": 8}

def encode_gain(db: float) -> bytes:
    """Encode gain `db` (0.01 dB steps) as 2 bytes. Negative values wrap as int16."""
    return ((round(db * 100) & 0xFFFF) ^ MASK16).to_bytes(2, "big")

def decode_gain(raw: bytes) -> float:
    """Decode 2 gain bytes `raw` to dB, sign-extending from int16."""
    v = int.from_bytes(raw, "big") ^ MASK16
    return (v - 0x10000 if v & 0x8000 else v) / 100

def encode_delay(ms: float) -> bytes:
    """Encode delay `ms` (1 µs steps) as 4 bytes."""
    return ((round(ms * 1000) & 0xFFFFFFFF) ^ MASK32).to_bytes(4, "big")

def decode_delay(raw: bytes) -> float:
    """Decode 4 delay bytes `raw` to milliseconds."""
    return (int.from_bytes(raw, "big") ^ MASK32) / 1000

def encode_frequency(hz: int) -> bytes:
    """Encode EQ frequency `hz` (whole hertz) as 2 bytes."""
    return (int(hz) ^ MASK16).to_bytes(2, "big")

def encode_q(q: float) -> bytes:
    """Encode EQ `q` (0.1 steps) as 2 bytes."""
    return (round(q * 10) ^ MASK16).to_bytes(2, "big")

def encode_bool(active: bool) -> int:
    """Encode `active` (mute on, polarity inverted, band on, link on) as a byte."""
    return int(active) ^ 0x63

def encode_filter_type(name: str) -> int:
    """Encode EQ filter type `name`, a key of FILTER_TYPES, as one byte."""
    return FILTER_TYPES[name] ^ 0xE3
```

Worked example: −11 dB → −1100 → int16 `0xfbb4` → `0xfbb4 ^ 0x6317` = `98 a3`.

## Limits of each encoding

- **Gain**: GUI range −48 to +12 dB. The endpoints are not `00 00` and `ff ff`. Parse typed values with `Decimal(str(db))` to avoid float noise.
- **Delay**: only 0 to 10 ms tested, so the upper two bytes never changed. Whether the field is one 32-bit integer is open. A 100 ms test settles it: the 32-bit model predicts `63 16 34 24`.
- **Frequency and Q**: only 1000/1200 Hz and Q 1.0/1.4 were seen. Ranges and rounding are unknown.
- **Boolean**: confirmed for both states of mute, polarity and EQ enable. The link toggle fits with one observation. Do not assume it for other booleans.
- **Filter type**: code 7 never appeared. Low Pass is 8. Do not assign 7 without a capture.

# How channels, bands and links are addressed

For choosing bytes 8 and 9, and for handling linked output pairs.

## Pick the channel selector (byte 8)

| Channel | Byte 8 | Seen with |
|:-----------|:-------|:----------------------------------------|
| Input 1 | `7b` | Gain, delay |
| Input 2 | `7a` | Gain, delay |
| Output 1 | `fb` | Gain, mute, polarity, delay, EQ |
| Output 2 | `fa` | Delay, EQ |
| Output 3 | `f9` | Delay |
| Output 4 | `f8` | Delay |

Outputs equal inputs plus `0x80`. Inputs 3–4 were never captured; the pattern predicts `79` and `78`.

## Pick the EQ band selector (byte 9)

| Band | Byte 9 | Status |
|:-----|:-------|:--------------------------------------|
| 1 | `2a` | Observed on outputs 1 and 2 |
| 2 | `2b` | Observed on output 1 |
| 10 | `23` | Observed on output 1 |
| 3–9 | — | Not captured |

- Working hypothesis: `0x2A ^ (band - 1)`. It fits all three observations.
- The additive guess `0x29 + band` fails: it predicts `33` for band 10.
- Band 3 decides between them: XOR predicts `28`, additive predicts `2c`.
- Controls without a band carry `2a`, which is "band 1" under the XOR rule.

## Handle the Output 1/2 link

| GUI action | Messages sent |
|:----------------------------------|:-------------------------------------------------------|
| Unlinked, change Output 1 delay | One 19-byte `ed`, selector `fb` |
| Unlinked, change Output 2 delay | One 19-byte `ed`, selector `fa` |
| Enable the 1/2 link | 16-byte `ed`, ID `2a 68 ce`, byte 9 `28`; then 9-byte `fd 01 ff` |
| Linked, change Output 1 delay | One 29-byte `ed`, selector `fb`, two delay fields |

```text
link on   00 0b 44 4a ed 2a 68 ce fb 28 62 fd 00 ff 93 ee
          00 04 44 4a fd 01 ff d1 72
linked    00 18 44 4a ed 27 60 df fb 2a 63 17 b1 6c cc 9c 66 3a
          cc 2b 36 5a 1c c3 fd 00 ff ae 45
```

- In the 29-byte form, `[10:14]` is the delay and `[22:24]` repeats it with mask `0x1F2B`. Bytes 14–21 stayed `cc 9c 66 3a cc 2b 36 5a`.
- The second field is not proven to be Output 2: both fields always held the same value.
- The output-delay run most likely had outputs 1/2 linked. Both GUI outputs produced the same 29-byte `fb` command there.
- Record the link state of every pair with every action. Input pair links were never captured.

# Which command IDs are known

Reference for every observed set-parameter command. All use opcode `ed`.

| Control | ID `[5:8]` | Length | Value at | Encoding |
|:------------------------------|:-----------|:-------|:---------------|:--------------|
| Gain, input or output | `25 62 d7` | 17 | `[10:12]` | Gain |
| Delay, unlinked | `27 60 df` | 19 | `[10:14]` | Delay |
| Delay, outputs 1/2 linked | `27 60 df` | 29 | `[10:14]`, `[22:24]` | Delay, 2nd field |
| Mute | `2a 65 d9` | 16 | `[10]` | Boolean |
| Polarity invert | `2a 6a d8` | 16 | `[10]` | Boolean |
| Output 1/2 link | `2a 68 ce` | 16 | `[10]` | Boolean |
| EQ frequency | `25 67 d6` | 17 | `[10:12]` | Frequency |
| EQ gain | `25 67 d7` | 17 | `[10:12]` | Gain |
| EQ Q | `25 67 d5` | 17 | `[10:12]` | Q |
| EQ enable | `2a 67 cf` | 16 | `[10]` | Boolean |
| EQ filter type | `2a 67 d4` | 16 or 24 | `[10]` | Filter type |

Byte 5 tracks the value width: `25` for 2 bytes, `27` for 4 bytes, `2a` for 1 byte.

```text
17 B  gain, in 1, -11 dB    00 0c 44 4a ed 25 62 d7 7b 2a 98 a3 fd 00 ff 1c a1
16 B  mute on, out 1        00 0b 44 4a ed 2a 65 d9 fb 2a 62 fd 00 ff d7 b2
19 B  delay, in 1, 1 ms     00 0e 44 4a ed 27 60 df 7b 2a 63 17 b1 6c fd 00 ff 38 1d
17 B  EQ freq, out 1 b10    00 0c 44 4a ed 25 67 d6 fb 23 67 a7 fd 00 ff a9 62
```

## Messages not decoded yet

Two 24-byte `ed` messages keep the ID, selector and value at the usual offsets, then add 8 bytes:

```text
EQ gain 0 dB  00 13 44 4a ed 2a 67 cf fb 2a 63 13 ba 81 c8 16 64 32 4d fd 00 ff 60 e5
Low Shelf     00 13 44 4a ed 2a 67 d4 fb 2a e0 13 ba 81 ca 16 64 32 53 fd 00 ff 86 87
```

- The "EQ gain to 0 dB" step sent the EQ **enable** ID `2a 67 cf`, not the EQ gain ID. Do not decode it as a gain command.
- Both start their extra bytes with `13 ba 81`. The link between them is not established.

A 44-byte `ea` message, selector `7b`, recurs about every 30 s (every ~487 requests). It goes mostly to the DSP not open in the GUI. Its body never changed. It is not tied to any GUI action.

```text
00 27 44 4a ea 2a 6f f4 7b 2a 09 14 b5 83 c6 96 64 58 4e 2c 31 54 1e 2b
11 e9 d4 b6 4f 87 03 2a 14 54 fc 0f ea 2d 08 fd 00 ff 1b e2
```

# How to run a capture experiment

For an operator re-running or extending the experiments. Live scripts run on Windows beside the OEM GUI. Offline analyzers run anywhere.

Each script declares its Python version and packages in a PEP 723 header. `uv run script.py` installs them on the fly. A header does not cover the sibling scripts it imports, so each script lists Scapy itself. Npcap and TShark are not Python packages: install them yourself.

## Set up the capture PC

- Windows PC running ALLControl, wired to the DSPs on APIPA (169.254.0.0/16).
- Npcap in WinPcap-compatible mode.
- [uv](https://docs.astral.sh/uv/), or `py -m pip install scapy` to run the scripts with `py`.
- Keep `zerodsp_probe.py` and `zerodsp_gain_sweep.py` beside the other live scripts. They import both.
- Pick the wired NIC with `--list-ifaces`. The preflight refuses a NIC that sees no PC→DSP traffic on port 50675.

## Follow the operator rules

- Save the preset first. Play no audio. Keep amplifiers safe.
- Never sweep: firmware, network settings, PIN, access rights, preset load or save, limiter protection, high output gain, unmuting high-power outputs.
- One GUI change per step, then press Enter once. `s` skips a step, `q` saves and quits.
- Type exact values. Never drag a fader.
- Unlink pairs unless the link is the subject. Note the link state anyway.
- Go baseline → one edit → back to baseline. Touch nothing else during a step.

## Pick a live script

All live scripts take `--iface`, `--model {AD42,AD442}` and `--target-ip`. All re-analyze offline with `--analyze <pcap> [--session <json>]`.

| Script | Purpose |
|:----------------------------------|:-------------------------------------------------|
| `zerodsp_probe.py` (v0.1) | Guided capture and device inventory |
| `zerodsp_gain_sweep.py` (v0.3) | Input gain sweep; holds the TCP reassembly reused by the others |
| `zerodsp_gain_decimal.py` (v0.4) | Decimal gain sweep with typed readback and channel confirmation |
| `zerodsp_delay_probe.py` (v0.5) | Input delay sweep |
| `zerodsp_output_delay_probe.py` | 1, 2, 0 ms on outputs 1–4 |
| `zerodsp_output_link_probe.py` | Output 1/2 delay, unlinked then linked |
| `zerodsp_inventory_mapper.py` (v1.0) | Any inventory parameter, from a group or a plan file |
| `research/conformance/` | Window that asks for each ALLControl action of a plan, decodes its frames live with libzerodsp, and checks them. Its options differ: see its [README](../research/conformance/README.md). |

```bash
py zerodsp_inventory_mapper.py --list-parameters
py zerodsp_inventory_mapper.py --iface "Ethernet" --model AD42 --group basic --output 1
py zerodsp_inventory_mapper.py --iface "Ethernet" --model AD42 \
    --plan admark_eq_filter_types_sweep.plan.json
py zerodsp_inventory_mapper.py --resume admark_map_AD42_output1_basic.progress.json
```

- Groups: `basic` (gain, mute, polarity), `eq` (one band, `--band`), `pilot` (both).
- Each run writes its own PCAP. `.progress.json` allows resuming. `.mapping.json` indexes evidence across runs.

A plan file lists the setup and one action per GUI edit:

```json
{
  "plan_version": 1,
  "label": "eq_types_out1_band1_six_remaining_v1",
  "setup": "Select AD42 ... Unlink the outputs ...",
  "actions": [
    {"parameter_path": "outputs.1.peq.1.type", "intended_value": "AllPass",
     "instruction": "Change filter TYPE from Bell to AllPass. Press Enter once.",
     "link_state_intended": "Output channels unlinked; EQ Band 1 enabled",
     "value_kind": "enum"}
  ]
}
```

## Analyze a capture offline

| Script | Needs | Output |
|:----------------------------------------|:-----------------|:------------------------------|
| `research/scripts/zerodsp_prototype.py` | Stdlib; classic PCAP only | Console report, `--json` |
| `zerodsp_pcap_analyzer.py` (v0.2) | Scapy | `.report.txt`, `.analysis.json` |
| `zerodsp_protocol_analyzer_v2.py` | Scapy | Generic explorer; `--device NAME=IP`, `--events events.csv` |
| `zerodsp_analyzer_gpt6.py` | TShark | `report.md`, `analysis.json`, `packets.csv`, `streams/*.bin` |

```bash
python3 research/scripts/zerodsp_prototype.py \
    research/captures/admark_20260919_130720.pcap \
    --target-ip 169.254.107.75 --json out.json
```

## Know what each run writes

| File | Content | Share? |
|:--------------------|:----------------------------------------------------------|:-------|
| `.pcap` | Full capture, including unrelated traffic on the NIC | No |
| `.session.json` | NIC, PC MAC/IP, inventory, step windows (Unix time), operator answers | No |
| `.analysis.json` | Non-poll messages per step, decoded candidate fields | Yes |
| `.report.txt` | Human summary | Yes |
| `.progress.json` | Mapper resume state | No |
| `.mapping.json` | Mapper evidence per parameter path, across runs | Yes |

`.mapping.json` files hold absolute Windows paths of the original machine.

# What is still unknown

For choosing the next experiment. Ordered by value for a decoder.

| Question | Test that settles it |
|:------------------------------------------|:------------------------------------------------|
| Is the delay one 32-bit field? | Input 1 delay to 100 ms. 32-bit model predicts `63 16 34 24`. |
| Band selector for bands 3–9 | Change band 3 frequency. XOR predicts `28`, additive `2c`. |
| Input EQ addressing | Change Input 1 / EQ band 1 frequency. The earlier attempt changed Output 1 instead. |
| Is the 2nd field of the 29-byte command Output 2? | Set Output 1 to 1 ms and Output 2 to 2 ms, link, change Output 1. See if the fields differ. |
| The 24-byte EQ messages | EQ gain +1 → 0 → +1 dB with no other action. |
| The 44-byte periodic `ea` message | Capture 2 minutes idle with each DSP open in turn. |
| The link toggle (`28` in byte 9, `fd 01 ff`) | Toggle link 1/2 and 3/4, on and off. |
| Inputs 3–4 selectors | Change one gain on each. Prediction: `79`, `78`. |
| DSP → PC replies | Correlate reply bytes with GUI readback. |
| Ranges, steps and rounding | Sweep endpoints of each field. |
| How ALLControl finds units; the announcement's last 20 bytes | The Discovery actions of the conformance tool. |

Never captured: HPF/LPF, limiter, band compressor (BLC), routing matrix, FIR, presets, input mute, input pair link. The [conformance tool](../research/conformance/README.md#what-the-default-plan-covers)'s default plan records each of them.

From the GUI inventory, still to check in the GUI itself:

- Which physical outputs the AD42 really drives. Both GUIs show four.
- Whether the AD42 has FIR, and what FIR, CALC and APPLY do on the AD442.
- Whether the BLC popup exists on inputs, outputs or both, and if "BLC" is a toggle.
- The full option lists of PEQ type, HPF/LPF type and slope, compressor filter, delay unit.
- Whether limiter ATT and REL are writable, and their units.
- What the Main, Edit, Hardware and Preset menus expose.

A hypothesis worth one test: `0x63` (booleans) is the first byte of `0x6317`, and `0xE3` differs from it by bit 7 only. The payload may be XORed with one fixed key per byte position. Filter codes would then be `0x80 + n`. Compare zero-valued fields across message lengths to test it.

## Questions the source notes left open, now settled

| Question | Answer | Basis |
|:----------------------------------|:-----------------------------------------|:------------------------------|
| What is the second-to-last byte? | Shared counter, `01` to `fe` | [Sequence byte](#sequence-byte) |
| Does `fb` address Outputs 1 and 2? | No. Unlinked: `fb` = 1, `fa` = 2 | Link capture `151800` |
| The six unmapped filter types | Mapped | Filter-type capture `155048` |
| Which MAC is the AD442? | `b8:96:74:02:a1:58`, so the AD42 is `b8:96:74:02:d0:7d` | AD442 GUI title bar, Figure 1 |
| −48 dB = `00 00`, +12 dB = `ff ff`? | No: `8e 57` and `67 a7` | Decimal gain sweep `140516` |
| Band 10 selector `33`? | No: `23` | EQ spot check `160517` |

# Devices and GUI

For scoping new experiments: which units exist and which controls the GUI offers.

| Unit | MAC | IP in captures |
|:-------|:--------------------|:------------------|
| AD42 | `b8:96:74:02:d0:7d` | `169.254.107.75` |
| AD442 | `b8:96:74:02:a1:58` | `169.254.247.227` |
| PC | `02:00:00:00:00:01` | `169.254.90.203` |

- The GUI is ALLControl, an AllDSP OEM product. Both units show 4 inputs and 4 outputs in it.
- The AD42 family is sold as two-channel, the AD442 as four-channel. Physical outputs are not established.
- One GUI action can cause traffic to both DSPs. Traffic volume does not identify a model.

The GUI inventory below comes from `admark_parameter_inventory_screenshots_v2.json`. It drives the mapper.

| Scope | Repeats | Parameters | Mapped |
|:---------------------|:-------------|:------------------------------------------------|:----------------|
| Device | 1 | Unit name, presets, power-on preset, standby, network, PIN, auto-standby, AES/analog failover | None |
| Pair link | Pairs 1/2, 3/4 | Linked, per inputs and per outputs | Outputs 1/2, partly |
| Inputs | 4 | Name, source, gain, mute, delay, HPF, LPF, 10 PEQ bands, limiter, compressor | Gain, delay |
| Outputs | 4 | As inputs, plus polarity invert and FIR (AD442) | Gain, mute, polarity, delay, PEQ in part |
| Routing matrix | 4 × 4 | Route gain (−48 to 0 dB), route mute | None |
| Band compressor (BLC) | 4 bands per channel | Enable, filter, frequency, Q, threshold, attack, release, ratio | None |
| Telemetry | — | Levels, gain reduction, sync state | Read-only research |

![AD442 Output 3 page: input mixer, 10-band PEQ, HPF/LPF, delay, polarity, gain, limiter and FIR. The title bar shows the unit's MAC.](figures/ad442_output3.png)

![Four-band compressor (BLC) popup.](figures/blc_compressor.png)

# Evidence

For checking a claim against the raw data. All captures date from 2026-09-19; file names use local time. Target is the AD42 unless stated. Full frames are in each `.report.txt`.

## Captures at a glance

Captures are named `admark_<kind>_20260919_<HHMMSS>`, some with a microsecond suffix. The time is unique, so this document cites captures by it. The scripts keep the `admark_` prefix: it names the hardware captured, and `research/.gitignore` matches it.

| Time | Kind | Script | What the operator did | Outcome |
|:-------|:------------|:----------------|:---------------------------|:---------------------------|
| `130720` | (none) | probe v0.1 | 3 gain edits on AD42 input 1, 1 on AD442 | First `ed` gain commands; ties each MAC to a model |
| `133924` | gain | gain sweep v0.3 | 15 gain edits | Wrong NIC (PC MAC `02:00:00:00:00:02`), no DSP traffic. Led to the preflight. |
| `134538` | gain | gain sweep v0.3 | 15 gain edits, inputs 1 and 2 | Gain field at `[10:12]`. "Input 2" steps carried `7b`. |
| `140114` | decimal | gain decimal v0.4 | 1 edit | Short run |
| `140516` | decimal | gain decimal v0.4 | 24 edits with typed readback | Gain formula; `7a` is Input 2 |
| `143128` | delay | delay probe v0.5 | 17 input delay edits | Delay formula |
| `144619` | output delay | output delay probe | 1, 2, 0 ms on outputs 1–4 | `f9`, `f8`; 29-byte form on outputs 1/2 |
| `151800` | output link | link probe | Outputs 1/2 unlinked, then linked | `fb`/`fa`; link toggle |
| `153818` | map AD42 basic | mapper v1.0 | Output 1 gain, mute, polarity | Three IDs |
| `154202` | eq output1 band1 | mapper v1.0 | Output 1 EQ band 1, all controls | Five EQ IDs |
| `155048` | filter types | mapper v1.0 | Six filter types, then Bell | All types |
| `155907` | eq addressing | mapper v1.0 | Output 1 band 2, Output 2 band 1 | Band 2, Output 2 |
| `160517` | eq spotcheck | mapper v1.0 | Output 1 band 10, then "Input 1 band 1" | Band 10 |

In the gain sweep `134538`, the five "Input 2" steps used selector `7b`. The inputs were probably linked or Input 1 was still selected. The decimal sweep confirmed each channel by typed input and shows `7a`.

## Gain

Bytes `[10:12]` from sweeps `134538` and `140516`, plus EQ gain +1 dB from `154202`. All 18 values match the formula. Inputs 1 and 2 gave identical bytes at −48, −11.5, −11, −10 and +12 dB.

| dB | Bytes | dB | Bytes | dB | Bytes |
|-----:|:--------|-----:|:--------|-----:|:--------|
| −48 | `8e 57` | −12 | `98 47` | −10.5 | `98 f1` |
| −47.9 | `8e 5d` | −11.5 | `98 95` | −10.1 | `9f 19` |
| −47.5 | `8e 65` | −11.2 | `98 b7` | −10 | `9f 0f` |
| −15 | `99 33` | −11.1 | `98 bd` | 0 | `63 17` |
| −14 | `99 9f` | −11 | `98 a3` | +11.9 | `67 b1` |
| −13 | `99 fb` | +1 (EQ) | `63 73` | +12 | `67 a7` |

Two steps of `140516` sent no `ed` command: Input 1 −11.1 dB and Input 1 +0.1 dB. The cause is unknown.

## Delay

Input delay, capture `143128`: 17 of 17 commands match, 8 distinct values, Input 1 (`7b`) and Input 2 (`7a`).

| ms | `[10:14]` | ms | `[10:14]` |
|-----:|:--------------|-----:|:--------------|
| 0 | `63 17 b2 84` | 2 | `63 17 b5 54` |
| 0.5 | `63 17 b3 70` | 3 | `63 17 b9 3c` |
| 1 | `63 17 b1 6c` | 5 | `63 17 a1 0c` |
| 1.5 | `63 17 b7 58` | 10 | `63 17 95 94` |

- Output delay, captures `144619` and `151800`: 0, 1 and 2 ms gave the same bytes on all four outputs.
- 29-byte second field `[22:24]`: 0 ms `1f 2b`, 1 ms `1c c3`, 2 ms `18 fb`.
- In `144619`, Output 3's 0 ms step also held a 3 ms command. Output 4's 0 ms step held two identical 0 ms commands. The script marked both steps ambiguous.

## Output 1 basic controls

Capture `153818`, selector `fb`.

| Action | Bytes after `ed` |
|:-----------------|:-----------------------------------------|
| Gain −11 dB | `25 62 d7 fb 2a 98 a3` |
| Gain −12 dB | `25 62 d7 fb 2a 98 47` |
| Unmute | `2a 65 d9 fb 2a 63` |
| Mute | `2a 65 d9 fb 2a 62` |
| Polarity inverted | `2a 6a d8 fb 2a 62` |
| Polarity normal | `2a 6a d8 fb 2a 63` |

## EQ

Capture `154202`, Output 1 band 1:

| Action | Bytes after `ed` |
|:--------------------|:-----------------------------------------|
| Frequency 1200 Hz | `25 67 d6 fb 2a 67 a7` |
| Frequency 1000 Hz | `25 67 d6 fb 2a 60 ff` |
| Gain +1 dB | `25 67 d7 fb 2a 63 73` |
| Gain 0 dB | 24-byte message, see [Messages not decoded yet](#messages-not-decoded-yet) |
| Q 1.4 | `25 67 d5 fb 2a 63 19` |
| Q 1.0 | `25 67 d5 fb 2a 63 1d` |
| Enable, disable, enable | `2a 67 cf fb 2a` + `62`, `63`, `62` |
| Notch, Bell | `2a 67 d4 fb 2a` + `e2`, `e3` |

- The step labelled "disable" holds two commands. The operator enabled the band, then disabled it. It is not a contradiction.
- The step logged as `OTHER_TYPE_NAME_UNRECORDED` was Notch.

Filter types, capture `155048` plus Bell and Notch from `154202`:

| Type | Byte 10 | Code | Type | Byte 10 | Code |
|:-----------|:------|-----:|:-----------|:------|-----:|
| Bell | `e3` | 0 | High Shelf | `e7` | 4 |
| Notch | `e2` | 1 | Band Pass | `e6` | 5 |
| AllPass | `e1` | 2 | High Pass | `e5` | 6 |
| Low Shelf | `e0` | 3 | Low Pass | `eb` | 8 |

High Shelf was sent twice in one step, with only the last two bytes different.

Band and output addressing, captures `155907` and `160517`:

```text
out 1 band 2   1200 Hz   00 0c 44 4a ed 25 67 d6 fb 2b 67 a7 fd 00 ff 12 d1
out 2 band 1   1200 Hz   00 0c 44 4a ed 25 67 d6 fa 2a 67 a7 fd 00 ff 4c 8f
out 1 band 10  1200 Hz   00 0c 44 4a ed 25 67 d6 fb 23 67 a7 fd 00 ff a9 62
out 1 band 10  1000 Hz   00 0c 44 4a ed 25 67 d6 fb 23 60 ff fd 00 ff 0b 9f
```

The spot check's last two steps were logged as Input 1 / band 1. The operator actually changed Output 1 / band 1, and the frames show `fb 2a`. They say nothing about input EQ.

## Sequence byte

Checked on 2026-12-08 while writing this document. Method: reassemble the PC→DSP stream to the AD42, split it on the length header, compare the second-to-last byte of consecutive messages.

| Capture | Messages | +1 | Wrap `fe`→`01` | Exact repeat | Other | Non-poll fitting |
|:---------|-------:|------:|----:|----:|----:|:--------|
| `143128` | 1848 | 1839 | 7 | 1 | 0 | 18 / 18 |
| `134538` | 2494 | 2482 | 10 | 1 | 0 | 16 / 16 |
| `151800` | 1356 | 1349 | 6 | 0 | 0 | 6 / 6 |
| `155048` | 686 | 682 | 3 | 0 | 0 | 8 / 8 |

```text
poll     00 04 44 4a fd 00 ff 37 95
command  00 0e 44 4a ed 27 60 df 7b 2a 63 17 b1 6c fd 00 ff 38 1d
poll     00 04 44 4a fd 00 ff 39 9b
```

- The counter never takes `00` or `ff`. It wraps every 254 messages.
- This explains why identical commands had different endings.
- It also explains two −10 dB commands in `134538` that ended alike (`b0 a6`): they are exactly 254 messages apart.

## Network

From the first capture `130720`, 142 s, 18 782 frames:

- Each DSP received about 16.2 polls per second, median gap 61 ms.
- TCP streams had no sequence gaps.
- The GUI keeps one TCP connection per DSP. Source ports change between GUI sessions.

Each unit broadcasts a 42-byte UDP announcement about once a second, to `255.255.255.255:50774`. Checked on 2026-12-09 in the 12 captures that hold DSP traffic:

```text
AD442  from 169.254.247.227:1027   44 44 42 33 30 "b8:96:74:02:a1:58" 30 30 30 00 00 01 38 39 30 31 32 01 0a 33 01 0a 33 39 30 51
AD42   from 169.254.107.75:1026    same, with "b8:96:74:02:d0:7d"
```

- It starts with `DDB30`, then the unit's MAC in ASCII at `[5:22]`.
- Its 20 last bytes never changed, and are the same on both units. Their meaning is unknown.
- It is probably how ALLControl finds units. Not proven: no capture starts ALLControl.

# Where the source notes disagree with the folder

For anyone reading the original notes in `docs/notes/`. This document already accounts for each point.

- `workspace_overview.md`, the original `docs/README.md`, places the findings notes in `analysis/experiments/analyzeadmark/`. They are in `docs/notes/`.
- It places `.pcap`, `.session.json`, `.analysis.json` and `.report.txt` in `docs/`. They are in `research/captures/` and `research/reports/`.
- It describes GUI prototypes in `drafts/` (a Tkinter mockup and a Tauri/Leptos app). There is no `drafts/` folder.
- It names `analysis/scripts/admark_protocol_analyzer.py`. Only its successor, `zerodsp_protocol_analyzer_v2.py`, remains.
- Notes and reports name the scripts `admark_*.py`. They are now `zerodsp_*.py`: `admark_probe.py` is `zerodsp_probe.py`.
- `admark_output1_basic_and_eq_findings.md` says six filter types are unmapped. `admark_eq_filter_type_findings.md` maps them.
- `admark_output_delay_findings.md` says `fb` may serve both outputs 1 and 2. `admark_output_link_findings.md` shows `fb`/`fa` when unlinked.
- Several notes call the MAC-to-model link tentative. The AD442 screenshot title bar confirms it.

# Glossary

| Term | Meaning |
|:----------------------|:-----------------------------------------------------------------|
| AD42, AD442 | ADMARK amplifier DSP units under test |
| ALLControl | OEM control GUI from AllDSP used to drive the units |
| APIPA | Self-assigned IPv4 range 169.254.0.0/16 used by the PC and the DSPs |
| BLC | Band Limited Compressor: the four-band compressor popup |
| Big-endian | Most significant byte first |
| Check byte | Last byte of a request; makes the XOR of all bytes `0xaa` |
| `ed`, `ea`, `fd` | Opcodes at byte 4: set parameter, undecoded 44-byte message, poll |
| FIR | Finite impulse response filter; shown on the AD442 output page |
| HPF, LPF | High-pass and low-pass crossover filters |
| Link | GUI coupling of an input or output pair so one edit applies to both |
| Mapper | `zerodsp_inventory_mapper.py`, the plan-driven capture tool |
| Operator-intended | The value the operator meant to set, not one read back from the DSP |
| Parameter ID | Bytes 5–7 of a request; names the control |
| PEQ | Parametric EQ; 10 bands per channel |
| Poll | 9-byte `fd` request sent about 16 times per second |
| Q | Bandwidth of an EQ band |
| Readback | Value shown by the GUI after an edit, typed back by the operator |
| Selector | Byte 8 (channel) or byte 9 (EQ band) of a request |
| Sequence byte | Second-to-last byte of a request; 8-bit counter per connection |
| Session JSON | Step windows, NIC and inventory saved with each capture |
| XOR mask | Constant XORed with a value before it goes on the wire |

# Sources

Notes in `docs/notes/`:

- `workspace_overview.md`: workspace overview, the original `docs/README.md`.
- `admark_gain_findings.md`: input gain.
- `admark_delay_findings.md`: input delay.
- `admark_output_delay_findings.md`: output delay.
- `admark_output_link_findings.md`: Output 1/2 link.
- `admark_output1_basic_and_eq_findings.md`: Output 1 basic controls and EQ band 1.
- `admark_eq_filter_type_findings.md`: filter types.
- `admark_eq_band_addressing_findings.md`: EQ band addressing.

Reports in `research/reports/`, one `.report.txt` and `.analysis.json` each:

- `admark_20260919_130720`
- `admark_gain_20260919_133924`, `admark_gain_20260919_134538`
- `admark_decimal_20260919_140114`, `admark_decimal_20260919_140516`
- `admark_delay_20260919_143128`
- `admark_output_delay_20260919_144619`
- `admark_output_link_20260919_151800`
- `admark_map_AD42_basic_output1_eqband1_20260919_153818_970942`
- `admark_eq_output1_band1_20260919_154202_985468`
- `admark_filter_types_output1_band1_20260919_155048_787682`
- `admark_eq_addressing_20260919_155907_558586`
- `admark_eq_spotcheck_20260919_160517_977989`

Data in `research/captures/`: the matching `.pcap` and `.session.json` files, `admark_20260919_130720.json`, and mapper `.progress.json` and `.mapping.json` files.

Scripts and inputs in `research/`:

- `experiments/`: `zerodsp_probe.py`, `zerodsp_pcap_analyzer.py`, `zerodsp_gain_sweep.py`, `zerodsp_gain_decimal.py`, `zerodsp_delay_probe.py`, `zerodsp_output_delay_probe.py`, `zerodsp_output_link_probe.py`, `zerodsp_inventory_mapper.py`, `gain_decoder.py`, `input_delay_decoder.py`.
- `experiments/`: `admark_parameter_inventory_screenshots_v2.json` and three `.plan.json` files.
- `scripts/`: `zerodsp_prototype.py`, `zerodsp_protocol_analyzer_v2.py`, `zerodsp_analyzer_gpt6.py`.

Screenshots in `docs/figures/`: `ad442_output3.png`, `blc_compressor.png`.

External manuals cited by the inventory:

- AllDSP ALLControl user manual: <https://alldsp-oem.com/wp-content/downloads/support/AllDSP%20ALLControl%20User%20Manual.pdf>
- Related DSPControl manual (BLC): <https://www.camcoaudio.com/old_website/downloads/TDA30XDSPCENE_User_Manual_DSPControl_2017-05-19.pdf>
