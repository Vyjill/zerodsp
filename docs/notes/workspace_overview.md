# ADMARK Protocol Analysis Workspace

This documentation folder contains the project’s passive network-analysis and reverse-engineering notes for Admark DSP devices (AD42 / AD442) seen on a local Ethernet/APIPA network. The project is built around Wireshark/Scapy packet captures, session metadata, and Python tooling that looks for recurring TCP payload patterns and correlates them with GUI-driven parameter changes.

The goal is exploratory and evidence-driven: identify traffic families, isolate candidate command payloads, and document how GUI actions show up in the capture. Nothing in this workspace sends control traffic to the devices; it is designed for offline inspection only.

## What is in this folder

### Raw capture data
- `admark_*.pcap`  
  Packet captures from the local network. These are the primary protocol evidence files.
- `admark_*.session.json`  
  Session metadata containing the PC MAC/IP, device MACs, and labeled experiment windows tied to GUI settings changes.
- `admark_*.analysis.json`  
  Structured JSON output from the passive analyzers.
- `admark_*.report.txt`  
  Human-readable summaries of the capture, candidate families, and observed action windows.

### Protocol analysis scripts
- `../analysis/scripts/admark_protocol_analyzer.py`  
  Offline protocol explorer that reads PCAP files and extracts TCP/UDP payload patterns.
- `../analysis/scripts/admark_analyzer_gpt6.py`  
  Additional analysis utility focused on packet-family discovery and field-hypothesis generation.
- `../analysis/experiments/analyzeadmark/`  
  A supporting analysis directory containing more specialized scripts and experiment notes.

### Experiment and findings workspace
The `../analysis/experiments/analyzeadmark/` directory includes scripts and notes for specific parameter studies, such as:

- `admark_gain_sweep.py` and `admark_gain_findings.md`
- `admark_delay_probe.py` and `admark_delay_findings.md`
- `admark_output_delay_probe.py` and `admark_output_delay_findings.md`
- `admark_output_link_probe.py` and `admark_output_link_findings.md`
- `admark_eq_band_addressing_findings.md`
- `admark_eq_filter_type_findings.md`
- `admark_output1_basic_and_eq_findings.md`
- `admark_parameter_inventory_screenshots_v2.json`

These documents capture repeated experiments where changes in the GUI (gain, delay, EQ, output routing, filter types, etc.) were correlated with packet traffic, helping infer how settings are encoded in the control protocol.

### GUI prototypes
- `../drafts/admark_gui_mockup.py`  
  Nonfunctional Tkinter interface draft.
- `../drafts/admark-tauri/`  
  Rust/Tauri desktop mockup with a Leptos WebAssembly frontend focused on the Main mixer. Run `npm install` and `npm run tauri dev` from that directory (with Rust, Trunk, and the WebAssembly target installed). The UI is visual-only and does not control hardware.

### Visual references
- `../results/photos/`  
  Screenshots and visual evidence used during the reverse-engineering process.

## How the data was used

The workflow was deliberately passive:

1. Capture traffic between a Windows host and one or more ADMARK DSPs.
2. Identify recurring TCP payload families and packet timing patterns.
3. Correlate those payloads with labeled GUI actions or known setting changes.
4. Build hypotheses about which bytes represent identifiers, counters, checksums, or parameter values.
5. Keep the evidence in JSON and text reports for later validation.

The output reports repeatedly state that results are hypotheses, not verified official protocol documentation. For example, recurring payloads often show structure like:

- a TCP flow to port `50675`
- a repeating payload prefix such as `00 04 44 4a fd 00 ff ...`
- small fields changing in lockstep with GUI settings
- XOR- or checksum-like relationships that suggest encoded values

## Important caveats

- This project is a reverse-engineering dataset, not a production control library.
- TCP packet payloads are not assumed to equal full application messages.
- UDP and TCP boundaries are treated carefully; repeated traffic patterns are only evidence of possible protocol structure.
- Several findings are based on passive observation and may still be incomplete or partially incorrect.
- No live device commands are sent by this workspace.

## Typical usage

A typical analysis flow is:

```bash
# install dependencies
py -m pip install scapy

# run the offline prototype on one capture
py analysis\scripts\admark_prototype.py results\captures\admark_20260919_130720.pcap
```

This produces reports and JSON artifacts that can then be compared against the labeled experiment windows and the findings in `../analysis/experiments/analyzeadmark/`.

## Project purpose

This workspace is best understood as a laboratory for offline protocol exploration:

- reverse-engineer control traffic from Admark DSPs,
- test patterns for gain and delay encoding,
- correlate packet-level changes with GUI operations,
- and accumulate evidence for eventual decoder development.

The folder is not a finished application or product; it is a research record of captured traffic and analysis artifacts.
