# Handwritten core + AXI DMA on PYNQ-Z2.
#   vivado -mode batch -source overlays/build_axis_pynq.tcl
# Append -tclargs validate for a connectivity check without a board preset or bitstream.
set root [file normalize [file join [file dirname [info script]] ..]]
set validate_only [expr {$argc == 1 && [lindex $argv 0] eq "validate"}]
if {$argc && !$validate_only} {error "Expected no arguments or -tclargs validate"}
set out [file join $root overlays build_axis]
if {$validate_only} {set out [file join $root runs axis_validate]}
if {[info exists ::env(BW_AXIS_WORK)]} {set out [file normalize $::env(BW_AXIS_WORK)]}
if {!$validate_only} {
    set boards [get_board_parts -quiet -latest_file_version {*:pynq-z2:*}]
    if {![llength $boards]} {error "Install the TUL PYNQ-Z2 Vivado board files"}
}
create_project burnwatch_axis $out -part xc7z020clg400-1 -force
if {!$validate_only} {set_property board_part [lindex $boards 0] [current_project]}
foreach f {tile_engine.sv burnwatch_axis.sv burnwatch_axil.sv burnwatch_top.v} {
    add_files -norecurse [file join $root overlays rtl_sim $f]
}
update_compile_order -fileset sources_1
create_bd_design system
create_bd_cell -type ip -vlnv xilinx.com:ip:processing_system7:* ps7
apply_bd_automation -rule xilinx.com:bd_rule:processing_system7 -config [list make_external "FIXED_IO, DDR" apply_board_preset [expr {!$validate_only}]] [get_bd_cells ps7]
set_property -dict [list CONFIG.PCW_USE_M_AXI_GP0 {1} CONFIG.PCW_USE_S_AXI_HP0 {1} CONFIG.PCW_USE_FABRIC_INTERRUPT {1} CONFIG.PCW_IRQ_F2P_INTR {1} CONFIG.PCW_FPGA0_PERIPHERAL_FREQMHZ {100}] [get_bd_cells ps7]

create_bd_cell -type ip -vlnv xilinx.com:ip:axi_dma:* axi_dma_0
# A frame is 3,686,400 bytes, so the length register needs at least 22 bits.
set_property -dict [list CONFIG.c_include_sg {0} CONFIG.c_sg_length_width {23} CONFIG.c_m_axis_mm2s_tdata_width {32}] [get_bd_cells axi_dma_0]
create_bd_cell -type module -reference burnwatch_top burnwatch_0

connect_bd_intf_net [get_bd_intf_pins axi_dma_0/M_AXIS_MM2S] [get_bd_intf_pins burnwatch_0/s_axis]
connect_bd_intf_net [get_bd_intf_pins burnwatch_0/m_axis] [get_bd_intf_pins axi_dma_0/S_AXIS_S2MM]
# GP0 controls the accelerator and DMA. Both DMA memory channels share HP0.
create_bd_cell -type ip -vlnv xilinx.com:ip:smartconnect:* control
set_property -dict [list CONFIG.NUM_SI {1} CONFIG.NUM_MI {2}] [get_bd_cells control]
create_bd_cell -type ip -vlnv xilinx.com:ip:smartconnect:* memory
set_property -dict [list CONFIG.NUM_SI {2} CONFIG.NUM_MI {1}] [get_bd_cells memory]
foreach {master slave} {
    ps7/M_AXI_GP0       control/S00_AXI
    control/M00_AXI     burnwatch_0/s_axi
    control/M01_AXI     axi_dma_0/S_AXI_LITE
    axi_dma_0/M_AXI_MM2S memory/S00_AXI
    axi_dma_0/M_AXI_S2MM memory/S01_AXI
    memory/M00_AXI      ps7/S_AXI_HP0
} {
    connect_bd_intf_net [get_bd_intf_pins $master] [get_bd_intf_pins $slave]
}

create_bd_cell -type ip -vlnv xilinx.com:ip:proc_sys_reset:* rst
# Vivado propagates the active-low polarity from FCLK_RESET0_N at validation.
connect_bd_net [get_bd_pins ps7/FCLK_RESET0_N] [get_bd_pins rst/ext_reset_in]
foreach pin {ps7/M_AXI_GP0_ACLK ps7/S_AXI_HP0_ACLK control/aclk memory/aclk
             axi_dma_0/s_axi_lite_aclk axi_dma_0/m_axi_mm2s_aclk axi_dma_0/m_axi_s2mm_aclk
             rst/slowest_sync_clk burnwatch_0/ap_clk} {
    connect_bd_net [get_bd_pins ps7/FCLK_CLK0] [get_bd_pins $pin]
}
foreach pin {control/aresetn memory/aresetn axi_dma_0/axi_resetn burnwatch_0/ap_rst_n} {
    connect_bd_net [get_bd_pins rst/peripheral_aresetn] [get_bd_pins $pin]
}
create_bd_cell -type ip -vlnv xilinx.com:ip:xlconcat:* irq_concat
set_property CONFIG.NUM_PORTS {3} [get_bd_cells irq_concat]
connect_bd_net [get_bd_pins burnwatch_0/irq] [get_bd_pins irq_concat/In0]
connect_bd_net [get_bd_pins axi_dma_0/mm2s_introut] [get_bd_pins irq_concat/In1]
connect_bd_net [get_bd_pins axi_dma_0/s2mm_introut] [get_bd_pins irq_concat/In2]
connect_bd_net [get_bd_pins irq_concat/dout] [get_bd_pins ps7/IRQ_F2P]
assign_bd_address
validate_bd_design
if {[get_property CONFIG.C_EXT_RESET_HIGH [get_bd_cells rst]] != 0} {
    error "Reset controller did not inherit active-low PS reset"
}
save_bd_design
if {$validate_only} {
    puts "Block design connectivity validated without a board preset. No bitstream generated."
    close_project
    return
}

set bd [get_files */system.bd]
generate_target all $bd
add_files -norecurse [make_wrapper -files $bd -top]
set_property top system_wrapper [current_fileset]
launch_runs impl_1 -to_step write_bitstream -jobs 4
wait_on_run impl_1
if {[get_property PROGRESS [get_runs impl_1]] ne "100%"} {error "Implementation failed. Inspect impl_1."}
open_run impl_1
report_timing_summary -report_unconstrained -file [file join $out timing.rpt]
report_utilization -hierarchical -file [file join $out utilization.rpt]
report_clock_interaction -file [file join $out clocks.rpt]
report_drc -file [file join $out drc.rpt]
foreach delay_type {max min} {
    set worst [get_timing_paths -delay_type $delay_type -max_paths 1]
    if {![llength $worst] || [get_property SLACK $worst] < 0} {error "Timing failed ($delay_type); see timing.rpt"}
}
file copy -force [file join [get_property DIRECTORY [get_runs impl_1]] system_wrapper.bit] [file join $out burnwatch_axis.bit]
set hwh [lindex [glob [file join $out *.gen sources_1 bd system hw_handoff *.hwh]] 0]
file copy -force $hwh [file join $out burnwatch_axis.hwh]
