# zerodsp-cli

For a technician or developer who changes an AD42 or AD442 unit from a shell, or who changes the tool. It covers the command syntax, what goes on the wire, and the exit codes.

`zerodsp` turns `out1.eq1 type=bell freq=440` into frames with the `zerodsp` Rust library ([../protocol](../protocol/README.md)), sends them over TCP port 50675, and waits for each reply.

## Build and install it

```sh
make                          # list the targets
make build                    # ../target/release/zerodsp
make test                     # unit tests and end-to-end tests against a fake unit
make install PREFIX=~/.local  # $PREFIX/bin/zerodsp
```

Needs Rust 1.85 or later.

## Find what it accepts

```sh
zerodsp help          # options, connection rules, examples, exit codes
zerodsp help set      # every target, field, value, range, filter type and verified address
zerodsp help decode   # input and output formats
zerodsp help poll     # output format
zerodsp licenses      # licenses of the third-party crates built in
```

- The ranges, channels and verified addresses in `zerodsp help set` are computed from the library. They always match what `set` accepts.
- `zerodsp` or `zerodsp set` with no arguments prints its help and exits with 1.

## Send a change

```sh
export ZERODSP_HOST=169.254.107.75
zerodsp set out1.eq1 type=bell freq=440 q=1.7 gain=-3
zerodsp set out1 gain=-6 mute=on
zerodsp set out1 out2 mute=on            # several targets, same fields
zerodsp set out1.eq{1..10} enable=off    # shell brace expansion
zerodsp set -f show.txt                  # one "TARGET… FIELD=VALUE…" per line; - reads stdin
```

Syntax: `zerodsp [-H HOST] [-n] [-v] [-t MS] set [--unverified] [--force] TARGET… FIELD=VALUE…`

- `-H` takes an IP address, a name, or `host:port`. It defaults to `$ZERODSP_HOST`.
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
$ zerodsp set -n out1.eq1 type=bell freq=440 q=1.7 gain=-3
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
zerodsp decode 000c444aed2562d77b2a98a3fd00ff1ca1        # in1 gain=-11
zerodsp decode < ../protocol/tests/data/frames.hex       # one stream per line
```

- Arguments are joined into one stream of frames. Spaces between hex digits are ignored.
- Without arguments, each stdin line is a stream. Lines starting with `#` are skipped.
- Output is `set` syntax, so `zerodsp decode … | zerodsp set -f -` replays the frames.
- A poll prints as `# poll`. A frame the library does not read is reported on stderr, and decoding goes on.

## Check the link

```sh
zerodsp poll -c 5            # five polls, 60 ms apart
zerodsp poll -c 0 -i 1000    # one poll a second until interrupted
```

Each poll prints one line: `01  49 bytes  1.8 ms`, or `01  no reply`.

## Test without a unit

Point `zerodsp` at the [simulator](../simulator/README.md). It shows each frame it receives, applies it, and answers it.

```sh
make -C ../simulator headless            # shell 1: a simulated AD42 on 127.0.0.1:50675
zerodsp -H 127.0.0.1 set out1 mute=on     # shell 2
```

`make -C ../simulator test` runs `zerodsp set` and `zerodsp poll` against it.

## How it talks to the unit

- One TCP connection per run, through the `zerodsp-link` crate ([`link/`](../link/README.md)), shared with the GUI. Connect timeout 2 s.
- The sequence byte starts at `01` on each connection, polls included.
- After each frame, the CLI waits up to `-t` ms (default 500) for the reply whose byte 7 is the frame's sequence byte.
- A reply to another sequence byte, such as a late one, is skipped. `-v` shows it.
- A missing reply is reported, and the next frame is sent anyway.
- No polls are sent between `set` frames. The unit may need them: see the checks in [docs/architecture.md](../docs/architecture.md#what-to-check-on-a-unit-before-writing-to-it).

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

## Update the third-party licenses

`zerodsp licenses` prints `THIRD_PARTY_LICENSES.txt`, which the binary embeds. Regenerate it after a `Cargo.lock` change:

```sh
make licenses        # rewrite THIRD_PARTY_LICENSES.txt
make licenses-check  # fail if it is stale; make test runs it
```

- Both need cargo-about: see [the root README](../README.md#build-and-test). Without it, `licenses-check` is skipped with a message.
- CI installs cargo-about, so a stale file fails there.
- The file is checked in: a plain `cargo build` needs no extra tool.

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
| `tests/cli.rs` | The binary against a fake unit on `127.0.0.1` |
| `THIRD_PARTY_LICENSES.txt` | Licenses of the crates built in; generated by `make licenses` from `about.hbs` |
