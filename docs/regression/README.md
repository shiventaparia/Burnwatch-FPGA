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

Both software modes processed all [32 public clips](../../testdata/heldout_labels.csv)
at three samples per second using NumPy 2.5.4 and OpenCV 5.0.0.

| Measure | [8 × 8 report](public8.json) | [16 × 16 report](public16.json) |
|---|---:|---:|
| Smoke clips with an alarm | 6 / 8 | 5 / 8 |
| Smoke clips missed | 2 / 8 | 3 / 8 |
| Non-smoke clips with an alarm | 7 / 24 | 5 / 24 |
| False alarms per hour across 35.5 minutes of non-smoke footage | 11.8 | 8.4 |

Every alarm time, clip decision and rejection stage matched the
[earlier run](../heldout/RESULTS.md). The new check **did not reduce false
alarms on these clips**. The only changed value was the diagnostic motion
estimate for `intel/bolt-multi-size-detection` in each mode, from 117.7 to
127.8 pixels per second. The tracker does not use this estimate.

An alarm anywhere in a smoke clip counts, even if its box misses the smoke.
The public labels lack onset times. See the [review and reproduction commands](../heldout/RESULTS.md#reproduce)
for source revisions and download instructions.

## Field validation

No dedicated recordings have been scored. The [field protocol](../field-validation.md)
keeps tuning and final sessions separate from each other and from both sets
above. Final validation will use the frozen detector on new fixed-camera
sessions with annotated smoke windows and non-smoke examples.
