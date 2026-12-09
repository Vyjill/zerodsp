# zerodsp-link

For a developer who sends frames to a unit from Rust, or who changes how the CLI and the GUI talk to one. It says what the crate does, what it leaves to the caller, and how it fails.

`zerodsp-link` opens a TCP connection to an AD42 or AD442, sends one frame, and waits for the reply that carries its sequence byte. The CLI and the GUI both use it. Frames come from [`zerodsp-protocol`](../protocol/README.md).

## Send a frame

```rust
use std::time::Duration;

use zerodsp::{Channel::Out, Command, Seq};
use zerodsp_link::Link;

let mut link = Link::connect("169.254.107.75", Duration::from_millis(500))?;
let seq = Seq::FIRST;
let answer = link.exchange(&Command::Mute { ch: Out(1), on: true }.encode(seq)?, seq)?;
```

| Item | Does |
|:--|:--|
| `Link::connect(host, timeout)` | Connects to an IP address, a name, or `host:port`. Tries each address of `host` for `CONNECT_TIMEOUT`. |
| `Link::exchange(frame, seq)` | Sends `frame`, then waits up to `timeout` for the reply that carries `seq` |
| `Answer::reply` | That reply, or `None` if it did not come in time |
| `Answer::stray` | Replies to other sequence bytes that came first, such as late ones |
| `resolve(host)` | The socket addresses of `host`, to check an address before connecting |
| `PORT` | 50675, used when `host` names no port |

## What the caller does

- Counts sequence bytes: one counter per connection, starting at `Seq::FIRST`.
- Polls, retries and reconnects. `exchange` sends only the frame it is given.
- Decides what a missing reply means. The unit may or may not have applied the frame.

| Caller | How it uses the crate |
|:--|:--|
| CLI | One `Link` per run. `-t` sets the reply timeout. See [cli/README.md](../cli/README.md#how-it-talks-to-the-unit). |
| GUI | One thread per live unit: a command queue, polls when idle, reconnects. See [gui/README.md](../gui/README.md#how-an-edit-travels). |

## When it fails

| Case | `exchange` returns |
|:--|:--|
| No matching reply in time | `Ok`, with `reply: None` |
| A reply that is not `DDW…`, or whose length disagrees with its header | `Err`, `InvalidData`. The stream can no longer be cut into replies: reconnect. |
| The unit closes the connection | `Err`, `UnexpectedEof` |

- It blocks: up to `timeout` per frame, and `CONNECT_TIMEOUT` per address on connect. It starts no thread.
- Reply bodies are not decoded. Only their length and sequence byte are read, as in `docs/wire-format.md`, "What the DSP sends back".

## Test it

```sh
make -C link test    # against a fake unit on 127.0.0.1: strays, a split reply, timeout, malformed reply, closed connection
make -C link lint
```
