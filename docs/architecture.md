# ZeroDSP frame library, link and CLI: architecture

For a developer who builds or extends `libzerodsp`, the frame library, `zerodsp-link`, the TCP link, or `zerodsp`, the command-line tool. It answers what each part does, how the parts fit, and why.

- Status: `protocol/`, `link/` and `cli/` are tested against the captures, a fake unit and the simulator. None has talked to a unit yet.
- The wire format lives in `wire-format.md`. This page links to it and does not repeat it.
- The CLI and the GUI will be the first tools in this project that write to a unit. Every script so far only listens.

## What are the parts

```text
cli/  zerodsp ─────┐
gui/  Session ─────┼──▶ protocol/ zerodsp-protocol ──▶ frame bytes
C, Python ── FFI ──┘
cli/, gui/ ──▶ link/ zerodsp-link:  frame bytes ── TCP 50675 ──▶ AD42 / AD442, or simulator/
```

| Part | Folder | Builds | Does | Does not |
|:--|:--|:--|:--|:--|
| `zerodsp-protocol` | `protocol/` | `libzerodsp.so`, `libzerodsp.a`, Rust rlib, `zerodsp.h` | Turns a command into frame bytes, and back | Open sockets, keep state, allocate across the C boundary |
| `zerodsp-link` | `link/` | Rust rlib | Connects to a unit, sends a frame, waits for the reply that carries its sequence byte | Build frames, count sequence bytes, poll, reconnect |
| `zerodsp-cli` | `cli/` | `zerodsp` binary | Parses a command line, sends frames through `zerodsp-link`, reports replies | Encode bytes itself |
| `zerodsp-core`, `zerodsp-gui` | `gui/` | `zerodsp-gui` binary | Edits mock units, and live units through `zerodsp-link`; see [gui/README.md](../gui/README.md) | Read a unit's settings or meters |
| `zerodsp-sim` | `simulator/` | Python package `zerodsp_sim`, Tkinter window | Pretends to be a unit on TCP 50675: shows, applies and answers frames | Encode or decode bytes itself |

## Where does each file go

```text
zerodsp/
├── Cargo.toml              workspace: protocol, link, cli
├── Makefile                build, test, lint, install every part; docs
├── docs/                   this page, protocol, library contract; see docs/README.md
├── protocol/               zerodsp-protocol; [lib] name = "zerodsp" → libzerodsp.so
│   ├── cbindgen.toml
│   ├── include/zerodsp.h   generated, checked in so header changes show in review
│   ├── src/
│   │   ├── lib.rs          Rust API
│   │   ├── frame.rs        length header, sequence byte, check byte, split
│   │   ├── value.rs        value codecs
│   │   ├── command.rs      Command ↔ parameter ID, selectors, value
│   │   └── ffi.rs          extern "C" layer; the only file with unsafe
│   ├── tests/
│   │   ├── golden.rs       frames quoted in docs/wire-format.md
│   │   ├── data/frames.hex every `ed` frame from research/captures/
│   │   └── c/smoke.c       builds against zerodsp.h, links the .so
│   └── python/             zerodsp Python package over the C ABI; see its README.md
├── link/                   zerodsp-link; src/lib.rs: TCP connection, reply matching, timeouts; see link/README.md
├── cli/                    zerodsp-cli; [[bin]] name = "zerodsp"; see cli/README.md
│   ├── src/
│   │   ├── main.rs         clap, dispatch, sequence counter, exit codes
│   │   ├── args.rs         TARGET… FIELD=VALUE… ↔ Command, safety guards
│   │   └── help.rs         help pages: every target, field, range, built from the library
│   └── tests/cli.rs        the binary against a fake unit
├── simulator/              zerodsp-sim: a unit on TCP, on the zerodsp Python package; see simulator/README.md
│   ├── zerodsp_sim/        core.py state and replies, server.py TCP, ui.py window, headless.py log
│   └── tests/              core, server, window; zerodsp set and poll against --headless
├── gui/                    own workspace; depends on protocol and link by path; see gui/README.md
├── research/               captures, capture scripts, analyzers; see docs/wire-format.md
│   └── conformance/        checks libzerodsp against ALLControl; see its README.md
└── tools/                  sensitive.py private-data check, package.sh release files
```

