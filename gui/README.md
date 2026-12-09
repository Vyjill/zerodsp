# ZeroDSP GUI

For a developer who wants to run, change or extend the new GUI for ADMARK AD42 and AD442 units.
It answers how to run it, what it covers, and what it sends to a unit.

The app holds two mock units, which exist only in the app. It also connects to live units by address: a real unit, or the [simulator](../simulator/README.md). A live unit gets each change that has a known command.

## Run the app

Install what Tauri needs once:

| System | Install |
|:--|:--|
| Debian, Ubuntu | `sudo apt install libwebkit2gtk-4.1-dev build-essential curl wget file libxdo-dev libssl-dev libayatana-appindicator3-dev librsvg2-dev` |
| macOS | Xcode's command line tools: `xcode-select --install`. Tauri uses the system WKWebView. |
| Windows | The MSVC build tools, which Rust needs anyway. Tauri uses WebView2, part of Windows 11. |

`make run` and `make release` also need cargo-about, for the license notices: see [the root README](../README.md#build-and-test).

Start it from this folder, as a debug build:

```sh
make run        # `make` alone lists every target
```

No Node, bundler or `tauri-cli` is needed: Tauri serves `ui/` as is. The web inspector opens with Ctrl+Shift+I.

`make release` builds the optimised binary at `target/release/zerodsp-gui` (`.exe` on Windows), with the web files inside it. It needs the `tauri/custom-protocol` feature: without it, Tauri stays in dev mode.

On macOS, `bash ../tools/package.sh macos-arm64 gui` also wraps the binary into `ZeroDSP.app`, zipped in `../dist/`, with the CLI and the library.

### Preview the GUI in a browser

To work on the look without building Tauri, run `make preview` and open http://localhost:8000.

The preview edits values and undoes them. Presets, paste, reset, links, clamping and connecting need the app.

## Connect to a unit

These frames drive power amplifiers. On a real unit, run [the unit checks](../docs/architecture.md#what-to-check-on-a-unit-before-writing-to-it) first, with amplifiers safe.

```sh
make -C ../simulator headless             # a simulated AD42 on 127.0.0.1:50675
ZERODSP_HOST=127.0.0.1 ZERODSP_UNVERIFIED=1 make run    # the GUI, connected to it
```

| Variable | Does |
|:--|:--|
| `ZERODSP_HOST` | Connects to this unit at start-up |
| `ZERODSP_MODEL` | `AD442` makes it an AD442. AD42 otherwise. |
| `ZERODSP_UNVERIFIED` | `1` also sends frames never seen in a capture. Fine for the simulator; on a real unit, see below. |

Or click **+** next to Units, then type the address: `192.168.1.50`, a name, or `host:port`.

- The unit's settings cannot be read back. A live unit starts from the defaults, and the GUI sends only what changes.
- **Send all**, on the Unit page, sends every control that has a command, so that the unit matches the GUI.
- The Unit page's Connection card shows the link: online or not, frames waiting, answered, unanswered, held back.
- The status bar badge reads LIVE while a live unit is shown.
- A live unit's id is its address as typed: `127.0.0.1` and `localhost` make two units, and two connections.

## What reaches the unit

| Change | Sent |
|:--|:--|
| Gain, delay, mute, polarity, 1/2 links, PEQ bands | Yes, one frame per field that changed |
| The same, on an address never seen in a capture: input EQ, output EQ bands 3 to 9, input mute, gain and delay of inputs 3 and 4 | Only if "Send frames never seen in a capture" is on. Otherwise held back and counted: Send all sends them once it is on. |
| Names, source, HPF, LPF, limiter, compressor, routing, FIR, 3/4 links, unit settings, Identify | No: no command is known. Kept in the GUI, and the status bar says so. |
| Store, rename or clear a preset | No: presets live in the GUI, not on the unit |

- The EQ card marks each held-back band with a yellow dot, and says so under the band table.
- Undo, redo, paste, reset, import and preset recall send what they changed, like any edit.
- Switching on a 1/2 link sends the link, then each field the partner copied.
- Standby is not sent either: a live unit keeps playing. The tab bar says so while standby is on.
- The meters of a live unit do not move: the meter format is not decoded.
- No reply within `REPLY_TIMEOUT`: the frame counts as unanswered, and the next one goes anyway. The unit may or may not have applied it.

## Test it

```sh
make test   # model: clamping, links, undo, presets, import; live units against a fake unit and the simulator;
            # JS: filter curves, parsing, REW tables, every page
make lint   # clippy on the model, syntax check of every JS module
```

- The smoke test runs the whole GUI on a small fake DOM (`ui-tests/fakedom.js`). It catches build and wiring errors, not layout ones.
- `core/tests/simulator.rs` edits a live unit, then reads the simulator's state. Without `python3` or libzerodsp (`make -C ../protocol lib`), it is skipped with a message.

## Where each ALLControl function lives

| ALLControl function | Here |
|:--|:--|
| Input source, gain, mute, delay | Overview strip, Channel page |
| Output gain, mute, polarity, delay | Overview, Channel, Crossover |
| Delay shown in ms, m or ft | Unit menu next to a delay (Channel, Crossover) |
| HPF and LPF | Channel (graph and table), Crossover |
| 10-band PEQ, Q or BW display | Channel (graph and table) |
| Limiter | Channel, Advanced tab |
| Four-band compressor, BLC | Channel, Advanced tab, inline rather than a popup |
| Routing gain and mute | Routing matrix, Channel "Mix" card on the Advanced tab |
| FIR on AD442 outputs: on, coefficients, CALC, APPLY | Channel, Advanced tab |
| Pair links | Overview, Channel |
| Presets: store, recall, rename, clear, power-on | Presets |
| Unit name, standby, auto standby, AES failover | Unit |
| Network, PIN and access | Unit, applied as a set |
| Identify | Top bar, Unit |
| Level and gain-reduction meters | Overview, Channel |

Left out: the "generic RMS compressor" (hold, makeup gain). Only the ALLControl manual describes it; the ADMARK screenshots do not show it.

## Where the Info view's content comes from

The info button, right of the top bar, replaces the window with Quickstart, Manual and Licenses. Back or Esc returns.

- Quickstart and Manual are for the person at the unit. Their text is in `ui/js/guide.js`, as blocks of plain text.
- They name the pages' buttons and say what reaches a unit. Change them with the pages, and with "What reaches the unit" above.
- The Manual's shortcut table and the `?` dialog share `SHORTCUTS`, in the same file.

The Licenses tab:

- `make licenses` writes `ui/licenses.html` with cargo-about, from `Cargo.lock`, `about.hbs` and `../about.toml`. `make run` and `make release` run it first.
- Tauri embeds `ui/` at compile time, so the notices are inside the binary. The file is gitignored.
- `src-tauri/build.rs` stops a release build without the file. A debug build without it shows a message in the tab.
- `about.hbs` escapes every text. This is why `info.js` may insert the file as HTML.

## What makes it quicker to use

- **One screen for the system.** Overview shows all 8 channels with meter, fader, mute, link and EQ thumbnail. Crossover shows every output's filters on one graph.
- **Direct EQ.** Drag a point for frequency and gain; scroll on it for Q.
- **Every number works the same way.** Drag, scroll, arrow keys, or click and type ("-6", "1.2k", "2.5 m"). Double-click restores the default. Shift is 10× finer, Ctrl 10× coarser.
- **Undo and redo everything.** A drag counts as one step.
- **Channel clipboard.** Copy a channel and paste it onto another, or reset one block (PEQ, HPF…). Name, mute, source and routing stay.
- **REW filters.** The EQ card's "REW…" menu pastes a filter table copied from REW into the PEQ, or loads and saves one as a `.txt` file. See "How REW filters map to the PEQ".
- **Fewer dialogs.** Undo replaces confirmations. Confirmations remain for clearing a preset and for overwriting a program that no preset holds.
- **Keyboard.** Alt+1…6 pages, `[` `]` channels, `M` mute, Ctrl+C/V channels. Press `?` for the list.
- The app remembers the page, channel, channel tab and display units between runs. Nothing else: programs, presets and live units are lost when it closes.

## How REW filters map to the PEQ

Paste, load and save use REW's filter table: the equaliser name, a header row, one tab-separated row per filter. The code is `ui/js/rew.js`.

| REW type | PEQ band |
|:--|:--|
| PK, Modal | Bell |
| LSC, HSC | Low Shelf, High Shelf |
| NO, AP, BP | Notch, AllPass, Band Pass |
| HP, LP (Q 0.71), HPQ, LPQ | High Pass, Low Pass |

- REW filter n goes to band n. Bands left over return to their defaults, so they are flat.
- The whole PEQ is one write: one undo step, and the linked channel follows.
- Values are rounded to the PEQ resolution: 59.5 Hz becomes 60 Hz, Q 2.786 becomes 2.8. Values out of range are clamped, and the status bar names them.
- Refused, nothing changes: more than 10 filters, any other type (LS, HS…), a compound filter that is set.
- Saving writes PK, LSC, HSC, NO, AP, BP, HPQ or LPQ, with each band's Q. A saved file loads back as the same filters.

## How an edit travels

```text
widget → ctx.set(pointer, value) → queue → invoke("apply", {id, op}) → Session::apply → View → widgets
                                         live unit: wire::changes → link thread → zerodsp-link → TCP 50675
```

An edit is one JSON op:

```json
{"op": "set", "pointer": "/program/outputs/2/peq/0/gain_db", "value": -3}
```

`Session::apply` then:

1. writes the value; only `/program/…` and `/settings/…` are writable;
2. mirrors it to the linked channel, except name, mute, source and routing;
3. clamps it to the catalog range and checks option lists;
4. records an undo step. Edits of the same field within 1 s merge;
5. on a live unit, queues the controls that changed, as `wire::changes` lists them.

The front end sends one op at a time. A newer edit of the same field replaces a queued one, so fast drags never pile up.

The link thread (`core/src/link.rs`) does the same for frames:

- It sends one command at a time and waits for its reply. A newer command for the same control replaces a queued one.
- It encodes each command when it sends it, so the sequence byte is always the next one.
- While idle, it polls every `POLL_EVERY`, as ALLControl does. After `SILENT_POLLS` unanswered polls, the unit shows offline.
- After a failure, it reconnects every `RETRY_EVERY`, until the unit is disconnected.

## What is not verified on a unit

- Ranges marked `verified: false` in `core/src/catalog.rs`. Their tooltips in the GUI say so.
- Option lists: HPF/LPF kinds beyond the two seen, compressor band filters, input sources per model, network modes, access levels, FIR lengths.
- Number of preset slots (20 here).
- Route mute: a separate flag here. On the unit it may be route gain at −∞.
- BLC, CALC and APPLY: their effect on the unit is unknown. CALC and APPLY only show a message.
- EQ curves: textbook RBJ, Butterworth, Linkwitz-Riley and Bessel shapes, not measured ones.

## Where things are

| Path | Holds |
|:--|:--|
| `core/` | `zerodsp-core`: model, catalog of ranges, session with undo and presets, meter simulation. No Tauri. |
| `core/src/wire.rs` | Which model fields a frame can set, as protocol commands |
| `core/src/link.rs` | One thread per live unit: command queue, polls, reconnects, over `zerodsp-link` |
| `core/tests/simulator.rs` | A live unit against the Python simulator |
| `src-tauri/` | `zerodsp-gui`: Tauri shell, one command per session method |
| `ui/js/app.js` | Window chrome, edit queue, shortcuts, meter and link polling, the connect dialog |
| `ui/js/pages/` | One module per page |
| `ui/js/info.js` | Info view: its tabs, and the Licenses tab |
| `ui/js/guide.js` | Quickstart and Manual text, and the shortcut list |
| `ui/js/widgets.js` | Bound controls: number field, fader, meter, toggle, drop-down |
| `ui/js/eq.js`, `graph.js` | Filter responses and the canvas graph |
| `ui/js/rew.js` | REW filter tables to and from the PEQ |
| `ui/mock/session.json` | Data for the browser preview; generated by `make mock` |
| `ui-tests/` | Node tests |

## Why plain HTML and JavaScript

The front end runs without any JavaScript toolchain. Leptos or Dioxus would make it Rust too. They need a WebAssembly build (`trunk`) and more code per widget.

## Gotchas

- `src-tauri` builds but has no tests. Only `core` and the JavaScript are tested.
- `save_text_file` and `read_text_file` accept any path from the page. This is safe only while the page loads local files, never remote content.
- REW mapping: only PK rows come from a real REW table. The other type codes, and whether REW reads a saved file back, are not checked.
- `make preview` regenerates `ui/mock/session.json` when `core/` changes.
- Without `ui/licenses.html`, cargo rebuilds `src-tauri` on every build: `build.rs` watches the missing file.
- cargo-about reads the crates of every platform in `about.toml`, so its first run downloads them.
