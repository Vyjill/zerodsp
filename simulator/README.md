# Simulator

For a developer who builds the simulator, or who tests the CLI or the GUI without a unit. It says what the simulator does, how its window looks, and how the code is split.

Status: built, and tested against the CLI and the GUI.

The simulator pretends to be an AD42 or AD442 on TCP port 50675. It shows each frame it receives, in hex and decoded. It keeps the state those frames set, shows it, and answers like a unit. It is written in Python on the [`zerodsp` package](../protocol/python/README.md), with a Tkinter window.

## Run it

```sh
make sim                                     # window on 127.0.0.1:50675; or make -C simulator run ARGS="-m ad442"
make -C simulator headless ARGS=-v           # no window: one line per frame on stdout
zerodsp -H 127.0.0.1 set out1 mute=on         # in another shell
ZERODSP_HOST=127.0.0.1 ZERODSP_UNVERIFIED=1 make run    # or the GUI, with the simulator as a live unit
make -C simulator test                       # also part of make test
```

Or install both packages, then run `zerodsp-sim`: `pip install -e protocol/python -e simulator`. Install them in one command: `zerodsp` is not on PyPI.

| Option | Default | Does |
|:--|:--|:--|
| `-l`, `--listen ADDR` | `127.0.0.1:50675` | Address and port. `0.0.0.0:50675` accepts other machines. |
| `-m`, `--model` | `ad42` | `ad42` or `ad442`. Changes the name shown, nothing else yet. |
| `--headless` | off | No window. Log on stdout; Enter prints the state. For CI and SSH. |
| `-v` | off | Headless only: also print polls and replies. |

## What it does with each frame

| Frame | State | Reply | Log |
|:--|:--|:--|:--|
| Set frame | Changed | Yes | `out1 mute=on`, was `off` |
| Poll | Unchanged | Yes | `poll` |
| Well-formed, not read by `zerodsp`: 24-byte EQ, 29-byte delay, `ea` | Unchanged | Yes | `not read`, and the library's reason |
| Malformed, or sequence byte `00` or `ff` | Unchanged | No | `malformed`, and the reason |

- **Reply**: `44 44 57 00 00 00 00 <seq> 00 1f`, then the 31-byte body of the most common captured reply. 41 bytes, for a set frame and a poll alike.
- **Timing**: the network thread replies at once, then tells the window. The captured median latency is 2 ms.
- **Clients**: several may connect. They share one state. Each has its own sequence check.
- **Sequence jump**: a byte that does not follow the previous one is answered, and flagged.
- **Stream**: frames split across TCP segments are reassembled. An incomplete tail waits for the next read.

## What state it keeps

| Control | On | Starts at |
|:--|:--|:--|
| Gain, delay, mute | 4 inputs, 4 outputs | 0 dB, 0 ms, off |
| Polarity | Outputs | normal |
| Link | Pairs 1/2 and 3/4, inputs and outputs | off. Frames set the 1/2 links only. |
| EQ, 10 bands | Every channel | on, bell, octaves from 20 Hz, Q 1, 0 dB |

- The starting values copy the GUI's defaults, `gui/core/src/model.rs`. The unit's power-on state is not known.
- One frame changes one control. A linked pair does not copy a change to its partner.
- **Reset state** returns every control to its starting value.

## How the window looks

```text
┌─ ZeroDSP simulator · AD42 · 127.0.0.1:50675 ─────────────────────────────────────────┐
│ 2 clients · 14 frames · 31.9 polls/s        [Reset state] [Clear log] [Save log]     │
│ [ ] Show polls   [ ] Show replies   [ ] Pause log                                    │
├─ Channels ────────────────────────────────────┬─ EQ · out1 ──────────────────────────┤
│ ch     gain    delay  mute  polarity  link    │ band on  type       freq   q  gain   │
│ in1    0 dB    0 ms   off   -         off     │ 1    on  lowshelf  120 Hz  1  -3 dB  │
│ …                                             │ 2    on  bell       40 Hz  1   0 dB  │
│ out1  -6 dB    0 ms   on    normal    off     │ …                                    │
├─ Frames ──────────────────────────────────────┴──────────────────────────────────────┤
│ time          c  hex                                      decoded       effect       │
│ 12:04:01.231  1  00 0b 44 4a ed 2a 65 d9 fb 2a 62 fd 00 … out1 mute=on  was off      │
│ 12:04:01.233  1  00 0c 44 4a ed 25 62 d7 fb 2a 9e bf fd … out1 gain=-6  was 0        │
│ 12:04:01.300  2  00 04 44 4a fd 00 ff 05 9b               poll          seq jump     │
└──────────────────────────────────────────────────────────────────────────────────────┘
```

