# Handwritten core + AXI DMA on PYNQ-Z2. NEVER RUN: written without access to Vivado.
#   vivado -mode batch -source overlays/build_axis_pynq.tcl
set root [file normalize [file join [file dirname [info script]] ..]]
set out [file join $root overlays build_axis]
create_project burnwatch_axis $out -part xc7z020clg400-1 -force
set boards [get_board_parts -quiet -latest_file_version {*:pynq-z2:*}]
if {![llength $boards]} {error "Install the TUL PYNQ-Z2 Vivado board files"}
set_property board_part [lindex $boards 0] [current_project]
foreach f {tile_engine.sv burnwatch_axis.sv burnwatch_axil.sv burnwatch_top.v} {
    add_files -norecurse [file join $root overlays rtl_sim $f]
}
update_compile_order -fileset sources_1
create_bd_design system
create_bd_cell -type ip -vlnv xilinx.com:ip:processing_system7:* ps7
apply_bd_automation -rule xilinx.com:bd_rule:processing_system7 -config {make_external "FIXED_IO, DDR" apply_board_preset "1"} [get_bd_cells ps7]
set_property -dict [list CONFIG.PCW_USE_M_AXI_GP0 {1} CONFIG.PCW_USE_S_AXI_HP0 {1} CONFIG.PCW_USE_FABRIC_INTERRUPT {1} CONFIG.PCW_IRQ_F2P_INTR {1} CONFIG.PCW_FPGA0_PERIPHERAL_FREQMHZ {100}] [get_bd_cells ps7]

create_bd_cell -type ip -vlnv xilinx.com:ip:axi_dma:* axi_dma_0
# A frame is 3,686,400 bytes, so the length register needs at least 22 bits.
set_property -dict [list CONFIG.c_include_sg {0} CONFIG.c_sg_length_width {23} CONFIG.c_m_axis_mm2s_tdata_width {32}] [get_bd_cells axi_dma_0]
create_bd_cell -type module -reference burnwatch_top burnwatch_0

connect_bd_intf_net [get_bd_intf_pins axi_dma_0/M_AXIS_MM2S] [get_bd_intf_pins burnwatch_0/s_axis]
connect_bd_intf_net [get_bd_intf_pins burnwatch_0/m_axis] [get_bd_intf_pins axi_dma_0/S_AXIS_S2MM]
foreach slave {burnwatch_0/s_axi axi_dma_0/S_AXI_LITE} {
    apply_bd_automation -rule xilinx.com:bd_rule:axi4 -config {Master "/ps7/M_AXI_GP0" Clk "Auto"} [get_bd_intf_pins $slave]
}
foreach master {axi_dma_0/M_AXI_MM2S axi_dma_0/M_AXI_S2MM} {
    apply_bd_automation -rule xilinx.com:bd_rule:axi4 -config {Slave "/ps7/S_AXI_HP0" Clk "Auto"} [get_bd_intf_pins $master]
}
connect_bd_net -quiet [get_bd_pins ps7/FCLK_CLK0] [get_bd_pins burnwatch_0/ap_clk]
create_bd_cell -type ip -vlnv xilinx.com:ip:xlconcat:* irq_concat
set_property CONFIG.NUM_PORTS {3} [get_bd_cells irq_concat]
connect_bd_net [get_bd_pins burnwatch_0/irq] [get_bd_pins irq_concat/In0]
connect_bd_net [get_bd_pins axi_dma_0/mm2s_introut] [get_bd_pins irq_concat/In1]
connect_bd_net [get_bd_pins axi_dma_0/s2mm_introut] [get_bd_pins irq_concat/In2]
connect_bd_net [get_bd_pins irq_concat/dout] [get_bd_pins ps7/IRQ_F2P]
assign_bd_address
validate_bd_design
save_bd_design

set bd [get_files */system.bd]
generate_target all $bd
add_files -norecurse [make_wrapper -files $bd -top]
set_property top system_wrapper [current_fileset]
launch_runs impl_1 -to_step write_bitstream -jobs 4
wait_on_run impl_1
open_run impl_1
report_timing_summary -report_unconstrained -file [file join $out timing.rpt]
report_utilization -hierarchical -file [file join $out utilization.rpt]
foreach delay_type {max min} {
    set worst [get_timing_paths -delay_type $delay_type -max_paths 1]
    if {![llength $worst] || [get_property SLACK $worst] < 0} {error "Timing failed ($delay_type); see timing.rpt"}
}
file copy -force [file join [get_property DIRECTORY [get_runs impl_1]] system_wrapper.bit] [file join $out burnwatch_axis.bit]
set hwh [lindex [glob [file join $out *.gen sources_1 bd system hw_handoff *.hwh]] 0]
file copy -force $hwh [file join $out burnwatch_axis.hwh]
