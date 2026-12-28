// Formal only: the scoring core replaced by arbitrary behaviour, so the proofs cover the AXI logic around it.
module tile_engine #(parameter STREAMING = 0) (
    input wire ap_clk, ap_rst_n, ap_start, abort, reset, update_this_frame, frame_valid,
    output wire ap_idle, ap_done, frame_ready,
    input wire [3:0] k_slow, k_fast,
    input wire [7:0] w_edge, w_grey, t_flag, sat_max,
    input wire [4:0] score_shift,
    input wire [15:0] sat_tol, t_global,
    input wire [11:0] gate_tiles,
    output wire [19:0] frame_addr,
    input wire [31:0] frame_data,
    output wire [7:0] scores,
    output wire [11:0] scores_addr, changed_out,
    output wire scores_valid, gate_out,
    output wire [31:0] frame_count
);
    (* anyseq *) wire any_idle, any_done, any_ready, any_valid, any_gate;
    (* anyseq *) wire [19:0] any_addr;
    (* anyseq *) wire [7:0] any_score;
    (* anyseq *) wire [11:0] any_index, any_changed;
    (* anyseq *) wire [31:0] any_count;
    assign ap_idle = any_idle, ap_done = any_done, frame_ready = any_ready, scores_valid = any_valid;
    assign gate_out = any_gate, frame_addr = any_addr, scores = any_score, scores_addr = any_index;
    assign changed_out = any_changed, frame_count = any_count;
endmodule
