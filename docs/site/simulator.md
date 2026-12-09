# Simulator

For a developer who tests the CLI or the GUI without a unit. It says how to run the simulator, what it answers, and what it guesses about the real unit.

`zerodsp-sim` pretends to be an AD42 or AD442 on TCP port 50675. It shows each frame it receives, applies it to its state, and answers like a unit. It is written in Python on the [library](library/index.md)'s `zerodsp` package, with a Tkinter window.

## Run it

```sh
make sim                                     # window on 127.0.0.1:50675; options in ARGS="-m ad442"
make -C simulator headless ARGS=-v           # no window: one line per frame; Enter prints the state
zerodsp -H 127.0.0.1 set out1 mute=on         # in another shell
ZERODSP_HOST=127.0.0.1 ZERODSP_UNVERIFIED=1 make run    # or the GUI, with the simulator as a live unit
make -C simulator test                       # also part of make test
```

| Option | Default | Does |
|:--|:--|:--|
| `-l`, `--listen ADDR` | `127.0.0.1:50675` | Address and port. `0.0.0.0:50675` accepts other machines. |
| `-m`, `--model` | `ad42` | `ad42` or `ad442`. Changes the name shown, nothing else yet. |
| `--headless` | off | No window. For CI and SSH. |
| `-v` | off | Headless only: also print polls and replies. |

Debian and Ubuntu need `apt install python3-tk` for the window.

## What it answers

| Frame | State | Reply |
|:--|:--|:--|
| Set frame | Changed | Yes |
| Poll | Unchanged | Yes |
| Well-formed, not read by the library, such as the 24-byte EQ form | Unchanged | Yes |
| Malformed, or sequence byte `00` or `ff` | Unchanged | No |

- Every reply is 41 bytes: a header with the frame's sequence byte, then the most common captured reply body.
- Several clients may connect. They share one state.
- A sequence byte that does not follow the previous one is answered, and flagged.
- Each frame shows in hex and as `set` words, so a line can be replayed with `zerodsp set`.

## What it guesses about the real unit

| Question | Simulator's guess |
|:--|:--|
| What a reply body holds | One captured body, always |
| Whether a malformed frame gets a reply | No reply |
| The power-on state | The GUI's defaults: 0 dB, unmuted, flat bells |
| Whether a second client is accepted | Yes |
| Whether a linked pair copies changes | No |
| How the AD42 and AD442 differ | By name only |

The [unit checks](start/architecture.md#what-to-check-on-a-unit-before-writing-to-it) settle some of these.

Source: {repo}`simulator/README.md`.
