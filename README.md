# ZeroDSP

**Open Source ADMARK AD42/AD442 control**

> [!CAUTION]
> **Unfinished: not usable in this state.** The protocol is only partly decoded. No tool here has sent a frame to a real unit yet.
>
> These tools are meant to drive power amplifiers. Before sending anything to a unit, run the checks in [docs/architecture.md](docs/architecture.md#what-to-check-on-a-unit-before-writing-to-it), with amplifiers safe.

> [!WARNING]
> **Vibe-coded.** Apart from the architecture, everything was written by AI: code, scripts, tests and docs.

This is an independent project. It is not affiliated with or endorsed by ADMARK or AllDSP. Their names and ALLControl belong to their owners.

For anyone opening this folder for the first time. It says what the project is, where things are, and how to build it.

The project decodes how the OEM GUI (ALLControl) talks to ADMARK AD42 and AD442 DSP amplifiers over TCP port 50675. It then builds open tools on top: a frame library, a command-line tool and a desktop GUI.

![The desktop GUI's Channel page: 10-band PEQ on a graph and a table](docs/figures/gui_channel_eq.png)

*The desktop GUI, Channel page. Units are simulated. See [gui/README.md](gui/README.md).*

**Documentation: <https://vyjill.github.io/zerodsp/>.** It summarizes the protocol, the tools and the research.

## Where things are

| Folder | Holds | Status |
|:--|:--|:--|
| [`docs/`](docs/README.md) | Protocol reference, architecture, library contract, original notes, the documentation site | Start here |
| `research/` | Capture scripts, the [conformance tool](research/conformance/README.md), captures, analysis reports: the evidence behind `docs/` | Ongoing: more controls to capture |
| [`protocol/`](protocol/README.md) | Frame library `zerodsp-protocol`: Rust API and C ABI | Tested against captures only |
| [`link/`](link/README.md) | TCP link `zerodsp-link`: sends a frame, waits for its reply. Shared by the CLI and the GUI. | Tested against a fake unit and the simulator only |
| [`cli/`](cli/README.md) | Command-line tool `zerodsp` | Tested against a fake unit and the simulator only |
| [`gui/`](gui/README.md) | Desktop GUI: mock units, and live units by address | Tested against a fake unit and the simulator only |
| [`simulator/`](simulator/README.md) | Simulated unit on TCP, with a Tkinter window: frames, state, replies | Tested against the CLI and the GUI |

How to run a capture and what each run writes: [docs/wire-format.md](docs/wire-format.md#how-to-run-a-capture-experiment).

## Build and test

```sh
make          # list the targets
make test     # tests of protocol, link, cli, gui, simulator and the conformance tool
make build    # libzerodsp, zerodsp and the GUI, release
make docs     # docs/wire-format.pdf
make site     # documentation site, docs/site/_build/html
make sim      # simulator window on 127.0.0.1:50675, for the CLI and the GUI
```

- Needs Rust 1.85 or later, a C compiler, Node for the GUI tests, and Python 3.10+ for the simulator. Its window also needs Tkinter.
- The GUI needs the WebKitGTK libraries: see [gui/README.md](gui/README.md).
- Building the GUI, and checking the CLI's license notices, needs cargo-about: `cargo install cargo-about --version 0.9.3 --features cli --locked`.
- The site needs Python 3.13 or later. `make site` installs Sphinx into `.venv`.

## How CI and releases work

| Workflow | Runs on | Does |
|:--|:--|:--|
| `ci.yml` | Push to `main`, pull request | `make lint` and `make test`; clippy on the GUI shell; tests on macOS and Windows; a build with the minimum Rust; Python syntax; public IPs |
| `docs.yml` | Change under `docs/`, outside `docs/site/` | Builds `wire-format.pdf`, kept as a run artifact |
| `pages.yml` | Change under `docs/` | Builds the documentation site. On `main`, publishes it to GitHub Pages. |
| `release.yml` | Tag `v*`, or by hand | Runs CI, builds the files below, attaches them to a GitHub release. Run by hand, it only builds them. |

To release, set the same `version` in `protocol/Cargo.toml`, `link/Cargo.toml`, `cli/Cargo.toml`, `gui/Cargo.toml`, `protocol/python/pyproject.toml` and `simulator/pyproject.toml`, then push the matching tag:

```sh
git tag v0.2.0 && git push origin v0.2.0
```

What a release holds, for `v0.2.0`:

| File | Holds | Platforms |
|:--|:--|:--|
| `ZeroDSP-v0.2.0_<platform>[.exe]` | Desktop GUI, one executable | `linux-amd64`, `win-amd64` |
| `ZeroDSP-v0.2.0_macos-arm64.zip` | Desktop GUI, `ZeroDSP.app` | `macos-arm64`: Apple silicon only |
| `ZeroDSP-cli-v0.2.0_<platform>[.exe]` | Command-line tool `zerodsp`, one executable | `linux-amd64`, `win-amd64`, `macos-arm64` |
| `ZeroDSP-lib-v0.2.0_<platform>.tar.gz` | libzerodsp and `zerodsp.h`; `zerodsp.pc` on Linux; `.zip` on Windows | `linux-amd64`, `win-amd64`, `macos-arm64` |
| `ZeroDSP-wire-format-v0.2.0.pdf` | Protocol reference | All |
| `SHA256SUMS` | Checksums of the files above | All |

- Linux binaries need glibc 2.35 or later: Ubuntu 22.04, Debian 12 or newer. Run `chmod +x` after the download.
- The Linux GUI needs WebKitGTK 4.1: `sudo apt install libwebkit2gtk-4.1-0`.
- The Windows GUI needs WebView2. Windows 11 has it; Windows Update installs it on Windows 10.
- The macOS app is signed ad hoc, not notarized, so macOS blocks it at first launch. Open it once from System Settings, Privacy & Security, "Open Anyway". Or run `xattr -dr com.apple.quarantine ZeroDSP.app`.
- On macOS 15 and later, the app asks for local network access at first connection. Without it, no unit is reachable.
- `bash tools/package.sh linux-amd64 gui` builds the Linux files into `dist/` locally.
- In the GUI, the Info button opens a Quickstart and a Manual for the person at the unit.

## Before publishing

```sh
make check-sensitive   # lists the sensitive data left; fails if there is any
make hide-sensitive    # replaces it in place with dummies, then checks
make hooks             # runs check-sensitive before each commit, once per clone
```

- `.env` lists your real values: the MACs of your PC and LAN, the PC's hostname, the project folder in its paths. It is never committed.
- `.env.example` holds a dummy for each, matched by name. To start on another machine, copy it to `.env`.
- Public IPv4 addresses become documentation addresses (RFC 5737).
- Both skip what git ignores: the captures, their session and progress files, `.env` itself.
- `make hide-sensitive` cannot be undone.
- Screenshots are not checked: look at them yourself.
- `.pcap` files never go into git, hidden or not: the root `.gitignore` excludes them in every folder.
- `research/.gitignore` also keeps out the session and progress files of each capture.

## License

MIT-0: use it as you like, no attribution required. See [LICENSE](LICENSE).

The CLI and the GUI contain third-party crates. Their licenses ask for their text to ship with every copy.

| Program | Shows the notices | Where they come from |
|:--|:--|:--|
| `zerodsp` | `zerodsp licenses` | `cli/THIRD_PARTY_LICENSES.txt`, checked in. `make -C cli licenses` regenerates it. |
| GUI | Info button, Licenses tab | `gui/ui/licenses.html`, written by `make -C gui licenses` before each build |

- Both are generated by cargo-about from the lockfiles. `about.toml` lists the licenses accepted: a crate under any other fails the generation.
- libzerodsp has no third-party crates.
