`timescale 1ns / 1ps
// AXI4-Lite control and interrupt around burnwatch_axis. Register map: AXIS.md.
module burnwatch_axil (
    input  wire        ap_clk, ap_rst_n,
    input  wire [5:0]  s_axi_awaddr,
    input  wire        s_axi_awvalid,
    output wire        s_axi_awready,
    input  wire [31:0] s_axi_wdata,
    input  wire [3:0]  s_axi_wstrb,
    input  wire        s_axi_wvalid,
    output wire        s_axi_wready,
    output wire [1:0]  s_axi_bresp,
    output logic       s_axi_bvalid,
    input  wire        s_axi_bready,
    input  wire [5:0]  s_axi_araddr,
    input  wire        s_axi_arvalid,
    output wire        s_axi_arready,
    output logic [31:0] s_axi_rdata,
    output wire [1:0]  s_axi_rresp,
    output logic       s_axi_rvalid,
    input  wire        s_axi_rready,
    output wire        irq,
    input  wire [31:0] s_axis_tdata,
    input  wire [3:0]  s_axis_tkeep,
    input  wire        s_axis_tvalid, s_axis_tlast,
    output wire        s_axis_tready,
    output wire [31:0] m_axis_tdata,
    output wire [3:0]  m_axis_tkeep,
    output wire        m_axis_tvalid, m_axis_tlast,
    input  wire        m_axis_tready
);
    localparam [3:0] CTRL = 0, STATUS = 1, IRQ_EN = 2, IRQ_STATUS = 3, FLAGS = 4, KSHIFT = 5,
                     WEIGHTS = 6, THRESH = 7, GATE = 8, CHANGED = 9, FRAMES = 10, VERSION = 11;

    logic ap_start, clear_error, abort_input, error_seen;
    logic [1:0] irq_en, irq_status;
    logic [31:0] flags, kshift, weights, thresh, gate;
    wire gate_out, ap_idle, ap_done, protocol_error;
    wire [11:0] changed_out;
    wire [31:0] frame_count;

    // One write and one read outstanding. Address and data are taken together.
    // Register READY to avoid combinational paths from the AXI inputs to outputs.
    // The master keeps both VALID signals and payloads stable until acceptance.
    logic write_ready;
    wire write = write_ready && s_axi_awvalid && s_axi_wvalid;
    wire read  = ap_rst_n && s_axi_arvalid && !s_axi_rvalid;
    assign s_axi_awready = write_ready;
    assign s_axi_wready = write_ready;
    assign s_axi_arready = ap_rst_n && !s_axi_rvalid;
    assign s_axi_bresp = 2'b00;
    assign s_axi_rresp = 2'b00;
    assign irq = |(irq_en & irq_status);

    wire [31:0] mask = {{8{s_axi_wstrb[3]}}, {8{s_axi_wstrb[2]}}, {8{s_axi_wstrb[1]}}, {8{s_axi_wstrb[0]}}};
    function automatic [31:0] merge(input [31:0] old);
        merge = (old & ~mask) | (s_axi_wdata & mask);
    endfunction

    wire [1:0] events = {protocol_error && !error_seen, ap_done};
    wire [1:0] ack = write && s_axi_awaddr[5:2] == IRQ_STATUS && s_axi_wstrb[0] ? s_axi_wdata[1:0] : 2'b00;

    always_ff @(posedge ap_clk) begin
        if (!ap_rst_n) begin
            s_axi_bvalid <= 0; s_axi_rvalid <= 0; ap_start <= 0; clear_error <= 0; error_seen <= 0;
            irq_en <= 0; irq_status <= 0; write_ready <= 0; abort_input <= 0;
            // Defaults match detector/config.py Params.
            flags <= 32'h2; kshift <= 32'h0006; weights <= 32'h0008_0404;
            thresh <= 32'h0400_2828; gate <= 32'h05A0_1800;
        end else begin
            write_ready <= !write_ready && !s_axi_bvalid && s_axi_awvalid && s_axi_wvalid;
            ap_start <= 0;
            clear_error <= 0;
            abort_input <= 0;
            error_seen <= protocol_error;
            irq_status <= (irq_status & ~ack) | events;      // a new event beats a simultaneous clear
            if (s_axi_bready) s_axi_bvalid <= 0;
            if (s_axi_rready) s_axi_rvalid <= 0;
            if (write) begin
                s_axi_bvalid <= 1;
                case (s_axi_awaddr[5:2])
                    CTRL: if (s_axi_wstrb[0]) begin
                        ap_start <= s_axi_wdata[0];          // ignored unless idle
                        clear_error <= s_axi_wdata[1];
                        abort_input <= s_axi_wdata[2];
                    end
                    IRQ_EN: if (s_axi_wstrb[0]) irq_en <= s_axi_wdata[1:0];
                    FLAGS: flags <= merge(flags);
                    KSHIFT: kshift <= merge(kshift);
                    WEIGHTS: weights <= merge(weights);
                    THRESH: thresh <= merge(thresh);
                    GATE: gate <= merge(gate);
                    default: ;
                endcase
            end
            if (read) begin
                s_axi_rvalid <= 1;
                case (s_axi_araddr[5:2])
                    STATUS: s_axi_rdata <= {28'b0, gate_out, protocol_error, irq_status[0], ap_idle};
                    IRQ_EN: s_axi_rdata <= {30'b0, irq_en};
                    IRQ_STATUS: s_axi_rdata <= {30'b0, irq_status};
                    FLAGS: s_axi_rdata <= flags;
                    KSHIFT: s_axi_rdata <= kshift;
                    WEIGHTS: s_axi_rdata <= weights;
                    THRESH: s_axi_rdata <= thresh;
                    GATE: s_axi_rdata <= gate;
                    CHANGED: s_axi_rdata <= {20'b0, changed_out};
                    FRAMES: s_axi_rdata <= frame_count;
                    VERSION: s_axi_rdata <= 32'h4257_0002;
                    default: s_axi_rdata <= 0;
                endcase
            end
        end
    end

    burnwatch_axis core (
        .reset(flags[0]), .update_this_frame(flags[1]),
        .k_slow(kshift[3:0]), .k_fast(kshift[11:8]),
        .w_edge(weights[7:0]), .w_grey(weights[15:8]), .score_shift(weights[20:16]),
        .t_flag(thresh[7:0]), .sat_max(thresh[15:8]), .sat_tol(thresh[31:16]),
        .t_global(gate[15:0]), .gate_tiles(gate[27:16]),
        .*
    );

`ifdef FORMAL
    // 1-inductive register and interrupt-arbiter properties (proven in formal/axil.sby).
    reg f_past = 1'b0;
    always_ff @(posedge ap_clk) f_past <= 1'b1;
    always @(posedge ap_clk) begin
        if (ap_rst_n) assert (irq == |(irq_en & irq_status));
        if (f_past && !$past(ap_rst_n) && ap_rst_n) begin
            assert (irq_en == 2'd0 && irq_status == 2'd0);
            assert (flags == 32'h2 && kshift == 32'h0006 && weights == 32'h0008_0404);
            assert (thresh == 32'h0400_2828 && gate == 32'h05A0_1800);
        end
        if (f_past && $past(ap_rst_n) && ap_rst_n) begin
            // A new interrupt event must win over a simultaneous write-1-to-clear.
            if ($past(ap_done)) assert (irq_status[0]);
            if ($past(protocol_error && !error_seen)) assert (irq_status[1]);
            // W1C clears when no simultaneous event occurs; otherwise bits stay sticky.
            if ($past(ack[0] && !ap_done)) assert (!irq_status[0]);
            if ($past(ack[1] && !(protocol_error && !error_seen))) assert (!irq_status[1]);
            if ($past(!ack[0] && !ap_done)) assert (irq_status[0] == $past(irq_status[0]));
            if ($past(!ack[1] && !(protocol_error && !error_seen))) assert (irq_status[1] == $past(irq_status[1]));
            // CTRL command pulses are strictly single-cycle and honor wstrb[0].
            assert (ap_start == $past(write && s_axi_awaddr[5:2] == CTRL && s_axi_wstrb[0] && s_axi_wdata[0]));
            assert (clear_error == $past(write && s_axi_awaddr[5:2] == CTRL && s_axi_wstrb[0] && s_axi_wdata[1]));
            assert (abort_input == $past(write && s_axi_awaddr[5:2] == CTRL && s_axi_wstrb[0] && s_axi_wdata[2]));
            // Byte-strobed write updates and hold behavior for RW registers.
            assert (irq_en == ($past(write && s_axi_awaddr[5:2] == IRQ_EN && s_axi_wstrb[0]) ? $past(s_axi_wdata[1:0]) : $past(irq_en)));
            assert (flags == ($past(write && s_axi_awaddr[5:2] == FLAGS) ? (($past(flags) & ~$past(mask)) | ($past(s_axi_wdata) & $past(mask))) : $past(flags)));
            assert (kshift == ($past(write && s_axi_awaddr[5:2] == KSHIFT) ? (($past(kshift) & ~$past(mask)) | ($past(s_axi_wdata) & $past(mask))) : $past(kshift)));
            assert (weights == ($past(write && s_axi_awaddr[5:2] == WEIGHTS) ? (($past(weights) & ~$past(mask)) | ($past(s_axi_wdata) & $past(mask))) : $past(weights)));
            assert (thresh == ($past(write && s_axi_awaddr[5:2] == THRESH) ? (($past(thresh) & ~$past(mask)) | ($past(s_axi_wdata) & $past(mask))) : $past(thresh)));
            assert (gate == ($past(write && s_axi_awaddr[5:2] == GATE) ? (($past(gate) & ~$past(mask)) | ($past(s_axi_wdata) & $past(mask))) : $past(gate)));
            // Readback values match the sampled register contents.
            if ($past(read)) begin
                case ($past(s_axi_araddr[5:2]))
                    STATUS: assert (s_axi_rdata == {28'b0, $past(gate_out), $past(protocol_error), $past(irq_status[0]), $past(ap_idle)});
                    IRQ_EN: assert (s_axi_rdata == {30'b0, $past(irq_en)});
                    IRQ_STATUS: assert (s_axi_rdata == {30'b0, $past(irq_status)});
                    FLAGS: assert (s_axi_rdata == $past(flags));
                    KSHIFT: assert (s_axi_rdata == $past(kshift));
                    WEIGHTS: assert (s_axi_rdata == $past(weights));
                    THRESH: assert (s_axi_rdata == $past(thresh));
                    GATE: assert (s_axi_rdata == $past(gate));
                    CHANGED: assert (s_axi_rdata == {20'b0, $past(changed_out)});
                    FRAMES: assert (s_axi_rdata == $past(frame_count));
                    VERSION: assert (s_axi_rdata == 32'h4257_0002);
                    default: assert (s_axi_rdata == 32'd0);
                endcase
            end
            // Reachability checks within depth 12 (ap_done requires 900 output beats, tested in tb_axil.sv).
            cover (ack[1] && protocol_error && !error_seen);
            cover (!irq && |irq_status);
            cover (!irq_status[1] && $past(ack[1] && !(protocol_error && !error_seen) && irq_status[1]));
            cover (write && s_axi_awaddr[5:2] == WEIGHTS && s_axi_wstrb == 4'b0101);
        end
    end
`endif
endmodule
