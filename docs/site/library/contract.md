# Contract

For a developer who calls the library or changes it. It states what the Rust API promises. The C ABI keeps the same promises: [C ABI](c-abi.md) covers only what C adds.

## What every function promises

| Promise | Meaning |
|:--|:--|
| Pure | The result depends only on the arguments. No I/O, no global state, no clock. |
| No allocation | A `Frame` lives on the stack and holds at most `FRAME_MAX` bytes. |
| No panic | Bad input returns an `Error`. |
| Reentrant | Any function can run on any thread at any time. |
| Strict | Out-of-range input is rejected, never clamped. Clamping is the caller's choice. |
| Round trip | If `Command::decode(f)` returns `(c, s)`, then `c.encode(s)` returns exactly `f`. |

## Build a frame

| Item | Does |
|:--|:--|
| `Command` | One control change: gain, delay, mute, polarity, link, or one field of an EQ band |
| `Command::new(param, ch, band, value)` | Builds a command from a `Param` and a number. `band` counts only for EQ fields. |
| `Command::eq(ch, band, kind, hz, q, db)` | Returns the four commands that set an EQ band: type, frequency, Q, gain |
| `Command::encode(seq)` | Returns the frame, or the first error found |
| `poll(seq)` | Returns the poll frame |

- Channels count from 1: `Channel::In(1)` to `Channel::Out(4)`. Bands count from 1 to 10.
- In `Command::new`, a boolean is 0 or 1, and a filter type is its `FilterType::code()`.

## Choose the sequence byte

- The caller owns the counter, one per TCP connection.
- Start with `Seq::FIRST`. `seq.next()` gives the following byte and wraps.
- Use one sequence byte per frame, polls included.
- `Seq::new(byte)` returns `Error::Seq` for `00` and `ff`.

## How values are rounded and checked

1. The value is rounded to its step, half away from zero.
2. The rounded value must lie within the range, bounds included.
3. Otherwise, and for NaN or infinity, `encode` returns `Error::Value`.

`Param::range()` gives the bounds and the step. `Range::verified` is true only where a unit was seen accepting the range.

| `Param` | Value | Range verified |
|:--|:--|:--|
| `Gain` | dB | Yes |
| `Delay` | ms | No: 0 to 10 ms captured |
| `Mute` | 1 mutes | Yes |
| `Polarity` | 1 inverts | Yes |
| `Link` | 1 links the pair | Yes |
| `EqEnable` | 1 enables the band | Yes |
| `EqType` | `FilterType` code | Yes |
| `EqFreq`, `EqQ`, `EqGain` | Hz, Q, dB | No |

## Which controls exist on which channels

| `Param` | Inputs | Outputs |
|:--|:--|:--|
| `Gain`, `Delay` | Yes | Yes |
| `Mute` | Yes, unverified | Yes |
| `Polarity` | `Error::Absent` | Yes |
| `Link` | Pair 1/2 | Pair 1/2 |
| EQ fields | Yes, unverified | Yes |

- `Link` on either channel of a pair builds the same frame. It addresses the pair through its first channel.
- Pair 3/4 returns `Error::Unknown`.

## When a frame counts as verified

`Command::verified()` is true when every address byte of the frame was seen in a capture:

- the parameter ID on that bus, inputs or outputs;
- the channel selector;
- the band selector, for EQ fields.

It says nothing about the value: see `Range::verified`. An unverified address is a prediction. It may reach another control.

## Read a frame or a reply

| Item | Does |
|:--|:--|
| `Command::decode(frame)` | Returns the command and sequence byte of one whole frame |
| `frame_len(head)` | Returns a request's total length from its first two bytes |
| `split(stream)` | Yields the whole frames at the start of a stream. `rest()` returns the tail. |
| `reply_len(head)` | Returns a reply's total length from its first ten bytes |
| `reply_seq(reply)` | Returns the sequence byte of the request a reply answers |

- `decode` accepts only frames this library builds. Other well-formed frames return `Error::Unsupported`.
- The rest of a reply is not decoded.

## What each error means

| `Error` | Returned when |
|:--|:--|
| `Channel` | The channel is not 1 to 4, or a selector is unknown |
| `Band` | The EQ band is not 1 to 10 |
| `Value` | The value is out of range, not finite, or not a valid boolean or filter code |
| `Absent` | The unit has no such control: polarity on an input |
| `Unknown` | The control exists, but its frame was never captured: the 3/4 links |
| `Seq` | The sequence byte is `00` or `ff` |
| `Frame` | Malformed bytes: length header, signature, trailer or check byte |
| `Unsupported` | A well-formed frame this library does not build |
| `Param`, `Buffer`, `Null` | C only: unknown parameter code, buffer too small, NULL pointer |

`Error::code()` is the negative number C receives. `Error::message()` is a one-line description.

## How versions change

- Semantic versioning. While the version is 0.x, a minor release may break the API or the ABI.
- A code never changes meaning: error, parameter, filter and channel codes. New codes get new numbers.

Source: {repo}`docs/protocol-contract.md`.
