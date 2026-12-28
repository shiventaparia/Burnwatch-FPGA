# Formal proofs

AXI4-Lite and AXI4-Stream handshake properties of `burnwatch_axil`, proved by k-induction. The scoring core is a
stub with arbitrary behaviour, so nothing here proves the scores (the golden regressions cover those).

    pip install yowasp-yosys z3-solver
    cd formal && yowasp-sby -f axil.sby --yosys yowasp-yosys --smtbmc yowasp-yosys-smtbmc