## Build a frame from Rust

```rust
pub enum Channel { In(u8), Out(u8) }              // 1-based, as on the unit

pub enum Command {
    Gain { ch: Channel, db: f64 },
    Delay { ch: Channel, ms: f64 },
    Mute { ch: Channel, on: bool },
    Polarity { ch: Channel, inverted: bool },     // outputs only
    Link { ch: Channel, on: bool },               // the channel's pair
    Eq { ch: Channel, band: u8, field: EqField },
}

pub enum EqField { Enable(bool), Type(FilterType), Freq(f64), Q(f64), Gain(f64) }

impl Command {
    pub fn encode(&self, seq: Seq) -> Result<Vec<u8>, Error>;
    pub fn decode(frame: &[u8]) -> Result<(Command, Seq), Error>;
    pub fn verified(&self) -> bool;
    pub fn eq(ch: Channel, band: u8, kind: FilterType, hz: f64, q: f64, db: f64) -> [Command; 4];
}

pub fn poll(seq: Seq) -> Vec<u8>;
pub fn split(stream: &[u8]) -> impl Iterator<Item = &[u8]>;
```

```rust
let mut seq = Seq::FIRST;
for cmd in Command::eq(Out(1), 1, FilterType::Bell, 440.0, 1.7, -3.0) {
    sock.write_all(&cmd.encode(seq)?)?;
    seq = seq.next();
}
```

- `Command::eq` returns four commands: the unit takes one control per frame. Order: type, frequency, Q, gain.
- `encode` rejects a channel, band or value its field cannot hold. Known GUI ranges also apply (`wire-format.md`, "Limits of each encoding").
- `encode` returns `Error::Unknown` for a control with no captured frame, such as the 3/4 link.
- `verified` is false for an address `wire-format.md` lists as predicted, not captured.
- `Seq::next` follows the counter rule in `wire-format.md`, "Read a request".

## Build a frame from C

```c
#include <zerodsp.h>

uint8_t buf[4 * ZERODSP_FRAME_MAX], seq = 1;
int n = zerodsp_set_eq(ZERODSP_OUT1, 1, ZERODSP_BELL, 440, 1.7, -3, &seq, buf, sizeof buf);
if (n < 0)
    errx(1, "%s", zerodsp_strerror(n));
write(sock, buf, n);
```

| Function | Does |
|:--|:--|
| `zerodsp_set(param, ch, band, value, seq, buf, cap)` | Writes one frame. `band` counts only for EQ fields. Booleans are 0 or 1. Filter types are `zerodsp_filter` values. |
| `zerodsp_set_eq(ch, band, type, hz, q, db, &seq, buf, cap)` | Writes the four EQ frames back to back. Advances `seq` by four. |
| `zerodsp_poll(seq, buf, cap)` | Writes the poll. |
| `zerodsp_seq_next(seq)` | Returns the sequence byte after `seq`. |
| `zerodsp_verified(param, ch, band)` | Returns 1 if this address was seen in a capture. |
| `zerodsp_strerror(err)` | Returns a static message for a negative result. |

- Writers return the byte count, or a negative `zerodsp_error`. They never write past `cap`.
- No allocation crosses the boundary. No global state: every function is reentrant.
- `ffi.rs` takes enums as plain integers and converts them with `TryFrom`. An out-of-range value in a Rust enum is undefined behaviour.
- A panic in an `extern "C"` function aborts the host process. `ffi.rs` checks every pointer and length first.
- Build with `make -C protocol lib`. `build.rs` sets the soname, `make header` runs cbindgen, `make install` writes `zerodsp.pc`.
- The `zerodsp` Python package in `protocol/python` wraps this ABI with `ctypes`. The analyzers could use it and drop their own codecs.

