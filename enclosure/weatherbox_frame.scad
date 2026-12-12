// weatherBox picture-frame wall case
// ------------------------------------------------------------------
// Parametric OpenSCAD model of a picture-frame style wall case for:
//   - Waveshare 7.5" e-Paper V2 raw panel + e-Paper Driver HAT (SKU 13504)
//   - Raspberry Pi 3 Model B
//   - Adafruit BMP280 (2651) and a generic SCD41 breakout
//   - one Adafruit 1490 tactile button
//
// Four printed parts (see README.md for colours, print settings, assembly):
//   frame   : moulded picture frame (Wood PLA), printed back-side down
//   mat     : bevel-cut mat board (White PLA), printed front-side down
//   carrier : back plate + shadow box holding the electronics (Black PLA)
//   lid     : back cover with keyhole hangers (Black PLA)
//
// Render one part:  openscad -D 'part="frame"' -o frame.stl weatherbox_frame.scad
// Parts: frame, mat, carrier, lid, assembly, exploded, back
//
// Coordinates in "assembly": x right, y up (as seen from the front),
// z towards the viewer. The wall is the plane z = 0.
// All units mm.
// ------------------------------------------------------------------

part = "assembly";

$fn = 48;
eps = 0.01;

// ---------------- Bought parts (datasheet values) ----------------
// Waveshare 7.5" V2 raw panel (GDEW075T7 class): outline 170.2 x 111.2,
// active area 163.2 x 97.92, ~1.2 mm thick. The active area is centred
// left/right (3.5 mm margins). The extra vertical margin is on the FPC
// (ribbon) side; 9.78 / 3.5 is our reading of the drawing, so check it
// against your panel (or print the mat first, it is quick).
pnl_w = 170.2;
pnl_h = 111.2;
pnl_t = 1.25;
aa_w = 163.2;
aa_h = 97.92;
aa_fpc = 9.78;                       // margin on the ribbon side (top)
aa_far = pnl_h - aa_h - aa_fpc;      // margin opposite the ribbon (3.5)
fpc_w = 26;                          // ribbon width allowance (~24 mm)

// Raspberry Pi 3 Model B: 85 x 56, M2.5 holes 58 x 49 apart, 3.5 from edges
pi_l = 85;
pi_wd = 56;
pi_holes = [[3.5, 3.5], [61.5, 3.5], [3.5, 52.5], [61.5, 52.5]];
pi_usb_x = 10.6;                     // micro-USB centre from the SD-card end

// Waveshare e-Paper driver board, measured by Mike (Dec 8): 65.4 x 30.4,
// holes 60.57 x 26 centre to centre. It joins the panel's breakout board by
// a 200 mm ribbon, so it can sit anywhere in the box.
hat_l = 65.4;
hat_wd = 30.4;
hat_hx = 60.57;  hat_hy = 26;
hat_holes = [for (i = [-1, 1], j = [-1, 1]) [hat_l / 2 + i * hat_hx / 2, hat_wd / 2 + j * hat_hy / 2]];

// Panel breakout (FPC adapter) board, measured: 32 x 18, holes 27.54 x 13.5.
// The panel's ribbon tail reaches 20.87 mm from the glass to this board, so it
// mounts right under the ribbon slot.
brk_l = 32;
brk_wd = 18;
brk_hx = 27.54;  brk_hy = 13.5;
brk_holes = [for (i = [-1, 1], j = [-1, 1]) [brk_l / 2 + i * brk_hx / 2, brk_wd / 2 + j * brk_hy / 2]];
brk_standoff = 4;

// Sensor boards slide edge-first into card guides. Set these to the
// width of YOUR boards (the edge that sits in the guides) + nothing.
// Boards stand on edge in the guides; bw is the side across the guides, the
// other side points towards the lid. Measured by Mike (Dec 8).
scd_board_w = 21.6;                  // generic SCD41 board, 21.6 x 13.5
bmp_board_w = 25.52;                 // Adafruit BMP280 2651 (STEMMA QT), 25.52 x 17.75
board_t = 1.6;

// Adafruit 1490 tactile button: 6 x 6 mm body, round actuator
btn_body = 6.1;
btn_act_d = 4.0;                     // hole for the actuator

