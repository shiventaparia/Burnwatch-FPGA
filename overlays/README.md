# overlays/

The final PYNQ overlay location. A deployable PYNQ build should provide a matching pair:

```text
overlays/<name>.bit
overlays/<name>.hwh
```

| Path | Build script | Run option |
|---|---|---|
| Handwritten RTL with AXI DMA | [build_axis_pynq.tcl](build_axis_pynq.tcl) | `--rtl-bit overlays/build_axis/burnwatch_axis.bit` |
| Vitis HLS with direct memory access | [build_pynq.tcl](build_pynq.tcl) | `--pl-bit overlays/build/burnwatch.bit` |

No final bitstream pair is checked in. The [current RTL reports](rtl_sim/AXIS.md) cover internal timing. The board-independent connectivity check includes the processor and DMA. See the [quick start](../START-HERE.md) for build instructions and [board verification](../device/README.md) for the outstanding tests.
