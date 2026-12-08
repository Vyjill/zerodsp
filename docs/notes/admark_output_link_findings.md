# ADMARK — Output 1/2 linking and delay commands

**Source:** `admark_output_link_20260919_151800.report.txt` and `.analysis.json` (passive capture, AD42 selected). Byte offsets below are **zero-based**. The GUI changes were operator-intended; this capture did **not** independently read back the DSP's settings.

## 1. Independent output selectors (unlinked)

| GUI control | Byte `[8]` | Packet length | Observed delay changes |
|---|---|---:|---|
| Output 1 delay | `fb` | 19 bytes | 0 → 1 → 0 ms |
| Output 2 delay | `fa` | 19 bytes | 0 → 2 → 0 ms |
| Output 3 delay | `f9` | 19 bytes | 0, 1 and 2 ms in the preceding output-delay experiment |
| Output 4 delay | `f8` | 19 bytes | 0, 1 and 2 ms in the preceding output-delay experiment |

With Outputs 1/2 explicitly **unlinked**, changing Output 1 generated a 19-byte command with selector `fb`; changing Output 2 generated a separate 19-byte command with selector `fa`. Thus `fb` is **not** an individual selector for both outputs.

## 2. Delay value encoding

The 19-byte commands carry the delay at bytes `[10:14]` (big-endian):

```python
encoded = round(delay_ms * 1000) ^ 0x6317B284
# Decode: delay_ms = (int.from_bytes(packet[10:14], 'big') ^ 0x6317B284) / 1000
```

| Delay | Bytes `[10:14]` |
|---:|:---|
| 0 ms | `63 17 b2 84` |
| 1 ms | `63 17 b1 6c` |
| 2 ms | `63 17 b5 54` |

This is the **same candidate encoding** identified for input and output delays. Only small delays have been tested: a delay exceeding 65.535 ms is still needed to prove how the upper 16 bits behave.

## 3. Linking changes packet layout

| Controlled GUI action | Observed messages to selected DSP |
|---|---|
| Unlinked: Output 1 → 1 ms | One 19-byte `ed` command, selector `fb`, decoded 1 ms |
| Unlinked: Output 2 → 2 ms | One 19-byte `ed` command, selector `fa`, decoded 2 ms |
| Enable Output 1/2 link | One 16-byte `ed` command (`00 0b 44 4a ed 2a 68 ce fb 28 62 fd 00 ff 93 ee`) and a separate 9-byte `fd` message |
| Linked: Output 1 → 1 ms | One **29-byte** `ed` command, selector `fb`, with two delay-dependent fields |

In the linked 29-byte command, bytes `[10:14]` decode to **1 ms** using `0x6317B284`. Bytes `[22:24]` are `1c c3`, which also decode to **1,000 µs** under the candidate 16-bit XOR mask `0x1F2B`:

```python
secondary_us = int.from_bytes(packet[22:24], 'big') ^ 0x1F2B
```

**Working interpretation:** unlinked changes use a single-output 19-byte command; linked changes can use a 29-byte command carrying values for a pair. However, the second field has **not** been independently assigned to Output 2: linked captures so far contain equal values in both fields. The exact meaning of the 16-byte link-toggle command and the additional 9-byte message also remains unverified.

## 4. Shared packet observations

- The first two bytes encode `len(packet) - 5`, e.g. `00 0e` for 19 bytes and `00 18` for 29 bytes.
- `44 4a` is the observed signature; `ed` is the opcode in these setting commands.
- All captured relevant messages satisfy `XOR(all packet bytes) == 0xAA`. The **penultimate byte still has unknown semantics**; the final byte can be calculated only after all preceding bytes are known.

## 5. Implication for the future mapping script

Store the **link state** alongside every guided action; associate **all** non-poll messages with each action; handle both individual 19-byte and bundled 29-byte commands; and avoid assigning the second linked-packet value to Output 2 until separately verified. Record actual GUI readbacks as distinct observations from user-intended settings.
