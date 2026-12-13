# Standalone scoring core at 100 MHz

Vivado 2022.2 closed internal timing after routing on xc7z020clg400-1
with the original 10.000 ns clock and BUFGCTRL_X0Y0 parent clock assumption.
The run used no false paths, multicycle exceptions or clock relaxation.

| Metric | [Earlier core](https://github.com/shiventaparia/Burnwatch-FPGA/blob/af8d6b8bca062af38feb44066862fdf7bbbb2ded/overlays/rtl_sim/OOC_VALIDATION.md) | Pipelined core |
|---|---:|---:|
| Vivado | 2022.1 | 2022.2 |
| Setup WNS | −20.092 ns | +0.527 ns |
| Setup TNS | −311,408.031 ns | 0 ns |
| Failing setup endpoints | 52,834 | 0 |
| Hold WHS | +0.008 ns | +0.054 ns |
| Failing hold endpoints | 0 | 0 |
| Worst setup logic levels | 33 | 11 |
| Slice LUTs | 12,708 | 1,250 |
| Flip-flops | 1,005 | 792 |
| BRAM tiles | 0 | 18.5 |
| DSPs | 7 | 2 |
| Max simulated cycles per frame | 928,802 | 950,411 |

All 1,923 routable nets were fully routed with zero routing errors.
Vivado reported zero unconstrained internal endpoints, zero total hold
violation and +3.750 ns worst pulse-width slack.

The previous critical path crossed baseline memory, score arithmetic and
write enable in one clock. Synchronous memories and seven cycles per tile
separate those operations. The new worst setup path runs from the luma
baseline RAM to the changed-tile counter enable, with 9.168 ns data delay.
The scan still accepts one pixel per clock. The price is 21,609 additional
cycles per frame and more block RAM.

## Verification and reproduction

[Verilator 5.054 regression](https://github.com/shiventaparia/Burnwatch-FPGA/actions/runs/49153369239) ran with
`-Werror-WIDTH` and zero width diagnostics. Across 120 synthetic frames,
432,000 scores matched the golden model. See the [per-frame log](reports/verilator_extended.txt).
The bench also checks score address coverage, changed count, gate, frame
count and saved baseline state when present. This is RTL simulation.
The older XSim and synthesis reports describe the previous revision.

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

Source revision `0c0b284e5a7f46f48f77b24a09ea6726ceb77ffa`. SHA-256 of tile_engine.sv with LF endings
`bfa0d518b67fde925cfc4e258401dc74302c0a3405f4eeb087fa7dede0a91411`.

## Boundary of this result

The single DRC warning (ZPS7-1) concerns the missing PS7 block in the
isolated core. The 117 inputs and 88 outputs have no external delay constraints.
The parent design must provide the clock, partition connections and real
interface constraints. The top byte of each RGB word is unused by design.
Full PS/AXI timing, DDR, the separate HLS overlay, a board bitstream and
measured video throughput remain outside this run.
