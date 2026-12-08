# ADMARK mock GUI

For a developer who wants to run, change or extend the new GUI for ADMARK AD42 and AD442 units.
It answers how to run it, what it covers, and where the protocol will plug in.

The app is GUI only. No packet leaves the PC: units, presets and meters are simulated in Rust.

## Run the app

Install the Tauri system libraries once (Debian, Ubuntu):

```sh
sudo apt install libwebkit2gtk-4.1-dev build-essential curl wget file libxdo-dev \
  libssl-dev libayatana-appindicator3-dev librsvg2-dev
```

Start it from this folder, as a debug build:

```sh
make run        # `make` alone lists every target
```

No Node, bundler or `tauri-cli` is needed: Tauri serves `ui/` as is. The web inspector opens with Ctrl+Shift+I.

`make release` builds the optimised binary `target/release/admark-gui`, with the web files inside it. It needs the `tauri/custom-protocol` feature: without it, Tauri stays in dev mode.

### Preview the GUI in a browser

To work on the look without building Tauri, run `make preview` and open http://localhost:8000.

The preview edits values and undoes them. Presets, paste, reset, links and clamping need the app.

## Test it

```sh
make test   # model: clamping, links, undo, presets, import; JS: filter curves, parsing, REW tables, every page
make lint   # clippy on the model, syntax check of every JS module
```

The smoke test runs the whole GUI on a small fake DOM (`ui-tests/fakedom.js`). It catches build and wiring errors, not layout ones.

## Where each ALLControl function lives

| ALLControl function | Here |
|:--|:--|
| Input source, gain, mute, delay | Overview strip, Channel page |
| Output gain, mute, polarity, delay | Overview, Channel, Crossover |
| Delay shown in ms, m or ft | Unit menu next to a delay (Channel, Crossover) |
| HPF and LPF | Channel (graph and table), Crossover |
| 10-band PEQ, Q or BW display | Channel (graph and table) |
| Limiter | Channel |
| Four-band compressor, BLC | Channel, inline rather than a popup |
| Routing gain and mute | Routing matrix, Channel "Mix" card |
| FIR on AD442 outputs: on, coefficients, CALC, APPLY | Channel |
| Pair links | Overview, Channel |
| Presets: store, recall, rename, clear, power-on | Presets |
| Unit name, standby, auto standby, AES failover | Unit |
| Network, PIN and access | Unit, applied as a set |
| Identify | Top bar, Unit |
| Level and gain-reduction meters | Overview, Channel |

Left out: the "generic RMS compressor" (hold, makeup gain). Only the ALLControl manual describes it; the ADMARK screenshots do not show it.

## What makes it quicker to use

- **One screen for the system.** Overview shows all 8 channels with meter, fader, mute, link and EQ thumbnail. Crossover shows every output's filters on one graph.
- **Direct EQ.** Drag a point for frequency and gain; scroll on it for Q.
- **Every number works the same way.** Drag, scroll, arrow keys, or click and type ("-6", "1.2k", "2.5 m"). Double-click restores the default. Shift is 10× finer, Ctrl 10× coarser.
- **Undo and redo everything.** A drag counts as one step.
- **Channel clipboard.** Copy a channel and paste it onto another, or reset one block (PEQ, HPF…). Name, mute, source and routing stay.
- **REW filters.** The EQ card's "REW…" menu pastes a filter table copied from REW into the PEQ, or loads and saves one as a `.txt` file. See "How REW filters map to the PEQ".
- **Fewer dialogs.** Undo replaces confirmations. Confirmations remain for clearing a preset and for overwriting a program that no preset holds.
- **Keyboard.** Alt+1…6 pages, `[` `]` channels, `M` mute, Ctrl+C/V channels. Press `?` for the list.
- The app remembers the page, channel and display units between runs.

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
```

An edit is one JSON op:

```json
{"op": "set", "pointer": "/program/outputs/2/peq/0/gain_db", "value": -3}
```

`Session::apply` then:

1. writes the value; only `/program/…` and `/settings/…` are writable;
2. mirrors it to the linked channel, except name, mute, source and routing;
3. clamps it to the catalog range and checks option lists;
4. records an undo step. Edits of the same field within 1 s merge.

The front end sends one op at a time. A newer edit of the same field replaces a queued one, so fast drags never pile up.

## Where the protocol plugs in

- **`Session` is the seam.** A real session sends each changed field as a frame (`docs/wire-format.md`, "How a PC → DSP message is built") and sets `Info.synced`. The GUI does not change.
- **Field → parameter ID.** Map JSON pointers to the IDs in `docs/wire-format.md`, "Which command IDs are known".
- **Meters.** The unit answers the 16/s poll. Its meter format is not decoded yet.
- **No IDs known yet** for presets, unit settings, compressor, limiter and FIR.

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
| `core/` | `admark-core`: model, catalog of ranges, session with undo and presets, meter simulation. No Tauri. |
| `src-tauri/` | `admark-gui`: Tauri shell, one command per session method |
| `ui/js/app.js` | Window chrome, edit queue, shortcuts, meter polling |
| `ui/js/pages/` | One module per page |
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
