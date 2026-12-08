# admark-cli

For a technician or developer who changes an AD42 or AD442 unit from a shell, or who changes the tool. It covers the command syntax, what goes on the wire, and the exit codes.

`admark` turns `out1.eq1 type=bell freq=440` into frames with the `admark` Rust library ([../protocol](../protocol/README.md)), sends them over TCP port 50675, and waits for each reply.

## Build and install it

```sh
make                          # list the targets
make build                    # ../target/release/admark
make test                     # unit tests; end-to-end tests against a fake unit and the simulator
make install PREFIX=~/.local  # $PREFIX/bin/admark
```

Needs Rust 1.85 or later.

## Find what it accepts

```sh
admark help          # options, connection rules, examples, exit codes
admark help set      # every target, field, value, range, filter type and verified address
admark help decode   # input and output formats
admark help poll     # output format
admark help sim      # simulator behaviour and output
```

- The ranges, channels and verified addresses in `admark help set` are computed from the library. They always match what `set` accepts.
- `admark` or `admark set` with no arguments prints its help and exits with 1.

## Send a change

```sh
export ADMARK_HOST=169.254.107.75
admark set out1.eq1 type=bell freq=440 q=1.7 gain=-3
admark set out1 gain=-6 mute=on
admark set out1 out2 mute=on            # several targets, same fields
admark set out1.eq{1..10} enable=off    # shell brace expansion
admark set -f show.txt                  # one "TARGET… FIELD=VALUE…" per line; - reads stdin
```

Syntax: `admark [-H HOST] [-n] [-v] [-t MS] set [--unverified] [--force] TARGET… FIELD=VALUE…`

- `-H` takes an IP address, a name, or `host:port`. It defaults to `$ADMARK_HOST`.
- Targets come first, then fields. An argument with `=` is a field.
- Each field is sent to every target, then the next field: `out1 out2 mute=on gain=-6` mutes both outputs before changing either gain.
- Everything is parsed and encoded before the CLI connects. An error never leaves a half-applied change.
- In a `-f` file, each line is a separate command. Blank lines and lines starting with `#` are skipped.

## What a target and a field are

| Target | Fields |
|:--|:--|
| `in1` … `in4` | `gain`, `delay`, `mute`, `link` |
| `out1` … `out4` | As inputs, plus `polarity` |
| `in1.eq1` … `out4.eq10` | `enable`, `type`, `freq`, `q`, `gain` |

| Field | Value | Example |
|:--|:--|:--|
| `gain` | dB | `gain=-6` |
| `delay` | ms | `delay=2.5` |
| `mute`, `link`, `enable` | `off` or `on` | `mute=on` |
| `polarity` | `normal` or `inverted` | `polarity=inverted` |
| `type` | `bell` (alias `peak`), `notch`, `allpass`, `lowshelf`, `highshelf`, `bandpass`, `highpass`, `lowpass` | `type=lowshelf` |
| `freq` | Hz; a `k` suffix multiplies by 1000 | `freq=1.2k` |
| `q` | Q | `q=0.7` |

- `link` links the pair the channel belongs to. Only pair 1/2 is known.
- Values are rounded to the step of their field. The ranges come from the library: `Param::range()` in [docs/protocol-contract.md](../docs/protocol-contract.md).

## See what would be sent

`-n` prints the frames and sends nothing. It needs no host.

```text
$ admark set -n out1.eq1 type=bell freq=440 q=1.7 gain=-3
00 0b 44 4a ed 2a 67 d4 fb 2a e3 fd 00 ff 01 ea      out1.eq1 type=bell
00 0c 44 4a ed 25 67 d6 fb 2a 62 af fd 00 ff 02 cd   out1.eq1 freq=440
00 0c 44 4a ed 25 67 d5 fb 2a 63 06 fd 00 ff 03 67   out1.eq1 q=1.7
00 0c 44 4a ed 25 67 d7 fb 2a 9d c3 fd 00 ff 04 59   out1.eq1 gain=-3
```

- The text after each frame is the frame decoded back. It shows the rounded value.
- A link frame addresses its pair through the first channel: `out2 link=on` prints as `out1 link=on`.
- `-v` prints each frame on stderr as it is sent: `>`, then the `-n` line. Each reply follows: `<`, then its hex. A reply to another sequence byte ends with `(stray)`.

## Read a captured frame

```sh
admark decode 000c444aed2562d77b2a98a3fd00ff1ca1        # in1 gain=-11
admark decode < ../protocol/tests/data/frames.hex       # one stream per line
```

- Arguments are joined into one stream of frames. Spaces between hex digits are ignored.
- Without arguments, each stdin line is a stream. Lines starting with `#` are skipped.
- Output is `set` syntax, so `admark decode … | admark set -f -` replays the frames.
- A poll prints as `# poll`. A frame the library does not read is reported on stderr, and decoding goes on.

## Check the link

```sh
admark poll -c 5            # five polls, 60 ms apart
admark poll -c 0 -i 1000    # one poll a second until interrupted
```

