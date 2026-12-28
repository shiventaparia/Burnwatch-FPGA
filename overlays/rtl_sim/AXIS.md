# BurnWatch AXI4-Stream scoring core

[RTL](burnwatch_axis.sv) · [Testbench](tb_axis.sv) · [Simulation log](reports/axis_sim.txt) · [CI run](https://github.com/shiventaparia/Burnwatch-FPGA/actions/runs/49989986875)

This optional top connects the handwritten core to two 32-bit packet streams.
It uses one clock and one outstanding frame. `burnwatch_axis` exposes the scalar
parameters as pins. The separate HLS driver and register map stay unchanged.

## Transfer contract

| Direction | Bytes | 32-bit transfers | Packing |
|---|---:|---:|---|
| Input | 3,686,400 | 921,600 | R in bits 7–0, G in 15–8, B in 23–16, padding in 31–24 |
| Output | 3,600 | 900 | Tile 4n in bits 7–0 through tile 4n+3 in 31–24 |

1. Assert active-low synchronous `ap_rst_n` across a rising clock edge at startup.
   Release it, wait for `ap_idle`, present configuration and pulse `ap_start`
   for one clock. A start while busy is ignored. Use the separate `reset`
   flag to reinitialize baselines on a valid frame.
2. A beat transfers only when TVALID and TREADY are both high at a rising edge.
   Keep payload and sidebands unchanged while stalled. Use TKEEP = 0xF
   throughout. Assert TLAST only on the final transfer of each **frame**.
   Video sources that mark line ends need a packetizer.
3. Pixel counters advance only on transfers. Previously accepted pixels keep
   moving through the Sobel window. A missing input beat adds one cycle.
4. A 900-word on-chip buffer captures the entire non-stallable score burst.
   Readout begins after scoring completes. The receiver can stall even on
   the last word. No new frame is accepted until that word transfers.
5. Sample gate, changed count and frame count on `ap_done`. This pulse follows
   the final output handshake. Frame state updates at internal completion,
   before the receiver necessarily finishes.

Early or absent TLAST on the expected last beat, or any partial input word,
latches `protocol_error`. Input acceptance stops, the frame is dropped and no
result is issued. Recover by resetting the DMA (discarding partial transfers),
then pulsing `clear_error`; restart at pixel zero. Learned baselines and the frame
count are kept. Asserting `ap_rst_n` instead wipes them. A source that stops
sending entirely can wait forever; there is no software abort for that case yet,
so the host must time out and reload the overlay.

## AXI4-Lite wrapper

`burnwatch_axil` puts these registers around the stream core; `burnwatch_top.v`
is its block-design top. Driver: `device/axis_engine.py`.

| Offset | Register | Bits |
|---|---|---|
| 0x00 | CTRL (write) | 0 start, 1 clear_error; self-clearing |
| 0x04 | STATUS | 0 idle, 1 done, 2 protocol error, 3 gate |
| 0x08 | IRQ_EN | 0 done, 1 error |
| 0x0C | IRQ_STATUS | 0 done, 1 error; write 1 to clear |
| 0x10 | FLAGS | 0 reset, 1 update_this_frame |
| 0x14 | K | 3:0 k_slow, 11:8 k_fast |
| 0x18 | WEIGHTS | 7:0 w_edge, 15:8 w_grey, 20:16 score_shift |
| 0x1C | THRESH | 7:0 t_flag, 15:8 sat_max, 31:16 sat_tol |
| 0x20 | GATE | 15:0 t_global, 27:16 gate_tiles |
| 0x24 | CHANGED | tiles changed in the last frame |
| 0x28 | FRAMES | frames since baseline reset |
| 0x2C | VERSION | 0x42570001 |

Tests: `python tools/verify_axil.py` (golden frames, random registers and stalls,
faulty packets). Handshake proofs: [formal](../../formal/README.md). Block design:
`overlays/build_axis_pynq.tcl`, which has **never been run**.

## Measured evidence

These reports are from the RTL **before** the abort path and AXI4-Lite wrapper
were added. They do not describe the current design.

Vivado 2022.2, xc7z020clg400-1, 10 ns, out-of-context implementation of
`burnwatch_axis` including the scoring engine and score memory.

| Metric | Post-route |
|---|---:|
| Setup slack | +1.617 ns |
| Hold slack | +0.058 ns |
| Pulse-width slack | +3.750 ns |
| Failing setup / hold endpoints | 0 / 0 |
| Unconstrained internal endpoints | 0 |
| Fully routed / routable nets | 1,998 / 1,998 |
| Slice LUTs / flip-flops | 1,133 / 1,031 |
| Block RAM tiles / DSPs | 13.5 / 2 |

[Timing](reports/axis_timing_summary.rpt) · [Utilization](reports/axis_utilization.rpt) · [Routing](reports/axis_route_status.rpt) · [DRC](reports/axis_drc.rpt) · [Batch result](reports/axis_result.txt)

The standalone and streaming tops were routed independently. Placement
affects slack. The streaming top uses one more BRAM tile than the fixed-rate
build. Report headers omit local paths and host names.

Run from the repository root in the relevant environments.

```sh
python tools/verify_rtl.py
vivado -mode batch -source overlays/rtl_sim/implement_axis_ooc.tcl
```

The Verilator regression replays 40 frames from synthetic-u3 under a
fixed-seed pattern of input gaps and output stalls. It checks 144,000 scores,
byte order, packet boundaries, frame status, three bad packets and a hard
reset during a stalled response. Stall totals include the interrupted transfer.
Five simulation assertions cover stalled payloads, completion, stream
exclusion and sticky faults. These are simulation checks, not formal proofs.

## PYNQ-Z2 integration boundary

The reports above are out-of-context builds of `burnwatch_axis` alone. The full
overlay (PS7, DMA, DDR, system timing, bitstream) has not been built or tested.
