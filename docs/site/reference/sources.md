# Sources

For checking where a summary on this site came from. Each page here summarizes one of the reference pages below.

## Reference pages

| Page | Summarized in |
|:--|:--|
| {repo}`docs/wire-format.md` | [Protocol](../protocol/index.md), [Research](../research/index.md) |
| {repo}`docs/architecture.md` | [Architecture](../start/architecture.md) |
| {repo}`docs/protocol-contract.md` | [Contract](../library/contract.md) |
| {repo}`docs/protocol-ffi.md` | [C ABI](../library/c-abi.md) |
| {repo}`protocol/README.md` | [Library](../library/index.md) |
| {repo}`link/README.md` | [Library](../library/index.md#send-frames-to-a-unit) |
| {repo}`cli/README.md` | [CLI](../cli.md) |
| {repo}`gui/README.md` | [GUI](../gui.md) |
| {repo}`simulator/README.md` | [Simulator](../simulator.md) |
| {repo}`research/conformance/README.md` | [Research](../research/index.md#pick-a-live-script) |
| {repo}`protocol/python/README.md` | [C ABI](../library/c-abi.md#use-it-from-python) |
| {repo}`README.md` | [Start here](../start/index.md) |

`ZeroDSP-wire-format-vX.Y.Z.pdf`, the protocol reference as a PDF, is attached to each [GitHub release](https://github.com/Vyjill/zerodsp/releases).

## Findings notes

One note per experiment in {repo}`docs/notes`, kept as written. The protocol reference supersedes them.

| Note | Topic |
|:--|:--|
| `admark_gain_findings.md` | Input gain |
| `admark_delay_findings.md` | Input delay |
| `admark_output_delay_findings.md` | Output delay |
| `admark_output_link_findings.md` | Output 1/2 link |
| `admark_output1_basic_and_eq_findings.md` | Output 1 basic controls, EQ band 1 |
| `admark_eq_filter_type_findings.md` | EQ filter types |
| `admark_eq_band_addressing_findings.md` | EQ band addressing |
| `workspace_overview.md` | The original `docs/README.md`. Most of its paths are wrong. |

## Reports and captures

- {repo}`research/reports`: one `.report.txt` and `.analysis.json` per capture, listed in [Evidence](../research/evidence.md#which-capture-showed-what).
- {repo}`research/captures`: mapper `.mapping.json` files. The `.pcap`, `.session.json` and `.progress.json` files stay out of git.
- {repo}`protocol/tests/data/frames.hex`: every captured request frame, as hex.

## Scripts and inputs

- {repo}`research/experiments`: live capture scripts, decoders, the GUI inventory and three `.plan.json` files.
- {repo}`research/scripts`: offline analyzers.

## Figures

| Figure | File |
|:--|:--|
| {numref}`fig-ad442-output3` | {repo}`docs/figures/ad442_output3.png` |
| {numref}`fig-blc` | {repo}`docs/figures/blc_compressor.png` |

## External manuals

- [AllDSP ALLControl user manual](https://alldsp-oem.com/wp-content/downloads/support/AllDSP%20ALLControl%20User%20Manual.pdf)
- [DSPControl manual, for the BLC](https://www.camcoaudio.com/old_website/downloads/TDA30XDSPCENE_User_Manual_DSPControl_2017-05-19.pdf)
