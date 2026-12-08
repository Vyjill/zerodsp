# Devices

For scoping a new experiment. It says which units were captured and which controls the OEM GUI offers.

## Which units were captured

| Unit | MAC | IP in captures |
|:--|:--|:--|
| AD42 | `b8:96:74:02:d0:7d` | `169.254.107.75` |
| AD442 | `b8:96:74:02:a1:58` | `169.254.247.227` |

- The GUI is ALLControl, an AllDSP OEM product. Both units show 4 inputs and 4 outputs in it.
- The AD42 family is sold as two-channel, the AD442 as four-channel. Physical outputs are not established.
- One GUI action can cause traffic to both units. Traffic volume does not identify a model.

## What the GUI offers

From the GUI inventory, `research/experiments/admark_parameter_inventory_screenshots_v2.json`. It drives the mapper.

| Scope | Repeats | Parameters | Mapped |
|:--|:--|:--|:--|
| Device | 1 | Unit name, presets, power-on preset, standby, network, PIN, auto-standby, AES/analog failover | None |
| Pair link | Pairs 1/2, 3/4 | Linked, per inputs and per outputs | Outputs 1/2, partly |
| Inputs | 4 | Name, source, gain, mute, delay, HPF, LPF, 10 PEQ bands, limiter, compressor | Gain, delay |
| Outputs | 4 | As inputs, plus polarity invert and FIR (AD442) | Gain, mute, polarity, delay, PEQ in part |
| Routing matrix | 4 × 4 | Route gain (−48 to 0 dB), route mute | None |
| Band compressor (BLC) | 4 bands per channel | Enable, filter, frequency, Q, threshold, attack, release, ratio | None |
| Telemetry | — | Levels, gain reduction, sync state | Read-only |

## What the GUI looks like

```{figure} ../../figures/ad442_output3.png
:alt: AD442 Output 3 page in ALLControl
:name: fig-ad442-output3

AD442 Output 3 page: input mixer, 10-band PEQ, HPF/LPF, delay, polarity, gain, limiter and FIR. The title bar shows the unit's MAC.
```

```{figure} ../../figures/blc_compressor.png
:alt: Four-band compressor popup in ALLControl
:name: fig-blc

Four-band compressor (BLC) popup.
```

Source: {repo}`docs/wire-format.md`, "Devices and GUI".
