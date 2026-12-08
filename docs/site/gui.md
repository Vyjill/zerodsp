# GUI

For a developer who runs, changes or extends the new desktop GUI. It answers how to run it, what it covers, and where the protocol will plug in.

The app is a mock. No packet leaves the PC: units, presets and meters are simulated in Rust.

## Run the app

Install the Tauri system libraries once, on Debian or Ubuntu:

```sh
sudo apt install libwebkit2gtk-4.1-dev build-essential curl wget file libxdo-dev \
  libssl-dev libayatana-appindicator3-dev librsvg2-dev
```

```sh
make -C gui run       # debug build; Ctrl+Shift+I opens the web inspector
make -C gui release   # target/release/admark-gui, web files inside
make -C gui preview   # look only, in a browser at http://localhost:8000
make -C gui test      # model, filter curves, REW tables, every page
```

- No Node, bundler or `tauri-cli` is needed to run it. Tauri serves `ui/` as is.
- The browser preview edits and undoes values. Presets, paste, reset, links and clamping need the app.

## What it covers

| ALLControl function | Page here |
|:--|:--|
| Input source, gain, mute, delay | Overview, Channel |
| Output gain, mute, polarity, delay | Overview, Channel, Crossover |
| HPF, LPF | Channel, Crossover |
| 10-band PEQ | Channel |
| Limiter, four-band compressor (BLC) | Channel |
| Routing gain and mute | Routing matrix, Channel |
| FIR on AD442 outputs | Channel |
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
```

```json
{"op": "set", "pointer": "/program/outputs/2/peq/0/gain_db", "value": -3}
```

`Session::apply` then:

1. writes the value; only `/program/…` and `/settings/…` are writable;
2. mirrors it to the linked channel, except name, mute, source and routing;
3. clamps it to the catalog range and checks option lists;
4. records an undo step. Edits of the same field within 1 s merge.

## Where the protocol plugs in

- **`Session` is the seam.** A real session sends each changed field as a frame. The GUI does not change.
- **Field → parameter ID.** Map JSON pointers to the [known command IDs](protocol/addressing.md#which-command-ids-are-known).
- **Meters.** The unit answers the 16/s poll. Its meter format is not decoded yet.
- **No IDs known yet** for presets, unit settings, compressor, limiter and FIR.

## What is not verified on a unit

- Ranges marked `verified: false` in `gui/core/src/catalog.rs`. Their tooltips say so.
- Option lists beyond those seen: HPF/LPF kinds, compressor filters, input sources, network modes, FIR lengths.
- The number of preset slots, 20 here.
- Route mute, BLC, CALC and APPLY.
- EQ curves: textbook shapes, not measured ones.

## Gotchas

- `src-tauri` builds but has no tests. Only `core` and the JavaScript are tested.
- `save_text_file` and `read_text_file` accept any path from the page. This is safe only while the page loads local files.
- The front end is plain HTML and JavaScript, with no toolchain. Leptos or Dioxus would need a WebAssembly build.

Source: {repo}`gui/README.md`.
