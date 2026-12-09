# zerodsp-conformance

For an operator who records what ALLControl sends, one action at a time, and for a developer who reads or extends the results. It answers how to run a session, what the default plan covers, and what a run writes.

The window asks for one ALLControl action at a time. Meanwhile it captures the network card, reads each frame with libzerodsp, and shows what it means, or that it is not understood. Each action ends with Done, an optional message and an optional screenshot. An action that expects commands passes or fails. ALLControl is the reference, libzerodsp is under test: pass means libzerodsp read the commands ALLControl sent, in order.

![The window during a replay: the plan, the action, its check, and its frames.](../../docs/figures/conformance_window.png)

## Install it on the capture PC

On Windows, beside ALLControl:

1. Install [Npcap](https://npcap.com/), in WinPcap-compatible mode, and [uv](https://docs.astral.sh/uv/).
2. Build libzerodsp at the repository root. It needs Rust.
3. Start the tool. uv installs Python, Scapy, Pillow and the repository's packages on first run.

```powershell
cargo build --release -p zerodsp-protocol    # target\release\zerodsp.dll
cd research\conformance
uv run zerodsp-conformance
```

- Releases ship no libzerodsp. Without Rust on the capture PC, build `zerodsp.dll` on another Windows machine and set `ZERODSP_LIB` to its path.
- On Linux, `make run`. Capturing needs root or `cap_net_raw`.
- To try the window without a unit: `uv run zerodsp-conformance --replay ..\captures\<file>.pcap`.

## Run a session

1. Pick the wired card in the window, then click Capture. Link-local cards (169.254.x.x) come first. `--iface Ethernet` skips this step.
2. Read the action. Click Start, do it in ALLControl, click Done. Ctrl+Enter does Start, then Done.
3. Type a message, or attach a screenshot, whenever it helps:
   - **Grab screen** hides the window and grabs every screen.
   - **Paste** takes the image on the clipboard, after Win+Shift+S for example.
   - **File...** copies an image file.
4. Skip what does not apply. Close the window at any time. `--resume runs\<folder>\run.json` goes on where it stopped.

| Status | Meaning |
|:--|:--|
| pass | Every expected command was captured, in order |
| fail | An expected command is missing. The check says the last value seen for that control. |
| done | Done, on an action that only records what happens |
| skipped | The operator skipped it |

- A `?` count after the status is the number of frames of that action not understood.
- The operator rules of the [research page](../../docs/site/research/index.md#follow-the-operator-rules) still hold. The plan loads and saves presets, and types the administrator password, once each: never in a sweep.
- A caution line, in orange, comes with each risky action. The first action asks for amplifiers off.

## What the default plan covers

163 actions, about two hours. `--write-plan plan.json` writes it, to edit; `--plan plan.json` runs the edited one. Expectations use the CLI's words: see `zerodsp help set`.

- 91 actions check controls libzerodsp reads: they pass or fail.
- The others record controls it does not read yet. Their frames show as not understood: that is the evidence sought.
- A recording action changes one field to two known values, then back. The operator writes the previous value in the message: three points to model the encoding.
- A second channel, band or input gives the selector bytes.
- The plan never touches network settings, the PIN, passwords or firmware.

| Group | Actions | What it settles |
|:--|:--|:--|
| Setup | Safety, unit under test, 2 minutes idle | The baseline; the periodic `ea` message |
| Discovery | Start ALLControl, search again, switch units, unplug the cable | How ALLControl finds units, and what it reads on connection |
| Access | Wrong password, administrator login, log out and in | Whether the unit checks passwords, and how they travel |
| Files | Save to a file, change, load it back | Whether saving reads the unit, what loading sends |
| Presets | List, save, recall, switch, overwrite | The preset frames, never captured yet |
| In 1 to Out 4 | Gain, mute, delay, polarity, the 5 fields of EQ band 1 | Every control libzerodsp reads, on every channel. Inputs 3–4, input mute and input EQ are new. |
| EQ bands | Bands 2–10 of Out 1; every filter type | The band selectors of bands 3–9 |
| Links | Pairs 1/2 and 3/4, a linked gain, a linked delay | The link frames; the 29-byte delay |
| HPF and LPF | Enable, frequency, type of Out 1; HPF of Out 2 and In 1; HPF from the X-over view | The crossover frames; whether type and slope are one field |
| Limiter | Threshold, release, attack of Out 1; threshold of Out 2 and In 1 | The limiter frames; whether ATT is editable |
| Compressor | Every field of Out 1 band 1; band 2; Out 2; In 1; the BLC label | The 4-band compressor frames; whether inputs have one |
| Routing | Out 1 mixer: In 1 level, In 2 to Mute; Out 2 mixer | The matrix frames; whether Mute is a level or a switch |
| Channel settings | In 1 source, channel names, delay unit, Q/BW display | Which of them the unit stores |
| FIR | Open, switch, apply unchanged on Out 1. AD442 only. | The FIR frames, coefficients included |
| Unit | Every menu, unit name, standby, auto-standby, power-on preset, failover | The device settings frames; what the plan misses |
| Meters | A tone into In 1; a tone above the limiter. Optional. | Which poll reply bytes carry levels and gain reduction |
| Open questions | Delay 100 ms, EQ gain to 0 dB, value ranges | Items of [What is still unknown](../../docs/wire-format.md#what-is-still-unknown) |
| End | Load the file saved first; log out; close ALLControl | Puts the unit back as it was; how ALLControl leaves |

## How frames are read

| Kind | What it is |
|:--|:--|
| command | A request libzerodsp reads, shown in the CLI's words: `out1.eq3 freq=1200` |
| poll, poll reply | The 16-a-second poll of each unit, and its reply. Counted, not listed. |
| reply | The reply to any other request, with its delay |
| not understood | A request libzerodsp cannot read, a reply without its request, or bytes outside any frame |
| announcement | A unit's UDP broadcast with its MAC. Counted, not listed. |
| connection | A TCP connection to port 50675 opening or closing |
| other traffic | Anything else: ARP, DHCP, UDP broadcasts. Discovery shows here. |

- Only libzerodsp decodes. The tool adds no codec, so a frame it reads is one the CLI and the GUI would send.
- "Address never captured before" marks a command libzerodsp reads by its predicted selectors. Such a frame is new evidence.
- A frame not understood says what the research knows of it. For a longer form of a known ID, it reads the leading fields as a guess: "the leading fields read as out1 delay=1".
- An announcement is the UDP broadcast each unit sends once a second: see [Network](../../docs/wire-format.md#network). Only its MAC is read.

## What a run writes

Each run is a folder `runs/<date>_<time>/`. Git ignores `runs/`.

| File | Holds |
|:--|:--|
| `run.json` | Each action: status, start and end times, message, screenshot, check, counts, frames. The frames not understood, grouped by shape. The frames between actions. |
| `capture.pcap` | Every packet of the card, whole |
| `screenshots/` | One image per action, named after its id |

```json
{"id": "in1.gain", "group": "In 1", "title": "In 1 gain: -6 dB, then 0 dB",
 "expect": ["in1 gain=-6", "in1 gain=0"], "status": "pass",
 "started": "2026-12-09T10:31:02.120+01:00", "finished": "2026-12-09T10:31:09.874+01:00",
 "message": "", "check": ["ok       in1 gain=-6", "ok       in1 gain=0"],
 "counts": {"poll": 122, "poll reply": 122, "command": 2, "reply": 2},
 "frames": [{"t": 1796808662.5, "kind": "command", "unit": "169.254.107.75",
             "text": "in1 gain=-6", "hex": "00 0c 44 4a ed 25 62 d7 7b 2a 9f 0f fd 00 ff 1c 36"}]}
```

- The run is saved after each Start, Done and Skip, and every 5 s while frames arrive.
- A run folder is private, like a `.session.json`: it holds the PC's address, perhaps the password, and screenshots of the desktop.
- Frame times `t` are capture times. In a replay, they are the pcap's.

## Test it

```sh
make test        # decoder, plan, run; window tests need a display, capture tests Scapy (uv sync)
```

- The decoder tests read every frame of `protocol/tests/data/frames.hex`: each is a command, or not understood with an explanation.
- The window test feeds packets as a capture would, then checks Start, Done and the check.

## Where things are

| Path | Holds |
|:--|:--|
| `zerodsp_conformance/decode.py` | Packets to frames: TCP reassembly, request and reply pairing, what the research knows. No I/O. |
| `zerodsp_conformance/plan.py` | Actions, the default plan, expectations in the CLI's words, the check |
| `zerodsp_conformance/run.py` | Results per action, `run.json`, resume |
| `zerodsp_conformance/capture.py` | Live capture and replay. The only module that imports Scapy. |
| `zerodsp_conformance/ui.py` | The Tkinter window |
| `tests/` | unittest, no unit needed |

## Gotchas

- A frame goes to the action running when it arrives. Between Done and the next Start, touch nothing in ALLControl, or its frames land in "between actions".
- Pass means ALLControl sent the commands. Replies are not decoded, so it does not prove the unit applied them.
- EQ gain to 0 dB sent a 24-byte frame in earlier captures. libzerodsp does not read it, so that action fails. This is a finding, not a bug.
- Some actions say "then type its previous value back": the default EQ values are not known.
- Grab screen needs Pillow and a screen it may read. WSLg refuses; use File... there.
- The units' DHCP requests and other programs' multicast show as other traffic. Untick "Show other traffic" to hide them.
