# BurnWatch AXI4-Stream scoring core

[RTL](burnwatch_axis.sv) · [Testbench](tb_axis.sv) · [Simulation log](reports/axis_sim.txt) · [CI run](https://github.com/shiventaparia/Burnwatch-FPGA/actions/runs/49989986875)

This optional top connects the handwritten core to two 32-bit packet streams.
It uses one clock and one outstanding frame. It exposes the existing scalar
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
latches `protocol_error`. Input acceptance stops and no result is issued.
Reset the source, receiver and core together, discard partial transfers and
restart at pixel zero. A source that stops sending entirely can wait forever.
Use a host timeout and reset the full transfer path before reusing buffers.

## Measured evidence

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

The clock source assumes BUFGCTRL_X0Y0. The 124 inputs and 83 outputs have
no parent I/O delays. ZPS7-1 is the only DRC warning because PS7 is absent.
The OOC build produces a checkpoint under `runs/rtl/axis_ooc`. A board overlay
still needs a processor control interface, DMA, DDR, system timing and a bitstream.
For a future simple DMA design use 32-bit streams, a length field of at least
22 bits and a receive buffer of 3,600 bytes. Arm receive before sending the
3,686,400-byte input. Compare the first returned packet and status with
the same golden vectors before benchmarking live video.
