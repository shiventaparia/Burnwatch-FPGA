# BurnWatch FPGA

BurnWatch flags rising or spreading smoke-like regions in fixed-camera video. Its integer reference model scores 3,600 tiles per 1280 × 720 frame using changes in edge strength, luminance and saturation. The runtime suppresses global scene changes and saves an annotated JPEG for each suspect event.

## Hardware verification

**[AXI4-Stream accelerator](overlays/rtl_sim/AXIS.md)** accepts a 720p RGB frame with pauses between pixels and returns 3,600 scores in 900 packed words. The stream test replays the sparse-update sequence with randomized stalls and checks invalid packets and reset recovery. The combined RTL passed 100 MHz internal timing after routing in Vivado 2022.2. Integration with the Zynq processor and DMA on hardware remains open.

**432,000 exact tile scores across 120 synthetic frames** in a Verilator simulation of the handwritten SystemVerilog core. The bench also checks each tile address, background state, global-change flag, changed-tile count and frame counter. [Frame-by-frame log](overlays/rtl_sim/reports/verilator_extended.txt) · [Testbench](overlays/rtl_sim/tb_tile_engine.sv) · [Board verification guide](device/README.md)

| 40-frame sequence | What it exercises | Result |
|---|---|---|
| Default | Synthetic plume, moving foreground, colour rejection and a lighting step | 144,000 scores matched |
| Sparse updates | Baseline updates every third frame and a second reset at frame 30 | 144,000 scores matched |
| Register overrides | All ten tuning registers changed, including large weights and a different shift | 144,000 scores matched |

**100 MHz internal timing closed** for the [standalone core](overlays/rtl_sim/OOC_VALIDATION.md) in Vivado 2022.2 on xc7z020clg400-1. Post-route setup slack was +1.427 ns and hold slack was +0.055 ns. The pipelined core used 1,104 LUTs and 12.5 BRAM tiles. The [Verilator regression](https://github.com/shiventaparia/Burnwatch-FPGA/actions/runs/49989986875) treats width warnings as errors and recorded **925,217 simulated cycles per frame** with the testbench memory interface. After the raster scan, the core emits all 3,600 scores in consecutive clocks. The testbench also interrupts pixel processing and score writeback to verify reset recovery. Board I/O timing, DDR throughput and the separate HLS-based PYNQ overlay still need hardware validation.

The table measures arithmetic agreement with Python. See [labelled video results](docs/test_table.md) for smoke detection performance.

### Reproduce the hardware checks

With Vivado on PATH, run `vivado -mode batch -source overlays/rtl_sim/implement_core_ooc.tcl` from the repository root. See the [core guide](overlays/rtl_sim/README.md) for reports and checkpoints.

On Linux with Python, NumPy, OpenCV, Verilator 5, make and a C++ toolchain, run the following from the repository root. The regression runs both the standalone and stream testbenches. It generates about 450 MB of vectors under runs/rtl and fails on any mismatch.

~~~sh
python tools/verify_rtl.py
python board_check.py runs/rtl/vectors/synthetic-u3 --reference --report runs/reference.json
~~~

The second command checks fixture replay on the CPU. For the PYNQ test, use the [paired ARM and PL commands](device/README.md) and retain the overlay hashes with the timing reports.

## Run

Install NumPy and OpenCV, then run `python burnwatch.py --demo`. For recordings, cameras, PYNQ HDMI input and optional cloud delivery, see the [quick start](START-HERE.md).

## Components

| Component | Implementation and validation |
|---|---|
| Video runtime | Camera, file and deterministic demo inputs, persistent region tracking, JSONL event logs and annotated JPEG evidence. |
| PYNQ-Z2 | Base overlay HDMI capture feeds the ARM reference model. Board validation is pending. A memory-fed overlay build script and AXI driver are included for video and USB-camera inputs. Bitstream generation and on-board validation are pending. |
| FPGA datapath | [Vitis HLS](hls/README.md), [standalone RTL and implementation reports](overlays/rtl_sim/README.md), and a [ZedBoard VIO project](zedboard/README.md). |
| Optional AWS delivery | Uploads original suspect frames to S3. Lambda requests a Qwen3.5-9B verdict, writes a DynamoDB item, publishes an IoT verdict and requests an SNS alert for confirmed labels. Tests exercise this path with mocked service clients. |
| Design | [Wire formats and fixed-point specification](docs/contracts.md), [architecture diagrams](docs/README.md) and [project plan](BUILD_PLAN.md). |

## Validation

Run `python -m pip install -r requirements-laptop.txt` and `python -m pytest -q` from the repository root. The synthetic demo exercises the detector and evidence writer. Field accuracy, live cloud delivery and end-to-end hardware performance require measurements with the target installation.

The live runner uses the collaboration's region tracker (persistence, growth or rise, and score fluctuation). Its offline state machine, clip evaluator, replay viewer and labelled results are included. The [original 28-clip evaluation](docs/test_table.md) recorded suspects in 8 of 19 smoke clips and 2 of 9 negative clips. These are offline results from the shared project. The source videos are distributed separately.

The complete collaborative revision is pinned as a Git submodule at `upstream/Burnwatch`. Run `git submodule update --init` to check out its original files and history alongside this version.

Developed from the [original BurnWatch project](https://github.com/sushant-mishra-dtu/Burnwatch). See [LICENSE](LICENSE).
