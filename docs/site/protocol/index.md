# Protocol

For a developer who decodes, logs or builds ADMARK control traffic. It says what is decoded so far and which page holds each part of the wire format.

All findings come from passive captures of ALLControl. No vendor specification was used.

## What to know first

- The GUI talks TCP to port **50675**, one connection per unit.
- A TCP segment is not a message. Reassemble the stream, then split it on the length header.
- Every request starts with `44 4a` ("DJ"). Every reply starts with `44 44 57` ("DDW").
- Numbers are big-endian, then XORed with a constant that depends on the field width.
- The unit takes one control per frame. A whole EQ band is four frames.
- Byte offsets are zero-based. `[10:12]` is a Python slice: bytes 10 and 11.
- Settings in the evidence are what the operator intended. No script read them back from the unit.

## What is decoded so far

| Control | Status | Page |
|:--|:--|:--|
| Framing, check byte, sequence byte | Confirmed | [Framing](framing.md) |
| Input and output gain | Confirmed on 17 values | [Values](values.md) |
| Input and output delay | Strong, tested up to 10 ms only | [Values](values.md) |
| EQ frequency, gain, Q | Two values each | [Values](values.md) |
| Mute, polarity, EQ enable | Both states confirmed | [Values](values.md) |
| EQ filter type | All 8 GUI options | [Values](values.md) |
| Channel selector | Inputs 1–2, outputs 1–4 | [Addressing](addressing.md) |
| EQ band selector | Bands 1, 2, 10 | [Addressing](addressing.md) |
| Output 1/2 link | Partial | [Addressing](addressing.md) |
| Reply header | Length and sequence byte only | [Framing](framing.md#read-a-reply) |
| HPF/LPF, limiter, compressor, routing, FIR, presets, input EQ | Not captured | [Unknowns](../research/unknowns.md) |

## Where the full reference is

- {repo}`docs/wire-format.md` holds every rule, with its evidence.
- The same page as a PDF, `ZeroDSP-wire-format-vX.Y.Z.pdf`, is attached to each [GitHub release](https://github.com/Vyjill/zerodsp/releases).

```{toctree}
:hidden:

framing
values
addressing
```
