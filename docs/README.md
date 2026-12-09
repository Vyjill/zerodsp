# Documentation

For anyone looking for a page about the project. It says which page answers which question, and what each file here holds.

The [documentation site](https://vyjill.github.io/zerodsp/) summarizes these pages and the folder READMEs. The pages here stay the reference.

## Which page answers my question

| Question | Page |
|:--|:--|
| What do the bytes on TCP port 50675 mean? | [wire-format.md](wire-format.md) |
| How do I run a capture experiment? | [wire-format.md](wire-format.md#how-to-run-a-capture-experiment) |
| How do I check libzerodsp against what ALLControl sends? | [research/conformance/README.md](../research/conformance/README.md) |
| How do I use the GUI? | Its Info button: Quickstart and Manual. Developers: [gui/README.md](../gui/README.md). |
| What is in `research/`? | [wire-format.md](wire-format.md#where-things-are-in-the-folder) |
| How do the library, the CLI and the GUI fit together, and why? | [architecture.md](architecture.md) |
| What must I check on a unit before writing to it? | [architecture.md](architecture.md#what-to-check-on-a-unit-before-writing-to-it) |
| What does each library function promise? | [protocol-contract.md](protocol-contract.md) |
| How do I call the library from C or Python? | [protocol-ffi.md](protocol-ffi.md) |
| How do I build, use or change one part? | Its folder's README: [protocol](../protocol/README.md), [link](../link/README.md), [cli](../cli/README.md), [gui](../gui/README.md), [simulator](../simulator/README.md) |

## What each file holds

| File | Holds | For |
|:--|:--|:--|
| `wire-format.md` | Framing, value encodings, addressing, capture how-to, evidence, glossary | Developer decoding traffic; operator running a capture |
| `wire-format.yaml` | Title page, table of contents and fonts of the PDF | Whoever restyles the PDF |
| `figures/` | Screenshots of ALLControl, the GUI and the conformance tool | Readers of the pages that show them |
| `architecture.md` | Parts of the library, the link, the CLI and the GUI; design choices; unit checks | Developer extending the tools |
| `protocol-contract.md` | What the Rust API of `zerodsp-protocol` promises | Developer calling the library |
| `protocol-ffi.md` | What the C ABI adds: names, memory rules, linking, versions | C, C++ and Python callers |
| `notes/` | Original findings notes | Someone checking where a finding came from |
| `site/` | Sphinx sources of the documentation site: one summary page per reference page | Whoever changes the site |

## What `notes/` holds

One note per experiment, kept as written. `wire-format.md` merges them and supersedes them.

| Note | Topic |
|:--|:--|
| `admark_gain_findings.md` | Input gain |
| `admark_delay_findings.md` | Input delay |
| `admark_output_delay_findings.md` | Output delay |
| `admark_output_link_findings.md` | Output 1/2 link |
| `admark_output1_basic_and_eq_findings.md` | Output 1 basic controls, EQ band 1 |
| `admark_eq_filter_type_findings.md` | EQ filter types |
| `admark_eq_band_addressing_findings.md` | EQ band addressing |
| `workspace_overview.md` | The original `docs/README.md` |

- Some notes contradict each other or the folder. [wire-format.md](wire-format.md#where-the-source-notes-disagree-with-the-folder) lists each case.
- Most paths in `workspace_overview.md` are wrong.

## Rebuild the PDF

```sh
make docs    # from the root folder
```

- It writes `wire-format.pdf`, which git ignores. Each GitHub release attaches it as `ZeroDSP-wire-format-vX.Y.Z.pdf`.
- Needs pandoc and pdflatex.

## Build the site

```sh
make site    # from the root folder
```

- It writes `site/_build/html`, which git ignores.
- The first run creates `.venv` at the root and installs `site/requirements.txt` into it. It reinstalls when that file changes.
- Needs Python 3.13 or later. It takes `python3.14`, then `python3.13`, then `python3`. Force one with `make site SITE_PYTHON=...`.
- After changing Python, delete `.venv` so the next run recreates it.
- Warnings fail the build, as in CI. `pages.yml` publishes the site from `main`.

## Add a page

- Put a page here when it spans several folders. A page about one folder goes in that folder's README.
- When a fact changes, change its page here first, then its summary in `site/`. [`site/reference/sources.md`](site/reference/sources.md) maps each page to its summary.
- Follow the writing rules in [../CLAUDE.md](../CLAUDE.md), "Documentation".
