# PYNQ-Z2 hardware validation

Load one overlay at a time. The base HDMI overlay feeds the ARM reference scorer. The HLS overlay reads packed RGB frames from DDR. The [handwritten RTL overlay](../overlays/rtl_sim/AXIS.md) uses AXI DMA and a separate register map.

## Compare the board against the reference

Build either the [RTL overlay](../START-HERE.md#build-the-handwritten-rtl-overlay) or [HLS overlay](../START-HERE.md#build-the-memory-fed-fpga-accelerator). Review timing.rpt, utilization.rpt, clocks.rpt and drc.rpt in the build directory before loading it. Check setup, hold, unconstrained paths and clock interactions. Board validation is pending.

On the laptop, generate a 40-frame sequence. The test inserts a lighting change at frame 20, resets at frames 0 and 30 and skips 26 baseline updates.

~~~sh
python tools/dump_golden.py --synthetic --update-every 3 --reset-at 0,30 --name synthetic-u3
python board_check.py testdata/golden/synthetic-u3 --reference --report runs/reference.json
~~~

Copy the project, the generated testdata/golden/synthetic-u3 directory (about 150 MB) and the matching `.bit` and `.hwh` pair to the board. Run the reference and the command for the overlay you built from the project root.

~~~sh
bash device/run.sh board_check.py testdata/golden/synthetic-u3 --reference --report runs/arm.json
bash device/run.sh board_check.py testdata/golden/synthetic-u3 --rtl-bit overlays/build_axis/burnwatch_axis.bit --report runs/rtl.json
bash device/run.sh board_check.py testdata/golden/synthetic-u3 --bit overlays/build/burnwatch.bit --report runs/pl.json
~~~

Check that both runs pass, their vector hashes match, and each reports 144,000 tile scores. Hardware runs also verify the frame counter at offset 0x28 for RTL or 0xA0 for HLS and record hashes for both overlay files. A failure returns a nonzero exit code and records the first error. A mismatch at tile [y,x] corresponds to pixel origin (16x,16y).

Compare median and p95 step times on the same board. The PL measurement includes pixel packing, cache maintenance, control writes, polling and readback. It excludes file loading, comparison and region tracking. Use the full timing arrays to inspect outliers. Keep the two JSON reports and Vivado reports with the build revision.

## HDMI input check

The following check uses the base overlay separately. Run it from this repository on the PYNQ.

1. **Cable:** laptop HDMI out → the board's **HDMI IN** port (not HDMI OUT).
2. **Laptop display settings:** select the new display, choose **Extend these displays**, resolution **1280 × 720**, and under Advanced display a refresh rate of **60 Hz**.
3. **Laptop:** find the camera and the 1280 × 720 display, then show the feed full screen on it:
   ```bash
   python tools/camfeed.py --list
   python tools/camfeed.py --camera 1 --monitor 2
   ```
   Keys in the feed window: `q` quit, `b` black frame, `space` pause. The window never shows text, because the board analyses it.
4. **Board:** `configure()` blocks until HDMI locks, so start this only once the feed is on screen:
   ```bash
   cd ~/burnwatch && bash device/run.sh device/hdmi_check.py
   ```
   Expect `locked: VideoMode: width=1280 height=720 bpp=24`, a readframe rate near 60 fps, and 3 PNGs in `/home/xilinx/burnwatch/frames/`.
5. **Look at the frames** on the laptop:
   ```bash
   scp "xilinx@<pynq-ip>:/home/xilinx/burnwatch/frames/*.png" .
   ```

The HDMI check proves input capture only. It does not prove smoke detection, FPGA acceleration, cloud upload or board-level end-to-end behavior.

## Troubleshooting

For the handwritten RTL, pair this driver with a version 2 bitstream and matching HWH. It checks register `0x2C` for `0x42570002` before allocating buffers. An old overlay must be rebuilt. See [stalled input recovery](../overlays/rtl_sim/AXIS.md#stalled-input-recovery) for timeout handling and limits.

- **Stuck at "configure() BLOCKS"**: there's no lock. The laptop output must be exactly 1280 × 720 @ 60 Hz. Press `Ctrl-C`; if that doesn't return, `sudo pkill -f hdmi_check` from a second SSH session.
- **Extend, not Duplicate.** Duplicate forces the laptop panel's mode onto HDMI and mirrors the desktop into the feed.
- **Try another cable** or another HDMI port/adapter. Turn off HDR and variable refresh rate for that display.
- **Overlay busy:** if a Jupyter notebook holds the base overlay or `hdmi_in`, shut down that kernel first.
- **Colours look wrong:** point the phone at something red. `hdmi_check` prints the mean of each channel, and R should be the largest. If B is, the pixel format isn't `PIXEL_RGB`.
- **`date` must be correct.** The board has no battery-backed clock, and a wrong date breaks TLS to AWS IoT and S3 request signing. Check with `date`, and set it with `sudo date -s "2026-10-10 14:00:00"` if NTP can't reach the internet.
