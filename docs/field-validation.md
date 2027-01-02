# Fixed-camera validation

**No dedicated field recordings have been evaluated.** Keep camera recordings
outside the repository and outside synchronized folders. The recorder defaults
to `~/.burnwatch/field`. It accesses the selected camera only during an explicit
`record` command, writes silent MJPEG video, and never uploads it.

| Source | Purpose | Location |
|---|---|---|
| Generated scenes | Synthetic regression | `runs/synthetic/regression/` |
| 32 public clips | Repeatable [public regression](regression/README.md#public-clips) | `testdata/clips/{furg,intel,opencv}/` |
| Dedicated fixed camera | Threshold selection | `~/.burnwatch/field/tune/` |
| Dedicated fixed camera | Repeatable checks after changes | `~/.burnwatch/field/regression/` |
| Unseen fixed-camera sessions | One final evaluation with frozen settings | `~/.burnwatch/field/final/` |

## Run without a camera

```sh
python -m pip install -r requirements/video.txt
python tools/synthetic_regression.py
```

The command generates an empty view, a travelling flickering rectangle, a brief
flash and a rising patch with a stationary base. It decodes each video in both
modes and writes the eight results to `runs/synthetic/regression/report.json`.
Only the rising patch should raise an alarm. These are software checks with
artificial imagery. They cannot measure real smoke sensitivity.

## Collect independent sessions

Choose a fixed viewpoint and keep the camera still. Assign the entire session
to one split **before** recording. Use separate days, scenes or cameras for
final validation. Avoid adjacent segments of the same event across splits,
even when they have different filenames. Record both smoke and clear scenes
in each split. Include ordinary disturbances such as passersby, moving shadows,
steam and lighting changes. Use existing, safely observed footage for smoke
examples. Do not create fires for testing.

The following are example commands for separate sessions. Run each only when
the corresponding scene is present. If the onset is unknown, omit `--onset`
and fill in `smoke_start_s` in that split's `labels.csv` after capture.
Use `--onset 0` only if smoke is already visible in the first frame.

```sh
python tools/field_clips.py record --split tune --session day01 --label empty --seconds 60
python tools/field_clips.py record --split tune --session day01 --label smoke --seconds 60
python tools/field_clips.py record --split regression --session day02 --label person --seconds 60
python tools/field_clips.py record --split final --session day03 --label empty --seconds 60
python tools/field_clips.py record --split final --session day03 --label smoke --seconds 60
```

Select a device with `--camera 1` if needed. A recording contains three
samples per second on a 1280 × 720 canvas. Missing a full sample interval or
losing the camera discards the incomplete recording. The recorder decodes
the saved file and checks every frame before listing it. Each split has its own
`labels.csv`. A designated annotator should check the labels and enter any
known smoke end times before scoring. Keep final footage and labels away from
the person tuning the detector.

## Tune and freeze

```sh
python tools/field_clips.py tune
python tools/field_clips.py tune --set MIN_ACTIVE_FRAC=0
python tools/field_clips.py tune --set MIN_ACTIVE_FRAC=0.5
python tools/field_clips.py regression
```

Select the tracker during tuning. The default follows the largest eligible
region. Run `python tools/field_clips.py tune --set MULTI_REGION=1` to try
tracking every eligible region. To test hybrid tracking, run
`python tools/field_clips.py tune --set HYBRID=1`. For the experimental
colour check, run `python tools/field_clips.py tune --set PLUME=1`.
Select one option. Include smoke without flames and clear scenes with
bright moving objects. Choose the tradeoff between misses and false
alarms using tuning sessions alone. Regression and final scoring reuse the
saved mode in both tile sizes. Keep the final set sealed until that choice is fixed.

Each tuning run replaces `tune/report.json` with the selected parameters,
labels, video hashes, detector and evaluation code hash, and results for both tile sizes. Rerun the chosen tuning
configuration last. Evaluate the optional regression split as often as needed.
Neither command opens final videos or labels. Freeze the code revision and
settings before final validation.

## Final validation

Run `python tools/field_clips.py final` once after the detector is frozen.
The command reuses the tuning report, rejects changed code or tuning data, checks
session names and video hashes for overlap, and requires smoke and non-smoke
examples. It writes both tile modes to `final/report.json`. A completed
experiment cannot be scored again through this tool. Use a new
`--root PATH` before the subcommand and fresh final footage for a new study.

Report smoke-window detections, non-smoke clips with alarms, total false
alarms and time to first in-window alarm when onset is known. Each clip's
`locations` lists alert times, full-canvas boxes and which evidence triggered
them. Review these against the images before counting a plume as localized.
Byte hashes catch exact copies only. They cannot detect re-encoded duplicates
or establish that two recordings are independent.
