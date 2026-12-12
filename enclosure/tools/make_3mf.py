#!/usr/bin/env python3
"""Pack the lid and its colour inserts into one multi-colour 3MF.

The lid, the text insert and the emblem insert become parts of a single object,
so they stay lined up. Filament slots are pre-assigned for Bambu Studio
(Metadata/model_settings.config): lid = slot 1, inserts = slot 2 (or 3).
Also packs the one-piece frame + mat (frame = slot 1, mat = slot 2).
Usage: python3 tools/make_lid_3mf.py [lid|frame] [slot for part 2] [slot for part 3]
"""
import sys, zipfile, os

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SETS = {
    # out file, object name, parts: (stl, part name)
    "lid": ("lid_color.3mf", "weatherbox_lid_color",
            [("lid", "weatherbox_lid"), ("lid_text", "engraving_text"),
             ("lid_emblem", "engraving_cloud")]),
    "carrier": ("carrier_color.3mf", "weatherbox_carrier_color",
                [("carrier", "carrier_black"), ("carrier_labels", "labels_white")]),
    "frame": ("frame_mat_onepiece.3mf", "weatherbox_frame_and_mat",
              [("onepiece_frame", "frame_wood"), ("onepiece_mat", "mat_white")]),
}
COLORS = {1: "#1A1A1AFF", 2: "#F5F5F0FF", 3: "#9E9E9EFF", 4: "#2E7D32FF"}


def read_stl(path):
    verts, index, tris = [], {}, []
    tri = []
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line.startswith("vertex"):
                v = tuple(round(float(x), 5) for x in line.split()[1:4])
                if v not in index:
                    index[v] = len(verts)
                    verts.append(v)
                tri.append(index[v])
                if len(tri) == 3:
                    if len(set(tri)) == 3:
                        tris.append(tuple(tri))
                    tri = []
    return verts, tris


def main():
    which = sys.argv[1] if len(sys.argv) > 1 else "lid"
    outname, objname, PARTS = SETS[which]
    slots = [1] + [int(a) for a in sys.argv[2:4]]
    while len(slots) < len(PARTS):
        slots.append(2)
    objs, comps = [], []
    for i, (stl, name) in enumerate(PARTS, start=1):
        verts, tris = read_stl(os.path.join(HERE, "stl", stl + ".stl"))
        vx = "".join(f'<vertex x="{x}" y="{y}" z="{z}"/>' for x, y, z in verts)
        tx = "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in tris)
        objs.append(f'<object id="{i}" name="{name}" type="model" pid="10" pindex="{slots[i-1]-1}">'
                    f'<mesh><vertices>{vx}</vertices><triangles>{tx}</triangles></mesh></object>')
        comps.append(f'<component objectid="{i}"/>')
    parent = len(PARTS) + 1
    mats = "".join(f'<base name="slot{k}" displaycolor="{COLORS[k]}"/>' for k in (1, 2, 3, 4))
    model = ('<?xml version="1.0" encoding="UTF-8"?>\n'
             '<model unit="millimeter" xml:lang="en-US" '
             'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">'
             '<metadata name="Application">BambuStudio-01.10.00.00</metadata>'
             '<metadata name="BambuStudio:3mfVersion">1</metadata>'
             '<metadata name="Title">weatherBox case part</metadata>'
             f'<resources><basematerials id="10">{mats}</basematerials>'
             + "".join(objs) +
             f'<object id="{parent}" name="{objname}" type="model"><components>'
             + "".join(comps) + '</components></object></resources>'
             f'<build><item objectid="{parent}" printable="1"/></build></model>')
    parts_cfg = "".join(
        f'<part id="{i}" subtype="normal_part"><metadata key="name" value="{name}"/>'
        f'<metadata key="extruder" value="{slots[i-1]}"/></part>'
        for i, (_, name) in enumerate(PARTS, start=1))
    cfg = ('<?xml version="1.0" encoding="UTF-8"?>\n<config>'
           f'<object id="{parent}"><metadata key="name" value="{objname}"/>'
           f'<metadata key="extruder" value="1"/>{parts_cfg}</object></config>')
    ctypes = ('<?xml version="1.0" encoding="UTF-8"?>\n'
              '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
              '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
              '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>'
              '<Default Extension="config" ContentType="text/xml"/></Types>')
    rels = ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Target="/3D/3dmodel.model" Id="rel0" '
            'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')
    out = os.path.join(HERE, "stl", outname)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", ctypes)
        z.writestr("_rels/.rels", rels)
        z.writestr("3D/3dmodel.model", model)
        z.writestr("Metadata/model_settings.config", cfg)
    print(out, os.path.getsize(out))


if __name__ == "__main__":
    main()
