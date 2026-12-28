`timescale 1ns / 1ps
// Native standalone scoring core. Algorithm: detector/golden.py, spec v1.
// The frame address/data and score-valid ports are private simulation-harness
// connections, not the AXI interfaces of the planned PYNQ overlay.
module tile_engine #(parameter bit STREAMING = 0) (
    input  wire        ap_clk,
    input  wire        ap_rst_n,
    input  wire        ap_start,
    // Drop the frame in flight. Baselines, prev_gate and frame_count are kept.
    input  wire        abort,
    output wire        ap_idle,
    output reg         ap_done,
    input  wire        reset,
    input  wire        update_this_frame,
    input  wire [3:0]  k_slow, k_fast,
    input  wire [7:0]  w_edge, w_grey,
    input  wire [4:0]  score_shift,
    input  wire [7:0]  t_flag, sat_max,
    input  wire [15:0] sat_tol, t_global,
    input  wire [11:0] gate_tiles,
    output wire [19:0] frame_addr,
    input  wire [31:0] frame_data,
    input  wire        frame_valid,
    output wire        frame_ready,
    output reg  [7:0]  scores,
    output reg  [11:0] scores_addr,
    output reg         scores_valid,
    output reg         gate_out,
    output reg  [11:0] changed_out,
    output reg  [31:0] frame_count
);

    localparam integer W = 1280, NT = 3600;
    typedef enum logic [2:0] {IDLE, PIXELS, DRAIN, FETCH, FLUSH, FINISH} phase_t;
    phase_t phase;
    logic [10:0] col;
    logic [9:0] row;
    logic [11:0] tile_index;
    logic [3:0] drain_left;
    logic reset_pending, reset_frame, update_frame, prev_gate;
    logic [3:0] slow_q, fast_q;
    logic [7:0] edge_q, grey_q, flag_q, sat_q;
    logic [4:0] shift_q;
    logic [15:0] sat_tol_q, global_q;
    logic [11:0] gate_tiles_q;
    assign ap_idle = phase == IDLE;
    wire run = ap_rst_n && !abort;
    logic [19:0] pixel_index;
    assign frame_addr = pixel_index;
    assign frame_ready = phase == PIXELS;
    // A missing beat inserts a bubble. Older pixels continue down the pipe.
    wire take_pixel = frame_ready && (!STREAMING || frame_valid);

    // Register the RGB products before combining them into luminance.
    wire [7:0] red = frame_data[7:0];
    wire [7:0] green = frame_data[15:8];
    wire [7:0] blue = frame_data[23:16];
    logic [15:0] red_y, green_y, blue_y;
    logic [7:0] high_rg, low_rg, blue_d;
    logic [7:0] y, sat;
    wire [15:0] weighted_y = red_y + green_y + blue_y;
    logic [10:0] col_d, x;
    logic [9:0] row_d, y_pos;
    logic rgb_valid, pixel_valid, window_valid, grad_valid, abs_valid, edge_valid;
    logic [7:0] line1 [0:W-1], line2 [0:W-1];
    logic [7:0] top_right, mid_right, bottom_right;
    logic [7:0] ul, uc, ml, mc, dl, dc;
    logic [11:0] window_tile, grad_tile, abs_tile, edge_tile;
    logic window_first, grad_first, abs_first, edge_first;
    logic [10:0] window_x;
    logic [9:0] window_y;
    logic [10:0] gx, gy, ax, ay;
    logic [7:0] edge_value;
    wire [10:0] magnitude = ax + ay;
    wire [10:0] centre_x = x - 11'd1;
    wire [9:0] centre_y = y_pos - 10'd1;
    function automatic [11:0] tile_at(input [9:0] r, input [10:0] c);
        tile_at = {6'b0,r[9:4]} * 12'd80 + {5'b0,c[10:4]};
    endfunction
    function automatic [10:0] weighted3(input [7:0] a, b, c);
        weighted3 = {3'b0,a} + {2'b0,b,1'b0} + {3'b0,c};
    endfunction

    // Two synchronous row delays. Exclude borders so stale rows cannot
    // contribute during startup. Wraparound subtraction is signed in 11 bits.
    always_ff @(posedge ap_clk) begin
        if (pixel_valid) begin
            top_right <= line2[x];
            mid_right <= line1[x];
            bottom_right <= y;
            line2[x] <= line1[x];
            line1[x] <= y;
        end
        red_y <= 16'd77 * red;
        green_y <= 16'd150 * green;
        blue_y <= 16'd29 * blue;
        high_rg <= red > green ? red : green;
        low_rg <= red < green ? red : green;
        blue_d <= blue;
        y <= weighted_y[15:8];
        sat <= (high_rg > blue_d ? high_rg : blue_d) - (low_rg < blue_d ? low_rg : blue_d);
        col_d <= col;
        row_d <= row;
        x <= col_d;
        y_pos <= row_d;
        window_x <= x;
        window_y <= y_pos;
        // The first valid Sobel centre in the top/left tiles is 1, not 0.
        window_first <= (centre_x == 1 || centre_x[3:0] == 0) &&
                        (centre_y == 1 || centre_y[3:0] == 0);
        grad_first <= window_first;
        abs_first <= grad_first;
        edge_first <= abs_first;
        window_tile <= tile_at(centre_y, centre_x);
        if (window_valid) begin
            ul <= uc; uc <= top_right;
            ml <= mc; mc <= mid_right;
            dl <= dc; dc <= bottom_right;
        end
        gx <= weighted3(top_right, mid_right, bottom_right) - weighted3(ul, ml, dl);
        gy <= weighted3(dl, dc, bottom_right) - weighted3(ul, uc, top_right);
        ax <= gx[10] ? -gx : gx;
        ay <= gy[10] ? -gy : gy;
        edge_value <= magnitude[10:3];
        grad_tile <= window_tile;
        abs_tile <= grad_tile;
        edge_tile <= abs_tile;
        rgb_valid <= run && take_pixel;
        pixel_valid <= run && rgb_valid;
        window_valid <= run && pixel_valid;
        grad_valid <= run && window_valid && window_x >= 2 && window_y >= 2;
        abs_valid <= run && grad_valid;
        edge_valid <= run && abs_valid;
    end

    wire [15:0] sumE, sumY, sumS;
    wire [11:0] input_tile = tile_at(y_pos, x);
    wire pixel_first = x[3:0] == 0 && y_pos[3:0] == 0;
    bw_tile_sum accum_e(ap_clk, run, edge_first, tile_index, edge_valid, edge_tile, edge_value, sumE);
    bw_tile_sum accum_y(ap_clk, run, pixel_first, tile_index, pixel_valid, input_tile, y, sumY);
    bw_tile_sum accum_s(ap_clk, run, pixel_first, tile_index, pixel_valid, input_tile, sat, sumS);

    // Issue successive tile reads. Each valid bit tracks one stage from
    // memory read through saturation. The final write retires in FLUSH.
    logic [5:0] valid_pipe;
    logic [11:0] retire_index;
    logic [15:0] base_e, base_y, base_s, base_e2, base_y2, base_s2;
    logic [15:0] base_e3, base_y3, base_s3, write_e, write_y, write_s;
    logic [15:0] change_distance;
    logic sat_mul, sat_add;
    wire retire = valid_pipe[5] && run;
    logic [15:0] bE [0:NT-1], bY [0:NT-1], bS [0:NT-1];
    logic [15:0] old_e, old_y, old_s, xE, xY, xS;
    logic [15:0] old_dist, new_dist, edge_drop, grey_shift;
    logic [23:0] edge_product, grey_product;
    logic [24:0] combined;
    logic [7:0] tile_score;
    logic sat_ok;
    wire [24:0] shifted = combined >> shift_q;
    wire [3:0] k = prev_gate ? fast_q : slow_q;
    wire [16:0] rounding = (17'd1 << k) >> 1;
    logic signed [17:0] de, dy, ds;
    logic [15:0] step_e, step_y, step_s;
    logic [15:0] next_e, next_y, next_s;
    // Shift signed deltas at full precision. Only the low 16 bits are
    // needed for addition modulo 2^16 into an unsigned Q8 baseline.
    function automatic [15:0] ema_step(input signed [17:0] delta, input [3:0] shift);
        logic signed [17:0] shifted_delta;
        begin
            shifted_delta = delta >>> shift;
            ema_step = shifted_delta[15:0];
        end
    endfunction
    function automatic [15:0] distance16(input [15:0] a,b);
        distance16 = a >= b ? a-b : b-a;
    endfunction
    function automatic signed [17:0] rounded_delta(input [15:0] feature, baseline, input [16:0] bias);
        rounded_delta = $signed({2'b0,feature}) - $signed({2'b0,baseline}) + $signed({1'b0,bias});
    endfunction

    always_ff @(posedge ap_clk) begin
        old_e <= bE[tile_index];
        old_y <= bY[tile_index];
        old_s <= bS[tile_index];
        if (retire && (reset_frame || (update_frame && (prev_gate || tile_score < flag_q)))) begin
            bE[retire_index] <= write_e;
            bY[retire_index] <= write_y;
            bS[retire_index] <= write_s;
        end
    end

    always_ff @(posedge ap_clk) begin
        if (!run) valid_pipe <= 0;
        else valid_pipe <= {valid_pipe[4:0], phase == FETCH};

        if (valid_pipe[0]) begin
            xE <= {sumE[15:8],8'b0};
            xY <= {sumY[15:8],8'b0};
            xS <= {sumS[15:8],8'b0};
            old_dist <= distance16(old_y,16'h8000);
            new_dist <= distance16({sumY[15:8],8'b0},16'h8000);
            base_e <= old_e; base_y <= old_y; base_s <= old_s;
        end
        if (valid_pipe[1]) begin
            edge_drop <= base_e > xE ? base_e-xE : 16'd0;
            grey_shift <= old_dist > new_dist ? old_dist-new_dist : 16'd0;
            sat_ok <= xS[15:8] <= sat_q && {1'b0,xS} <= {1'b0,base_s}+{1'b0,sat_tol_q};
            change_distance <= distance16(xY,base_y);
            de <= rounded_delta(xE,base_e,rounding);
            dy <= rounded_delta(xY,base_y,rounding);
            ds <= rounded_delta(xS,base_s,rounding);
            base_e2 <= reset_frame ? xE : base_e;
            base_y2 <= reset_frame ? xY : base_y;
            base_s2 <= reset_frame ? xS : base_s;
        end
        if (valid_pipe[2]) begin
            edge_product <= {8'b0,edge_q} * edge_drop;
            grey_product <= {8'b0,grey_q} * grey_shift;
            step_e <= ema_step(de, k);
            step_y <= ema_step(dy, k);
            step_s <= ema_step(ds, k);
            base_e3 <= base_e2; base_y3 <= base_y2; base_s3 <= base_s2;
            sat_mul <= sat_ok;
        end
        if (valid_pipe[3]) begin
            combined <= {1'b0,edge_product} + {1'b0,grey_product};
            next_e <= reset_frame ? base_e3 : base_e3 + step_e;
            next_y <= reset_frame ? base_y3 : base_y3 + step_y;
            next_s <= reset_frame ? base_s3 : base_s3 + step_s;
            sat_add <= sat_mul;
        end
        if (valid_pipe[4]) begin
            tile_score <= reset_frame || !sat_add ? 8'd0 : |shifted[24:8] ? 8'hff : shifted[7:0];
            write_e <= next_e; write_y <= next_y; write_s <= next_s;
        end
    end

    always_ff @(posedge ap_clk) begin
        if (!ap_rst_n) begin
            phase <= IDLE;
            retire_index <= 0;
            col <= 0; row <= 0; pixel_index <= 0; tile_index <= 0;
            reset_pending <= 1; prev_gate <= 0; ap_done <= 0; gate_out <= 0;
            changed_out <= 0; frame_count <= 0;
            scores <= 0; scores_addr <= 0; scores_valid <= 0;
        end else if (abort) begin
            phase <= IDLE;
            ap_done <= 0;
            scores_valid <= 0;
        end else begin
            ap_done <= 0;
            scores_valid <= 0;
            case (phase)
                IDLE: if (ap_start) begin
                    reset_frame <= reset | reset_pending;
                    reset_pending <= reset | reset_pending;   // survives an aborted reset frame
                    update_frame <= update_this_frame;
                    slow_q <= k_slow; fast_q <= k_fast;
                    edge_q <= w_edge; grey_q <= w_grey; flag_q <= t_flag; sat_q <= sat_max;
                    shift_q <= score_shift; sat_tol_q <= sat_tol; global_q <= t_global;
                    gate_tiles_q <= gate_tiles;
                    tile_index <= 0; row <= 0; col <= 0; pixel_index <= 0;
                    changed_out <= 0; gate_out <= 0;
                    retire_index <= 0;
                    phase <= PIXELS;
                end
                PIXELS: if (take_pixel) begin
                    if (pixel_index != 20'd921599) pixel_index <= pixel_index + 1'b1;
                    if (col == 11'd1279) begin
                        col <= 0;
                        if (row == 10'd719) begin
                            drain_left <= 4'd9;
                            phase <= DRAIN;
                        end else row <= row + 1'b1;
                    end else col <= col + 1'b1;
                end
                DRAIN: begin
                    if (drain_left == 1) phase <= FETCH;
                    else drain_left <= drain_left - 1'b1;
                end
                FETCH: begin
                    if (tile_index == 12'd3599) phase <= FLUSH;
                    else tile_index <= tile_index + 1'b1;
                end
                FLUSH: begin end
                FINISH: begin ap_done <= 1; phase <= IDLE; end
                default: phase <= IDLE;
            endcase
            if (valid_pipe[2] && !reset_frame && change_distance > global_q)
                changed_out <= changed_out + 1'b1;
            if (retire) begin
                scores <= tile_score;
                scores_addr <= retire_index;
                scores_valid <= 1;
                if (retire_index == 12'd3599) begin
                    gate_out <= changed_out > gate_tiles_q;
                    prev_gate <= changed_out > gate_tiles_q;
                    reset_pending <= 0;
                    frame_count <= reset_frame ? 32'd1 : frame_count + 1'b1;
                    phase <= FINISH;
                end else retire_index <= retire_index + 1'b1;
            end
        end
    end
endmodule

// Synchronous read/modify/write with explicit forwarding for successive
// pixels in the same tile. A 16x16 tile sums to at most 65280.
module bw_tile_sum(
    input wire clk, rst_n, first_sample,
    input wire [11:0] index,
    input wire valid,
    input wire [11:0] addr,
    input wire [7:0] value,
    output logic [15:0] read_data
);
    logic [15:0] mem [0:3599];
    logic [11:0] pending_addr;
    logic [7:0] pending_value;
    logic pending, bypass, initialise;
    logic [15:0] forwarded;
    wire [15:0] total = (initialise ? 16'd0 : bypass ? forwarded : read_data) + {8'b0,pending_value};
    always_ff @(posedge clk) begin
        read_data <= mem[valid ? addr : index];
        // Overwrite on each tile's first contribution, including after reset.
        initialise <= first_sample;
        if (pending) mem[pending_addr] <= total;
        pending <= rst_n && valid;
        pending_addr <= addr;
        pending_value <= value;
        bypass <= pending && pending_addr == addr;
        forwarded <= total;
    end

`ifdef FORMAL
    // Address-abstracted k-induction proof for a single symbolic tile address.
    (* anyconst *) wire [11:0] watch_addr;
    logic [15:0] ref_val;
    logic ref_known, init_done;
    logic [1:0] idle_since_write;
    initial begin
        init_done = 1'b0;
        ref_known = 1'b0;
        ref_val = 16'd0;
        idle_since_write = 2'd0;
    end
    always_ff @(posedge clk) begin
        init_done <= 1'b1;
        if (!rst_n) begin
            ref_known <= 1'b0;
            idle_since_write <= 2'd0;
        end else if (valid && addr == watch_addr) begin
            ref_val <= first_sample ? {8'b0, value} : (ref_val + {8'b0, value});
            ref_known <= first_sample ? 1'b1 : ref_known;
            idle_since_write <= 2'd0;
        end else if (idle_since_write != 2'd2) begin
            idle_since_write <= idle_since_write + 1'b1;
        end
    end
    always @(posedge clk) begin
        assume (watch_addr < 12'd3600);
        assume (addr < 12'd3600);
        assume (index < 12'd3600);
        if (!init_done) assume (!rst_n);
        if (init_done && ref_known) begin
            if (pending && pending_addr == watch_addr)
                assert (total == ref_val);
            else
                assert (mem[watch_addr] == ref_val);
        end
        if (init_done && $past(rst_n && !valid && index == watch_addr && ref_known &&
                               !(pending && pending_addr == watch_addr)))
            assert (read_data == $past(ref_val));
        if (init_done && rst_n) begin
            cover (valid && addr == watch_addr && first_sample);
            cover (pending && pending_addr == watch_addr && bypass && !initialise && ref_known);
            cover (pending && pending_addr == watch_addr && !bypass && !initialise && ref_known);
            cover (pending && pending_addr == watch_addr && bypass && initialise);
            cover (ref_known && idle_since_write == 2'd2 && $past(!valid && index == watch_addr));
        end
    end
`endif
endmodule
