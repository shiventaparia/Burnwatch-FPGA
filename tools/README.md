# tools/

Implemented utilities:

| File | What it does |
|---|---|
| `camfeed.py` | Opens a webcam or clip, letterboxes to 1280×720 and displays it full-screen on a selected monitor |
| `contracts.py` | Shared MQTT/S3/UDP/RGB-packing constants and helpers |
| `dump_golden.py` | Generates deterministic synthetic, clip or PNG golden vectors and state dumps |
| `gen_header.py` | Generates/checks `hls/config.h` from `detector/config.py` |
| `eval_clips.py` | Runs golden (ARM-fast) + regions + state offline on every clip in `testdata/labels.csv` and writes `docs/test_table.md`; `--sweep` for parameter grids, `--snapshots` saves each SUSPECT frame |
| `replay_viewer.py` | Plays a clip with the tile heat map, region box and state badge; `--save` writes an annotated video instead |
| `fetch_public_clips.py` | Downloads the 32 public clips from pinned revisions into the ignored `testdata/clips/` directory |
| `heldout_eval.py` | Reports public regression alarms and locations for either tile size. Use `--multi-region`, `--hybrid` or `--plume` to select a tracker. |
| `compare_trackers.py` | Replays the same public samples in four modes, verifies previous alarm times and measures CPU time. Use `--locations PATH` for a CSV of boxes. |
| `verify_rtl.py` | Generates fixtures and compares standalone and AXI4-Stream scores with the reference under Verilator |
| `verify_axil.py` | Tests register access, interrupts, stalled transfers, malformed packets and baseline recovery |
| `synthetic_regression.py` | Generates and checks four artificial scenes. Use `--hybrid` for seven scenes under `runs/synthetic/regression/hybrid/`. |
| `field_clips.py` | Captures silent real video and evaluates disjoint tuning, regression and final sessions |

Use `--set MULTI_REGION=1`, `--set HYBRID=1` or `--set PLUME=1` with `eval_clips.py`, `replay_viewer.py` or
`field_clips.py tune`. The default is `0`. The tuning evaluator also accepts
`--sweep MULTI_REGION=0,1`. Existing manual reviews refer to single-region
boxes. Review each tracker's snapshots separately.

See the [public clip commands](../docs/heldout/RESULTS.md#reproduce), [hardware checks](../overlays/rtl_sim/AXIS.md) and [board replay](../device/README.md).
