# Standalone scoring core at 100 MHz

This run uses the default fixed-rate input. For the independently routed AXI4-Stream top see [stream results](AXIS.md).

Vivado 2022.2 closed internal timing after routing on xc7z020clg400-1
with the original 10.000 ns clock and BUFGCTRL_X0Y0 parent clock assumption.
The run used no false paths, multicycle exceptions or clock relaxation.

| Metric | [Previous core](https://github.com/shiventaparia/Burnwatch-FPGA/blob/388cee8e32700033020428417fc952c7bcc75c86/overlays/rtl_sim/OOC_VALIDATION.md) | Burst scoring |
|---|---:|---:|
| Vivado | 2022.2 | 2022.2 |
| Setup WNS | +0.527 ns | +1.427 ns |
| Setup TNS | 0 ns | 0 ns |
| Failing setup endpoints | 0 | 0 |
| Hold WHS | +0.054 ns | +0.055 ns |
| Failing hold endpoints | 0 | 0 |
| Worst setup logic levels | 11 | 8 |
| Slice LUTs | 1,250 | 1,104 |
| Flip-flops | 792 | 991 |
| BRAM tiles | 18.5 | 12.5 |
| DSPs | 2 | 2 |
| Tile output interval | 7 clocks | 1 clock |
| Max simulated cycles per frame | 950,411 | 925,217 |

All 1,919 routable nets were fully routed with zero routing errors.
Vivado reported zero unconstrained internal endpoints, zero total hold
violation and +3.750 ns worst pulse-width slack. The worst setup path
runs from the second line buffer to the horizontal Sobel gradient register
with 8.429 ns data delay. Hold slack remains positive with less margin.
Check both setup and hold again after integration.

Each tile initializes on its first sample, saving 3,600 clocks. Overlapping
the seven scoring stages reduces scoring to 3,606 clocks including the pipeline
tail. This saves 25,194 clocks per frame overall (2.65%). Reading the image
accounts for over 99% of remaining cycles. The extra pipeline registers
cost 199 flip-flops while saving 146 LUTs and six block RAM tiles.

## Verification and reproduction

[Verilator 5.054 regression](https://github.com/shiventaparia/Burnwatch-FPGA/actions/runs/49989986875) ran with
`-Werror-WIDTH` and zero width diagnostics. Across 120 synthetic frames,
432,000 scores matched the golden model. See the [per-frame log](reports/verilator_extended.txt).
The bench also checks score address coverage, changed count, gate, frame
count and saved baseline state. It enforces consecutive ordered outputs and exercises mid-frame reset twice. This is RTL simulation.
The older XSim and synthesis reports describe the original pre-pipeline revision.

From the repository root run the following in the appropriate environments.

```sh
python tools/verify_rtl.py
vivado -mode batch -source overlays/rtl_sim/implement_core_ooc.tcl
```

See [requirements and pipeline details](README.md). The Tcl script writes to
`runs/rtl/ooc` and fails on missing or negative internal setup or hold slack.
Inspect [timing](reports/ooc_timing_summary.rpt), [routing](reports/ooc_route_status.rpt),
[utilization](reports/ooc_utilization.rpt), [DRC](reports/ooc_drc.rpt) and
[batch result](reports/ooc_result.txt). Report headers omit local host and directory names.

Source revision `ea5baf445d81789a371090deb819cbcadbc86116`. SHA-256 of tile_engine.sv with LF endings
`7e03c20c0c9c25e3601ca9a30bb4bee0cf3ea7b0879959bc185b9448726be340`.

## Boundary of this result

The single DRC warning (ZPS7-1) concerns the missing PS7 block in the
isolated core. The 117 inputs and 89 outputs have no external delay constraints.
The parent design must provide the clock, partition connections and real
interface constraints. The top byte of each RGB word is unused by design.
Full PS/AXI timing, DDR, the separate HLS overlay, a board bitstream and
measured video throughput remain outside this run.