| Pane | Shows | Behaviour |
|:--|:--|:--|
| Status bar | Clients, frames, poll rate | Updated every 0.5 s |
| Channels | One row per channel | A row that just changed is highlighted for 2 s |
| EQ | The 10 bands of one channel | Follows the channel of the last EQ frame. A click on a channel pins it. |
| Frames | One row per frame, newest at the bottom | Scrolls with new rows, unless scrolled up. Keeps the last 5000. |

- **Decoded** uses the `set` words the CLI prints, so a line can be replayed with `zerodsp set`.
- Row colours: poll grey, not read orange, malformed red, sequence jump on yellow.
- Polls are hidden by default: ALLControl sends 16 a second to each unit.
- Ctrl-C copies the hex of the selected rows, one frame per line, ready for `zerodsp decode`.
- **Save log** writes every frame in hex, one per line, in the same form.

## How the code is split

```text
simulator/
├── README.md          this page
├── Makefile           run, headless, test; sets PYTHONPATH to both packages
├── pyproject.toml     package zerodsp-sim; needs zerodsp, from protocol/python
├── zerodsp_sim/
│   ├── __main__.py    options; starts the window, or the headless log
│   ├── words.py       Command → set words, as `zerodsp decode` prints them
│   ├── core.py        Unit state, handle(frame) → Outcome, reply(). Pure: no I/O.
│   ├── server.py      TCP listener, one thread per client, events on a queue
│   ├── headless.py    --headless: events as text lines; Enter prints the state
│   └── ui.py          Tkinter window; drains the queue every 50 ms
└── tests/
    ├── support.py     paths, the zerodsp binary, a child's PYTHONPATH
    └── test_*.py      one file per module; test_headless.py runs the CLI against it
```

| Rule | Why |
|:--|:--|
| `core.handle(unit, frame, last_seq)` returns the reply and what to show | Every behaviour above is testable without a socket or a display |
| The network thread sends the reply, then posts an event | A busy window never delays a reply |
| Only the Tk thread touches widgets. It reads a `queue.Queue` with `after(50)`. | Tkinter is not thread-safe |
| One lock around the `Unit` | Clients share it |
| `--headless` runs the same core and server | CI has no display |
| No codec here: every byte goes through `zerodsp` | One codec, in Rust |

## How it is tested

| Part | Test |
|:--|:--|
| `core` | Each row of the frame table, the sequence jump, the reply header through `zerodsp.reply_seq` |
| `words` | Every frame of `protocol/tests/data/frames.hex` reads as `zerodsp decode` prints it. Skipped if `zerodsp` is not built. |
| `server` | Real sockets on port 0: frames in one write, a frame split across writes, two clients |
| End to end | `zerodsp set` and `zerodsp poll` against `--headless`, then the printed state |
| GUI | `gui/core/tests/simulator.rs`: edits and an undo on a live unit, then the printed state |
| `ui` | Opens and closes the window. Skipped without a display. |

## Why Tkinter

| Toolkit | For | Against |
|:--|:--|:--|
| Tkinter, ttk | Standard library. `ttk.Treeview` fits tables and logs. | Plain look. Colours per row, not per cell. Debian and Ubuntu need `apt install python3-tk`. |
| PySide6 (Qt) | Rich tables, colour per cell | 200 MB wheel, LGPL |
| Textual | Runs in a terminal, over SSH | Not a desktop window |
| Dear PyGui | Fast at high event rates | Needs a GPU, non-native look |

The window holds two small tables and a log. A few dozen events a second is well within what Tkinter handles.

## What it does not know about the real unit

| Question | Simulator's guess | Settled by |
|:--|:--|:--|
| What a reply body holds | One captured body, always | Decoding replies |
| Whether a malformed frame gets a reply | No reply | A [unit check](../docs/architecture.md#what-to-check-on-a-unit-before-writing-to-it) |
| The power-on state | The GUI's defaults | Reading a unit, once replies are decoded |
| Whether a second client is accepted | Yes | A unit check, with ALLControl connected |
| Whether a linked pair copies changes | No | A capture with the pair linked |
| How the AD42 and AD442 differ | By name only | Captures of AD442-only controls, such as FIR |

## What to add next

- Fault injection: drop, delay or duplicate replies, refuse a second client.
- Replay captured reply bodies from a `.pcap`.
- Edit the state from the window, to test a client's read-back once replies are decoded.
