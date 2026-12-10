#!/bin/sh
# Re-export the STLs and render the preview images (needs openscad + xvfb-run).
set -e
cd "$(dirname "$0")"
for p in frame mat carrier lid; do
  openscad -D "part=\"$p\"" -o "stl/$p.stl" weatherbox_frame.scad
done
r() { xvfb-run -a openscad -D 'part="none"' -D "view=\"$1\"" --camera="$2" $3 \
      --imgsize=1600,1200 --colorscheme=Tomorrow -o "renders/$4.png" scene.scad; }
P="--viewall --autocenter --projection=p"
r front    "0,0,30,0,0,0,560"         "--projection=o" front
r hero     "-160,-420,330,0,0,25"     "$P" hero
r exploded "-260,-520,330,0,0,60"     "$P" exploded
r back     "-160,-420,330,0,0,-20"    "$P" back
r inside   "-120,-330,420,0,0,-20"    "$P" inside
xvfb-run -a openscad -D 'part="lid"' --camera="12,17,0,0,180,0,200" --projection=o \
  --imgsize=1200,800 --colorscheme=Tomorrow -o renders/lid_text.png weatherbox_frame.scad
for p in lid_text lid_emblem carrier_labels; do
  openscad -D "part=\"$p\"" -o "stl/$p.stl" weatherbox_frame.scad
done
for p in onepiece_frame onepiece_mat; do openscad -D "part=\"$p\"" -o "stl/$p.stl" weatherbox_frame.scad; done
python3 tools/make_3mf.py lid
python3 tools/make_3mf.py frame
python3 tools/make_3mf.py carrier
