# Unknowns

For choosing the next experiment. It lists the open questions, ordered by value for a decoder, with the test that settles each.

## Which test settles which question

| Question | Test that settles it |
|:--|:--|
| Is the delay one 32-bit field? | Input 1 delay to 100 ms. The 32-bit model predicts `63 16 34 24`. |
| Band selector for bands 3–9 | Change band 3 frequency. XOR predicts `28`, additive `2c`. |
| Input EQ addressing | Change Input 1 EQ band 1 frequency. |
| Is the 2nd field of the 29-byte delay Output 2? | Set Output 1 to 1 ms and Output 2 to 2 ms, link, change Output 1. Compare the fields. |
| The 24-byte EQ messages | EQ gain +1 → 0 → +1 dB with no other action. |
| The 44-byte periodic `ea` message | Capture 2 minutes idle with each unit open in turn. |
| The link toggle: `28` in byte 9, `fd 01 ff` | Toggle link 1/2 and 3/4, on and off. |
| Inputs 3–4 selectors | Change one gain on each. Prediction: `79`, `78`. |
| Reply contents | Correlate reply bytes with GUI readback. |
| Ranges, steps and rounding | Sweep the endpoints of each field. |
| How ALLControl finds units; the announcement's last 20 bytes | The Discovery actions of the conformance tool. |

## What was never captured

HPF/LPF, limiter, band compressor (BLC), routing matrix, FIR, presets, input mute, input pair link. The conformance tool's default plan records each of them: see {repo}`research/conformance/README.md`.

## What to check in the GUI itself

- Which physical outputs the AD42 really drives. Both GUIs show four.
- Whether the AD42 has FIR, and what FIR, CALC and APPLY do on the AD442.
- Whether the BLC popup exists on inputs, outputs or both.
- The full option lists of PEQ type, HPF/LPF type and slope, compressor filter, delay unit.
- Whether limiter attack and release are writable, and their units.
- What the Main, Edit, Hardware and Preset menus expose.

## A hypothesis worth one test

- `0x63`, the boolean mask, is the first byte of `0x6317`. `0xE3` differs from it by bit 7 only.
- The payload may be XORed with one fixed key per byte position. Filter codes would then be `0x80 + n`.
- Test: compare zero-valued fields across message lengths.

## Which questions are settled

| Question | Answer | Basis |
|:--|:--|:--|
| What is the second-to-last byte? | Shared counter, `01` to `fe` | [Sequence byte](evidence.md#sequence-byte) |
| Does `fb` address outputs 1 and 2? | No. Unlinked, `fb` is 1 and `fa` is 2. | Capture `151800` |
| The six unmapped filter types | Mapped | Capture `155048` |
| Which MAC is the AD442? | `b8:96:74:02:a1:58` | AD442 GUI title bar, {numref}`fig-ad442-output3` |
| Are −48 and +12 dB `00 00` and `ff ff`? | No: `8e 57` and `67 a7` | Capture `140516` |
| Is the band 10 selector `33`? | No: `23` | Capture `160517` |

Source: {repo}`docs/wire-format.md`, "What is still unknown".
