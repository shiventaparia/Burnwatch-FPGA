`timescale 1ns / 1ps
// AXI4-Lite + stream test. Scores must match golden.py even with faulty packets between frames.
// Plusargs: +VEC=<vector dir> +FRAMES=<n> +SEED=<n> +K=<hex> +W=<hex> +T=<hex> +G=<hex>
module tb_axil;
    logic ap_clk = 0, ap_rst_n = 0;
    always #5 ap_clk = !ap_clk;
    logic [5:0] s_axi_awaddr = 0, s_axi_araddr = 0;
    logic s_axi_awvalid = 0, s_axi_wvalid = 0, s_axi_bready = 0, s_axi_arvalid = 0, s_axi_rready = 0;
    logic [31:0] s_axi_wdata = 0, s_axis_tdata = 0;
    logic [3:0] s_axi_wstrb = 0, s_axis_tkeep = 4'hf;
    logic s_axis_tvalid = 0, s_axis_tlast = 0, m_axis_tready = 0;
    wire s_axi_awready, s_axi_wready, s_axi_bvalid, s_axi_arready, s_axi_rvalid, irq;
    wire [1:0] s_axi_bresp, s_axi_rresp;
    wire [31:0] s_axi_rdata, m_axis_tdata;
    wire [3:0] m_axis_tkeep;
    wire s_axis_tready, m_axis_tvalid, m_axis_tlast;

    burnwatch_axil dut(.*);

    byte unsigned rgb [0:3686399], expected [0:3599];
    string root, header;
    integer fd, file_id, no, rst, upd, gate_e, changed_e, frames, seed, count = 0;
    // Functional coverage: every bin must be hit.
    integer cov_gated = 0, cov_reset = 0, cov_noupdate = 0, cov_early = 0, cov_keep = 0, cov_nolast = 0;
    integer cov_gap = 0, cov_stall = 0, cov_irq_done = 0, cov_irq_err = 0;
    integer cov_abort = 0, cov_irq_race_done = 0, cov_irq_race_err = 0, cov_irq_masked = 0;
    longint cycles = 0;
    always @(posedge ap_clk) begin
        cycles <= cycles + 1;
        if (cycles > 90000000) $fatal(1, "watchdog");
    end

    task automatic wr(input [5:0] a, input [31:0] d, input [3:0] strb = 4'hf);
        s_axi_awaddr = a; s_axi_wdata = d; s_axi_wstrb = strb;
        // Address first or data first, chosen at random: the slave must wait for both.
        if ($urandom_range(1) == 0) s_axi_awvalid = 1; else s_axi_wvalid = 1;
        repeat ($urandom_range(3)) @(negedge ap_clk);
        s_axi_awvalid = 1; s_axi_wvalid = 1;
        do @(posedge ap_clk); while (!(s_axi_awready && s_axi_wready));
        @(negedge ap_clk);
        s_axi_awvalid = 0; s_axi_wvalid = 0;
        repeat ($urandom_range(3)) @(negedge ap_clk);
        if (!s_axi_bvalid || s_axi_bresp != 0) $fatal(1, "no write response");
        s_axi_bready = 1; @(negedge ap_clk); s_axi_bready = 0;
    endtask
    task automatic rd(input [5:0] a, output [31:0] d);
        s_axi_araddr = a; s_axi_arvalid = 1;
        do @(posedge ap_clk); while (!s_axi_arready);
        @(negedge ap_clk);
        s_axi_arvalid = 0;
        repeat ($urandom_range(3)) @(negedge ap_clk);
        if (!s_axi_rvalid) $fatal(1, "no read data");
        d = s_axi_rdata;
        s_axi_rready = 1; @(negedge ap_clk); s_axi_rready = 0;
    endtask
    task automatic expect_reg(input [5:0] a, input [31:0] want);
        logic [31:0] got;
        rd(a, got);
        if (got !== want) $fatal(1, "register %h: expected %h got %h", a, want, got);
    endtask

    // Send a bad packet, check it is quarantined, then recover WITHOUT ap_rst_n.
    task automatic fault(input integer kind);
        integer length, i;
        logic [31:0] status;
        length = kind == 2 ? 921600 : $urandom_range(900000, 20000);
        if (kind == 3) length = 0;
        if (kind == 4) length = 921599;
        wr(6'h00, 1);
        i = 0;
        // Align an IRQ_STATUS error clear (bit 1) with the rising edge of protocol_error.
        if (kind == 6) begin
            s_axis_tvalid = 1;
            s_axis_tdata = $urandom;
            s_axis_tlast = 0;
            s_axis_tkeep = 4'h7;
            while (!s_axis_tready) @(negedge ap_clk);
            if (s_axi_bvalid || s_axi_awready) $fatal(1, "write channel busy before error race");
            s_axi_awaddr = 6'h0C; s_axi_wdata = 32'h2; s_axi_wstrb = 4'hf;
            s_axi_awvalid = 1; s_axi_wvalid = 1;
            @(posedge ap_clk);
            @(negedge ap_clk);
            s_axis_tvalid = 0; s_axis_tkeep = 4'hf;
            if (!(dut.events[1] && dut.ack[1])) $fatal(1, "error interrupt did not coincide with clear");
            @(posedge ap_clk);
            @(negedge ap_clk);
            s_axi_awvalid = 0; s_axi_wvalid = 0;
            if (!s_axi_bvalid || s_axi_bresp != 0) $fatal(1, "no write response on error race");
            s_axi_bready = 1; @(negedge ap_clk); s_axi_bready = 0;
            if (!irq) $fatal(1, "error interrupt lost during simultaneous clear");
            expect_reg(6'h0C, 32'h2);
            cov_irq_race_err++;
        end
        while (kind != 6 && i < length) begin
            s_axis_tvalid = 1;
            s_axis_tdata = $urandom;
            s_axis_tlast = kind == 0 && i == length - 1;
            s_axis_tkeep = (kind == 1 && i == length - 1) ? 4'h7 : 4'hf;
            @(posedge ap_clk);
            if (s_axis_tready) i++;
            @(negedge ap_clk);
        end
        s_axis_tvalid = 0; s_axis_tlast = 0; s_axis_tkeep = 4'hf;
        if (kind >= 3 && kind <= 5) begin
            repeat (200) @(negedge ap_clk);
            wr(6'h00, 4, 4'b1110); // masked ABORT must be ignored
            rd(6'h04, status);
            if (!s_axis_tready || status[2:0] != 0 || irq || m_axis_tvalid)
                $fatal(1, "input gap unexpectedly completed");
            wr(6'h00, 4);
        end
        repeat (20) @(negedge ap_clk);
        rd(6'h04, status);
        if (!status[2] || status[0] || s_axis_tready || m_axis_tvalid || !irq) $fatal(1, "fault %0d not quarantined", kind);
        cov_irq_err++;
        expect_reg(6'h28, count);
        wr(6'h00, 2);
        wr(6'h0C, 2);
        rd(6'h04, status);
        if (status[2] || !status[0] || irq) $fatal(1, "fault %0d not cleared", kind);
        if (kind == 0) cov_early++; else if (kind == 1) cov_keep++;
        else if (kind == 2) cov_nolast++; else if (kind == 6) cov_keep++; else cov_abort++;
    endtask

    task automatic frame_io(input bit test_done_race = 0);
        integer i, n;
        wr(6'h00, 1);
        i = 0;
        while (i < 921600) begin
            s_axis_tvalid = $urandom_range(15) != 0;
            if (!s_axis_tvalid) cov_gap++;
            s_axis_tlast = i == 921599;
            s_axis_tdata = {rgb[4*i+3], rgb[4*i+2], rgb[4*i+1], rgb[4*i]};
            @(posedge ap_clk);
            if (s_axis_tvalid && s_axis_tready) i++;
            @(negedge ap_clk);
        end
        s_axis_tvalid = 0; s_axis_tlast = 0;
        n = 0;
        if (no == 5) begin
            // Too late to abort: a stalled output must still deliver every word.
            do @(negedge ap_clk); while (!m_axis_tvalid);
            wr(6'h00, 4);
            if (!m_axis_tvalid || irq) $fatal(1, "output dropped on late abort");
        end
        while (n < 900) begin
            if (test_done_race && n == 899) begin
                // Wait until the last word is offered, then align W1C clear (bit 0) with ap_done.
                m_axis_tready = 0;
                do @(negedge ap_clk); while (!(m_axis_tvalid && m_axis_tlast));
                if (m_axis_tdata !== {expected[4*n+3], expected[4*n+2], expected[4*n+1], expected[4*n]})
                    $fatal(1, "score mismatch frame %0d word %0d", no, n);
                if (s_axi_bvalid || s_axi_awready) $fatal(1, "write channel busy before done race");
                s_axi_awaddr = 6'h0C; s_axi_wdata = 32'h1; s_axi_wstrb = 4'hf;
                s_axi_awvalid = 1; s_axi_wvalid = 1;
                m_axis_tready = 1;
                @(posedge ap_clk);
                @(negedge ap_clk);
                m_axis_tready = 0;
                if (!(dut.ap_done && dut.ack[0])) $fatal(1, "done interrupt did not coincide with clear");
                @(posedge ap_clk);
                @(negedge ap_clk);
                s_axi_awvalid = 0; s_axi_wvalid = 0;
                if (!s_axi_bvalid || s_axi_bresp != 0) $fatal(1, "no write response on done race");
                s_axi_bready = 1; @(negedge ap_clk); s_axi_bready = 0;
                if (!irq) $fatal(1, "done interrupt lost during simultaneous clear");
                expect_reg(6'h0C, 32'h1);
                cov_irq_race_done++;
                n++;
                continue;
            end
            m_axis_tready = $urandom_range(3) != 0;
            @(posedge ap_clk);
            if (m_axis_tvalid && !m_axis_tready) cov_stall++;
            if (m_axis_tvalid && m_axis_tready) begin
                if (m_axis_tdata !== {expected[4*n+3], expected[4*n+2], expected[4*n+1], expected[4*n]} ||
                    m_axis_tlast !== (n == 899))
                    $fatal(1, "score mismatch frame %0d word %0d", no, n);
                n++;
            end
            @(negedge ap_clk);
        end
        m_axis_tready = 0;
        repeat (3) @(negedge ap_clk);
    endtask

    initial begin
        logic [31:0] k, w, t, g, status;
        if (!$value$plusargs("VEC=%s", root) || !$value$plusargs("FRAMES=%d", frames) ||
            !$value$plusargs("SEED=%d", seed)) $fatal(1, "missing plusargs");
        void'($urandom(seed));
        repeat (4) @(negedge ap_clk);
        ap_rst_n = 1;
        @(negedge ap_clk);
        expect_reg(6'h2C, 32'h4257_0002);
        expect_reg(6'h30, 32'h0);                        // unmapped offset reads zero
        wr(6'h00, 4);
        expect_reg(6'h04, 1);                            // idle abort does nothing
        expect_reg(6'h14, 32'h0006);
        expect_reg(6'h18, 32'h0008_0404);
        expect_reg(6'h1C, 32'h0400_2828);
        expect_reg(6'h20, 32'h05A0_1800);
        wr(6'h18, 32'hAABBCCDD, 4'b0101);                  // byte strobes
        expect_reg(6'h18, 32'h00BB_04DD);
        if (!$value$plusargs("K=%h", k) || !$value$plusargs("W=%h", w) || !$value$plusargs("T=%h", t) ||
            !$value$plusargs("G=%h", g)) $fatal(1, "missing register plusargs");
        wr(6'h14, k); wr(6'h18, w); wr(6'h1C, t); wr(6'h20, g);
        wr(6'h08, 3);
        fd = $fopen({root, "/expect.txt"}, "r");
        if (fd == 0 || $fgets(header, fd) == 0) $fatal(1, "missing expectations");
        for (integer f = 0; f < frames; f++) begin
            if ($fscanf(fd, "%d %d %d %d %d", no, rst, upd, gate_e, changed_e) != 5 || no != f)
                $fatal(1, "missing frame");
            file_id = $fopen($sformatf("%s/frame_%04d.bin", root, f), "rb");
            if (file_id == 0 || $fread(rgb, file_id) != 3686400) $fatal(1, "bad frame file");
            $fclose(file_id);
            file_id = $fopen($sformatf("%s/scores_%04d.bin", root, f), "rb");
            if (file_id == 0 || $fread(expected, file_id) != 3600) $fatal(1, "bad score file");
            $fclose(file_id);
            wr(6'h10, {30'b0, upd[0], rst[0]});
            if (f == 1) wr(6'h08, 0);                        // verify IRQ_EN masking
            if (f == 4) fault(3);                            // zero input beats
            if (f == 7) fault(5);                            // random partial frame
            if (f == 9) fault(4);                            // source stops one pixel short
            if (f == 11) fault(6);                           // error interrupt arrives during its clear
            if (f == 21) fault(3);                           // retain previous-frame gate after a lighting step
            if (f % 4 == 2) fault((f / 4) % 3);             // between frames: must not disturb the baselines
            if (f == 13) begin
                fault(4);                                   // a dropped reset must remain pending
                wr(6'h10, {30'b0, upd[0], 1'b0});
            end
            frame_io(f == 6);
            count = rst[0] ? 1 : count + 1;
            cov_gated += gate_e; cov_reset += rst; cov_noupdate += (upd == 0);
            rd(6'h04, status);
            if (f == 1) begin
                if (irq || !status[1] || !status[0] || status[2] || status[3] !== gate_e[0])
                    $fatal(1, "masked irq bad status frame %0d", f);
                cov_irq_masked++;
                wr(6'h08, 3);
            end
            if (!irq || !status[1] || !status[0] || status[2] || status[3] !== gate_e[0]) $fatal(1, "bad status frame %0d", f);
            cov_irq_done++;
            expect_reg(6'h24, changed_e);
            expect_reg(6'h28, count);
            wr(6'h0C, 1);
            if (irq) $fatal(1, "irq stuck");
        end
        $display("COV gated=%0d reset=%0d noupdate=%0d early=%0d keep=%0d nolast=%0d gap=%0d stall=%0d irq_done=%0d irq_err=%0d abort=%0d irq_race_done=%0d irq_race_err=%0d irq_masked=%0d",
                 cov_gated, cov_reset, cov_noupdate, cov_early, cov_keep, cov_nolast, cov_gap, cov_stall,
                 cov_irq_done, cov_irq_err, cov_abort, cov_irq_race_done, cov_irq_race_err, cov_irq_masked);
        $display("AXIL PASS frames=%0d", frames);
        $finish;
    end
endmodule