Each poll prints one line: `01  49 bytes  1.8 ms`, or `01  no reply`.

## Test without a unit

`admark sim` runs a simulated unit. It prints each frame it receives, applies it to its state, and answers it.

```sh
admark sim                               # shell 1: an AD42 on 127.0.0.1:50675
admark -H 127.0.0.1 set out1 mute=on     # shell 2
```

```text
AD42 simulator listening on 127.0.0.1:50675
Enter prints the state. Ctrl-C stops.
c1 connected from 127.0.0.1:48288
c1 > 00 0b 44 4a ed 2a 65 d9 fb 2a 62 fd 00 ff 01 64            out1 mute=on   (was off)
c1 closed: 1 frame, 0 polls
```

- Each line shows the connection, the frame in hex, the frame as `set` words, and the value it replaced.
- Enter prints the state: one row per channel, then the EQ bands off their default as `set` words.
- `-v` also shows polls and replies. `-m ad442` names the unit an AD442. `-l 0.0.0.0:50675` accepts other machines.

| Frame | State | Reply |
|:--|:--|:--|
| Set frame | Changed | Yes |
| Poll | Unchanged | Yes |
| Well-formed, not read by the library, such as the 24-byte EQ form | Unchanged | Yes |
| Malformed, or sequence byte `00` or `ff` | Unchanged | No |

What the simulator does not know about the real unit:

- **Reply body.** Every reply carries the body of the most common captured reply. Replies are not decoded beyond their header.
- **Initial state.** It starts at the mock GUI's defaults: 0 dB, unmuted, flat bells at octaves from 20 Hz.
- **Errors.** Whether a unit answers a malformed frame is one of the [unit checks](../docs/architecture.md#what-to-check-on-a-unit-before-trusting-the-cli).
- **Links.** A linked pair does not copy changes between its channels.
- **Models.** The AD42 and AD442 differ only by name. Their frames show no difference yet.

A sequence byte that does not follow the previous one is answered, and flagged as `sequence jump`.

## How it talks to the unit

- One TCP connection per run. Connect timeout 2 s.
- The sequence byte starts at `01` on each connection, polls included.
- After each frame, the CLI waits up to `-t` ms (default 500) for the reply whose byte 7 is the frame's sequence byte.
- A reply to another sequence byte, such as a late one, is skipped. `-v` shows it.
- A missing reply is reported, and the next frame is sent anyway.
- No polls are sent between `set` frames. The unit may need them: see the checks in [docs/architecture.md](../docs/architecture.md#what-to-check-on-a-unit-before-trusting-the-cli).

Reply timings are in `docs/wire-format.md`, "What the DSP sends back".

## What the exit code means

| Code | Meaning |
|:--|:--|
| 0 | Every frame sent and answered |
| 1 | Usage, encoding or decoding error. `set` sent nothing. |
| 2 | Connection failed, dropped, or sent a malformed reply |
| 3 | Sent, but at least one frame got no reply |

## Which commands need a flag

| Flag | Needed for | Why |
|:--|:--|:--|
| `--unverified` | An address never seen in a capture: `Command::verified()` is false | It may hit another control. |
| `--force` | `mute=off` on an output; output `gain` above 0 dB | Unmuting or raising a power amplifier blindly can damage speakers. |

The guards live here, not in the library: safety policy belongs to the tool that talks to amplifiers.

## Why named fields, not `set out1 eq1 peak 440 1.7 -3`

- Positional numbers swap easily. `1.7` and `-3` are both valid as Q or as gain, and a swap reaches an amplifier.
- The unit takes one control per frame anyway. Named fields allow `freq=500` alone.
- Several targets plus brace expansion cover "mute every output" without a loop.

| Other scheme | Example | Drawback |
|:--|:--|:--|
| Positional | `set out1 eq1 peak 440 1.7 -3` | Ambiguous; every field required |
| Flags | `eq --out 1 --band 1 --freq 440` | Verbose; one target per call |
| sysctl paths | `set out1.eq1.freq=440 out1.eq1.q=1.7` | Repeats the path |

## Gotchas

- No frame from this tool has reached a unit yet. Run the checks in docs/architecture.md first, with amplifiers safe.
- There is no `get`: replies are not decoded, so nothing can be read back.
- On linked outputs 1/2, the GUI sends a 29-byte delay frame that this tool cannot build. Unlink before setting a delay.
- clap's own usage errors exit with 1 here, not clap's usual 2: 2 means a connection failure.

## Where things are

| Path | Holds |
|:--|:--|
| `src/main.rs` | Options, dispatch, output, exit codes |
| `src/args.rs` | `TARGET… FIELD=VALUE…` ↔ `Command`, safety guards, hex input |
| `src/help.rs` | The reference sections of each help page, computed from the library |
| `src/link.rs` | TCP connection, reply matching, timeouts |
| `src/sim.rs` | `admark sim`: TCP server, one line per frame, replies |
| `src/unit.rs` | The simulated unit's state and its text form |
| `tests/cli.rs` | The binary against a fake unit on `127.0.0.1`, and against `admark sim` |
