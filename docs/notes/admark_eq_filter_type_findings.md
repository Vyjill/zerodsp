# ADMARK EQ filter-type protocol findings

**Experiment:** AD42 GUI, Output 1, EQ Band 1, outputs unlinked. Passive PC → DSP capture. Byte offsets are **zero-based**. The requested GUI changes, rather than DSP readback, establish the value labels.

## Command layout

Changing the filter type sends an `0xED` command to the selected DSP. The observed fields are:

| Offset | Meaning | Observed value |
|---|---|---|
| `0:2` | Length header, equal to packet length minus 5 | `00 0b` (16-byte packet); `00 13` (24-byte packet) |
| `2:5` | Signature and opcode | `44 4a ed` |
| `5:8` | EQ Band 1 filter-type command identifier | `2a 67 d4` |
| `8` | Output 1 selector (unlinked) | `fb` |
| `9` | Constant in observed commands | `2a` |
| `10` | Filter-type value | See table below |
| `11:14` | Common trailer in 16-byte form | `fd 00 ff` |
| Last two bytes | Variable; final byte participates in observed packet XOR check | Not yet fully decoded |

For the **16-byte commands**, the whole-packet XOR is `0xaa`, as in the other captured ADMARK commands. The same check also holds for the observed longer command.

## All eight GUI filter types

The following **wire values were observed**, combining the earlier Bell/Notch capture and the new six-type sweep:

| GUI option | Encoded byte at offset 10 | Encoded byte XOR `0xE3` |
|---|---|---:|
| Bell | `e3` | 0 |
| Notch | `e2` | 1 |
| AllPass | `e1` | 2 |
| Low Shelf | `e0` | 3 |
| High Shelf | `e7` | 4 |
| Band Pass | `e6` | 5 |
| High Pass | `e5` | 6 |
| Low Pass | `eb` | 8 |

The compact **candidate** representation is `encoded = enum_code ^ 0xE3`. Low Pass uses code **8**, not 7. Code 7 was **not observed** and must not be assigned a filter type without another experiment.

```python
FILTER_TYPE_CODES = {
    "Bell": 0,
    "Notch": 1,
    "AllPass": 2,
    "Low Shelf": 3,
    "High Shelf": 4,
    "Band Pass": 5,
    "High Pass": 6,
    "Low Pass": 8,
}

def encode_filter_type(name: str) -> int:
    return FILTER_TYPE_CODES[name] ^ 0xE3
```

## Longer packet and unresolved details

Most type changes produced **16-byte** packets. The change to **Low Shelf** instead produced this **24-byte** packet:

```text
00 13 44 4a ed 2a 67 d4 fb 2a e0 13 ba 81 ca 16 64 32 53 fd 00 ff 86 87
```

The parameter identifier (`2a 67 d4`), Output 1 selector (`fb`), and type value (`e0`) remain at the same offsets. The additional bytes have **not been decoded**. A previously observed 24-byte command when resetting EQ gain to 0 dB likewise contains `13 ba 81` after its first value byte, but the relationship between these longer formats is not established.

The High Shelf step transmitted the **same 16-byte command twice**, with only the two variable trailer bytes different; this does not change its type mapping.

**Scope:** These addresses and values were observed on **Output 1 / EQ Band 1 of the selected AD42 DSP**. Do not assume identical command identifiers for other bands or channels until their addressing is tested. The mapper is passive and did not transmit any control commands.