// Screw holes in the box. self_tap = true: the machine screws cut their own
// threads straight into the plastic (no inserts). false: holes for heat-set
// inserts (sizes for common Ruthex/CNC Kitchen inserts).
self_tap = true;
m3_ins_d  = self_tap ? 2.6 : 4.0;  m3_ins_h  = self_tap ? 7.0 : 6.0;
m25_ins_d = self_tap ? 2.1 : 3.6;  m25_ins_h = self_tap ? 5.0 : 4.5;
m3_clear = 3.4;
// The frame's 8 back holes stay 4.0 mm either way: an M3 insert, or a #10 sheet-metal
// screw tapped straight in. With self_tap the plate's holes are opened up for the #10.
frame_hole_d = 4.0;  frame_hole_h = 6.0;
frame_clear = self_tap ? 5.2 : m3_clear;
m3_csk_d = 6.4;                      // M3 flat-head countersink

// ---------------- Look ----------------
mat_side = 18;                       // visible mat border, left/right/top
mat_top  = 18;
mat_bot  = 22;                       // "weighted" bottom, like a real mat
mat_t    = 2.4;
mould_w  = 20;                       // frame moulding width (front view)
frame_d  = 16;                       // frame depth at the outer bead
lip      = 4;                        // how far the frame lip overlaps the mat

// Text debossed on the back of the lid
title_text = "weatherBox";
maker_text = "Michael Levesque";
year_text  = "2026";
emblem     = "pixel_cloud";       // "snowflake", "pixel_cloud" or "none"
emblem_side = true;              // true: emblem left of the text; false: above it

// ---------------- Shadow box ----------------
wall   = 2.4;
plate_t = 3;
box_in_w = 196;
box_in_h = 136;
box_din  = 25;                       // inside depth (Pi USB stack is ~16 tall)
lid_t  = 3;
pi_standoff = 5;
hat_standoff = 5;

// ---------------- Derived ----------------
win_w = aa_w + 0.4;                  // mat window (back side) = active area
win_h = aa_h + 0.4;
win_cy = (mat_bot - mat_top) / 2;    // window sits a little above centre
sight_w = win_w + 2 * mat_side;      // frame opening
sight_h = win_h + mat_top + mat_bot;
outer_w = sight_w + 2 * mould_w;
outer_h = sight_h + 2 * mould_w;
reb_w = sight_w + 2 * lip;
reb_h = sight_h + 2 * lip;
reb_d = mat_t + pnl_t + 0.85;        // mat + panel + ~1 mm foam tape
mat_w = reb_w - 0.6;
mat_h = reb_h - 0.6;
pnl_cy = win_cy + (aa_fpc - aa_far) / 2;  // panel centre (ribbon at top)
pnl_top = pnl_cy + pnl_h / 2;
plate_w = outer_w - 6;
plate_h = outer_h - 6;
box_w = box_in_w + 2 * wall;
box_h = box_in_h + 2 * wall;
bx = box_in_w / 2;                   // inner half sizes
by = box_in_h / 2;
box_top_z = plate_t + box_din;       // carrier coords: top of walls
screw_u = 7.5;                       // frame screws, from the outer edge

// Layout inside the box (front view coordinates)
pi_x0 = -90;  pi_y0 = -56;           // Pi stands upright, micro-USB faces left
hat_x0 = 22;  hat_y0 = 2;             // driver board, middle right
brk_x0 = -brk_l / 2;                 // breakout board, just under the ribbon slot
div_y = -30;                         // top of the sensor chamber
div_x = -22;                         // left side of the sensor chamber
gap_x0 = 34;  gap_x1 = 46;           // double wall between SCD41 and BMP280
scd_cx = (div_x + 1 + gap_x0) / 2;
bmp_cx = (gap_x1 + bx) / 2;
board_y = -by + 9;                   // sensor boards sit 9 mm above the vents
btn_y = 15;
lid_screws = [[-bx + 3.5, -by + 3.5], [bx - 3.5, -by + 3.5], [-bx + 3.5, by - 3.5],
              [bx - 3.5, by - 3.5], [-bx + 3.5, 45], [bx - 3.5, 5],
              [(gap_x0 + gap_x1) / 2, -by + 3.5]];
keyholes = [[-60, 44], [60, 44]];    // 120 mm apart, centre of the big hole