## Send commands with the CLI

```sh
zerodsp set out1.eq1 type=bell freq=440 q=1.7 gain=-3    # four frames, one per field
```

- `zerodsp set` turns named fields into commands, `zerodsp-protocol` encodes them, and `zerodsp-link` sends them and matches the replies.
- Syntax, exit codes, safety flags, and why fields are named rather than positional: [cli/README.md](../cli/README.md).

## Why the code is split this way

| Choice | Why |
|:--|:--|
| The library does no I/O | The same frames serve C, the CLI, the GUI and the tests. Polls, retries and timeouts differ per caller. |
| The caller passes the sequence byte | It is per-connection state. Builders stay pure and reentrant. |
| One crate, three outputs (`cdylib`, `staticlib`, `rlib`) | The CLI uses the Rust API directly: no FFI, no unsafe outside `ffi.rs`. |
| `build.rs` and a Makefile around cargo | Plain cargo sets no soname and writes no header or `.pc`. |
| Transport in its own crate, `zerodsp-link` | The CLI and the GUI share one reply matcher. It blocks and starts no thread: the CLI calls it in line, the GUI from one thread per unit. |
| The simulator in Python, not in the CLI | Tkinter gives it a window from the standard library. Every byte still goes through `libzerodsp`. One simulator to keep in step with the unit. |
| Blocking `std::net`, not tokio | One connection, frames in order. |
| clap | Derive API, completions through `clap_complete`. `lexopt` if dependencies must stay at zero. |
| Binary named `zerodsp`, not `zerodspcli` | Shorter to type. The crate name already says CLI. |

The GUI maps its model fields to `Command`s in `gui/core/src/wire.rs`. It queues commands, not frames, and encodes each when it sends it, so a newer command can replace a queued one. `gui/core` keeps its own `FilterType`; `wire.rs` converts it.

## What to check on a unit before writing to it

No tool here has ever sent a frame. Check each point once, with no audio playing and amplifiers safe.

| Question | How to check |
|:--|:--|
| Does the unit accept a second client while ALLControl is connected? | Run `zerodsp poll -c 0 -i 1000` with ALLControl open. Watch both. |
| Does it accept any first sequence byte, and gaps? | Send a gain change starting at `01`, then one starting at `80`. |
| Does it need polls before or between commands? | Send one command with no poll. |
| Does a reply mean the frame was applied? | Every captured frame was valid and got a reply. Send one with a wrong check byte and compare the replies (`-v`). |
| Does it take several frames in one TCP write? | Set four EQ fields in one call. Check all four in ALLControl. |
| Does the 17-byte EQ gain frame work at 0 dB? | The GUI sent a 24-byte message for that step (`wire-format.md`, "Messages not decoded yet"). |
| What does the 19-byte delay frame do on linked outputs 1/2? | The GUI sends a 29-byte form there. Unlink first until this is known. |

## Test it

```sh
cargo test -p zerodsp-protocol      # golden frames; decode → encode of every captured `ed` frame
make -C link test                  # exchanges with a fake unit: stray, late and malformed replies
make -C protocol lib               # libzerodsp.so and libzerodsp.a under target/release/
make -C protocol ctest             # compiles protocol/tests/c/smoke.c against the .so and the .a
```

- Golden example: `Gain { ch: In(1), db: -11.0 }` at sequence `1c` gives `00 0c 44 4a ed 25 62 d7 7b 2a 98 a3 fd 00 ff 1c a1`.
- `protocol/tests/data/frames.hex` is extracted once from `research/captures/` with `protocol/tests/extract_frames.py` (`make -C protocol fixtures`). The `.pcap` files hold unrelated traffic and stay out of the tests.
