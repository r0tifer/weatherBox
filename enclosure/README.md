# Picture-frame wall case

A 3D-printed case that makes the weather station look like a small framed picture on the
wall: a moulded wood frame, a white bevel-cut mat around the e-paper screen, and a
black shadow box behind it that holds the electronics and hangs on two screws.

![Front](renders/front.png)

| | |
|---|---|
| ![Hero](renders/hero.png) | ![Exploded](renders/exploded.png) |
| ![Back](renders/back.png) | ![Inside, lid off](renders/inside.png) |

![Engraving on the back cover](renders/lid_text.png)

The renders show the parts lying face up (or face down for the back). The screen
contents are a stand-in.

## Size

- Frame: **239.6 × 178.3 mm**, 16 mm deep.
- The case stands **47 mm** off the wall. The black box is 19 mm smaller than the frame
  on every side, so from the front the frame seems to float.
- Visible screen: 163.6 × 98.3 mm (the panel's whole active area). The mat border is
  18 mm on the sides and top and 22 mm at the bottom, as on a real picture mat.

Every part fits the Bambu Lab X2D's 256 × 256 mm plate when printed with the main nozzle.
The frame is 239.6 mm wide, which is wider than the 235.5 mm that the X2D can reach with
both nozzles, so print it in one colour on the main nozzle.

## Parts and colours

| File | Colour | Orientation | Notes |
|---|---|---|---|
| `stl/frame_mat_onepiece.3mf` | **Wood** + **White** | Back face down (as saved) | **Recommended:** frame and mat in one two-colour print (frame = filament slot 1, mat = slot 2). The mat fills the recess, so the lip no longer overhangs. The panel drops into a pocket in the back. Use tree(auto) supports on build plate only for the short ledges over the panel pocket. Separate STLs: `onepiece_frame.stl`, `onepiece_mat.stl`. |
| `stl/frame.stl` | **Wood** | Back face down (as exported) | 0.12–0.16 mm layers for a smooth cove. **Needs supports under the lip**: the 4 mm lip over the mat overhangs the opening with nothing below it and sags into strands without them. Use tree(auto) supports, on build plate only; they form a ring inside the opening and snap off the hidden underside. Turn on Avoid crossing walls to cut stringing. |
| `stl/mat.stl` | **White** | Front face down (as exported) | Textured PEI gives the mat a paper-like finish. The window bevel is 45°, so no supports. |
| `stl/carrier.stl` | **Black** | Plate down (as exported) | Plate with the shadow box, standoffs, sensor bays and vents. No supports. |
| `stl/lid.stl` | **Black** (or Grey) | Wall side down (as exported) | Keyhole hangers, vents, and "weatherBox / Michael Levesque / 2026" debossed 0.6 mm into the back beside a pixel-art cloud raining ones and zeros (`title_text`, `maker_text`, `year_text`; set `emblem` to `"snowflake"` for a circuit-board snowflake or `"none"`, and `emblem_side = false` to put it above the text). No supports. |
| `stl/lid_text.stl`, `stl/lid_emblem.stl` | **White** (or any accent) | Import together with `lid.stl` | Colour inserts that fill the lid's engraving flush. In Bambu Studio select all three files in one import and answer **Yes** to loading them as one object with multiple parts, then give each insert its own filament. They only occupy the first 0.6 mm, so the colour change costs a few layers. |
| `stl/lid_color.3mf` | Black + White | As saved | The lid and both inserts as one multi-colour object, filament slot 1 (lid) and slot 2 (engraving) pre-assigned for Bambu Studio. Rebuild with `python3 tools/make_3mf.py lid [text_slot] [cloud_slot]` after re-exporting the STLs. |

Suggested colour scheme: **Wood frame, White mat, Black box and lid.** The white mat
matches the e-paper's paper-white background, the wood makes it read as a real picture
frame, and the black box disappears into the shadow behind the frame. Other options
with the filament on hand:

- Gallery look: Black frame, White mat, Grey box.
- Softer: White frame, Grey mat, Grey box.

Red, green and pink are better kept for small accents than whole parts.

General settings: PLA, 3 walls, 15 % gyroid infill, 0.4 mm nozzle. Wood-fill PLA can
clog finer nozzles.

Approximate filament: frame 110 g, mat 40 g, carrier 150 g, lid 70 g.

### Board labels on the box floor

`stl/carrier_color.3mf` is the box with white labels inlaid 0.4 mm into its floor
(RASPBERRY PI, E-PAPER DRIVER, SCREEN, SCD41, BMP280) so it is clear where each board
goes. Slot 1 = box (black), slot 2 = labels (white). The colour change only happens in
the few layers at the top of the floor. For a plain box, print `stl/carrier.stl` alone.

## Hardware

No heat-set inserts needed: the machine screws tap their own threads into the printed
holes (`self_tap = true`). Drive each screw in slowly the first time and stop as soon as
it is snug; PLA threads strip if over-tightened.

| Qty | Part | Where |
|---|---|---|
| 8 | #10 × 3/8 in pan-head sheet-metal screw | Plate to frame (taps into the frame's 4 mm holes; add a washer if one bottoms out) |
| 7 | M3 × 8 flat (countersunk) head | Lid to box, so the lid sits flat on the wall |
| 12 | M2.5 × 6 pan head | Pi, driver board and breakout board |
| 2 | #8 × 1-1/4 in pan-head wood screws (+ #8 drywall anchors) | Keyholes, 120 mm apart, level |
| — | 1 mm foam tape or felt strips | Between the plate and the back of the panel |

For heat-set inserts instead (15 × M3, hole 4.0 mm, up to 6 mm long; 12 × M2.5, hole
3.6 mm, up to 4.5 mm long; M3 × 8 pan heads for the frame), set `self_tap = false`.

If your inserts need a different hole size, change `m3_ins_d` or `m25_ins_d` in the
`.scad` file and re-export.

## Before printing everything

1. **Print the mat first** (about 1 hour) and lay the panel behind it. The window should
   frame the active area exactly. The panel's datasheet gives the active-area size but
   not the split of the top and bottom margins; the model assumes 9.78 mm on the ribbon
   side and 3.5 mm on the other. If the image is off, change `aa_fpc` and print the mat
   again.
2. The board sizes are measured from the actual parts (Dec 8): driver board 65.4 × 30.4 mm
   with holes 60.57 × 26 mm apart, panel breakout board 32 × 18 mm with holes
   27.54 × 13.5 mm apart, SCD41 board 21.6 × 13.5 mm, BMP280 25.52 × 17.75 mm. The sensor
   boards stand on edge in their guides with the long side across (`scd_board_w`,
   `bmp_board_w`).

## Layout and airflow

Seen from the front:

- **Top centre:** the panel's small breakout board, right below the slot that the
  panel's ribbon passes through (the ribbon tail is only 20.87 mm long).
  **The ribbon is at the top**, so the software must rotate the image 180°.
- **Middle right:** the driver board, joined to the breakout board by its 200 mm cable.
- **Left:** the Pi 3B stands upright with its micro-USB socket facing the left wall. The
  power cable plugs in through a notch in that wall and runs down the wall, hidden behind
  the frame. A right-angle (downward) micro-USB plug looks neatest. A small anchor next to
  the notch takes a cable tie for strain relief.
- **Bottom right:** a closed sensor chamber, split into two bays with an 8 mm air gap
  between them. The SCD41 (which runs warm) sits on the left and the BMP280 on the right,
  farthest from the Pi. Both boards slide into card guides and face vents in the bottom
  wall, where the room air is cool. The BMP280 bay also has vents in the right wall. A
  small notch at the top of each bay lets the wires through; plug it with a bit of foam
  once wired.
- **Heat:** the Pi's warm air leaves through vents in the top wall, the upper left wall and
  the lid, above and away from the sensors.
- **Button:** the 1490 button sits in a sleeve on the right wall, about mid-height. Its
  actuator pokes out through a 4 mm hole with a small countersink, so it can be found by
  touch from the side. A dab of hot glue behind the button holds it in the sleeve.

## Assembly

1. Melt the inserts in: 8 × M3 in the frame's back, 7 × M3 in the box's bosses,
   12 × M2.5 in the Pi, driver board and breakout board standoffs.
2. Mount the Pi, the driver board and the breakout board. Turn the breakout board so
   its ribbon socket faces the slot, and connect it to the driver board.
3. Wire the sensors (see the wiring table in [`docs/roadmap.md`](../docs/roadmap.md), Phase 2), slide them into their
   guides, then push the button into its sleeve from inside.
4. Lay the frame face down on a towel. Drop in the mat (bevel towards the front), then
   the panel, face down, with the ribbon at the top and inside the gap in the mat's
   locating fence.
5. Put foam tape or felt on the plate where the panel will rest, feed the ribbon through
   the slot without folding it sharply, and screw the plate to the frame (8 × M3 × 8).
   Connect the panel's ribbon to the breakout board.
6. Fit the lid (7 × M3 × 8 flat head), with the power cable in its notch.
7. Hang it on two screws, 120 mm apart and level. From the front, the screws are 34 mm
   below the top edge of the frame.

## Changing the design

Everything is in [`weatherbox_frame.scad`](weatherbox_frame.scad) (OpenSCAD 2021.01 or
newer). The main settings are at the top: mat borders, moulding width and depth, box
depth, board widths and insert sizes. The moulding profile is `frame_profile()`.

```sh
openscad -D 'part="frame"' -o stl/frame.stl weatherbox_frame.scad   # frame, mat, carrier, lid
./render_previews.sh       # re-exports all STLs and renders the images (needs xvfb-run)
```

## Sources

- Waveshare [7.5inch e-Paper HAT manual](https://www.waveshare.com/wiki/7.5inch_e-Paper_HAT_Manual):
  raw panel 170.2 × 111.2 mm, active area 163.2 × 97.92 mm, driver HAT 65.0 × 30.2 mm.
- [7.5" panel specification](https://www.mouser.com/datasheet/2/813/7.5in_ePaper-1670359.pdf):
  outline, front-plane and active-area sizes, 1.18 mm thickness.
- [Adafruit BMP280 (2651)](https://www.adafruit.com/products/2651): 19.2 × 17.9 × 2.9 mm.
- [Adafruit tactile buttons (1490)](https://www.adafruit.com/products/1490): 6 × 6 mm body.
- Raspberry Pi 3 Model B mechanical drawing: 85 × 56 mm, M2.5 holes 58 × 49 mm apart.
- [Bambu Lab X2D specification](https://www.solidprint3d.co.uk/wp-content/uploads/2026/04/Bambu-Lab-X2D-3d-printer-specification.pdf):
  256 × 256 × 260 mm with the main nozzle, 235.5 × 256 × 256 mm with both nozzles.
