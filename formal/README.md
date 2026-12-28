# Formal proofs

The [formal harness](axil_formal.sv) checks that stalled responses remain stable,
each accepted AXI4-Lite request produces a response, and the wrapper allows one
outstanding response per direction. It also checks write readiness, stream
payload stability, TKEEP and TLAST. The arithmetic core is a stub with arbitrary
outputs. The [Verilator regressions](../overlays/rtl_sim/AXIS.md) check actual scores.

The [proof and cover jobs](https://github.com/shiventaparia/Burnwatch-FPGA/actions/runs/52294633362/job/161726335929)
passed k-induction and reached all four covers (read, write, stream and interrupt).
Run from the project root in an environment with Python and the installed tools on PATH.

    python -m pip install -r requirements/formal.txt
    cd formal && yowasp-sby -f axil.sby --yosys yowasp-yosys --smtbmc yowasp-yosys-smtbmc
