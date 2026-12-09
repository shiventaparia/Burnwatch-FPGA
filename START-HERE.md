# Run BurnWatch locally

From this folder, install the two runtime dependencies with `python -m pip install numpy opencv-python`.

| Input | Command |
|---|---|
| Synthetic rising grey patch | `python burnwatch.py --demo` |
| USB or laptop camera | `python burnwatch.py --camera 0 --view` |
| Recorded clip | `python burnwatch.py --video "C:\videos\scene.mp4" --view` |

Keep the camera fixed and start with a clear view so the reference model can learn the background. Press Q in the preview to stop. Omit --view for batch processing. Every run creates its own folder under runs with an events.jsonl log and one annotated JPEG per suspect event. Timestamps are seconds from the start of the input. Choose a different results directory with --output.

The local runner uses the project integer tile scorer, suppresses output on global changes, and looks for a connected region that persists for six seconds and rises or spreads. Repeat snapshots are limited to one per two minutes. Review each snapshot yourself. The synthetic demo exercises the software path. It does not measure smoke detection accuracy. The original README documents the hardware and cloud components and their verification status.

## PYNQ and cloud operation

On PYNQ-Z2, connect a 720p HDMI source to HDMI IN and run `bash device/run.sh burnwatch.py --hdmi`. The base overlay captures frames and the ARM processor scores them. The standalone HLS and RTL designs have separate build instructions.

For AWS delivery, install boto3, deploy the existing SAM stack, confirm the SNS subscription and configure the device IAM credentials. Add `--bucket YOUR_STACK_BUCKET --camera-id rwa-gate-2` to the live input command. Evidence is saved locally before upload. Use a separate camera ID for each device. An upload failure stops the runner and leaves local evidence on disk.

The S3-triggered Lambda uses the Qwen2.5-VL-7B-Instruct vision model, stores the result in DynamoDB, publishes the verdict over IoT and requests an SNS alert for a confirmed label. Delivery is at least once, so a retried invocation can repeat an alert. The local preview shows detector state only. Configure the model endpoint as described in [cloud setup](cloud/README.md). Cloud deployment, camera calibration and real-board testing require the target environment.

## Build the memory-fed FPGA accelerator

With PYNQ-Z2 board definitions installed in Vivado and the Xilinx tools on PATH, run the following from the project root. Use a fresh build directory. In PowerShell:

~~~powershell
$env:BW_HLS_STEPS = "csynth export"
vitis_hls -f hls/run_hls.tcl
vivado -mode batch -source overlays/build_pynq.tcl
~~~

Copy `overlays/build/burnwatch.bit` and `burnwatch.hwh` together to the PYNQ. Run `bash device/run.sh burnwatch.py --demo --pl-bit /path/to/burnwatch.bit`. Use the same option with --video or --camera. HDMI input uses the separate base overlay. The combined live HDMI and PL datapath still requires hardware integration. The generated overlay and timing must be checked on the target toolchain before use.
