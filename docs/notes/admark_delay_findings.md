# ADMARK AD42 — Input delay protocol findings

Based on the controlled Input 1 / Input 2 Ethernet capture `admark_delay_20260919_143128` (17 observed delay-change commands). These are observations and working protocol hypotheses, **not** a complete specification.

## Observed command

A delay change sends a 19-byte PC → DSP command to `169.254.107.75` (TCP port 50675 in the earlier capture):

```text
00 0e 44 4a ed 27 60 df 7b 2a 63 17 b1 6c fd 00 ff 38 1d
                         ^^    ^^^^^^^^^^^
                         IN1   delay field (1 ms)
```

- Bytes **0–1**: `00 0e`, consistent with message length minus five (`19 − 5 = 14`).
- Bytes **2–4**: `44 4a ed`, shared framing/command-family prefix.
- Byte **8**: `7b` for Input 1; `7a` for Input 2, with the same delay bytes for corresponding settings.
- Bytes **10–13**: four-byte, big-endian delay-dependent field.
- Bytes **14–16**: `fd 00 ff` in observed delay commands.
- Byte **17**: varies; meaning **unknown**.
- Byte **18**: consistent with the observed checksum rule: XOR of all message bytes equals `0xaa`.

## Numerical encoding

Every tested delay value fits the following proposed mapping:

```python
def encode_delay_ms(delay_ms: float) -> bytes:
    microseconds = round(delay_ms * 1000)
    return ((microseconds & 0xFFFFFFFF) ^ 0x6317B284).to_bytes(4, "big")


def decode_delay_ms(field: bytes) -> float:
    if len(field) != 4:
        raise ValueError("Expected four bytes")
    microseconds = int.from_bytes(field, "big") ^ 0x6317B284
    return microseconds / 1000
```

| GUI delay | Observed bytes 10–13 | Decoded microseconds |
|---:|:---:|---:|
| 0 ms | `63 17 b2 84` | 0 |
| 0.5 ms | `63 17 b3 70` | 500 |
| 1 ms | `63 17 b1 6c` | 1,000 |
| 2 ms | `63 17 b5 54` | 2,000 |
| 5 ms | `63 17 a1 0c` | 5,000 |
| 10 ms | `63 17 95 94` | 10,000 |

The mapping matches **17/17** observed delay-change commands, spanning **8 distinct delays** on both inputs. Repeated settings reproduce the same four-byte field.

## Connection to gain encoding

The previously identified gain field (bytes 10–11 in a **17-byte** gain command) is:

```python
gain_field = ((round(gain_db * 100) & 0xFFFF) ^ 0x6317).to_bytes(2, "big")
```

The delay field begins with the same two-byte mask `63 17`, suggesting a shared serialization convention. **However**, the tested delays are all ≤10 ms (≤10,000 µs): their upper 16 integer bits never change. Thus the data cannot yet distinguish a single 32-bit XOR mask `0x6317B284` from an invariant two-byte prefix `63 17` followed by a 16-bit microsecond value XORed with `0xB284`.

**One-step discriminating test:** change Input 1 delay to **100 ms**, if allowed. A true 32-bit microsecond-XOR model predicts bytes 10–13 of `63 16 34 24`; the constant-prefix/16-bit model would not produce those same four bytes.

## Still unknown

The meaning of byte 17; whether the apparent four-byte delay field is genuinely one 32-bit integer; precise timing units/rounding for values beyond those tested; and whether the same transformations apply to other parameter types. The DSP address/model association is inferred from the controlled captures, not independently verified.
