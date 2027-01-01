# Detection regression results

The [tracker](../../detector/regions.py) now checks that at least four tiles in
the current region both fluctuate and stay above threshold for at least half
the recent samples. This helps distinguish a growing region with a persistent
base from an object that moves through the frame.

## Synthetic scenes

Each scene contains 36 generated frames at three frames per second. The two
moving scenes have the same brightness changes and upward edge speed. The
travelling rectangle keeps its height, while the rising patch grows from a
fixed base.

| Scene | 8 × 8 | 16 × 16 |
|---|---|---|
| Empty view | No alarm | No alarm |
| Short flash | No alarm | No alarm |
| Travelling, flickering rectangle | No alarm | No alarm |
| Rising patch | One alarm at 7.667 s | One alarm at 7.667 s |

With the new check disabled, the travelling rectangle qualifies as a candidate
in both modes. All eight [synthetic checks](synthetic.json) passed with it
enabled. Run `python tools/synthetic_regression.py` to recreate the videos and
report under `runs/synthetic/regression/`. These artificial scenes test specific
behaviours and cannot measure real smoke sensitivity.

Run `python tools/synthetic_regression.py --hybrid` for the seven-scene
[hybrid regression](synthetic-hybrid.json). All 14 cases passed across the two
tile sizes. The rising patch appeared at 1.667 s. The first alarm was at
7.667 s both alone and with a larger moving object, including a one-frame
occlusion. That gives a **6.0 s synthetic delay**. A longer disappearance
interrupted the track, and neither remaining fragment lasted six seconds.
The [adversarial tests](../../tests/test_hybrid.py) also exercise rigid
translation, shrinkage, intermittent evidence, gated frames and dropped input.

## Public clips

**Hybrid retained all seven smoke-labelled clips that triggered multi-region
alarms.** It reduced false alarms by 8 of 15 at 8 × 8 and 9 of 14 at 16 × 16.
These [32 videos](../../testdata/heldout_labels.csv) have been seen during
development. This is a regression comparison. It cannot establish field
sensitivity, and some alerts are off the plume.

| Tile size | Tracker | Smoke clips alarmed | Smoke clips missed | Non-smoke clips alarmed | False alarms per hour |
|---|---|---:|---:|---:|---:|
| 8 × 8 | Largest only | 6 / 8 | 2 / 8 | 7 / 24 | 11.8 |
| 8 × 8 | Multi-region | 7 / 8 | 1 / 8 | 15 / 24 | 25.3 |
| 8 × 8 | Hybrid | 7 / 8 | 1 / 8 | 7 / 24 | 11.8 |
| 16 × 16 | Largest only | 5 / 8 | 3 / 8 | 5 / 24 | 8.4 |
| 16 × 16 | Multi-region | 7 / 8 | 1 / 8 | 14 / 24 | 23.6 |
| 16 × 16 | Hybrid | 7 / 8 | 1 / 8 | 5 / 24 | 8.4 |

The [per-clip table](trackers.csv) lists alarm times in seconds from the start
of each clip. A blank means no alarm. The rate counts every alarm over
35.5 minutes of non-smoke footage, using the last sampled timestamp per clip.
Each alarming non-smoke clip produced one event. The sample is short, and
some cameras move. Treat the hourly rates as a comparison on this set only.

### Where the choice matters

All three trackers missed `furg/house5` at both sizes. Tracking only the largest
region also missed `furg/Car1` in both and `furg/car2` at 16 × 16. A larger
object can interrupt the smaller region's persistence history. The
[video regression test](../../tests/test_frame_rate.py) reproduces this
failure with a growing patch and a periodic distractor.

The default and hybrid raised equal numbers of false alarms on different
clips. At 8 × 8 hybrid added `intel/classroom` and `intel/store-aisle-detection`
and avoided `intel/head-pose-face-detection-female` and `opencv/vtest`.
At 16 × 16 it added `furg/cleaner` and avoided the same Intel head-pose clip.

### Localization spot checks

The alarm time is measured from the start of the file. The zero smoke
start times in the public labels mean whole clips. They cannot establish
onset latency. Coordinates are left, top, right and bottom on the 1280 × 720
canvas, with the right and bottom edges excluded. These visual checks cover
the first alert in the named clips. No ground-truth masks were available.

| Clip and tile size | Largest only | Multi-region | Hybrid time and box | Hybrid visual review |
|---|---|---|---|---|
| Car1, 8 × 8 | Miss | 6.7 s, on plume | 6.7 s, `0 0 752 304` | Covers the dark plume |
| Car1, 16 × 16 | Miss | 6.7 s, roadway | 20.4 s, `416 16 704 256` | Partial overlap with plume edge and background, near clip end |
| car2, 8 × 8 | 16.7 s, mixed smoke and activity | 6.3 s, people | 6.7 s, `464 208 672 592` | Partial overlap with smoke and roadway |
| car2, 16 × 16 | Miss | 6.3 s, people | 6.7 s, `160 160 288 544` | People left of the main plume |
| house5, both | Miss | Miss | No alert or alert box | Smoke visible above flames. The primary track did not pass the flicker check. |

Add `--only '^furg/(Car1|car2|house5)$' --snapshots runs/review` to a
single evaluation command and use a fresh snapshot folder for each mode.
Hybrid remains optional because the 16 × 16 results include an off-plume
alert and a late, partial overlap. Only independent recordings with labelled
onsets and smoke locations can settle the tradeoff.

### CPU cost

| Tile size | Largest only | Multi-region | Hybrid | Hybrid overhead vs multi-region |
|---|---:|---:|---:|---:|
| 8 × 8 | 0.0459 ms | 0.2101 ms | 0.2166 ms | +0.0065 ms per sample |
| 16 × 16 | 0.0438 ms | 0.2079 ms | 0.2122 ms | +0.0043 ms per sample |

These are median process CPU times per sample over three complete passes
on a Windows laptop with an Intel Core i7-13650HX. The run rotated tracker
order and used one OpenCV thread. It includes the tracker and alert state
machine. Decoding, tile scoring, hardware transfers and rendering are excluded.
Timing varies with the host. No ARM or FPGA timing was measured here.

### How to reproduce

Run the [evaluation commands](../heldout/RESULTS.md#reproduce). Compare
each JSON report's `alarms` with the corresponding column in the CSV.
The file also records SHA-256 hashes of the input videos and the number of
sampled frames. The [report tests](../../tests/test_evaluation.py) check the
labels, missed clips, false alarm counts and rates without downloading video.

The paired run used Python 3.14.6, NumPy 2.5.4 and OpenCV 5.0.0. Each tile
size processed 7,141 samples at about three frames per second, with default
thresholds and no cloud verdicts. The [comparison tool](../../tools/compare_trackers.py)
replays the same integer scores, timestamps and gates into separate histories.
The measured run reused locally cached golden scores after checking the
source hashes and sample counts. Both legacy modes reproduced every archived
alarm time. Largest-only alarm times also matched the earlier
[8 × 8](public8.json) and [16 × 16](public16.json) reports from before PR #3.
Those historical files belong to the earlier motion check.

## Field validation

No dedicated recordings have been scored. The [field protocol](../field-validation.md)
keeps tuning and final sessions separate from each other and from both sets
above. Final validation will use the frozen detector on new fixed-camera
sessions with annotated smoke windows and non-smoke examples. This prototype
has no field or safety certification.
