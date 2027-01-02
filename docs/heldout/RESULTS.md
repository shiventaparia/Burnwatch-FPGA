# Public video regression

These clips are now the public regression set. Keep them separate from the
[dedicated tuning and final validation sessions](../field-validation.md).
The original JSON reports below preserve the earlier tracker as a baseline.
See the [paired tracker comparison](../regression/README.md#public-clips) for the current results.

## Tracker choice

The default follows the largest region. A larger object can interrupt a
smaller smoke track. Passing `--multi-region` retains the tracker introduced
in [PR #3](https://github.com/shiventaparia/Burnwatch-FPGA/pull/3). It
alarmed on more smoke clips and more non-smoke clips. The historical
tables and JSON files below predate PR #3.

## Historical baseline

The [32 labelled clips](../../testdata/heldout_labels.csv) were held out from threshold selection. Both runs use the [Python reference model](../../detector/golden.py) at three samples per second. The 16 × 16 run uses the same tile size and image geometry as the FPGA.

| Measure | [ARM-fast, 8 × 8](tile8.json) | [Full, 16 × 16](tile16.json) |
|---|---:|---:|
| Smoke clips with an alarm | 6 / 8 | 5 / 8 |
| Non-smoke clips with an alarm | 7 / 24 | 5 / 24 |
| Clip precision / recall | 0.46 / 0.75 | 0.50 / 0.62 |
| False alarms per hour over 35.5 minutes | 11.8 | 8.4 |
| Fixed-camera smoke clips with an alarm | 4 / 5 | 3 / 5 |
| Intel and OpenCV non-smoke clips with an alarm | 3 / 18 | 2 / 18 |

A clip counts as positive if the detector raised at least one SUSPECT. An alarm can cover a different object from the smoke. The supplied visual review of the six ARM-fast detections placed three boxes clearly on smoke (`car2`, `car3`, `house6`), two partly on it (`case2_house`, `hand_held_winnebago`) and one elsewhere (`case2_car`).

## Where the detector struggled

- In `Car1`, the region did not persist long enough. In `house5`, the tile scores did not fluctuate enough. The full-resolution mode also missed `car2` at the persistence check.
- Four ARM-fast false alarms came from moving-camera FURG clips. Three came from the Intel and OpenCV set. These alarms passed every detector stage.
- The fixed-camera subset uses median scene motion below 5 pixels per second at 720p. That excludes `Car1`, `case2_house` and `hand_held_winnebago`.

## Limits

The labels came from four frames per clip. The smoke clips are mostly news or demonstration footage, with no annotated smoke onset times. Alarm times are measured from the start of each clip. This sample is too small to estimate field performance or detection delay. Using these clips to adjust thresholds would turn them into a tuning set.

The [original 28-clip evaluation](../test_table.md) used different footage and smoke windows. It was not repeated for this report.

## Reproduce

The [download script](../../tools/fetch_public_clips.py) pins revisions of [FURG](https://github.com/steffensbola/furg-fire-dataset/tree/6aff09d7baa27425f31d1df685284c26cbffe7af), [Intel sample videos](https://github.com/intel-iot-devkit/sample-videos/tree/57978890822836f2b4743852f04f62fc511757e4) and [OpenCV vtest](https://github.com/opencv/opencv/blob/6a7fb30566b9beb73d19433f5f445ec9d988d1fe/samples/data/vtest.avi). It stores about 674 MB locally. Run these commands from the project root with NumPy and OpenCV installed.

```sh
python tools/fetch_public_clips.py
python tools/heldout_eval.py --tile 8 --out runs/single8.json
python tools/heldout_eval.py --tile 8 --multi-region --out runs/multi8.json
python tools/heldout_eval.py --tile 16 --out runs/single16.json
python tools/heldout_eval.py --tile 16 --multi-region --out runs/multi16.json
python tools/heldout_eval.py --tile 8 --hybrid --out runs/hybrid8.json
python tools/heldout_eval.py --tile 16 --hybrid --out runs/hybrid16.json
python tools/heldout_eval.py --tile 8 --plume --out runs/plume8.json
python tools/heldout_eval.py --tile 16 --plume --out runs/plume16.json
```

To score the videos once per tile size and replay all four trackers, run
`python tools/compare_trackers.py --out runs/trackers.json --locations runs/locations.csv`.
This checks video hashes and all three prior modes against
[the archived times](../regression/trackers.csv). It reports process CPU
time after scoring and measures RGB preview preparation separately.
Compare the CSV with [the saved alert locations](../regression/locations.csv).
Each row records a timestamp, full-canvas box and evidence source.
Use Python 3.11 or later for this comparison tool.

Keep the same input files and labels across runs. Use `--clips PATH` if the
public videos are already cached elsewhere. Each report records the tracker
and tile size. Only merge chunks from the same mode and dataset. The stage
for a missed clip describes the primary region. It cannot explain why every
other region failed to qualify.

Add `--snapshots runs/review8` to save an annotated image at every alarm. Use `--only '^furg/car2$'` for a quick check. Running `python burnwatch.py --video testdata/clips/furg/car2.mp4` reproduces the ARM-fast alarm at 16.7 seconds.

### Reproduction check on 28 December 2026

A rerun with NumPy 2.5.4 and OpenCV 5.0.0 reproduced all 64 clip decisions, alarm times, stages, gated fractions and both summaries. The only difference from the archived JSON was the estimated motion of `intel/bolt-multi-size-detection`, 127.8 px/s on the rerun and 117.7 px/s in the archive for both modes. Motion is diagnostic and does not enter the alarm decision. The archived values are retained.
