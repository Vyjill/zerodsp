# ZeroDSP

**Open Source ADMARK AD42/AD442 control**

This site summarizes the whole project for a newcomer: the decoded protocol, the tools built on it, and the research behind them.

:::{admonition} Unfinished: not usable in this state
:class: danger
The protocol is only partly decoded. No tool here has sent a frame to a real unit yet.

These tools drive power amplifiers. Before sending anything to a unit, run [the unit checks](start/architecture.md#what-to-check-on-a-unit-before-writing-to-it), with amplifiers safe.
:::

:::{admonition} Vibe-coded
:class: yellow
Apart from the architecture, code, scripts, tests and docs were written by AI.
:::

## What the project does

The OEM GUI, ALLControl, drives the units over TCP port 50675. The project decodes that traffic from passive captures, then builds open tools on top.

| Part | Status | Page |
|:--|:--|:--|
| Protocol reference | Partly decoded | [Protocol](protocol/index.md) |
| Frame library `zerodsp-protocol` | Tested against captures only | [Library](library/index.md) |
| Command-line tool `zerodsp` | Tested against a fake unit and the simulator only | [CLI](cli.md) |
| Desktop GUI: mock units, and live units by address | Tested against a fake unit and the simulator only | [GUI](gui.md) |
| Simulated unit `zerodsp-sim` | Tested against the CLI and the GUI | [Simulator](simulator.md) |
| Capture research | Ongoing: more controls to capture | [Research](research/index.md) |

## Where to start

::::{grid} 1 2 2 3
:gutter: 3

:::{grid-item-card} Start here
:link: start/index
:link-type: doc

Folders, build, tests, CI, releases.
:::

:::{grid-item-card} Protocol
:link: protocol/index
:link-type: doc

What the bytes on TCP port 50675 mean.
:::

:::{grid-item-card} Library
:link: library/index
:link-type: doc

Build and read frames from Rust, C or Python.
:::

:::{grid-item-card} CLI
:link: cli
:link-type: doc

Change a unit from a shell.
:::

:::{grid-item-card} GUI
:link: gui
:link-type: doc

The desktop app, and what it sends to a unit.
:::

:::{grid-item-card} Research
:link: research/index
:link-type: doc

Run a capture, read the evidence, pick the next experiment.
:::
::::

## Which page answers my question

| Question | Page |
|:--|:--|
| How do I build and test everything? | [Start here](start/index.md#build-and-test-it) |
| How do the library, the CLI and the GUI fit together? | [Architecture](start/architecture.md) |
| What must I check on a unit before writing to it? | [Architecture](start/architecture.md#what-to-check-on-a-unit-before-writing-to-it) |
| How is a request frame built? | [Framing](protocol/framing.md) |
| How is a gain, delay or EQ value encoded? | [Values](protocol/values.md) |
| Which byte picks a channel or an EQ band? | [Addressing](protocol/addressing.md) |
| What does each library function promise? | [Library contract](library/contract.md) |
| How do I call the library from C or Python? | [C ABI](library/c-abi.md) |
| How do I set an EQ band from a shell? | [CLI](cli.md#send-a-change) |
| How do I test the CLI or the GUI without a unit? | [Simulator](simulator.md) |
| How do I connect the GUI to a unit? | [GUI](gui.md#connect-to-a-unit) |
| How do I run a capture experiment? | [Research](research/index.md) |
| How do I check libzerodsp against ALLControl? | [Research](research/index.md#pick-a-live-script) |
| How do I use the GUI at a unit? | Its Info button: Quickstart and Manual |
| What is still unknown? | [Unknowns](research/unknowns.md) |
| What does a term mean? | [Glossary](reference/glossary.md) |

## Who owns the names

This is an independent project. It is not affiliated with or endorsed by ADMARK or AllDSP. Their names and ALLControl belong to their owners.

The code and docs are under MIT-0: use them as you like, no attribution required.

```{toctree}
:hidden:

start/index
protocol/index
library/index
cli
gui
simulator
research/index
reference/index
```
