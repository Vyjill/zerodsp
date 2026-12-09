# Evidence

For checking a claim against the raw data, and for test vectors. All captures date from 2026-09-19. The target is the AD42 unless stated. Full frames are in each `.report.txt`.

## Which capture showed what

Captures are named `admark_<kind>_20260919_<HHMMSS>`. The time is unique, so pages cite captures by it.

| Time | Script | What the operator did | Outcome |
|:--|:--|:--|:--|
| `130720` | probe | 3 gain edits on AD42 input 1, 1 on AD442 | First gain commands; ties each MAC to a model |
| `133924` | gain sweep | 15 gain edits | Wrong NIC, no unit traffic. Led to the preflight. |
| `134538` | gain sweep | 15 gain edits, inputs 1 and 2 | Gain field at `[10:12]` |
| `140114` | gain decimal | 1 edit | Short run |
| `140516` | gain decimal | 24 edits with typed readback | Gain formula; `7a` is Input 2 |
| `143128` | delay probe | 17 input delay edits | Delay formula |
| `144619` | output delay probe | 1, 2, 0 ms on outputs 1–4 | `f9`, `f8`; 29-byte form on outputs 1/2 |
| `151800` | link probe | Outputs 1/2 unlinked, then linked | `fb` and `fa`; link toggle |
| `153818` | mapper | Output 1 gain, mute, polarity | Three IDs |
| `154202` | mapper | Output 1 EQ band 1, all controls | Five EQ IDs |
| `155048` | mapper | Six filter types, then Bell | All filter types |
| `155907` | mapper | Output 1 band 2, Output 2 band 1 | Band 2, Output 2 |
| `160517` | mapper | Output 1 band 10 | Band 10 |

- In `134538`, the "Input 2" steps carried `7b`. The inputs were probably linked. `140516` confirmed `7a` by typed input.
- In `160517`, the last two steps were logged as Input 1 band 1. The operator changed Output 1 band 1. They say nothing about input EQ.

## Gain

Bytes `[10:12]` from `134538` and `140516`, plus EQ gain +1 dB from `154202`. All 18 values match the formula.

| dB | Bytes | dB | Bytes | dB | Bytes |
|--:|:--|--:|:--|--:|:--|
| −48 | `8e 57` | −12 | `98 47` | −10.5 | `98 f1` |
| −47.9 | `8e 5d` | −11.5 | `98 95` | −10.1 | `9f 19` |
| −47.5 | `8e 65` | −11.2 | `98 b7` | −10 | `9f 0f` |
| −15 | `99 33` | −11.1 | `98 bd` | 0 | `63 17` |
| −14 | `99 9f` | −11 | `98 a3` | +11.9 | `67 b1` |
| −13 | `99 fb` | +1 (EQ) | `63 73` | +12 | `67 a7` |

Two steps of `140516` sent no `ed` command. The cause is unknown.

## Delay

Input delay, `143128`: 17 of 17 commands match, Inputs 1 and 2.

| ms | `[10:14]` | ms | `[10:14]` |
|--:|:--|--:|:--|
| 0 | `63 17 b2 84` | 2 | `63 17 b5 54` |
| 0.5 | `63 17 b3 70` | 3 | `63 17 b9 3c` |
| 1 | `63 17 b1 6c` | 5 | `63 17 a1 0c` |
| 1.5 | `63 17 b7 58` | 10 | `63 17 95 94` |

- Output delay, `144619` and `151800`: 0, 1 and 2 ms gave the same bytes on all four outputs.
- 29-byte second field `[22:24]`: 0 ms `1f 2b`, 1 ms `1c c3`, 2 ms `18 fb`.

## Output 1 controls and EQ

Bytes after `ed`, selector `fb`, from `153818` and `154202`:

| Action | Bytes |
|:--|:--|
| Gain −11 dB | `25 62 d7 fb 2a 98 a3` |
| Mute, unmute | `2a 65 d9 fb 2a 62`, `… 63` |
| Polarity inverted, normal | `2a 6a d8 fb 2a 62`, `… 63` |
| EQ frequency 1200, 1000 Hz | `25 67 d6 fb 2a 67 a7`, `… 60 ff` |
| EQ gain +1 dB | `25 67 d7 fb 2a 63 73` |
| EQ Q 1.4, 1.0 | `25 67 d5 fb 2a 63 19`, `… 63 1d` |
| EQ enable, disable | `2a 67 cf fb 2a 62`, `… 63` |

Band and output addressing, `155907` and `160517`:

```text
out 1 band 2   1200 Hz   00 0c 44 4a ed 25 67 d6 fb 2b 67 a7 fd 00 ff 12 d1
out 2 band 1   1200 Hz   00 0c 44 4a ed 25 67 d6 fa 2a 67 a7 fd 00 ff 4c 8f
out 1 band 10  1200 Hz   00 0c 44 4a ed 25 67 d6 fb 23 67 a7 fd 00 ff a9 62
out 1 band 10  1000 Hz   00 0c 44 4a ed 25 67 d6 fb 23 60 ff fd 00 ff 0b 9f
```

## Sequence byte

Method: reassemble the stream to the AD42, split it on the length header, compare the second-to-last byte of consecutive messages.

| Capture | Messages | +1 | Wrap `fe`→`01` | Exact repeat | Other |
|:--|--:|--:|--:|--:|--:|
| `143128` | 1848 | 1839 | 7 | 1 | 0 |
| `134538` | 2494 | 2482 | 10 | 1 | 0 |
| `151800` | 1356 | 1349 | 6 | 0 | 0 |
| `155048` | 686 | 682 | 3 | 0 | 0 |

Two −10 dB commands in `134538` ended alike. They are exactly 254 messages apart.

## Network

From `130720`, 142 s, 18,782 frames:

- Each unit received about 16.2 polls per second, median gap 61 ms.
- TCP streams had no sequence gaps.
- The GUI keeps one TCP connection per unit. Source ports change between GUI sessions.
- Each unit broadcasts a 42-byte UDP announcement about once a second, to `255.255.255.255:50774`: `DDB30`, its MAC in ASCII, then 20 constant bytes. All 12 captures with unit traffic hold it. It is probably how ALLControl finds units.

## Where the source notes disagree with the folder

The notes in `docs/notes/` are kept as written. The protocol reference already accounts for each point.

| Note | Says | Fact |
|:--|:--|:--|
| `workspace_overview.md` | Notes in `analysis/experiments/analyzeadmark/` | They are in `docs/notes/` |
| `workspace_overview.md` | Captures and reports in `docs/` | They are in `research/captures/` and `research/reports/` |
| `workspace_overview.md` | GUI prototypes in `drafts/` | There is no `drafts/` folder |
| `admark_output1_basic_and_eq_findings.md` | Six filter types unmapped | `admark_eq_filter_type_findings.md` maps them |
| `admark_output_delay_findings.md` | `fb` may serve outputs 1 and 2 | Unlinked, `fb` is 1 and `fa` is 2 |
| Several | The MAC-to-model link is tentative | The AD442 screenshot title bar confirms it |
| Notes and reports | Scripts are `admark_*.py` | They are `zerodsp_*.py` |

Source: {repo}`docs/wire-format.md`, "Evidence".
