# ADMARK DSP protocol — Output 1 basic controls and EQ Band 1

**Source:** Two passive, guided captures on the device selected as **AD42**, destination `169.254.107.75`, MAC `b8:96:74:02:d0:7d`: the Output 1 basic-controls pilot and the Output 1 EQ Band 1 pilot. The settings below are **operator-performed GUI actions**, not independent DSP readback. Byte offsets are **zero-based**. Outputs were intended to remain **unlinked**.

## 1. Output 1 gain, mute and polarity

All commands below use opcode `ed`, and byte `[8] = fb` selects unlinked **Output 1**.

| Control | Identifier, bytes `[5:8]` | Value position | Observed GUI setting → transmitted value |
|---|---|---|---|
| Output gain | `25 62 d7` | `[10:12]`, big-endian | −11 dB → `98 a3`; −12 dB → `98 47` |
| Output mute | `2a 65 d9` | `[10]` | Unmuted → `63`; muted → `62` |
| Output polarity | `2a 6a d8` | `[10]` | Normal → `63`; inverted → `62` |

**Gain:** the input-gain encoding applies to this output control as well:

```python
def encode_gain_db(db):
    return (round(db * 100) & 0xFFFF) ^ 0x6317
```

**Boolean-state candidate:** when the relevant state is *active* (mute active, polarity inverted), its observed wire value is `int(active) ^ 0x63`: active → `62`, inactive → `63`. This is confirmed for both states of these two controls, but should not be assumed for every protocol Boolean without testing.

Example unlinked Output 1 mute commands:

```text
Unmute: 00 0b 44 4a ed 2a 65 d9 fb 2a 63 fd 00 ff 8b ef
Mute:   00 0b 44 4a ed 2a 65 d9 fb 2a 62 fd 00 ff d7 b2
```

## 2. Output 1 EQ Band 1 (Bell / parametric filter)

With Output 1 unlinked, the following identifiers were captured for **EQ Band 1**. The EQ scalar controls below used 17-byte messages; enabled-state and filter-type changes used 16-byte messages.

| EQ control | Identifier, bytes `[5:8]` | Value position | Observed GUI setting → transmitted value |
|---|---|---|---|
| Frequency | `25 67 d6` | `[10:12]`, big-endian | 1200 Hz → `67 a7`; 1000 Hz → `60 ff` |
| Gain | `25 67 d7` | `[10:12]`, big-endian | +1 dB → `63 73` |
| Q | `25 67 d5` | `[10:12]`, big-endian | Q = 1.4 → `63 19`; Q = 1.0 → `63 1d` |
| Band enabled | `2a 67 cf` | `[10]` | Enabled → `62`; disabled → `63` |
| Filter type | `2a 67 d4` | `[10]` | Notch → `e2`; Bell → `e3` |

The observed numerical transformations are:

```python
encoded_frequency = int(frequency_hz) ^ 0x6317
encoded_eq_gain  = (round(gain_db * 100) & 0xFFFF) ^ 0x6317
encoded_q        = round(q * 10) ^ 0x6317
```

These are **observed encodings for the tested values**, not established valid ranges or rounding rules for every GUI setting. The frequency, Q, and +1 dB EQ-gain changes each produced an individual scalar command; **no coefficient bundle was observed for those specific edits**.

### EQ enable sequence — operator clarification

During the step labelled *disable*, the operator **first enabled the band, then disabled it**. The subsequent *enable* step enabled it again. Thus the captured sequence is consistent:

```text
Enable  → 62
Disable → 63
Enable  → 62
```

The two packets in the first guided window represent **two intentional actions**, not contradictory encodings.

### Available EQ filter types

The GUI dropdown shows eight options:

`Bell`, `Notch`, `AllPass`, `Low Shelf`, `High Shelf`, `Band Pass`, `High Pass`, `Low Pass`.

Only **Bell (`e3`) and Notch (`e2`)** have been captured and assigned to transmitted values. The hypothesis `wire_value = enum_code ^ 0xE3`, with Bell = 0 and Notch = 1, fits those two observations, but **the other six enum codes are not yet mapped**.

### Unresolved: EQ gain returning to 0 dB

The +1 dB change sent the expected 17-byte `25 67 d7` gain command. The step labelled *return to 0 dB* instead produced the following **24-byte** message, beginning with identifier `2a 67 cf` (also seen in the EQ enabled-state commands):

```text
00 13 44 4a ed 2a 67 cf fb 2a 63 13 ba 81 c8 16 64 32 4d fd 00 ff 60 e5
```

Do **not** decode this entire message as an ordinary gain command or conclude that 0 dB always uses this format. Its semantics need an isolated follow-up capture.

## 3. Shared packet observations and remaining work

- All commands in these two pilots address unlinked **Output 1** using selector `[8] = fb` and opcode `[4] = ed`.
- The common framing remains consistent: the first two bytes indicate packet length minus five; the XOR of **all** packet bytes is `0xaa`. The final two bytes vary between messages and are **not fully decoded**.
- Known data fields should be decoded **by command identifier and packet length**. The mapper's generic candidate gain/delay readouts for 16-byte Boolean/type commands are not meaningful parameter values.
- Next useful experiments: capture the six remaining EQ filter types, change one parameter on **Band 2** to identify band addressing, and investigate EQ gain `+1 → 0 → +1 dB` without other GUI actions.

**Capture report basenames:** `admark_map_AD42_basic_output1_eqband1_20260919_153818_970942` and `admark_eq_output1_band1_20260919_154202_985468`.
