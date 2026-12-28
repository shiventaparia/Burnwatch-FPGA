# Project credits

Shiven Taparia develops and maintains BurnWatch FPGA. His work in this
repository includes the [pipelined RTL scorer](../overlays/rtl_sim/tile_engine.sv),
[stream interface](../overlays/rtl_sim/burnwatch_axis.sv), Verilator regression,
Vivado implementation and board verification tools. The [commit history](https://github.com/shiventaparia/Burnwatch-FPGA/commits/main/)
records the development of those components.

The region tracker, labelled evaluation and replay tools incorporate work
from the [BurnWatch collaboration](https://github.com/sushant-mishra-dtu/Burnwatch/tree/fba128412f236f359df8d2e9c5b2527c957fdf46).
That link preserves the previously pinned source revision. The current
build uses the files in this repository and requires no submodule checkout.
The BurnWatch team's copyright and permission notice are in [LICENSE](../LICENSE).

See [video sources](heldout/RESULTS.md#reproduce) for the public benchmark
and [test data](../testdata/README.md) for the earlier FIRESENSE evaluation.
