# BurnWatch FPGA

BurnWatch flags rising or spreading smoke-like regions in fixed-camera video. Its integer reference model scores 3,600 tiles per 1280 × 720 frame using changes in edge strength, luminance and saturation. The runtime suppresses global scene changes and saves an annotated JPEG for each suspect event.

## Run

Install NumPy and OpenCV, then run `python burnwatch.py --demo`. For recordings, cameras, PYNQ HDMI input and optional cloud delivery, see the [quick start](START-HERE.md).

## Components

| Component | Implementation and validation |
|---|---|
| Video runtime | Camera, file and deterministic demo inputs, persistent region tracking, JSONL event logs and annotated JPEG evidence. |
| PYNQ-Z2 | Base overlay HDMI capture feeds the ARM reference model. Board validation is pending. A memory-fed overlay build script and AXI driver are included for video and USB-camera inputs. Bitstream generation and on-board validation are pending. |
| FPGA datapath | [Vitis HLS](hls/README.md), [standalone RTL and implementation reports](overlays/rtl_sim/README.md), and a [ZedBoard VIO project](zedboard/README.md). |
| Optional AWS delivery | Uploads original suspect frames to S3. Lambda requests a Qwen2.5-VL-7B-Instruct verdict, writes a DynamoDB item, publishes an IoT verdict and requests an SNS alert for confirmed labels. Tests exercise this path with mocked service clients. |
| Design | [Wire formats and fixed-point specification](docs/contracts.md), [architecture diagrams](docs/README.md) and [project plan](BUILD_PLAN.md). |

## Validation

Run `python -m pip install -r requirements-laptop.txt` and `python -m pytest -q` from the repository root. The synthetic demo exercises the detector and evidence writer. Field accuracy, live cloud delivery and end-to-end hardware performance require measurements with the target installation.

The live runner uses the collaboration's region tracker (persistence, growth or rise, and score fluctuation). Its offline state machine, clip evaluator, replay viewer and labelled results are included. The [original 28-clip evaluation](docs/test_table.md) recorded suspects in 8 of 19 smoke clips and 2 of 9 negative clips. These are offline results from the shared project. The source videos are distributed separately.

The complete collaborative revision is pinned as a Git submodule at `upstream/Burnwatch`. Run `git submodule update --init` to check out its original files and history alongside this version.

Developed from the [original BurnWatch project](https://github.com/sushant-mishra-dtu/Burnwatch). See [LICENSE](LICENSE).
