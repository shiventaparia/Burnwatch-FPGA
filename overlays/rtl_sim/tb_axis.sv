`timescale 1ns / 1ps
`include "bw_sim_paths.svh"
module tb_axis;
    logic ap_clk=0, ap_rst_n=0, ap_start=0, reset=0, update_this_frame=0, clear_error=0;
    always #5 ap_clk = !ap_clk;
    logic [31:0] s_axis_tdata;
    logic [3:0] s_axis_tkeep = 4'hf;
    logic s_axis_tvalid=0, s_axis_tlast=0, m_axis_tready=0;
    wire s_axis_tready, m_axis_tvalid, m_axis_tlast;
    wire [31:0] m_axis_tdata, frame_count;
    wire [3:0] m_axis_tkeep;
    wire gate_out, ap_idle, ap_done, protocol_error;
    wire [11:0] changed_out;
    byte unsigned rgb [0:3686399], expected [0:3599];
    string root, header;
    integer fd, file_id, no, rst, upd, gate, changed, count=0;
    integer gaps=0, stalls=0, accepted=0, cycles=0;
    logic [31:0] rng=32'h1a2b3c4d;
    always @(posedge ap_clk) begin
        rng <= {rng[30:0],rng[31]^rng[21]^rng[1]^rng[0]};
        cycles <= cycles+1;
        if(cycles>60000000) $fatal(1,"AXIS watchdog");
    end
    burnwatch_axis dut(.abort_input(1'b0),.k_slow(4'd6),.k_fast(4'd0),.w_edge(8'd4),.w_grey(8'd4),
        .score_shift(5'd8),.t_flag(8'd40),.sat_max(8'd40),.sat_tol(16'd1024),
        .t_global(16'd6144),.gate_tiles(12'd1440),.*);

    // Sample on the transfer edge, including the last stalled word.
    hold_output: assert property (@(posedge ap_clk) disable iff (!ap_rst_n)
        m_axis_tvalid && !m_axis_tready |=> m_axis_tvalid &&
        $stable({m_axis_tdata,m_axis_tkeep,m_axis_tlast}));
    hold_input: assert property (@(posedge ap_clk) disable iff (!ap_rst_n)
        s_axis_tvalid && !s_axis_tready && !protocol_error |=> s_axis_tvalid &&
        $stable({s_axis_tdata,s_axis_tkeep,s_axis_tlast}));
    final_handshake: assert property (@(posedge ap_clk) disable iff (!ap_rst_n)
        m_axis_tvalid && m_axis_tlast && m_axis_tready |=> ap_done && ap_idle);
    no_overlap: assert property (@(posedge ap_clk) disable iff (!ap_rst_n)
        m_axis_tvalid |-> !s_axis_tready && !ap_idle);
    fault_sticky: assert property (@(posedge ap_clk) disable iff (!ap_rst_n)
        protocol_error |=> protocol_error && !m_axis_tvalid && !ap_done);

    task automatic hard_reset;
        ap_rst_n=0; s_axis_tvalid=0; m_axis_tready=0;
        repeat(3) @(negedge ap_clk);
        ap_rst_n=1;
        @(negedge ap_clk);
        if(!ap_idle || protocol_error || m_axis_tvalid || ap_done || frame_count!=0)
            $fatal(1,"Reset failed");
    endtask
    task automatic launch;
        ap_start=1;
        @(negedge ap_clk);
        ap_start=0;
        if(!s_axis_tready || ap_idle) $fatal(1,"Start failed");
    endtask
    task automatic fault(input integer length, input bit last, input logic [3:0] keep);
        launch();
        s_axis_tvalid=1; s_axis_tdata=0; s_axis_tkeep=keep;
        for(integer i=0;i<length;i++) begin
            s_axis_tlast=last && i==length-1;
            if(!s_axis_tready) $fatal(1,"Fault test stalled");
            @(negedge ap_clk);
        end
        s_axis_tvalid=0; s_axis_tkeep=4'hf;
        repeat(12) begin
            if(!protocol_error || s_axis_tready || m_axis_tvalid || ap_done || ap_idle)
                $fatal(1,"Malformed packet not quarantined");
            @(negedge ap_clk);
        end
        hard_reset();
    endtask
    task automatic send_frame;
        integer i;
        i=0;
        while(i<921600) begin
            s_axis_tvalid=rng[2:0]!=0;
            s_axis_tlast=i==921599;
            s_axis_tdata={rgb[4*i+3],rgb[4*i+2],rgb[4*i+1],rgb[4*i]};
            if(!s_axis_tvalid) gaps++;
            @(posedge ap_clk);
            if(s_axis_tvalid && s_axis_tready) i++;
            if(m_axis_tvalid || protocol_error || ap_done) $fatal(1,"Unexpected status during input");
            @(negedge ap_clk);
        end
        s_axis_tvalid=0;
        if(s_axis_tready) $fatal(1,"Extra pixel requested");
    endtask
    task automatic receive_frame(input bit abort_packet);
        integer n, wait_left;
        logic [31:0] word;
        n=0; wait_left=0;
        while(n<900) begin
            if(ap_idle || ap_done || protocol_error || s_axis_tready)
                $fatal(1,"Premature completion");
            if(m_axis_tvalid) begin
                word={expected[4*n+3],expected[4*n+2],expected[4*n+1],expected[4*n]};
                if(m_axis_tdata!==word || m_axis_tkeep!==4'hf || m_axis_tlast!==(n==899))
                    $fatal(1,"Bad output frame %0d word %0d expected %h got %h",no,n,word,m_axis_tdata);
                if(abort_packet && n==21) begin
                    m_axis_tready=0;
                    @(negedge ap_clk);
                    hard_reset();
                    return;
                end
                if(wait_left==0) wait_left=(n==0 || n==899) ? 64 : integer'(rng[2:0])+1;
                m_axis_tready=wait_left==1;
                wait_left--;
                if(m_axis_tready) n++;
                else stalls++;
            end else begin
                if(wait_left!=0) $fatal(1,"Dropped TVALID under backpressure");
                m_axis_tready=0;
            end
            @(negedge ap_clk);
        end
        m_axis_tready=0;
        if(!ap_done || !ap_idle || m_axis_tvalid || gate_out!==gate[0] ||
           changed_out!==changed[11:0] || frame_count!==count[31:0])
            $fatal(1,"Bad completion for frame %0d",no);
        accepted+=n;
    endtask

    initial begin
        root={`BW_VECTOR_ROOT,"/synthetic-u3"};
        hard_reset();
        fault(11,1,4'hf);
        fault(1,0,4'h7);
        fault(921600,0,4'hf);
        fd=$fopen({root,"/expect.txt"},"r");
        if(fd==0 || $fgets(header,fd)==0) $fatal(1,"Missing expectations");
        for(integer frame=0;frame<40;frame++) begin
            if($fscanf(fd,"%d %d %d %d %d",no,rst,upd,gate,changed)!=5 || no!=frame)
                $fatal(1,"Missing frame");
            file_id=$fopen($sformatf("%s/frame_%04d.bin",root,no),"rb");
            if(file_id==0 || $fread(rgb,file_id)!=3686400) $fatal(1,"Invalid frame");
            $fclose(file_id);
            file_id=$fopen($sformatf("%s/scores_%04d.bin",root,no),"rb");
            if(file_id==0 || $fread(expected,file_id)!=3600) $fatal(1,"Invalid scores");
            $fclose(file_id);
            reset=rst[0]; update_this_frame=upd[0];
            count=reset ? 1 : count+1;
            if(frame==0) begin
                launch(); send_frame(); receive_frame(1);
            end
            launch(); send_frame(); receive_frame(0);
        end
        $fclose(fd);
        if(gaps==0 || stalls==0 || accepted!=36000) $fatal(1,"Coverage incomplete");
        $display("AXIS PASS frames=40 scores=144000 input_gaps=%0d output_stalls=%0d faults=3 aborts=1",gaps,stalls);
        $finish;
    end
endmodule
