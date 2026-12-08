# Addressing

For choosing the parameter ID, the channel byte and the band byte of a request, and for handling linked output pairs. It also lists the messages not decoded yet.

## Which command IDs are known

All use opcode `ed`.

| Control | ID `[5:8]` | Length | Value at | Encoding |
|:--|:--|:--|:--|:--|
| Gain, input or output | `25 62 d7` | 17 | `[10:12]` | Gain |
| Delay, unlinked | `27 60 df` | 19 | `[10:14]` | Delay |
| Delay, outputs 1/2 linked | `27 60 df` | 29 | `[10:14]`, `[22:24]` | Delay, then linked delay |
| Mute | `2a 65 d9` | 16 | `[10]` | Boolean |
| Polarity invert | `2a 6a d8` | 16 | `[10]` | Boolean |
| Output 1/2 link | `2a 68 ce` | 16 | `[10]` | Boolean |
| EQ frequency | `25 67 d6` | 17 | `[10:12]` | Frequency |
| EQ gain | `25 67 d7` | 17 | `[10:12]` | Gain |
| EQ Q | `25 67 d5` | 17 | `[10:12]` | Q |
| EQ enable | `2a 67 cf` | 16 | `[10]` | Boolean |
| EQ filter type | `2a 67 d4` | 16 or 24 | `[10]` | Filter type |

Byte 5 tracks the value width: `25` for 2 bytes, `27` for 4 bytes, `2a` for 1 byte.

```text
17 B  gain, in 1, -11 dB    00 0c 44 4a ed 25 62 d7 7b 2a 98 a3 fd 00 ff 1c a1
16 B  mute on, out 1        00 0b 44 4a ed 2a 65 d9 fb 2a 62 fd 00 ff d7 b2
19 B  delay, in 1, 1 ms     00 0e 44 4a ed 27 60 df 7b 2a 63 17 b1 6c fd 00 ff 38 1d
17 B  EQ freq, out 1 b10    00 0c 44 4a ed 25 67 d6 fb 23 67 a7 fd 00 ff a9 62
```

## Pick the channel selector (byte 8)

| Channel | Byte 8 | Seen with |
|:--|:--|:--|
| Input 1 | `7b` | Gain, delay |
| Input 2 | `7a` | Gain, delay |
| Input 3, 4 | `79`, `78` | Predicted, never captured |
| Output 1 | `fb` | Gain, mute, polarity, delay, EQ |
| Output 2 | `fa` | Delay, EQ |
| Output 3 | `f9` | Delay |
| Output 4 | `f8` | Delay |

Outputs equal inputs plus `0x80`.

## Pick the EQ band selector (byte 9)

| Band | Byte 9 | Status |
|:--|:--|:--|
| 1 | `2a` | Seen on outputs 1 and 2 |
| 2 | `2b` | Seen on output 1 |
| 10 | `23` | Seen on output 1 |
| 3–9 | — | Not captured |

- Working hypothesis: `0x2A ^ (band - 1)`. It fits all three.
- The additive guess `0x29 + band` fails: it predicts `33` for band 10.
- Band 3 decides: XOR predicts `28`, additive predicts `2c`.
- Controls without a band carry `2a`, which is "band 1" under the XOR rule.

## Handle the Output 1/2 link

| GUI action | Messages sent |
|:--|:--|
| Unlinked, change Output 1 delay | One 19-byte `ed`, selector `fb` |
| Unlinked, change Output 2 delay | One 19-byte `ed`, selector `fa` |
| Enable the 1/2 link | 16-byte `ed`, ID `2a 68 ce`, byte 9 `28`; then 9-byte `fd 01 ff` |
| Linked, change Output 1 delay | One 29-byte `ed`, selector `fb`, two delay fields |

```text
link on   00 0b 44 4a ed 2a 68 ce fb 28 62 fd 00 ff 93 ee
          00 04 44 4a fd 01 ff d1 72
linked    00 18 44 4a ed 27 60 df fb 2a 63 17 b1 6c cc 9c 66 3a
          cc 2b 36 5a 1c c3 fd 00 ff ae 45
```

- In the 29-byte form, `[22:24]` repeats the delay with mask `0x1F2B`. Bytes 14–21 never changed.
- The second field is not proven to be Output 2: both fields always held the same value.
- Record the link state of every pair with every action. Input pair links were never captured.

## Messages not decoded yet

Two 24-byte `ed` messages keep the ID, selector and value at the usual offsets, then add 8 bytes:

```text
EQ gain 0 dB  00 13 44 4a ed 2a 67 cf fb 2a 63 13 ba 81 c8 16 64 32 4d fd 00 ff 60 e5
Low Shelf     00 13 44 4a ed 2a 67 d4 fb 2a e0 13 ba 81 ca 16 64 32 53 fd 00 ff 86 87
```

- The "EQ gain to 0 dB" step sent the EQ **enable** ID, not the EQ gain ID. Do not decode it as a gain.
- Both start their extra bytes with `13 ba 81`. The link between them is not established.

A 44-byte `ea` message, selector `7b`, recurs about every 30 s. Its body never changed. It is not tied to any GUI action.

```text
00 27 44 4a ea 2a 6f f4 7b 2a 09 14 b5 83 c6 96 64 58 4e 2c 31 54 1e 2b
11 e9 d4 b6 4f 87 03 2a 14 54 fc 0f ea 2d 08 fd 00 ff 1b e2
```

Source: {repo}`docs/wire-format.md`, "How channels, bands and links are addressed" and "Which command IDs are known".