brk_y0 = pnl_top + 0.5 - 1 - brk_wd;    // top edge 1 mm below the ribbon slot
Z_fb = lid_t + box_din + plate_t;    // assembly z of the frame's back face

echo(str("Frame outer: ", outer_w, " x ", outer_h, " mm, depth from wall ",
         Z_fb + frame_d, " mm"));
echo(str("Mat: ", mat_w, " x ", mat_h, "  window ", win_w, " x ", win_h));
echo(str("Plate: ", plate_w, " x ", plate_h, "  Box: ", box_w, " x ", box_h));

// ---------------- Helpers ----------------
module rrect(w, h, r) {
    offset(r) square([w - 2 * r, h - 2 * r], center = true);
}

module rbox(w, h, d, r) {
    linear_extrude(d) rrect(w, h, r);
}

function arc(c, r, a0, a1, n = 16) =
    [for (i = [0 : n]) let(a = a0 + (a1 - a0) * i / n) [c[0] + r * cos(a), c[1] + r * sin(a)]];

// ---------------- Frame ----------------
// Profile in (u, h): u = distance in from the outer edge, h = height above the back.
// Outer bead, deep cove, small inner bead, then the lip over the mat.
function frame_profile() = concat(
    [[0, 0], [0, frame_d - 3]],
    arc([3, frame_d - 3], 3, 180, 90),                // outer bead
    [[5.5, frame_d]],
    arc([14, frame_d], 8.5, 180, 270),                // cove
    [[15, frame_d - 8.5]],
    arc([16.5, frame_d - 8.5], 1.5, 180, 0, 10),      // inner bead
    [[18, frame_d - 9.2], [mould_w, frame_d - 9.2],   // flat lip
     [mould_w, reb_d], [mould_w - lip, reb_d], [mould_w - lip, 0]]
);

module frame_side(len, half) {
    // one mitered side, outer edge at y = -half, running along x
    intersection() {
        translate([0, -half, 0]) rotate([90, 0, 90])
            linear_extrude(height = len + 2, center = true) polygon(frame_profile());
        translate([0, 0, -1]) linear_extrude(frame_d + 2) polygon([
            // 45 degree miters, nudged 0.03 mm outwards so the sides overlap
            [-len / 2 - 1.03, -half - 1], [len / 2 + 1.03, -half - 1],
            [len / 2 - mould_w - 1 + 0.03, -half + mould_w + 1],
            [-len / 2 + mould_w + 1 - 0.03, -half + mould_w + 1]]);
    }
}

function frame_screws() = let(
    sx = outer_w / 2 - screw_u, sy = outer_h / 2 - screw_u)
    [[-sx, -sy], [sx, -sy], [-sx, sy], [sx, sy], [0, -sy], [0, sy], [-sx, 0], [sx, 0]];

module frame() {
    difference() {
        union() {
            frame_side(outer_w, outer_h / 2);
            rotate(180) frame_side(outer_w, outer_h / 2);
            rotate(90) frame_side(outer_h, outer_w / 2);
            rotate(-90) frame_side(outer_h, outer_w / 2);
        }
        for (p = frame_screws())
            translate([p[0], p[1], -eps]) cylinder(d = frame_hole_d, h = frame_hole_h + 0.5);
    }
}

// ---------------- One-piece frame + mat (two colours) ----------------
// The mat fills the frame's recess, so the frame and mat print together with
// the AMS: wood for the frame, white for the mat. The panel drops into a pocket
// in the back. Frame coordinates: z = 0 is the back face.
op_pocket = pnl_t + 0.65;            // panel + ~1 mm foam tape, compressed

module op_window_cut() {
    // vertical window up to the bevel, then the 45 degree bevel to the front
    translate([0, win_cy, 0]) {
        translate([0, 0, -1]) linear_extrude(reb_d - mat_t + 1 + eps) square([win_w, win_h], center = true);
        hull() {
            translate([0, 0, reb_d - mat_t]) linear_extrude(eps) square([win_w, win_h], center = true);
            translate([0, 0, reb_d]) linear_extrude(eps + 0.01)
                square([win_w + 2 * mat_t, win_h + 2 * mat_t], center = true);
        }
    }
}

