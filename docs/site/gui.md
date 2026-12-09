# GUI

For a developer who runs, changes or extends the new desktop GUI. It answers how to run it, what it covers, and what it sends to a unit.

The app holds two mock units, which exist only in the app. It also connects to live units by address: a real unit, or the [simulator](simulator.md). A live unit gets each change that has a known command.

## Run the app

Install what Tauri needs once:

| System | Install |
|:--|:--|
| Debian, Ubuntu | `sudo apt install libwebkit2gtk-4.1-dev build-essential curl wget file libxdo-dev libssl-dev libayatana-appindicator3-dev librsvg2-dev` |
| macOS | Xcode's command line tools: `xcode-select --install` |
| Windows | The MSVC build tools, which Rust needs anyway |

```sh
make -C gui run       # debug build; Ctrl+Shift+I opens the web inspector
make -C gui release   # target/release/zerodsp-gui, web files inside
make -C gui preview   # look only, in a browser at http://localhost:8000
make -C gui test      # model, live units against a fake unit and the simulator, filter curves, REW tables, every page
```

- No Node, bundler or `tauri-cli` is needed to run it. Tauri serves `ui/` as is.
- `run` and `release` need cargo-about. It writes the notices of the Licenses tab: see {repo}`gui/README.md`.
- The info button, right of the top bar, opens Quickstart, Manual and Licenses in place of the window. Back or Esc returns.
- Quickstart and Manual are for the person at the unit. Their text is in {repo}`gui/ui/js/guide.js`.
- Programs, presets and live units are lost when the app closes. Only the page, channel and display units are kept.
- Releases hold the GUI for Linux, Windows and macOS on Apple silicon, as `ZeroDSP.app`: see {repo}`README.md`.
- The browser preview edits and undoes values. Presets, paste, reset, links, clamping and connecting need the app.

## Connect to a unit

:::{warning}
These frames drive power amplifiers. On a real unit, run [the unit checks](start/architecture.md#what-to-check-on-a-unit-before-writing-to-it) first, with amplifiers safe.
:::

```sh
make -C simulator headless                # a simulated AD42 on 127.0.0.1:50675
ZERODSP_HOST=127.0.0.1 ZERODSP_UNVERIFIED=1 make -C gui run   # the GUI, connected to it
```

`ZERODSP_MODEL=AD442` makes it an AD442. `ZERODSP_UNVERIFIED=1` also sends frames never seen in a capture: fine for the simulator, a risk on a real unit.

Or click **+** next to Units, then type the address: `192.168.1.50`, a name, or `host:port`.

- The unit's settings cannot be read back. A live unit starts from the defaults, and the GUI sends only what changes.
- **Send all**, on the Unit page, makes the unit match the GUI.
- The Unit page's Connection card shows the link: online or not, frames waiting, answered, unanswered, held back.

## What reaches the unit

| Change | Sent |
|:--|:--|
| Gain, delay, mute, polarity, 1/2 links, PEQ bands | Yes, one frame per field that changed |
| The same, on an address never seen in a capture: input EQ, output EQ bands 3 to 9, input mute, gain and delay of inputs 3 and 4 | Only if "Send frames never seen in a capture" is on. The EQ card marks held-back bands with a yellow dot. |
| Names, source, HPF, LPF, limiter, compressor, routing, FIR, 3/4 links, unit settings, Identify | No: no command is known |
| Store, rename or clear a preset | No: presets live in the GUI |

- Undo, redo, paste, reset, import and preset recall send what they changed, like any edit.
- Standby is not sent: a live unit keeps playing.
- The meters of a live unit do not move: the meter format is not decoded.

## What it covers

| ALLControl function | Page here |
|:--|:--|
| Input source, gain, mute, delay | Overview, Channel |
| Output gain, mute, polarity, delay | Overview, Channel, Crossover |
| HPF, LPF | Channel, Crossover |
| 10-band PEQ | Channel |
| Limiter, four-band compressor (BLC) | Channel, Advanced tab |
| Routing gain and mute | Routing matrix, Channel, Advanced tab |
| FIR on AD442 outputs | Channel, Advanced tab |
| Pair links | Overview, Channel |
| Presets: store, recall, rename, clear, power-on | Presets |
| Unit name, standby, failover, network, PIN | Unit |
| Level and gain-reduction meters | Overview, Channel |

Left out: the "generic RMS compressor". Only the ALLControl manual describes it, not the ADMARK screens.

## What makes it quicker than ALLControl

- **One screen for the system.** Overview shows all 8 channels. Crossover shows every output's filters on one graph.
- **Direct EQ.** Drag a point for frequency and gain. Scroll on it for Q.
- **Every number works the same way.** Drag, scroll, arrow keys, or type "-6", "1.2k", "2.5 m". Double-click restores the default.
- **Undo and redo everything.** A drag counts as one step. Undo replaces most confirmations.
- **Channel clipboard.** Copy a channel onto another, or reset one block.
- **REW filters.** Paste or load a REW filter table into the PEQ, or save one.
- **Keyboard.** Alt+1…6 pages, `[` `]` channels, `M` mute. `?` lists them all.

## How REW filters map to the PEQ

| REW type | PEQ band |
|:--|:--|
| PK, Modal | Bell |
| LSC, HSC | Low Shelf, High Shelf |
| NO, AP, BP | Notch, AllPass, Band Pass |
| HP, LP, HPQ, LPQ | High Pass, Low Pass |

- REW filter n goes to band n. Bands left over return to flat defaults.
- Values are rounded to the PEQ resolution and clamped to range. The status bar names clamped values.
- Refused, nothing changes: more than 10 filters, or any other type.

## How an edit travels

```text
widget → ctx.set(pointer, value) → queue → invoke("apply", {id, op}) → Session::apply → View → widgets
                                         live unit: wire::changes → link thread → zerodsp-link → TCP 50675
```

```json
{"op": "set", "pointer": "/program/outputs/2/peq/0/gain_db", "value": -3}
```

`Session::apply` then:

1. writes the value; only `/program/…` and `/settings/…` are writable;
2. mirrors it to the linked channel, except name, mute, source and routing;
3. clamps it to the catalog range and checks option lists;
4. records an undo step. Edits of the same field within 1 s merge;
5. on a live unit, queues the controls that changed.

The link thread sends one command at a time and waits for its reply. A newer command for the same control replaces a queued one. While idle, it polls the unit, as ALLControl does. After a failure, it reconnects.

## What is not verified on a unit

- Ranges marked `verified: false` in `gui/core/src/catalog.rs`. Their tooltips say so.
- Option lists beyond those seen: HPF/LPF kinds, compressor filters, input sources, network modes, FIR lengths.
- The number of preset slots, 20 here.
- Route mute, BLC, CALC and APPLY.
- EQ curves: textbook shapes, not measured ones.

## Gotchas

- `src-tauri` builds but has no tests. Only `core` and the JavaScript are tested.
- A live unit's id is its address as typed: `127.0.0.1` and `localhost` make two units, and two connections.
- `save_text_file` and `read_text_file` accept any path from the page. This is safe only while the page loads local files.
- The front end is plain HTML and JavaScript, with no toolchain. Leptos or Dioxus would need a WebAssembly build.

Source: {repo}`gui/README.md`.
