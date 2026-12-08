# Framing

For anyone parsing the request or reply stream. It covers the frame every request shares, the poll, the sequence byte and the reply header. Value fields are in [Values](values.md).

## Read a request

```text
offset   0-1    2-3    4    5-7       8    9    10..   -5..-3    -2   -1
field    len    sig    op   param ID  ch   idx  value  trailer   seq  check
example  00 0c  44 4a  ed   25 62 d7  7b   2a   98 a3  fd 00 ff  1c   a1
```

The example sets Input 1 gain to −11 dB. `op` is the opcode, `ch` the channel, `idx` the index.

| Field | Bytes | Rule |
|:--|:--|:--|
| Length | 0–1 | Big-endian. Total length minus 5. |
| Signature | 2–3 | `44 4a` on every request |
| Opcode | 4 | `ed` sets a parameter. `fd` is the poll. `ea` is not decoded. |
| Parameter ID | 5–7 | Which control: see [command IDs](addressing.md#which-command-ids-are-known) |
| Channel | 8 | Input or output selector |
| Index | 9 | EQ band selector. `2a` for controls without a band. |
| Value | 10 onward | 1, 2 or 4 bytes. Longer messages carry extra fields. |
| Trailer | last 5 to 3 | Always `fd 00 ff` in `ed` commands |
| Sequence | second to last | Counter shared by polls and commands |
| Check | last | Makes the XOR of all bytes equal `0xaa` |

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

## Count the sequence byte

- One counter per TCP connection. It adds 1 per message, polls included.
- It runs from `01` to `fe`, then wraps to `01`. It never takes `00` or `ff`.
- So identical commands end differently. Two frames 254 messages apart end alike.

```text
poll     00 04 44 4a fd 00 ff 37 95
command  00 0e 44 4a ed 27 60 df 7b 2a 63 17 b1 6c fd 00 ff 38 1d
poll     00 04 44 4a fd 00 ff 39 9b
```

Checked on four captures, 6,384 messages: [evidence](../research/evidence.md#sequence-byte).

## Recognize the poll

The GUI polls each unit about 16 times per second, median gap 61 ms:

```text
00 04 44 4a fd 00 ff 8b 29
```

- Bytes 7 and 8 are the sequence byte and the check.
- Scripts drop polls by the prefix `00 04 44 4a fd 00 ff`.
- Enabling the Output 1/2 link sent one variant, `00 04 44 4a fd 01 ff d1 72`. Its meaning is unknown.

## Read a reply

Only the header is decoded. These rules hold on 13 captures, 31,089 requests:

| Bytes | Rule |
|:--|:--|
| 0–2 | `44 44 57` |
| 7 | Sequence byte of the request it answers |
| 8–9 | Reply length minus 10 |

- Replies come from port 50675.
- Each request gets at most one reply. Replies come in request order.
- ALLControl does not retry a missed poll. Its next poll leaves about 60 ms later.

| Request | Answered | Latency, median / max |
|:--|:--|:--|
| Set frame | 172 of 172 | 2 ms / 63 ms |
| Poll | 30,905 of 30,917 | 2 ms / 249 ms |

```text
request  00 0c 44 4a ed 25 62 d7 7b 2a 9f 0f fd 00 ff 20 36
reply    44 44 57 00 00 00 00 20 00 27 e8 2b c0 78 d5 85 61 11 26 10 ...   (49 bytes)
```

Source: {repo}`docs/wire-format.md`, "How a PC → DSP message is built".