module op_pocket_cut() {
    translate([0, pnl_cy, -1]) linear_extrude(op_pocket + 1)
        square([pnl_w + 0.5, pnl_h + 0.5], center = true);
    // room for the ribbon to leave the top edge
    translate([0, pnl_top, -1]) linear_extrude(op_pocket + 1)
        translate([-(fpc_w + 6) / 2, -1]) square([fpc_w + 6, reb_h / 2 - pnl_top + 1]);
}

// white: the visible mat, from the top of the panel pocket to the lip
module onepiece_mat() {
    difference() {
        translate([0, 0, op_pocket]) linear_extrude(reb_d - op_pocket) square([reb_w, reb_h], center = true);
        op_window_cut();
        op_pocket_cut();
    }
}

// wood: the frame plus the hidden ring around the panel pocket
module onepiece_frame() {
    frame();
    difference() {
        linear_extrude(op_pocket + eps) square([reb_w + 0.02, reb_h + 0.02], center = true);
        op_pocket_cut();
        op_window_cut();
    }
}

// ---------------- Mat ----------------
// Modelled back face at z = 0, front face at z = mat_t, fence behind (z < 0).
module mat() {
    difference() {
        translate([0, 0, 0]) rbox(mat_w, mat_h, mat_t, 1);
        // 45 degree bevel window, wider at the front like a cut mat
        translate([0, win_cy, 0]) hull() {
            translate([0, 0, -eps]) linear_extrude(eps) square([win_w, win_h], center = true);
            translate([0, 0, mat_t]) linear_extrude(eps + 0.01)
                square([win_w + 2 * mat_t, win_h + 2 * mat_t], center = true);
        }
    }
    // locating fence for the panel (gap at the top for the ribbon)
    fh = pnl_t - 0.05;
    translate([0, pnl_cy, -fh]) difference() {  // overlaps the mat by eps
        rbox(pnl_w + 0.5 + 2.4, pnl_h + 0.5 + 2.4, fh + eps, 1);
        translate([0, 0, -eps]) linear_extrude(fh + 1) square([pnl_w + 0.5, pnl_h + 0.5], center = true);
        translate([0, pnl_h / 2, -eps]) linear_extrude(fh + 1) square([fpc_w + 6, 10], center = true);
        // break the long sides so the fence never bows the mat
        for (s = [-1, 1]) translate([s * 42, 0, -eps]) linear_extrude(fh + 1)
            square([12, pnl_h + 10], center = true);
    }
}

// ---------------- Carrier (plate + shadow box) ----------------
// Modelled with z = 0 at the plate front (against the frame), +z towards the wall.
module standoff(d_ins, h, od = 6.5) {
    difference() {
        cylinder(d = od, h = h);
        translate([0, 0, max(h - (d_ins == m3_ins_d ? m3_ins_h : m25_ins_h), 0.6)]) cylinder(d = d_ins, h = 40);
    }
}

function pi_pt(p) = [pi_x0 + p[1], pi_y0 + p[0]];   // Pi upright: long side vertical
function hat_pt(p) = [hat_x0 + p[0], hat_y0 + p[1]];
function brk_pt(p) = [brk_x0 + p[0], brk_y0 + p[1]];

module card_guides(cx, bw) {
    // two posts with slots facing each other; the board slides in from the lid side
    // and stands 3 mm off the plate, parallel to the vented bottom wall
    for (s = [-1, 1]) translate([cx, board_y, plate_t - eps]) difference() {
        translate([s > 0 ? bw / 2 - 0.9 : -(bw / 2 - 0.9) - 5, -4, 0]) cube([5, 8, box_din - 2]);
        translate([s > 0 ? bw / 2 - 1.9 : -(bw / 2 + 0.3), -(board_t + 0.4) / 2, 3])
            cube([2.2, board_t + 0.4, box_din]);
    }
}

module vent_row(n, pitch, len, w = 2.2) {
    for (i = [0 : n - 1]) translate([(i - (n - 1) / 2) * pitch, 0])
        square([w, len], center = true);
}

