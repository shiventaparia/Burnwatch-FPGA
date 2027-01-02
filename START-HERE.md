# Run BurnWatch locally

From this folder, install the two runtime dependencies with `python -m pip install -r requirements/video.txt`. The [CI environment](requirements/README.md) uses Python 3.12.

| Input | Command |
|---|---|
| Synthetic rising grey patch | `python burnwatch.py --demo` |
| USB or laptop camera | `python burnwatch.py --camera 0 --view` |
| Recorded clip | `python burnwatch.py --video "C:\videos\scene.mp4" --view` |

**Tracking choice.** The default follows the largest eligible region. A larger
object can interrupt a smaller smoke track. To follow all eligible regions,
append `--multi-region` to any command above. That setting raised alarms on
more smoke and non-smoke clips in the [public comparison](docs/regression/README.md#public-clips).
Use `--hybrid` to keep secondary tracks while checking for a sustained
source in the same area. To add an experimental check for smoke above
visible flames, try `python burnwatch.py --video scene.mp4 --plume --view`.
Choose just one tracker. In plume mode the event log identifies the
evidence as `plume` for a colour-based location, `aligned` for a box
refined relative to a moving source or `scores` for a verified hybrid
track. The score still measures the original tile response and can
be low even on a visible plume.

```sh
python tools/synthetic_regression.py --hybrid
python burnwatch.py --video runs/synthetic/regression/hybrid/distractor.avi --hybrid
```

The example saves one alert around the growing patch on the right while
a larger object moves on the left. This is a generated scene.

Run `python tools/synthetic_regression.py` for a camera-free check of sustained motion, a brief flash, an empty view and a rising smoke-like patch. See the [field validation guide](docs/field-validation.md) for the separate real-camera recorder and dataset splits.

Keep the camera fixed and start with a clear view so the reference model can learn the background. Press Q in the preview to stop. Omit --view for batch processing. Every run creates its own folder under runs with an events.jsonl log and one annotated JPEG per suspect event. Timestamps are seconds from the start of the input. Choose a different results directory with --output.

The runner samples about 3 frames per second of source time. The default software scorer uses 640 × 360 inputs. Both FPGA paths use 1280 × 720. The tracker looks for a flickering region that persists for six seconds and rises or spreads. Global scene changes suppress detection. A warning appears if the source falls behind.

The runner saves at most one suspect per camera every two minutes during a run. Without a verdict, it waits 90 seconds, then requires the region to remain absent for 60 seconds before re-arming. The preview shows local detector state. Review each image yourself.

## PYNQ and cloud operation

On PYNQ-Z2, connect a 720p HDMI source to HDMI IN and run `bash device/run.sh burnwatch.py --hdmi`. The base overlay captures frames and the ARM processor scores them. The standalone HLS and RTL designs have separate build instructions.

For AWS delivery, install boto3, deploy the existing SAM stack, confirm the SNS subscription and configure the device IAM credentials. Add `--bucket YOUR_STACK_BUCKET --camera-id rwa-gate-2` to the live input command. Evidence is saved locally before upload. Use a separate camera ID for each device. An upload failure stops the runner and leaves local evidence on disk.

The S3-triggered Lambda uses the Qwen3.5-9B vision model, stores the result in DynamoDB, publishes the verdict over IoT and requests an SNS alert for a confirmed label. Delivery is at least once, so a retried invocation can repeat an alert. The local preview shows detector state only. Configure the model endpoint as described in [cloud setup](cloud/README.md). Cloud deployment, camera calibration and real-board testing require the target environment.

## Build the handwritten RTL overlay

Run the connectivity check first. With the TUL PYNQ-Z2 board files installed, the second command requests a full implementation. Choose a fresh short output path with `BW_AXIS_WORK` if needed on Windows. The default full build directory is `overlays/build_axis/`.

```sh
vivado -mode batch -source overlays/build_axis_pynq.tcl -tclargs validate
vivado -mode batch -source overlays/build_axis_pynq.tcl
```

The connectivity check passed in Vivado 2022.2 without a board preset. The full build and board test remain pending. Review timing and DRC, then copy `burnwatch_axis.bit` and `burnwatch_axis.hwh` together to the board. Follow the [vector comparison](device/README.md) before running `bash device/run.sh burnwatch.py --demo --rtl-bit /path/to/burnwatch_axis.bit`. Use a USB camera or a file for live testing. The HDMI base overlay occupies the same programmable logic.

## Build the memory-fed FPGA accelerator

This separate path uses Vitis HLS and the `--pl-bit` option.

With PYNQ-Z2 board definitions installed in Vivado and the Xilinx tools on PATH, run the following from the project root. Use a fresh build directory. In PowerShell:

~~~powershell
$env:BW_HLS_STEPS = "csynth export"
vitis_hls -f hls/run_hls.tcl
vivado -mode batch -source overlays/build_pynq.tcl
~~~

Copy `overlays/build/burnwatch.bit` and `burnwatch.hwh` together to the PYNQ. Run `bash device/run.sh burnwatch.py --demo --pl-bit /path/to/burnwatch.bit`. Use the same option with --video or --camera. HDMI input uses the separate base overlay. The combined live HDMI and PL datapath still requires hardware integration. The generated overlay and timing must be checked on the target toolchain before use.
