# Run from repository root with Vivado in batch mode.
set src [file dirname [file normalize [info script]]]
set rtl [file join $src tile_engine.sv]
set top burnwatch_axis
if {$argc == 1 && [lindex $argv 0] eq "axil"} {
    set top burnwatch_top
} elseif {$argc != 0} {
    error "Expected no arguments (stream) or -tclargs axil (complete register wrapper)"
}
set results [file normalize [expr {$top eq "burnwatch_top" ? "runs/rtl/axil_ooc" : "runs/rtl/axis_ooc"}]]
file mkdir $results
file delete -force [file join $results result.txt]
create_project -in_memory -part xc7z020clg400-1
read_verilog -sv [list $rtl [file join $src burnwatch_axis.sv]]
if {$top eq "burnwatch_top"} {
    read_verilog -sv [file join $src burnwatch_axil.sv]
    read_verilog [file join $src burnwatch_top.v]
}
synth_design -top $top -part xc7z020clg400-1 -mode out_of_context
create_clock -name ap_clk -period 10.000 [get_ports ap_clk]
# This constraint models an external parent clock buffer, not a package pin.
set_property HD.CLK_SRC BUFGCTRL_X0Y0 [get_ports ap_clk]
set_property HD.PARTITION 1 [current_design]
write_checkpoint -force [file join $results ${top}_core_synth.dcp]
opt_design
place_design
phys_opt_design
route_design
report_utilization -file [file join $results utilization.rpt]
report_timing_summary -report_unconstrained -file [file join $results timing_summary.rpt]
report_route_status -file [file join $results route_status.rpt]
report_drc -file [file join $results drc.rpt]
write_checkpoint -force [file join $results ${top}_core_routed.dcp]
foreach type {max min} {
    set path [get_timing_paths -delay_type $type -max_paths 1 -from [get_clocks ap_clk] -to [get_clocks ap_clk]]
    if {[llength $path] != 1} { error "No internal $type path" }
    set slack($type) [get_property SLACK $path]
    if {![string is double -strict $slack($type)] || $slack($type) < 0.0} {
        error "Internal $type slack failed: $slack($type) ns"
    }
}
set fp [open [file join $results result.txt] w]
puts $fp "$top OOC 10 ns internal setup and hold PASS"
puts $fp "WNS $slack(max) ns, WHS $slack(min) ns"
puts $fp "Check pulse width, routing and DRC separately. Boundary timing excluded."
close $fp
puts "BURNWATCH AXIS OOC: $results"
close_project