// Where each board goes, inlaid in a second colour on the box floor. Positions are in
// front-view coordinates; each label is pre-mirrored because the carrier is exported
// mirrored (it is turned over in use), so the text reads right as you look into the box.
label_depth = 0.4;
carrier_labels = [
    // [x, y, text, size]
    [pi_x0 + pi_wd / 2, pi_y0 + pi_l / 2 + 4, "RASPBERRY PI", 4.5],
    [pi_x0 + pi_wd / 2, pi_y0 + pi_l / 2 - 5, "POWER TO NOTCH", 3],
    [hat_x0 + hat_l / 2, hat_y0 + hat_wd / 2, "E-PAPER DRIVER", 4],
    [brk_x0 + brk_l / 2, brk_y0 + brk_wd / 2, "SCREEN", 3.5],
    [scd_cx, (board_y + div_y) / 2 + 1, "SCD41", 4],
    [bmp_cx, (board_y + div_y) / 2 + 1, "BMP280", 4],
];
module carrier_labels_2d() {
    for (l = carrier_labels) translate([l[0], l[1]]) mirror([1, 0, 0])
        text(l[2], size = l[3], halign = "center", valign = "center",
             font = "Liberation Sans:style=Bold");
}

module carrier() {
    zc = plate_t + box_din / 2;
    difference() {
        union() {
            // plate
            rbox(plate_w, plate_h, plate_t, 3);
            // walls
            translate([0, 0, plate_t - eps]) difference() {
                rbox(box_w, box_h, box_din + eps, 4);
                translate([0, 0, -1]) rbox(box_in_w, box_in_h, box_din + 2, 1.6);
            }
            // lid screw bosses
            for (p = lid_screws) translate([p[0], p[1], plate_t - eps])
                standoff(m3_ins_d, box_din + eps, 8.5);
            // Pi and HAT standoffs
            for (p = pi_holes) translate(concat(pi_pt(p), plate_t - eps))
                standoff(m25_ins_d, pi_standoff + eps);
            for (p = hat_holes) translate(concat(hat_pt(p), plate_t - eps))
                standoff(m25_ins_d, hat_standoff + eps);
            for (p = brk_holes) translate(concat(brk_pt(p), plate_t - eps))
                standoff(m25_ins_d, brk_standoff + eps, 5.5);
            // sensor chamber walls (full height, the lid closes them)
            translate([div_x - 1, div_y - 1, plate_t - eps]) cube([bx - div_x + 2, 2, box_din]);
            translate([div_x - 1, -by - eps, plate_t - eps]) cube([2, div_y - -by + 1, box_din]);
            for (x = [gap_x0, gap_x1 - 2]) translate([x, -by - eps, plate_t - eps])
                cube([2, div_y - -by, box_din]);
            // card guides
            card_guides(scd_cx, scd_board_w);
            card_guides(bmp_cx, bmp_board_w);
            // button sleeve on the right wall, built up from the plate so it
            // needs no supports
            translate([bx - 7, btn_y - 5, plate_t - eps]) cube([7 + eps, 10, zc + 5 - plate_t]);
            // cable tie anchor near the power notch
            translate([-bx + 2, -30, plate_t - eps]) difference() {
                cube([6, 8, 6]);
                translate([-1, 2.5, 1.5]) cube([8, 3, 2.2]);
            }
        }
        // ribbon slot through the plate (just above the panel's top edge)
        translate([0, pnl_top + 0.5 + 3, -1]) linear_extrude(plate_t + 2)
            rrect(fpc_w + 8, 6, 1);
        // self-tapping: run the board screw holes down into the plate so a
        // 6 mm screw never bottoms out
        if (self_tap) for (q = concat([for (p = pi_holes) pi_pt(p)], [for (p = hat_holes) hat_pt(p)],
                                     [for (p = brk_holes) brk_pt(p)]))
            translate([q[0], q[1], 1]) cylinder(d = m25_ins_d, h = 20);
        // board labels (filled by carrier_labels.stl)
        translate([0, 0, plate_t - label_depth]) linear_extrude(label_depth + 1) carrier_labels_2d();
        // frame screw holes
        for (p = frame_screws()) translate([p[0], p[1], -1]) cylinder(d = frame_clear, h = plate_t + 2);
        // button: body pocket from inside, actuator hole through the wall
        translate([bx - 7 - 1, btn_y - btn_body / 2 - 0.15, zc - btn_body / 2 - 0.15])
            cube([7 + 1, btn_body + 0.3, btn_body + 0.3]);
        translate([bx - 1, btn_y, zc]) rotate([0, 90, 0]) cylinder(d = btn_act_d, h = wall + 2);
        translate([bx + wall - 0.8, btn_y, zc]) rotate([0, 90, 0]) cylinder(d1 = btn_act_d, d2 = 9, h = 0.8 + eps);
        // micro-USB power plug notch in the left wall (open towards the lid)
        translate([-bx - wall - 1, pi_y0 + pi_usb_x - 6.5, plate_t + pi_standoff - 1])
            cube([wall + 2, 13, box_din]);
        // wire notches in the sensor chamber walls, at the lid side
        for (x = [scd_cx, bmp_cx]) translate([x - 4, div_y - 2, box_top_z - 5]) cube([8, 4, 6]);
        // vents: bottom wall under each sensor bay
        for (b = [[scd_cx, 9], [bmp_cx, 8]]) translate([b[0], -by - wall - 1, plate_t + 3])
            rotate([-90, 0, 0]) linear_extrude(wall + 2) mirror([0, 1, 0])
                translate([0, box_din / 2 - 2.5]) vent_row(b[1], 5, box_din - 7);
        // vents: right wall beside the BMP280 bay
        translate([bx - 1, (-by + div_y) / 2, plate_t + 3]) rotate([0, 90, 0])
            linear_extrude(wall + 2) translate([-(box_din - 7) / 2 - 0, 0]) rotate(90)
                vent_row(6, 5, box_din - 7);
        // vents: top wall over the Pi (hot air out)
        translate([-62, by - 1, plate_t + 3]) rotate([-90, 0, 0]) linear_extrude(wall + 2)
            mirror([0, 1, 0]) translate([0, box_din / 2 - 2.5]) vent_row(9, 5, box_din - 7);
        // vents: left wall above the Pi
        translate([-bx - wall - 1, 50, plate_t + 3]) rotate([0, 90, 0])
            linear_extrude(wall + 2) translate([-(box_din - 7) / 2, 0]) rotate(90)
                vent_row(4, 5, box_din - 7);
    }
}

