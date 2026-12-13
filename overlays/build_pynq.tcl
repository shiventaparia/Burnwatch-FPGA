# Run after hls/run_hls.tcl has exported the tile_engine IP.
set root [file normalize [file join [file dirname [info script]] ..]]
set out [file join $root overlays build]
set work [file join $root hls build]
if {[info exists ::env(BW_HLS_WORK)]} {set work $::env(BW_HLS_WORK)}
set ip [file join $work tile_engine_prj sol1 impl ip]
if {![file isdirectory $ip]} {error "Export the HLS IP first: $ip"}
create_project burnwatch $out -part xc7z020clg400-1 -force
set boards [get_board_parts -quiet -latest_file_version {*:pynq-z2:*}]
if {![llength $boards]} {error "Install the TUL PYNQ-Z2 Vivado board files"}
set_property board_part [lindex $boards 0] [current_project]
set_property ip_repo_paths $ip [current_project]
update_ip_catalog
create_bd_design burnwatch_system
create_bd_cell -type ip -vlnv xilinx.com:ip:processing_system7:* ps7
apply_bd_automation -rule xilinx.com:bd_rule:processing_system7 -config {make_external "FIXED_IO, DDR" apply_board_preset "1"} [get_bd_cells ps7]
set_property -dict [list CONFIG.PCW_USE_M_AXI_GP0 {1} CONFIG.PCW_USE_S_AXI_HP0 {1} CONFIG.PCW_FPGA0_PERIPHERAL_FREQMHZ {100}] [get_bd_cells ps7]
set core [lindex [get_ipdefs -all -filter {NAME == tile_engine}] 0]
create_bd_cell -type ip -vlnv $core tile_engine_0
connect_bd_net [get_bd_pins ps7/FCLK_CLK0] [get_bd_pins tile_engine_0/ap_clk]
apply_bd_automation -rule xilinx.com:bd_rule:axi4 -config {Master "/ps7/M_AXI_GP0" Clk "Auto"} [get_bd_intf_pins tile_engine_0/s_axi_control]
foreach port {m_axi_gmem0 m_axi_gmem1} {
    apply_bd_automation -rule xilinx.com:bd_rule:axi4 -config {Slave "/ps7/S_AXI_HP0" Clk "Auto"} [get_bd_intf_pins tile_engine_0/$port]
}
assign_bd_address
validate_bd_design
save_bd_design
set bd [get_files */burnwatch_system.bd]
generate_target all $bd
add_files -norecurse [make_wrapper -files $bd -top]
set_property top burnwatch_system_wrapper [current_fileset]
launch_runs impl_1 -to_step write_bitstream -jobs 4
wait_on_run impl_1
set run [get_property DIRECTORY [get_runs impl_1]]
# Keep the reports with the exact bitstream being evaluated.
open_run impl_1
report_timing_summary -report_unconstrained -file [file join $out timing.rpt]
report_utilization -hierarchical -file [file join $out utilization.rpt]
report_clock_interaction -file [file join $out clocks.rpt]
report_drc -file [file join $out drc.rpt]
foreach delay_type {max min} {
    set worst [get_timing_paths -delay_type $delay_type -max_paths 1]
    if {![llength $worst]} {error "No constrained $delay_type path found"}
    if {[get_property SLACK $worst] < 0} {
        error "Timing failed for $delay_type paths. Inspect timing.rpt before loading the overlay."
    }
}

file copy -force [file join $run burnwatch_system_wrapper.bit] [file join $out burnwatch.bit]
set hwh [lindex [glob -nocomplain [file join $out *.gen sources_1 bd burnwatch_system hw_handoff *.hwh]] 0]
file copy -force $hwh [file join $out burnwatch.hwh]

