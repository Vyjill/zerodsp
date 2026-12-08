# Values

For anyone decoding or predicting value bytes. Every numeric value is big-endian, then XORed with a constant. The constant depends on the field width, not on the control.

## How each value is encoded

| Value | Bytes | Wire value | Used by |
|:--|:--|:--|:--|
| Gain, dB | 2 | `(round(dB·100) & 0xFFFF) ^ 0x6317`, signed | Input, output and EQ gain |
| Frequency, Hz | 2 | `int(Hz) ^ 0x6317` | EQ frequency |
| Q | 2 | `round(Q·10) ^ 0x6317` | EQ Q |
| Delay, ms | 4 | `round(ms·1000) ^ 0x6317B284` | Input and output delay |
| Linked delay, 2nd field | 2 | `round(ms·1000) ^ 0x1F2B` | 29-byte linked output delay |
| Boolean | 1 | `int(active) ^ 0x63` | Mute, polarity invert, EQ enable, link |
| Filter type | 1 | `code ^ 0xE3` | EQ filter type |

Worked example: −11 dB → −1100 → int16 `0xfbb4` → `0xfbb4 ^ 0x6317` = `98 a3`.

## Encode a value in Python

```python
MASK16, MASK32 = 0x6317, 0x6317B284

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
```

The other codecs follow the table the same way. All of them: {repo}`docs/wire-format.md`, "How values are encoded".

## Which code is each filter type

| Type | Code | Byte 10 | Type | Code | Byte 10 |
|:--|--:|:--|:--|--:|:--|
| Bell | 0 | `e3` | High Shelf | 4 | `e7` |
| Notch | 1 | `e2` | Band Pass | 5 | `e6` |
| AllPass | 2 | `e1` | High Pass | 6 | `e5` |
| Low Shelf | 3 | `e0` | Low Pass | 8 | `eb` |

Code 7 never appeared. Do not assign it without a capture.

## Where each encoding stops being proven

| Value | Proven | Open |
|:--|:--|:--|
| Gain | GUI range −48 to +12 dB, 17 values | Nothing. The endpoints are `8e 57` and `67 a7`, not `00 00` and `ff ff`. |
| Delay | 0 to 10 ms | Whether it is one 32-bit field. At 100 ms the model predicts `63 16 34 24`. |
| Frequency, Q | 1000 and 1200 Hz; Q 1.0 and 1.4 | Ranges and rounding |
| Boolean | Both states of mute, polarity, EQ enable | The link fits one observation. Do not assume it for other booleans. |
| Filter type | All 8 GUI options | Code 7 |

Parse typed gain values with `Decimal(str(db))` to avoid float noise.

Test vectors for gain and delay: [Evidence](../research/evidence.md#gain).

Source: {repo}`docs/wire-format.md`, "How values are encoded".
