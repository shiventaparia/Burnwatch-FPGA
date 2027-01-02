# BurnWatch FPGA

FPGA design and verification by **[Shiven Taparia](https://github.com/shiventaparia)** · [Project credits](docs/credits.md) · [MIT license](LICENSE)

[![BurnWatch regression](https://github.com/shiventaparia/Burnwatch-FPGA/actions/workflows/rtl.yml/badge.svg)](https://github.com/shiventaparia/Burnwatch-FPGA/actions/workflows/rtl.yml)
[Quick start](START-HERE.md) · [Video results](docs/regression/README.md) · [Field recorder](docs/field-validation.md) · [AXI register map](overlays/rtl_sim/AXIS.md) · [Board checks](device/README.md)

BurnWatch looks for rising or spreading smoke-like regions in fixed-camera video. A Python reference model and a handwritten SystemVerilog accelerator score changes in texture, brightness and saturation across an 80 × 45 grid. A suspect event saves an annotated JPEG and a line of JSON for review.

**Current status** — The software runs locally. The RTL wrapper meets 100 MHz internal timing in Vivado, and the Zynq block design passes a connectivity check. The PYNQ-Z2 bitstream and physical board still need verification. The detector misses smoke and raises false alarms, so treat its output as experimental.

## Try it without a board

```sh
python -m pip install -r requirements/video.txt
python burnwatch.py --demo
```

The synthetic demo processes 48 frames and raises one suspect event at about 7.7 seconds. Open the printed folder under `runs/` to see the image and `events.jsonl`. For your own footage, run `python burnwatch.py --video scene.mp4 --view` or `python burnwatch.py --camera 0 --view`. Press **Q** to stop.

![Synthetic smoke patch over a checkerboard on the left and the corresponding flagged tiles on the right](docs/golden_test1.png)

*The [first scoring test](tests/test_golden.py) shows which tiles respond to a blurred grey patch. An alert also requires a region to persist, rise or spread, and flicker.*

## Detection checks

The [camera-free regression](tools/synthetic_regression.py) checks two tile sizes on four artificial scenes. Both modes reject a travelling object, a short flash and an empty scene while detecting a rising patch with a stationary base. The [field recorder](docs/field-validation.md) keeps tuning, regression and final sessions separate. Dedicated fixed-camera validation is pending.

**The default follows the largest eligible region. A larger object can hide smoke.**
Use `--multi-region` to retain every eligible track or try
`python burnwatch.py --video scene.mp4 --hybrid --view`. The [hybrid tracker](detector/README.md#hybrid)
checks that the region expands over time and looks for sustained local
flicker in smaller tracks. On [32 public clips](docs/regression/README.md#public-clips)
it matched multi-region's smoke-clip alarm count and the default's false-alarm
count. It remains opt-in pending independent field validation.

Try `python burnwatch.py --video scene.mp4 --plume --view` for the
[experimental plume mode](detector/README.md#plume). It checks for smoke
above a changing warm source and verifies hybrid candidates against the
video. The latest [first-alert review](docs/regression/README.md#plume-localization)
found the smoke above the street in `case2_house`. Some boxes still include
background. These 32 clips informed development, so the zero false alarms
in this short replay cannot predict performance on new footage.

| Tile size | Tracker | Smoke clips missed | Non-smoke clips with an alarm |
|---|---|---:|---:|
| 8 × 8 | Largest only (default) | 2 / 8 | 7 / 24 |
| 8 × 8 | Multi-region | 1 / 8 | 15 / 24 |
| 8 × 8 | Hybrid | 1 / 8 | 7 / 24 |
| 8 × 8 | Plume | 0 / 8 | 0 / 24 |
| 16 × 16 | Largest only (default) | 3 / 8 | 5 / 24 |
| 16 × 16 | Multi-region | 1 / 8 | 14 / 24 |
| 16 × 16 | Hybrid | 1 / 8 | 5 / 24 |
| 16 × 16 | Plume | 0 / 8 | 0 / 24 |

A miss means no alarm anywhere in a smoke-labelled clip. A box may land away from smoke. These clips lack measured smoke onset times, so they cannot establish detection delay. See [per-clip alarm times](docs/regression/trackers.csv) and the separate [28-clip tuning set](docs/test_table.md).

## How it works

1. The [shared pipeline](detector/pipeline.py) samples about three frames per second of source time. Live capture, clip evaluation and replay use the same tracking and alert logic.
2. The [integer scorer](detector/golden.py) compares each tile against its background. A large scene-wide change suppresses detection for that frame. See the [datapath](docs/fpga_datapath.svg).
3. The [tracker](detector/regions.py) checks whether part of the region remains active and flickers in place as the region grows or rises. The [state machine](detector/state.py) limits repeat uploads and can re-arm after a missing verdict once the region has cleared. [Cloud verification](cloud/README.md) is optional.

## FPGA verification

The [AXI4-Stream core](overlays/rtl_sim/AXIS.md) accepts 921,600 packed RGB words and returns 3,600 scores in 900 words. AXI4-Lite exposes the tuning registers, status and interrupts. If pixels stop arriving, the driver can cancel the incomplete frame and retry once while retaining the learned background.

| Check | Evidence |
|---|---|
| Arithmetic | The [standalone and stream run](https://github.com/shiventaparia/Burnwatch-FPGA/actions/runs/52294633362/job/161726335666) matched 432,000 standalone scores across 120 synthetic frames and 144,000 scores across 40 stalled transfers of full frames. |
| Stream and register control | The [AXI4-Lite run](https://github.com/shiventaparia/Burnwatch-FPGA/actions/runs/52294633362/job/161726336040) matched 259,200 more scores across 72 frames and recovered from 15 software aborts and 18 malformed packets. [Formal checks](formal/README.md) cover handshake properties. |
| Routed RTL wrapper | Vivado 2022.2 on xc7z020clg400-1 reports [setup +1.211 ns and hold +0.044 ns](overlays/rtl_sim/reports/axil_timing_summary.rpt) at 100 MHz. [Utilization](overlays/rtl_sim/reports/axil_utilization.rpt) is 1,327 LUTs, 1,234 registers, 13.5 BRAM tiles and 2 DSPs. |
| System integration | The [PYNQ-Z2 design](overlays/build_axis_pynq.tcl) connects the Zynq processor, AXI DMA and handwritten RTL. The [board checker](device/README.md) supports both this path and the separate [Vitis HLS](hls/README.md) overlay. |

Internal timing excludes board I/O and DDR transfers. The [ZedBoard VIO project](zedboard/README.md) is a separate hardware demonstration.

## Reproduce the checks

```sh
python -m pip install -r requirements-laptop.txt
python -m pytest -q
```

On Linux with Verilator 5, make and a C++ toolchain, run the following from the repository root. Allow about 1 GB for generated vectors and builds.

```sh
python tools/verify_rtl.py
python tools/verify_axil.py
python board_check.py runs/rtl/vectors/synthetic-u3 --reference --report runs/reference.json
```

See [Vivado commands and reports](overlays/rtl_sim/AXIS.md), [public clip reproduction](docs/heldout/RESULTS.md), and [wire formats](docs/contracts.md).

All source needed for the build is included. See [pinned environments](requirements/README.md) and [project credits](docs/credits.md).
