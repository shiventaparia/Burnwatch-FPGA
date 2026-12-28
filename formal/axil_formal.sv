// Handshake properties of burnwatch_axil (with burnwatch_axis inside), stated on its ports.
module axil_formal (input wire ap_clk);
    (* anyseq *) wire ap_rst_n, s_axi_awvalid, s_axi_wvalid, s_axi_bready, s_axi_arvalid, s_axi_rready;
    (* anyseq *) wire s_axis_tvalid, s_axis_tlast, m_axis_tready;
    (* anyseq *) wire [5:0] s_axi_awaddr, s_axi_araddr;
    (* anyseq *) wire [31:0] s_axi_wdata, s_axis_tdata;
    (* anyseq *) wire [3:0] s_axi_wstrb, s_axis_tkeep;
    wire s_axi_awready, s_axi_wready, s_axi_bvalid, s_axi_arready, s_axi_rvalid, irq;
    wire [1:0] s_axi_bresp, s_axi_rresp;
    wire [31:0] s_axi_rdata, m_axis_tdata;
    wire [3:0] m_axis_tkeep;
    wire s_axis_tready, m_axis_tvalid, m_axis_tlast;

    burnwatch_axil dut (.*);

    reg past = 0;
    always @(posedge ap_clk) past <= 1;
    initial assume (!ap_rst_n);

    wire wr_hs = s_axi_awvalid && s_axi_awready && s_axi_wvalid && s_axi_wready;
    wire rd_hs = s_axi_arvalid && s_axi_arready;

    always @(posedge ap_clk) begin
        if (past && !$past(ap_rst_n) && ap_rst_n) begin
            assert (!s_axi_bvalid && !s_axi_rvalid && !irq);
            assert (!s_axi_awready && !s_axi_wready);
        end
        if (past && $past(ap_rst_n) && ap_rst_n) begin
            // A response, once offered, is held unchanged until it is taken.
            if ($past(s_axi_bvalid && !s_axi_bready)) assert (s_axi_bvalid && $stable(s_axi_bresp));
            if ($past(s_axi_rvalid && !s_axi_rready))
                assert (s_axi_rvalid && $stable(s_axi_rdata) && $stable(s_axi_rresp));
            if ($past(m_axis_tvalid && !m_axis_tready))
                assert (m_axis_tvalid && $stable(m_axis_tdata) && $stable(m_axis_tlast) && $stable(m_axis_tkeep));
            // A response appears only after its request was accepted; reads respond in one cycle.
            assert ($rose(s_axi_bvalid) == $past(wr_hs));
            assert ($rose(s_axi_rvalid) == $past(rd_hs));
            if ($past(s_axi_arvalid && !s_axi_rvalid)) assert (s_axi_rvalid);
            if ($past(s_axi_awvalid && s_axi_wvalid && !s_axi_awready && !s_axi_bvalid))
                assert (s_axi_awready && s_axi_wready);
            // Fixed read responses (writable/live registers are proven 1-inductively inside burnwatch_axil).
            if ($past(rd_hs)) begin
                case ($past(s_axi_araddr[5:2]))
                    4'd11: assert (s_axi_rdata == 32'h4257_0002);
                    4'd0, 4'd12, 4'd13, 4'd14, 4'd15: assert (s_axi_rdata == 32'd0);
                    default: ;
                endcase
            end
        end
        if (ap_rst_n) begin
            // Never more than one outstanding response; write address and data are accepted together.
            assert (!(s_axi_bvalid && (s_axi_awready || s_axi_wready)));
            assert (!(s_axi_rvalid && s_axi_arready));
            assert (s_axi_awready == s_axi_wready);
            assert (s_axi_bresp == 2'b00 && s_axi_rresp == 2'b00);
            assert (m_axis_tkeep == 4'hf);
            if (m_axis_tlast) assert (m_axis_tvalid);
            cover (m_axis_tvalid && m_axis_tready);
            cover (irq);
            cover (s_axi_bvalid && s_axi_bready);
            cover (s_axi_rvalid && s_axi_rready);
            cover (past && $past(rd_hs && s_axi_araddr[5:2] == 4'd6) && s_axi_rdata != 32'h0008_0404);
        end
    end
endmodule
