`timescale 1ns / 1ps
// One AXI DMA packet per image. Configuration is sampled on ap_start.
// After protocol_error: reset the DMA, then pulse clear_error. Learned baselines are kept (ap_rst_n wipes them).
module burnwatch_axis (
    input wire ap_clk, ap_rst_n, ap_start, reset, update_this_frame, clear_error, abort_input,
    input wire [3:0] k_slow, k_fast,
    input wire [7:0] w_edge, w_grey, t_flag, sat_max,
    input wire [4:0] score_shift,
    input wire [15:0] sat_tol, t_global,
    input wire [11:0] gate_tiles,
    output wire gate_out,
    output wire [11:0] changed_out,
    output wire [31:0] frame_count,
    output wire ap_idle,
    output logic ap_done, protocol_error,
    input wire [31:0] s_axis_tdata,
    input wire [3:0] s_axis_tkeep,
    input wire s_axis_tvalid, s_axis_tlast,
    output wire s_axis_tready,
    output logic [31:0] m_axis_tdata,
    output wire [3:0] m_axis_tkeep,
    output logic m_axis_tvalid, m_axis_tlast,
    input wire m_axis_tready
);
    wire [19:0] pixel;
    wire ready, core_idle, core_done, score_valid;
    wire [11:0] score_index;
    wire [7:0] score;
    logic busy, sending;
    wire start = ap_start && ap_idle;
    assign ap_idle = ap_rst_n && core_idle && !busy && !protocol_error;
    assign s_axis_tready = ap_rst_n && ready && !protocol_error;
    wire malformed = s_axis_tready && s_axis_tvalid &&
        (s_axis_tkeep != 4'hf || s_axis_tlast != (pixel == 20'd921599));

    tile_engine #(.STREAMING(1)) engine (
        .ap_rst_n(ap_rst_n), .abort(protocol_error), .ap_start(start),
        .ap_idle(core_idle), .ap_done(core_done), .frame_addr(pixel),
        .frame_data(s_axis_tdata), .frame_valid(s_axis_tvalid), .frame_ready(ready),
        .scores(score), .scores_addr(score_index), .scores_valid(score_valid), .*
    );

    // Capture the uninterruptible 3600-byte burst. Four consecutive scores
    // form one little-endian DMA word. Reads begin after the last write.
    logic [31:0] packet [0:899];
    logic [23:0] partial;
    logic [9:0] rd;
    assign m_axis_tkeep = 4'hf;
    wire load_word = sending && (!m_axis_tvalid || m_axis_tready);
    always_ff @(posedge ap_clk) begin
        if (score_valid) begin
            partial <= {score,partial[23:8]};
            if (score_index[1:0] == 3)
                packet[score_index[11:2]] <= {score,partial};
        end
        if (load_word) m_axis_tdata <= packet[rd];
    end

    always_ff @(posedge ap_clk) begin
        if (!ap_rst_n) begin
            busy <= 0; sending <= 0; protocol_error <= 0;
            ap_done <= 0; rd <= 0; m_axis_tvalid <= 0; m_axis_tlast <= 0;
        end else begin
            ap_done <= 0;
            if (start) busy <= 1;
            // Quarantine a stalled input exactly like a malformed packet. Only
            // PIXELS is cancellable: after that, baseline writes must complete
            // and an offered output word must remain stable under backpressure.
            if (malformed || (abort_input && busy && ready)) protocol_error <= 1;
            else if (clear_error && protocol_error) begin
                protocol_error <= 0;
                busy <= 0;
            end
            if (core_done && !protocol_error) begin
                sending <= 1;
                rd <= 0;
            end
            if (load_word) begin
                m_axis_tvalid <= 1;
                m_axis_tlast <= rd == 10'd899;
                if (rd == 10'd899) sending <= 0;
                else rd <= rd + 1'b1;
            end else if (m_axis_tvalid && m_axis_tready) begin
                m_axis_tvalid <= 0;
                m_axis_tlast <= 0;
                busy <= 0;
                ap_done <= 1;
            end
        end
    end
endmodule
