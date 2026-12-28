# BurnWatch AXI4-Stream scoring core

[RTL](burnwatch_axis.sv) · [Testbench](tb_axis.sv) · [Historical simulation log](reports/axis_sim.txt) · [Abort and recovery checks](https://github.com/shiventaparia/Burnwatch-FPGA/actions/runs/52294633362)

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
then pulsing `clear_error`. Restart at pixel zero. Learned baselines, the previous
gate and the frame count are kept. Asserting `ap_rst_n` wipes them.

### Stalled input recovery

The version 2 [driver](../../device/axis_engine.py) waits up to five seconds for
DONE or ERROR. On timeout it writes `0x04` to CTRL. The wrapper accepts this
request only during pixel input, including a stall before the first pixel.

1. An accepted abort latches ERROR, blocks new input and issues no scores. A
   requested baseline reset stays pending until a complete frame is processed.
2. After ERROR, reset the DMA to discard partial transfers. Restart both
   channels, pulse CLEAR_ERROR, acknowledge IRQ_STATUS and verify IDLE.
3. The driver retries the identical frame and flags once. A second acknowledged
   stall raises `InputFrameDropped`, a `TimeoutError` subclass, after recovery.
   The live runner discards the incomplete track, keeps the learned background
   and continues. Board replay treats every dropped test frame as a failure.

An abort during scoring or output is ignored. If DONE wins the race, the
driver consumes the result exactly once. It never retries an already scored
frame. An unacknowledged abort, failed DMA reset or stuck output leaves the
buffers marked active. Reload the overlay before reuse in these cases.

## AXI4-Lite wrapper

`burnwatch_axil` puts these registers around the stream core; `burnwatch_top.v`
is its block-design top. Driver: `device/axis_engine.py`.

| Offset | Register | Bits |
|---|---|---|
| 0x00 | CTRL (write) | 0 start, 1 clear_error, 2 abort_input (pulses) |
| 0x04 | STATUS | 0 idle, 1 done, 2 packet error or accepted abort, 3 gate |
| 0x08 | IRQ_EN | 0 done, 1 error |
| 0x0C | IRQ_STATUS | 0 done, 1 error; write 1 to clear |
| 0x10 | FLAGS | 0 reset, 1 update_this_frame |
| 0x14 | K | 3:0 k_slow, 11:8 k_fast |
| 0x18 | WEIGHTS | 7:0 w_edge, 15:8 w_grey, 20:16 score_shift |
| 0x1C | THRESH | 7:0 t_flag, 15:8 sat_max, 31:16 sat_tol |
| 0x20 | GATE | 15:0 t_global, 27:16 gate_tiles |
| 0x24 | CHANGED | tiles changed in the last frame |
| 0x28 | FRAMES | frames since baseline reset |
| 0x2C | VERSION | 0x42570002 (input abort available) |

Write address and data can arrive in either order. The slave asserts both READY
signals together after observing both VALID signals. A master must hold its
payloads until acceptance. Acknowledge stale interrupts before starting a frame.
STATUS.done stays high until IRQ_STATUS bit 0 is acknowledged.

### Current wrapper verification

The [AXI4-Lite regression](../../tools/verify_axil.py) compares 72 valid frames
(259,200 scores) with Python across three seeds. It injects malformed packets
and stalls at zero pixels, random partial lengths and one pixel before the end.
It also checks masked writes, pending reset, previous gate, frame count,
interrupts, late aborts and every output word after recovery.
The [formal checks](../../formal/README.md) cover handshake properties with
the arithmetic core replaced by a stub.

Vivado 2022.2 routed `burnwatch_top` on xc7z020clg400-1 with a 10 ns clock.
The build includes the scoring engine, packet buffers and AXI4-Lite wrapper.

| Metric | Post-route |
|---|---:|
| Setup / hold slack | +1.211 / +0.044 ns |
| Pulse-width slack | +3.750 ns |
| Failing setup / hold endpoints | 0 / 0 |
| Unconstrained internal endpoints | 0 |
| Fully routed / routable nets | 2,237 / 2,237 |
| Slice LUTs / flip-flops | 1,327 / 1,234 |
| Block RAM tiles / DSPs | 13.5 / 2 |

[Timing](reports/axil_timing_summary.rpt) · [Utilization](reports/axil_utilization.rpt) · [Routing](reports/axil_route_status.rpt) · [DRC](reports/axil_drc.rpt) · [Batch result](reports/axil_result.txt)

The standalone build omits the processing system, hence the ZPS7-1 warning.
The 81 inputs and 73 outputs without delay constraints are outside this
internal timing check. Run these commands from the repository root.

```sh
python tools/verify_axil.py
vivado -mode batch -source overlays/rtl_sim/implement_axis_ooc.tcl -tclargs axil
vivado -mode batch -source overlays/build_axis_pynq.tcl -tclargs validate
```

### Earlier stream-only implementation

The following reports predate the abort path and AXI4-Lite wrapper.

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

Vivado 2022.2 passed `validate_bd_design` for the [block design](../build_axis_pynq.tcl)
without a board preset. GP0 controls the DMA and accelerator. MM2S and S2MM
share the HP0 memory port. Vivado propagated the active-low PS reset. Use
single register accesses on the control bus as its low-area SmartConnect
does not support WRAP bursts.

Board-specific DDR configuration, system timing, bitstream generation and
[physical board replay](../../device/README.md) remain unverified.
