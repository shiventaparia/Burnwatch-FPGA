// Formal harness for bw_tile_sum (forwarding, bypass, first-sample overwrite and readback).
// The symbolic-address invariants live inside bw_tile_sum under `ifdef FORMAL.
module tile_sum_formal (input wire clk);
    (* anyseq *) wire rst_n, first_sample, valid;
    (* anyseq *) wire [11:0] index, addr;
    (* anyseq *) wire [7:0] value;
    wire [15:0] read_data;

    bw_tile_sum dut (.*);
endmodule