// ---------------- Lid ----------------
// Modelled with z = 0 at the wall side, z = lid_t inside.
module keyhole_cut() {
    // big hole (screw head enters), slot upwards (head hangs at the top)
    translate([0, 0, -1]) cylinder(d = 9, h = lid_t + 1 + 3.5);
    translate([0, 0, -1]) linear_extrude(lid_t + 2) hull() {
        circle(d = 4.6); translate([0, 11]) circle(d = 4.6);
    }
    translate([0, 0, lid_t - eps]) linear_extrude(3.5) hull() {
        circle(d = 9.6); translate([0, 11]) circle(d = 9.6);
    }
}

// A snowflake drawn as circuit traces: six arms with side branches, each ending in a
// solder pad, around a little chip. Lines are 1.2 mm so they engrave cleanly.
module trace(a, b, w = 1.2) hull() { translate(a) circle(d = w, $fn = 16); translate(b) circle(d = w, $fn = 16); }
module pad(d = 3.0, hole = 1.1) difference() { circle(d = d, $fn = 24); circle(d = hole, $fn = 16); }

module circuit_snowflake(r = 14) {
    for (k = [0 : 5]) rotate(k * 60 + 90) {
        trace([3.6, 0], [r - 1.5, 0]);
        translate([r, 0]) pad();
        // branches with vias
        for (s = [-1, 1]) {
            trace([r * 0.45, 0], [r * 0.45 + 3.2, s * 3.2]);
            translate([r * 0.45 + 3.2 + 0.9, s * (3.2 + 0.9)]) pad(2.2, 0.8);
            trace([r * 0.72, 0], [r * 0.72 + 2.2, s * 2.2]);
        }
    }
    // the chip in the middle, with a pin-1 dot
    difference() {
        rotate(45) square(5.2, center = true);
        rotate(45) square(3.0, center = true);
    }
}

// An 8-bit cloud raining ones and zeros.
cloud_bitmap = [
    ".......#####........",
    ".....#########......",
    "....###########.###.",
    "..#################.",
    ".###################",
    "####################",
    "####################",
    ".##################."];
digit_bitmaps = [
    ["###", "#.#", "#.#", "#.#", "###"],   // 0
    [".#.", "##.", ".#.", ".#.", "###"]];  // 1

