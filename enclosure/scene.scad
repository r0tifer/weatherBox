// Preview scenes built from the exported STLs (clean colours, no preview artefacts).
// Used by render_previews.sh; not needed for printing.
include <weatherbox_frame.scad>

view = "front";   // front, exploded, back, inside

module frame_i() color(c_wood) import("stl/frame.stl");
module mat_i() color(c_white) translate([0, 0, mat_t]) mirror([0, 0, 1]) import("stl/mat.stl");
module carrier_i() color(c_black) translate([0, 0, Z_fb]) rotate([0, 180, 0]) import("stl/carrier.stl");  // turned over, as in real life
module lid_i() color([0.22, 0.22, 0.23]) import("stl/lid.stl");

module scene(ex = 0, show_lid = true) {
    if (show_lid) translate([0, 0, -ex]) lid_i();
    translate([0, 0, ex * 0]) carrier_i();
    electronics_dummy(Z_fb - plate_t);
    translate([0, 0, Z_fb + reb_d - mat_t - pnl_t + 1.2 * ex]) panel_dummy();
    translate([0, 0, Z_fb + reb_d - mat_t + 2 * ex]) mat_i();
    translate([0, 0, Z_fb + 3 * ex]) frame_i();
}

// Views are rendered lying down (front up) because OpenSCAD lights those faces best.
if (view == "front" || view == "hero") scene(0);
else if (view == "exploded") scene(40);
else if (view == "back") rotate([0, 180, 0]) scene(0);
else if (view == "inside") rotate([0, 180, 0]) scene(0, false);
