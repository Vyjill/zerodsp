# ADMARK DSP — EQ band addressing findings

**Status:** Passive Wireshark/GUI observations on the device selected as **AD42** (`169.254.107.75`). Packet offsets are **zero-based**. These findings describe observed PC → DSP commands, not an independently verified firmware specification.

## Observed EQ frequency command

For the tested unlinked output controls, changing a band's frequency generates a 17-byte command with this layout:

```text
Offset       0–1   2–3  4   5–7       8        9        10–11      12–14     15–16
Meaning      len   sig  op  parameter output   EQ band  frequency  trailer   varying
Observed     000c  444a ed  2567d6    fb / fa  see below XOR 6317   fd00ff    unknown
```

- Bytes **5–7**: `25 67 d6` for EQ frequency in the observed commands.
- Byte **8**: output selector: Output 1 = `fb`; Output 2 = `fa` (confirmed by the earlier controlled EQ addressing capture).
- Byte **9**: EQ band selector, distinct from the output selector.
- Bytes **10–11**: frequency in whole hertz, big-endian, XOR `0x6317`. Thus **1000 Hz → `60 ff`** and **1200 Hz → `67 a7`**.
- The final two bytes vary between otherwise equivalent commands; do not treat them as a parameter value or construct complete outgoing packets from this template.

## Observed EQ band selectors

| GUI location | Byte 8 | Byte 9 | Status |
|---|---|---|---|
| Output 1 / EQ Band 1 | `fb` | `2a` | Observed in earlier EQ captures; reproduced in the latest capture. |
| Output 1 / EQ Band 2 | `fb` | `2b` | Observed in controlled frequency and type changes. |
| Output 1 / EQ Band 10 | `fb` | **`23`** | Observed at both 1000 Hz and 1200 Hz in the latest capture. |
| Output 2 / EQ Band 1 | `fa` | `2a` | Observed in the earlier controlled EQ addressing capture. |

For Output 1 / Band 10, the two frequency messages were:

```text
1200 Hz: 00 0c 44 4a ed 25 67 d6 fb 23 67 a7 fd 00 ff a9 62
1000 Hz: 00 0c 44 4a ed 25 67 d6 fb 23 60 ff fd 00 ff 0b 9f
```

### Band-number encoding: working hypothesis, **not confirmed**

An earlier additive guess (`0x29 + band_number`) happens to match Bands 1 and 2, but **fails at Band 10**: it predicts `0x33`, whereas the observed byte is `0x23`.

The following **XOR hypothesis** fits the three observed band selectors:

```python
band_selector = 0x2A ^ (band_number - 1)
# Band 1 -> 0x2A; Band 2 -> 0x2B; Band 10 -> 0x23
```

**Further testing may be needed on Band 3 before treating this as a general rule.** The XOR hypothesis predicts `0x28` for Band 3, whereas the additive guess predicts `0x2c`. The current observations do not establish selectors for Bands 3–9; do not mark them as experimentally mapped.

## Correction to the latest experiment: input EQ was **not tested**

The two final steps in the latest capture were labeled *Input 1 / EQ Band 1*, but the operator clarified that they actually changed **Output 1 / EQ Band 1**. Their observed `fb 2a` address and encoded 1200/1000 Hz values therefore **reconfirm the existing Output 1 / Band 1 mapping**. They must **not** be used as evidence of input-EQ addressing or of an input/output address collision. Input-EQ band selectors and parameter addressing remain unverified.

A separate 44-byte `0xea` message appeared in the first Band 10 action window. That window also contained the normal 17-byte frequency command, so the 44-byte message is **not assigned to the EQ-frequency adjustment** on present evidence.

## Status for the future passive mapper

**Observed:** Output 1/2 channel selectors for EQ, frequency parameter identifier, frequency XOR value encoding, and band selectors for Bands 1, 2 and 10 on Output 1. **Tentative:** general XOR formula for band number. **Still unknown:** Bands 3–9; input-EQ addressing; varying final packet bytes. Keep those distinctions in the mapping database.
