# ADMARK output-delay protocol findings

**Device tested:** AD42 selected in ALLControl (IP `169.254.107.75`, model association tentative). **Evidence:** `admark_output_delay_20260919_144619.report.txt` and `.analysis.json`. The operator tested 0 → 1 → 2 → 0 ms on four GUI output controls.

## Shared delay encoding

At **byte offsets 10–13** (zero-based), all four outputs use the same four-byte, big-endian, XOR-masked field observed for input delay:

```python
wire = (round(delay_ms * 1000) ^ 0x6317B284).to_bytes(4, "big")
delay_ms = (int.from_bytes(wire, "big") ^ 0x6317B284) / 1000
```

| Delay | Bytes 10–13 |
|---:|:---|
| 0 ms | `63 17 b2 84` |
| 1 ms | `63 17 b1 6c` |
| 2 ms | `63 17 b5 54` |

These values match the captured commands for **all four outputs**. The tested messages satisfy `XOR(all message bytes) == 0xAA`; this alone does not explain the penultimate byte.

## Output addressing and packet formats

| GUI output | Command length | Byte 8 | Additional observation |
|---|---:|:---:|---|
| 1 | 29 bytes | `fb` | Contains a second changing 16-bit field at offsets 22–23. |
| 2 | 29 bytes | `fb` | Same payload as Output 1 through byte 26 for matching delays; final two bytes vary. |
| 3 | 19 bytes | `f9` | One main encoded delay field. |
| 4 | 19 bytes | `f8` | One main encoded delay field. |

For the longer **Output 1/2** commands, bytes **22–23** also decode as the selected delay in microseconds using a different *16-bit* mask:

```python
secondary = (round(delay_ms * 1000) ^ 0x1F2B).to_bytes(2, "big")
```

Observed: 0 ms → `1f 2b`; 1 ms → `1c c3`; 2 ms → `18 fb`. The eight bytes at offsets 14–21 stayed constant during this sweep. **The meaning of this second field, and how Output 1 is distinguished from Output 2, remain unknown.** Do not assume `fb` uniquely identifies either output.

## Capture caveats and next test

- Output 3's 0 ms window included an extra command encoding **3 ms** before the expected 0 ms command; Output 4's 0 ms window contained two copies of the expected delay field. The script therefore marked these steps ambiguous, but their individual 0/1/2 ms fields still match the shared mask.
- Only delays ≤2 ms were tested here: the constant upper two bytes `63 17` do **not** by themselves prove a single 32-bit integer rather than separate fields.
- **Suggested follow-up:** unlink outputs; set Output 1 to **1 ms** and Output 2 to **2 ms**, capturing the changes separately and checking both GUI readbacks. If the 29-byte command's two delay fields diverge, that would help establish whether they correspond to the two output channels.

**Status:** Shared XOR delay encoding: strong evidence. Individual Output 1/2 addressing and secondary field semantics: unresolved.
