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

## Public clips

**Largest-only tracking reduces false alarms at the cost of more missed smoke clips.**
The comparison uses the [same 32 videos](../../testdata/heldout_labels.csv)
for each mode. Changing only the tracker gave these results.

| Tile size | Tracker | Smoke clips alarmed | Smoke clips missed | Non-smoke clips alarmed | False alarms per hour |
|---|---|---:|---:|---:|---:|
| 8 × 8 | Largest only | 6 / 8 | 2 / 8 | 7 / 24 | 11.8 |
| 8 × 8 | Multi-region | 7 / 8 | 1 / 8 | 15 / 24 | 25.3 |
| 16 × 16 | Largest only | 5 / 8 | 3 / 8 | 5 / 24 | 8.4 |
| 16 × 16 | Multi-region | 7 / 8 | 1 / 8 | 14 / 24 | 23.6 |

The [per-clip table](trackers.csv) lists alarm times in seconds from the start
of each clip. A blank means no alarm. The rate counts every alarm over
35.5 minutes of non-smoke footage, using the last sampled timestamp per clip.
Each alarming non-smoke clip produced one event. The sample is short, and
some cameras move. Treat the hourly rates as a comparison on this set only.

### Where the choice matters

Both trackers missed `furg/house5` at both sizes. Tracking only the largest
region also missed `furg/Car1` in both and `furg/car2` at 16 × 16. A larger
object can interrupt the smaller region's persistence history. The
[video regression test](../../tests/test_frame_rate.py) reproduces this
failure with a growing patch and a periodic distractor.

An alarm anywhere in a smoke-labelled clip counts. A visual check of the
extra multi-region alerts found that the 8 × 8 box on `Car1` at 6.7 s
covered visible smoke. At 16 × 16 the boxes on `Car1` at 6.7 s and `car2`
at 6.3 s were over the roadway and people, respectively, away from the
main plumes. These are spot checks. A clip-level hit alone cannot establish
correct localization. The zero start times in the labels stand for whole
clips. They do not measure smoke onset or detection delay.

### How to reproduce

Run the [four evaluation commands](../heldout/RESULTS.md#reproduce). Compare
each JSON report's `alarms` with the corresponding column in the CSV.
The file also records SHA-256 hashes of the input videos and the number of
sampled frames. The [report tests](../../tests/test_evaluation.py) check the
labels, missed clips, false alarm counts and rates without downloading video.

The paired run used Python 3.14.6, NumPy 2.5.4 and OpenCV 5.0.0. Each tile
size processed 7,141 samples at about three frames per second, with default
thresholds and no cloud verdicts. We checked the decoded frames and passed
the same tile scores and gates to both trackers with separate histories.
The opt-in tracker's regions, states and action types matched the
[merged tracker](https://github.com/shiventaparia/Burnwatch-FPGA/commit/b785d67434b0f47039092fdbaa99e190100d1724)
on every sample. Largest-only alarm times matched the earlier
[8 × 8](public8.json) and [16 × 16](public16.json) reports from before PR #3.
Those historical files belong to the earlier motion check.

## Field validation

No dedicated recordings have been scored. The [field protocol](../field-validation.md)
keeps tuning and final sessions separate from each other and from both sets
above. Final validation will use the frozen detector on new fixed-camera
sessions with annotated smoke windows and non-smoke examples. This prototype
has no field or safety certification.
