# CLI

For a technician or developer who changes a unit from a shell. It covers the command syntax, what goes on the wire, and the exit codes.

`admark` turns `out1.eq1 type=bell freq=440` into frames with the [library](library/index.md), sends them over TCP port 50675, and waits for each reply.

:::{warning}
No frame from this tool has reached a unit yet. Run [the unit checks](start/architecture.md#what-to-check-on-a-unit-before-trusting-the-cli) first, with amplifiers safe.
:::

## Build and install it

```sh
make -C cli build                     # target/release/admark
make -C cli test                      # unit tests, end-to-end tests against a fake unit
make -C cli install PREFIX=~/.local   # $PREFIX/bin/admark
```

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
- Each field goes to every target, then the next field.
- Everything is parsed and encoded before the CLI connects. An error never leaves a half-applied change.
- In a `-f` file, blank lines and lines starting with `#` are skipped.
- `admark help set` lists every target, field, range and verified address, computed from the library.

## What targets and fields are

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

- Values are rounded to the step of their field.
- `link` links the pair the channel belongs to. Only pair 1/2 is known.

## Which commands need a flag

| Flag | Needed for | Why |
|:--|:--|:--|
| `--unverified` | An address never seen in a capture | It may hit another control. |
| `--force` | `mute=off` on an output; output `gain` above 0 dB | Unmuting or raising a power amplifier blindly can damage speakers. |

## See what would be sent

`-n` prints the frames and sends nothing. It needs no host.

```console
$ admark set -n out1.eq1 type=bell freq=440 q=1.7 gain=-3
00 0b 44 4a ed 2a 67 d4 fb 2a e3 fd 00 ff 01 ea      out1.eq1 type=bell
00 0c 44 4a ed 25 67 d6 fb 2a 62 af fd 00 ff 02 cd   out1.eq1 freq=440
00 0c 44 4a ed 25 67 d5 fb 2a 63 06 fd 00 ff 03 67   out1.eq1 q=1.7
00 0c 44 4a ed 25 67 d7 fb 2a 9d c3 fd 00 ff 04 59   out1.eq1 gain=-3
```

- The text after each frame is the frame decoded back. It shows the rounded value.
- `-v` prints each frame on stderr as it is sent, then each reply. A reply to another sequence byte ends with `(stray)`.

## Read a captured frame

```sh
admark decode 000c444aed2562d77b2a98a3fd00ff1ca1        # in1 gain=-11
admark decode < protocol/tests/data/frames.hex          # one stream per line
```

- Output is `set` syntax, so `admark decode … | admark set -f -` replays the frames.
- A poll prints as `# poll`. A frame the library does not read goes to stderr, and decoding goes on.

## Check the link

```sh
admark poll -c 5            # five polls, 60 ms apart
admark poll -c 0 -i 1000    # one poll a second until interrupted
```

Each poll prints one line: `01  49 bytes  1.8 ms`, or `01  no reply`.

## Test without a unit

```sh
admark sim                               # shell 1: a simulated AD42 on 127.0.0.1:50675
admark -H 127.0.0.1 set out1 mute=on     # shell 2
```

The simulator prints each frame in hex and as `set` words, applies it to its state, and answers it. Enter prints the state. What it assumes about the real unit: {repo}`cli/README.md`, "Test without a unit".

## How it talks to the unit

- One TCP connection per run. Connect timeout 2 s.
- The sequence byte starts at `01` on each connection, polls included.
- After each frame, it waits up to `-t` ms, default 500, for the matching reply.
- A reply to another sequence byte is skipped. A missing reply is reported, and the next frame goes anyway.
- No polls are sent between `set` frames. The unit may need them.

## What the exit code means

| Code | Meaning |
|:--|:--|
| 0 | Every frame sent and answered |
| 1 | Usage, encoding or decoding error. `set` sent nothing. |
| 2 | Connection failed, dropped, or sent a malformed reply |
| 3 | Sent, but at least one frame got no reply |

clap's own usage errors exit with 1 here, not clap's usual 2: 2 means a connection failure.

## Why named fields, not positional values

- Positional numbers swap easily. `1.7` and `-3` are both valid as Q or as gain, and a swap reaches an amplifier.
- The unit takes one control per frame anyway. Named fields allow `freq=500` alone.
- Several targets plus brace expansion cover "mute every output" without a loop.

## Gotchas

- There is no `get`. Replies are not decoded, so nothing can be read back.
- On linked outputs 1/2, the GUI sends a 29-byte delay frame this tool cannot build. Unlink before setting a delay.

Source: {repo}`cli/README.md`.
