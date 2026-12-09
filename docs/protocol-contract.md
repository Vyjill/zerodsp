# zerodsp-protocol: API contract

For a developer who calls the library or changes it. It states what the API promises, in Rust terms. The C ABI keeps the same promises; [protocol-ffi.md](protocol-ffi.md) covers only what C adds.

## What every function promises

- **Pure.** The result depends only on the arguments. No I/O, no global state, no clock.
- **No allocation.** A `Frame` lives on the stack and holds at most `FRAME_MAX` bytes.
- **No panic.** Bad input returns an `Error`.
- **Reentrant.** Any function can run on any thread at any time.
- **Strict.** Out-of-range input is rejected, never clamped. Clamping is the caller's choice.
- **Round trip.** If `Command::decode(f)` returns `(c, s)`, then `c.encode(s)` returns exactly `f`.

## Build a frame

| Item | Does |
|:--|:--|
| `Command` | One control change: gain, delay, mute, polarity, link, or one field of an EQ band |
| `Command::new(param, ch, band, value)` | Builds a command from a `Param` and a number. `band` counts only for EQ fields. |
| `Command::eq(ch, band, kind, hz, q, db)` | Returns the four commands that set an EQ band: type, frequency, Q, gain, in that order |
| `Command::encode(seq)` | Returns the frame, or the first error found |
| `poll(seq)` | Returns the poll frame |

- Channels count from 1: `Channel::In(1)` to `Channel::Out(4)`. Bands count from 1 to 10.
- In `Command::new`, a boolean is 0 or 1, and a filter type is its `FilterType::code()`. Anything else is `Error::Value`.
- The unit takes one control per frame. A whole EQ band is four frames.

## Choose the sequence byte

The caller owns the counter, one per TCP connection.

- Start a connection with `Seq::FIRST`. `seq.next()` gives the following byte and wraps as `wire-format.md` describes ("Read a request").
- Use one sequence byte per frame, polls included.
- `Seq::new(byte)` returns `Error::Seq` for `00` and `ff`: the GUI's counter never takes them.

## How values are rounded and checked

1. The value is rounded to its step, half away from zero.
2. The rounded value must lie within the range, bounds included.
3. Otherwise, and for NaN or infinity, `encode` returns `Error::Value`.

`Param::range()` gives the bounds and the step. `Range::verified` is true only where a unit was seen accepting the range. The other ranges come from the GUI catalog.

| `Param` | Value | Range verified |
|:--|:--|:--|
| `Gain` | dB | Yes |
| `Delay` | ms | No: 0 to 10 ms captured |
| `Mute` | 1 mutes | Yes |
| `Polarity` | 1 inverts | Yes |
| `Link` | 1 links the pair | Yes |
| `EqEnable` | 1 enables the band | Yes |
| `EqType` | `FilterType` code | Yes |
| `EqFreq` | Hz | No |
| `EqQ` | Q | No |
| `EqGain` | dB | No |

## Which controls exist on which channels

| `Param` | Inputs | Outputs |
|:--|:--|:--|
| `Gain`, `Delay` | Yes | Yes |
| `Mute` | Yes, unverified | Yes |
| `Polarity` | `Error::Absent` | Yes |
| `Link` | Pair 1/2 | Pair 1/2 |
| EQ fields | Yes, unverified | Yes |

`Link` on either channel of a pair builds the same frame: it addresses the pair through its first channel. `decode` returns that first channel. Pair 3/4 is `Error::Unknown`.

## When a frame counts as verified

`Command::verified()` is true when every address byte of the frame was seen in a capture:

- the parameter ID on that bus (inputs or outputs);
- the channel selector;
- the band selector, for EQ fields.

It says nothing about the value: see `Range::verified`. An unverified address is a prediction from `wire-format.md` ("How channels, bands and links are addressed"). It may reach another control.

## Read a frame

| Item | Does |
|:--|:--|
| `Command::decode(frame)` | Returns the command and sequence byte of one whole frame |
| `frame_len(head)` | Returns a request's total length from its first two bytes. `None` with fewer than two. |
| `split(stream)` | Yields the whole frames at the start of a request stream. `rest()` returns the incomplete tail. |

`decode` accepts only frames this library builds. A well-formed frame of another form returns `Error::Unsupported`: the poll, the `ea` message, the 24-, 25- and 29-byte forms.

## Read a reply

The unit answers each request with one reply, in request order. The reply's byte 7 is the request's sequence byte. A few polls get no reply (`wire-format.md`, "What the DSP sends back").

| Item | Does |
|:--|:--|
| `reply_len(head)` | Returns a reply's total length from its first ten bytes. `None` with fewer than ten. |
| `reply_seq(reply)` | Returns the sequence byte of the request that `reply` answers |

The rest of the reply is not decoded.

## Errors

| `Error` | Returned when |
|:--|:--|
| `Channel` | The channel is not 1 to 4, or a selector is unknown |
| `Band` | The EQ band is not 1 to 10 |
| `Value` | The value is out of range, not finite, or not a valid boolean or filter code |
| `Absent` | The unit has no such control: polarity on an input |
| `Unknown` | The control exists, but its frame was never captured: the 3/4 links |
| `Seq` | The sequence byte is `00` or `ff` |
| `Frame` | Malformed bytes: length header, signature, trailer or check byte |
| `Unsupported` | A well-formed frame that this library does not build |
| `Param`, `Buffer`, `Null` | C only: unknown parameter code, buffer too small, NULL pointer |

`Error::code()` is the negative number C receives. `Error::message()` is a one-line description.

## How versions change

- Semantic versioning. While the version is 0.x, a minor release may break the API or the ABI.
- A code never changes meaning: error, parameter, filter and channel codes. New codes get new numbers.