module bitmap(rows, px) {
    for (r = [0 : len(rows) - 1], c = [0 : len(rows[r]) - 1])
        if (rows[r][c] == "#")
            translate([c * px, -r * px]) square(px + 0.01);  // solid pixels: gaps under 0.4 mm would not print
}

module pixel_cloud(px = 1.4, dpx = 1.0) {
    translate([-10 * px, 14]) bitmap(cloud_bitmap, px);
    for (d = [[-11, 0, 1], [-4, 0, 0], [3, 0, 1], [10, 0, 1],
              [-7.5, 1, 0], [-0.5, 1, 1], [6.5, 1, 0]])
        translate([d[0] - 1.5 * dpx, -1 - d[1] * 7.5]) bitmap(digit_bitmaps[d[2]], dpx);
}

// The text block and emblem as seen from behind (x to the viewer's right).
// The Pi's lid vents sit at the viewer's right, so the side-by-side layout
// is shifted left to stay clear of them.
module back_label(what = "all") {
    // raised into the open area between the keyholes and the vents
    translate([-8, 26]) back_label_body(what);
}

module back_label_body(what) {
    tx = emblem_side && emblem != "none" ? 8 : 0;     // text block centre
    if (what != "emblem") translate([tx, 0]) {
        text(title_text, size = 7, halign = "center", valign = "center",
             font = "Liberation Sans:style=Bold");
        translate([0, -14]) text(maker_text, size = 7, halign = "center", valign = "center",
             font = "Liberation Serif:style=Bold Italic");
        translate([0, -26]) text(year_text, size = 7, halign = "center", valign = "center",
             font = "Liberation Serif:style=Bold Italic");
    }
    // side: centred on the text block (y -30 .. +4); top: above it
    epos = emblem_side ? (emblem == "snowflake" ? [-42, -12] : [-42, -14]) : [0, 23];
    if (what != "text") translate(epos) {
        if (emblem == "snowflake") circuit_snowflake();
        if (emblem == "pixel_cloud") pixel_cloud();
    }
}

module lid() {
    difference() {
        union() {
            rbox(box_w, box_h, lid_t, 4);
            // locating lip that drops just inside the walls
            translate([0, 0, lid_t - eps]) difference() {
                rbox(box_in_w - 0.6, box_in_h - 0.6, 2, 1.3);
                translate([0, 0, -1]) rbox(box_in_w - 4.6, box_in_h - 4.6, 4, 1);
                // clear the screw bosses and chamber walls
                for (p = lid_screws) translate([p[0], p[1], -1]) cylinder(d = 9, h = 5);
                translate([div_x - 2, -by - 1, -1]) cube([bx - div_x + 3, div_y + by + 3, 5]);
                translate([-bx - 2, pi_y0 + pi_usb_x - 8, -1]) cube([6, 16, 5]);
            }
            // keyhole bosses
            for (k = keyholes) translate([k[0] - 8, k[1] - 8, lid_t - eps]) cube([16, 27, 5]);
        }
        for (k = keyholes) translate([k[0], k[1], 0]) keyhole_cut();
        for (p = lid_screws) translate([p[0], p[1], 0]) {
            translate([0, 0, -1]) cylinder(d = m3_clear, h = lid_t + 2);
            translate([0, 0, -eps]) cylinder(d1 = m3_csk_d, d2 = m3_clear - 0.2, h = 1.7);
        }
        // vents over the Pi
        translate([pi_x0 + pi_wd / 2, pi_y0 + pi_l / 2 - 8, -1]) linear_extrude(lid_t + 2)
            for (j = [-1, 0, 1]) translate([0, j * 22]) vent_row(9, 5, 16);
        // vents over the sensor bays
        for (b = [[scd_cx, 8], [bmp_cx, 8]]) translate([b[0], (-by + div_y) / 2, -1])
            linear_extrude(lid_t + 2) vent_row(b[1], 5, 22);
        // name, maker's mark and emblem debossed on the wall side. Laid out as seen
        // from behind, then mirrored into the model's coordinates.
        translate([0, 0, -eps]) linear_extrude(0.6) mirror([1, 0, 0]) back_label();
    }
}

