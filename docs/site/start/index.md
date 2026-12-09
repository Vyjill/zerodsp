# Start here

For a developer opening the project for the first time. It says where things are, how to build and test, how CI and releases work, and how to keep private data out of git.

## Where things are

| Folder | Holds |
|:--|:--|
| `docs/` | Protocol reference, architecture, library contract, original notes, this site |
| `research/` | Capture scripts, the conformance tool, captures, analysis reports: the evidence behind `docs/` |
| `protocol/` | Frame library `zerodsp-protocol`: Rust API and C ABI |
| `link/` | TCP link `zerodsp-link`, shared by the CLI and the GUI |
| `cli/` | Command-line tool `zerodsp` |
| `gui/` | Desktop GUI: mock units, and live units by address |
| `simulator/` | A simulated unit on TCP, to test the CLI and the GUI without one |
| `tools/` | `sensitive.py` finds and hides private data. `package.sh` builds the release files. |

File by file: [Architecture](architecture.md#where-does-each-file-go).

## Build and test it

```sh
make          # list the targets
make test     # tests of protocol, link, cli, gui, simulator and the conformance tool
make lint     # clippy, formatting, JavaScript syntax
make build    # libzerodsp, zerodsp and the GUI, release
make install  # library, header, zerodsp.pc and zerodsp under DESTDIR/PREFIX
make run      # the GUI, debug build
make sim      # the simulator window on 127.0.0.1:50675
```

- Needs Rust 1.85 or later, a C compiler, Node for the GUI tests, and Python 3.10+ for the simulator. Its window also needs Tkinter.
- The GUI needs the WebKitGTK libraries: see [GUI](../gui.md#run-the-app).
- Building the GUI, and checking the CLI's license notices, needs cargo-about: `cargo install cargo-about --version 0.9.3 --features cli --locked`.
- Each folder has its own Makefile: `make -C protocol`, `make -C link`, `make -C cli`, `make -C gui`, `make -C simulator`.

## Build the docs

| Command | Writes | Needs |
|:--|:--|:--|
| `make docs` | `docs/wire-format.pdf` | pandoc, pdflatex |
| `make site` | This site, in `docs/site/_build/html` | Python 3.13+; installs Sphinx into `.venv` |

- The PDF is the full protocol reference. Each GitHub release attaches it.
- `make site` turns every Sphinx warning into an error, as CI does.

## How CI and releases work

| Workflow | Runs on | Does |
|:--|:--|:--|
| `ci.yml` | Push to `main`, pull request | Lint and test on Linux; tests on macOS and Windows; build with the minimum Rust; Python syntax; public IPs |
| `docs.yml` | Change under `docs/`, outside `docs/site/` | Builds the PDF, kept as a run artifact |
| `pages.yml` | Change under `docs/` | Builds this site. On `main`, publishes it to GitHub Pages. |
| `release.yml` | Tag `v*`, or by hand | Runs CI, then attaches the GUI, the CLI, libzerodsp and the PDF to a release. Run by hand, it only builds them. |

To release, set the same `version` in `protocol/Cargo.toml`, `link/Cargo.toml`, `cli/Cargo.toml`, `gui/Cargo.toml`, `protocol/python/pyproject.toml` and `simulator/pyproject.toml`, then push the matching tag:

```sh
git tag v0.2.0 && git push origin v0.2.0
```

Files are named `ZeroDSP[-cli|-lib]-v0.2.0_<platform>`: the {repo}`README.md` lists them.

Dependabot opens one pull request a month per ecosystem: actions, Cargo, and the site's Python packages.

## Keep private data out of git

```sh
make hooks             # run check-sensitive before each commit, once per clone
make check-sensitive   # list the private data left; fail if any
make hide-sensitive    # replace it in place with dummies, then check
```

- `.env` lists the real values: the MACs of the capture PC and LAN, the PC's hostname, the project folder in its paths. It is never committed.
- `.env.example` holds one dummy per value, matched by name. Copy it to `.env` to start on another machine.
- Public IPv4 addresses become documentation addresses (RFC 5737).
- `make hide-sensitive` cannot be undone.
- Screenshots are not checked. Look at them yourself.
- `.pcap` files never go into git, hidden or not.

## Add or change a page

- The Markdown pages in `docs/` are the reference. This site summarizes them.
- Change a fact in its reference page first, then in its summary here.
- A page about one folder goes in that folder's README. A page that spans folders goes in `docs/`.
- Writing rules: "Documentation" in {repo}`CLAUDE.md`. Short sentences, answer first, one fact in one place.

```{toctree}
:hidden:

architecture
```
