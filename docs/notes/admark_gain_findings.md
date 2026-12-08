# Admark AD42 — input gain protocol findings

We passively captured Ethernet traffic while changing gains in the Admark control GUI. The controlled gain sweeps identified a reproducible 17-byte **PC → DSP** message sent over TCP to port **50675**. In the captures, the GUI-selected AD42 used `169.254.107.75`; this model/IP association is based on the labeled experiments, not a decoded device-identification response.

## Gain encoding

**Bytes 10–11 (zero-based) encode the requested input gain in hundredths of a decibel, XOR-masked with `0x6317`, in big-endian order:**

```python
from decimal import Decimal

def encode_gain(db):
    centidb = int(Decimal(str(db)) * 100)
    if not -4800 <= centidb <= 1200:
        raise ValueError("Gain outside observed GUI range")
    return ((centidb & 0xFFFF) ^ 0x6317).to_bytes(2, "big")

def decode_gain(raw):
    value = int.from_bytes(raw, "big") ^ 0x6317
    if value & 0x8000:
        value -= 0x10000
    return Decimal(value) / 100
```

| GUI gain | Captured bytes 10–11 |
|---:|:---|
| −48 dB | `8e 57` |
| −12 dB | `98 47` |
| −11.5 dB | `98 95` |
| −11.1 dB | `98 bd` |
| −11 dB | `98 a3` |
| −10 dB | `9f 0f` |
| 0 dB | `63 17` |
| +12 dB | `67 a7` |

For example, −11 dB → −1100 → signed 16-bit `0xfbb4` → `0xfbb4 ^ 0x6317 = 0x98a3`. The formula matched the trusted gain observations in both the original and decimal sweeps, including repeated settings. It does **not** mean the endpoints are encoded as `0000` and `ffff`.

## Candidate gain-command layout

Example: Input 1, −11 dB:

```text
00 0c 44 4a ed 25 62 d7 7b 2a 98 a3 fd 00 ff 1c a1
```

| Zero-based bytes | Finding |
|:--|:--|
| 0–1 | `000c`: number of bytes after the five-byte header (12) |
| 2–3 | `444a`: observed request signature |
| 4 | `ed`: observed gain-command type |
| 8 | `7b` on Input 1; `7a` on Input 2, in the controlled input comparison |
| 10–11 | Gain field, as decoded above |
| 16 | Last-byte XOR check: XOR of **all message bytes** equals `0xaa` in the tested PC→DSP requests |

**Still unknown:** the meaning of byte 15 (which varies even for repeated values), the semantics of several constant bytes, and whether other parameters such as **input delay** use the same XOR mask. The analysis was passive: no control packets were sent by our scripts.