// ---------------- Preview stand-ins ----------------
module panel_dummy() {
    color([0.93, 0.93, 0.90]) translate([0, pnl_cy, 0]) linear_extrude(pnl_t) square([pnl_w, pnl_h], center = true);
    // a fake screen so the preview reads as a weather display
    color([0.12, 0.12, 0.12]) translate([0, win_cy, pnl_t]) {
        translate([-70, 22, 0]) linear_extrude(0.05) text("12:34", size = 26, font = "Liberation Sans:style=Bold");
        translate([22, 34, 0]) linear_extrude(0.05) text("-3°C  Snow", size = 8, font = "Liberation Sans");
        translate([22, 20, 0]) linear_extrude(0.05) text("Wed 24 Dec", size = 6, font = "Liberation Sans");
        translate([-70, -20, 0]) linear_extrude(0.05) text("Indoor 21.4°C   46%", size = 7, font = "Liberation Sans");
        translate([-70, -34, 0]) linear_extrude(0.05) text("CO2 640 ppm   1013 hPa", size = 7, font = "Liberation Sans");
        translate([-75, 8, 0]) linear_extrude(0.05) square([150, 0.6]);
    }
}

module electronics_dummy(z0) {
    // z0 = assembly z of the plate's back face; parts hang towards the wall
    color([0.1, 0.5, 0.2]) translate([pi_x0, pi_y0, z0 - pi_standoff - 1.4]) cube([pi_wd, pi_l, 1.4]);
    color([0.75, 0.75, 0.78]) translate([pi_x0 + 2, pi_y0 + pi_l - 21, z0 - pi_standoff - 1.4 - 16]) cube([53, 21, 16]);
    color([0.1, 0.3, 0.6]) translate([hat_x0, hat_y0, z0 - hat_standoff - 1.4]) cube([hat_l, hat_wd, 1.4]);
    color([0.1, 0.3, 0.6]) translate([brk_x0, brk_y0, z0 - brk_standoff - 1.4]) cube([brk_l, brk_wd, 1.4]);
    color([0.1, 0.25, 0.6]) translate([scd_cx - scd_board_w / 2, board_y - 0.8, z0 - 20]) cube([scd_board_w, 1.6, 18]);
    color([0.2, 0.2, 0.2]) translate([bmp_cx - bmp_board_w / 2, board_y - 0.8, z0 - 20]) cube([bmp_board_w, 1.6, 18]);
}

// ---------------- Colours ----------------
c_wood = [0.72, 0.53, 0.34];
c_white = [0.96, 0.95, 0.92];
c_black = [0.16, 0.16, 0.17];

module assembly(ex = 0) {
    // ex spreads the parts apart for the exploded view
    color(c_black) lid();
    color(c_black) translate([0, 0, Z_fb + ex]) mirror([0, 0, 1]) carrier();
    electronics_dummy(Z_fb - plate_t + ex);
    translate([0, 0, Z_fb + reb_d - mat_t - pnl_t - 0.0 + 2.0 * ex]) panel_dummy();
    color(c_white) translate([0, 0, Z_fb + reb_d - mat_t + 3 * ex]) mat();
    color(c_wood) translate([0, 0, Z_fb + 4 * ex]) frame();
}

if (part == "frame") frame();
else if (part == "onepiece_frame") onepiece_frame();
else if (part == "onepiece_mat") onepiece_mat();
else if (part == "mat") mirror([0, 0, 1]) translate([0, 0, -mat_t]) mat();  // front down
// The carrier prints plate-down and is turned over (a rotation, not a mirror)
// to fit behind the frame, so it is exported mirrored to land the right way round.
else if (part == "carrier") mirror([1, 0, 0]) carrier();
else if (part == "carrier_labels") mirror([1, 0, 0]) translate([0, 0, plate_t - label_depth])
    linear_extrude(label_depth) carrier_labels_2d();
else if (part == "lid") lid();
// Colour inserts that fill the lid's engraving exactly. Load them together with
// lid.stl as one object (parts) and give each its own filament.
else if (part == "lid_text") linear_extrude(0.6) mirror([1, 0, 0]) back_label("text");
else if (part == "lid_emblem") linear_extrude(0.6) mirror([1, 0, 0]) back_label("emblem");
else if (part == "assembly") assembly(0);
else if (part == "exploded") assembly(45);
else if (part == "back") rotate([0, 180, 0]) assembly(0);
