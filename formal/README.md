# Formal proofs

The [formal harness](axil_formal.sv) checks that stalled responses remain stable,
each accepted AXI4-Lite request produces a response, and the wrapper allows one
outstanding response per direction. It also checks write readiness, byte-strobed
configuration registers, `VERSION` and unmapped reads, `CTRL` single-cycle pulses,
`IRQ_STATUS` event-over-clear priority, stream payload stability, TKEEP and TLAST.
The arithmetic core is a stub with arbitrary outputs.

The [accumulator proof](tile_sum_formal.sv) checks `bw_tile_sum` directly with a
symbolic constant tile address, covering first-sample overwrite, back-to-back
same-tile forwarding, non-consecutive memory accumulation and readback after drain.
The [Verilator regressions](../overlays/rtl_sim/AXIS.md) check actual scores.

The [proof and cover jobs](https://github.com/shiventaparia/Burnwatch-FPGA/actions/runs/52294633362/job/161726335929)
passed k-induction and reached all four covers (read, write, stream and interrupt).
Run from the project root in an environment with Python and the installed tools on PATH.

    python -m pip install -r requirements/formal.txt
    cd formal && yowasp-sby -f axil.sby --yosys yowasp-yosys --smtbmc yowasp-yosys-smtbmc
    cd formal && yowasp-sby -f tile_sum.sby --yosys yowasp-yosys --smtbmc yowasp-yosys-smtbmc
