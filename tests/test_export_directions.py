# Batch test (KLayout -z -nc -rx -r): the exported GDS and its .simcfg give each port the same settings, also the
# direction that the export chooses for a via port (ports.export_directions). A program that reads the ports from the
# GDS then gets the same model as one that reads the .simcfg.
#  1. A layout with a ground above one line and below another: whole cell, region box, selected shapes, split region.
#  2. The other properties of a port shape, a port without settings, and the layout itself stay as they are.
#  3. Two layouts of a cascode, one with a port below its ground, and the W-band Butler matrix with its EM region box.
# Output: OUT (default: a temp folder, see testpaths.py).
import json
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from testpaths import STACKUP, layout_file, out_dir

import pya
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
from klayout_em_export import tech
from klayout_em_export.export import EM_REGION, marker_box
from klayout_em_export.gds_entries import NUMBER_KEY
from klayout_em_export.pieces import export_pieces
from klayout_em_export.pipeline import export_em
from klayout_em_export.ports import DEVICE_INFO_KEY, DEVICE_KEY, PROP_KEY, PortSettings
from klayout_em_export.regions import OWNER_KEY, number_pieces
from klayout_em_export.selection import Selection
from klayout_em_export.stackup import Stackup

OUT = out_dir("export_directions")
M2, M5, TM2 = 10, 67, 134
st = Stackup(STACKUP)
failed = []


def check(ok, text):
    print("ok   " if ok else "FAIL ", text)
    if not ok:
        failed.append(text)


def port_shapes(layout, cell):
    """{port layer: [(bounding box, properties as {key: value})]} of all port shapes in cell."""
    out = {}
    for li in layout.layer_indexes():
        info = layout.get_info(li)
        if 201 <= info.layer <= 299 and info.datatype == 0:
            it = cell.begin_shapes_rec(li)
            while not it.at_end():
                shape = it.shape()
                props = dict(layout.properties(shape.prop_id)) if shape.prop_id else {}
                out.setdefault(info.layer, []).append((str(shape.bbox().transformed(it.trans())), props))
                it.next()
    return {layer: sorted(rows, key=str) for layer, rows in out.items()}


def exported(gds):
    ly = pya.Layout()
    ly.read(gds)
    return port_shapes(ly, ly.top_cell())


def same_ports(gds, title):
    """Every port of the .simcfg next to gds is in the GDS with the same settings, on every shape. Returns
    {port number: direction} of the .simcfg."""
    with open(os.path.splitext(gds)[0] + ".simcfg") as f:
        entries = json.load(f)["ports"]
    shapes = exported(gds)
    different = []
    for p in entries:
        want = (p["direction"], p["from_layername"] or "", p["to_layername"] or "", p["target_layername"] or "",
                p["port_Z0"], p["voltage"])
        rows = shapes.get(p["source_layernum"], [])
        for _, props in rows:
            s = PortSettings.decode(props.get(PROP_KEY))
            got = s and (s.direction, s.from_layer, s.to_layer, s.target, s.z0, s.voltage)
            if got != want:
                different.append(f"port {p['portnumber']}: GDS {got}, .simcfg {want}")
        if not rows:
            different.append(f"port {p['portnumber']}: not in the GDS")
    check(entries and not different, f"{title}: the {len(entries)} ports of the GDS and the .simcfg are the same"
          + "".join("\n        " + d for d in different[:5]))
    return {p["portnumber"]: p["direction"] for p in entries}


# ---------- 1. a line above its ground (left) and one below its ground (right) ----------
ly = pya.Layout()
ly.dbu = 0.001
cell = ly.create_cell("two_grounds")
sub = ly.create_cell("sub")                 # one port is drawn in a subcell
cell.insert(pya.CellInstArray(sub.cell_index(), pya.Trans(pya.Point(200000, 0))))
um = lambda *v: pya.Box(*[round(x / ly.dbu) for x in v])


def port(number, box, settings, *more, into=cell):
    props = ([[PROP_KEY, settings if isinstance(settings, str) else settings.encode()]] if settings else []) + list(more)
    into.shapes(ly.layer(200 + number, 0)).insert(um(*box), ly.properties_id(props))


cell.shapes(ly.layer(M2, 0)).insert(um(0, 0, 100, 100))         # left: ground on Metal2, line on TopMetal2
cell.shapes(ly.layer(TM2, 0)).insert(um(10, 45, 90, 55))
cell.shapes(ly.layer(M5, 0)).insert(um(200, 0, 300, 100))       # right: ground on Metal5, line on Metal2
cell.shapes(ly.layer(M2, 0)).insert(um(210, 45, 290, 55))
cell.shapes(ly.layer(TM2, 0)).insert(um(20, 80, 40, 90))        # left: two pads with a gap, for an in-plane port
cell.shapes(ly.layer(TM2, 0)).insert(um(50, 80, 70, 90))
seeds = [(M2, pya.Point(5000, 5000)), (M5, pya.Point(205000, 5000))]
tag, owner = [DEVICE_KEY, "device:npn13G2@1,2:C"], [OWNER_KEY, "p2"]
info = [DEVICE_INFO_KEY, '{"pcell": "npn13G2", "params": {"Nx": "8"}}']
port(1, (10, 45, 10, 55), PortSettings("Z", "Metal2", "TopMetal2"))
port(2, (90, 45, 90, 55), PortSettings("-Z", "Metal2", "TopMetal2", z0=75))                     # drawn the other way
port(3, (10, 45, 10, 50), PortSettings("Z", "Metal2", "Metal5"), tag, info, into=sub)           # line below ground
port(5, (290, 45, 290, 49), "port:dir=Z;from=Metal2;to=Metal5;z0=50;v=0;note=mine", owner)      # two shapes in
port(5, (290, 51, 290, 55), "port:dir=Z;from=Metal2;to=Metal5;z0=50;v=0;note=mine", owner)      # parallel
port(6, (40, 80, 50, 90), PortSettings("-X", target="TopMetal2"))                               # in-plane
port(7, (85, 45, 85, 55), None)                                                                 # no settings
technology = tech.for_layout(ly)[0]
before = port_shapes(ly, cell)
wanted = {1: "Z", 2: "Z", 3: "-Z", 4: "-Z", 5: "-X"}

whole = os.path.join(OUT, "whole_em.gds")
export_em(ly, cell, st, whole, technology, seeds=seeds)
directions = same_ports(whole, "whole cell")
check(directions == wanted, f"signal metal on the same end for every via port: {directions}")

boxed = os.path.join(OUT, "box_em.gds")
export_em(ly, cell, st, boxed, technology, box=pya.DBox(150, -10, 310, 110), seeds=seeds)
directions = same_ports(boxed, "region box")
check(directions == {1: "-Z", 2: "-Z"}, f"the box has the two ports of the line below its ground: {directions}")

selection = Selection(ly, cell)
for number in (M2, M5, TM2):
    li = ly.find_layer(number, 0)
    for shape in cell.shapes(li).each():
        selection.add_shape(shape, li, pya.ICplxTrans())
selected = os.path.join(OUT, "selected_em.gds")
export_em(ly, cell, st, selected, technology, selection=selection.completed(st), seeds=seeds)
directions = same_ports(selected, "selected shapes")
check(directions == wanted, f"the same directions as for the whole cell: {directions}")

# ---------- 2. what must stay ----------
check(port_shapes(ly, cell) == before, "the ports of the layout itself are as they were")
shapes = exported(whole)
check(sorted(shapes) == [201, 202, 203, 204, 205, 206], f"port layers without gaps: {sorted(shapes)}")
places = {201: 201, 202: 202, 203: 203, 205: 204, 206: 205, 207: 206}
check(all([b for b, _ in shapes[new]] == [b for b, _ in before[old]] for old, new in places.items()),
      "the port shapes are where they were")
props = shapes[203][0][1]
check([props.get(k) for k in (DEVICE_KEY, DEVICE_INFO_KEY)] == [tag[1], info[1]], "device name and data are kept")
check([p for _, p in shapes[204]] == [{PROP_KEY: "port:dir=-Z;from=Metal2;to=Metal5;z0=50;v=0;note=mine",
                                       OWNER_KEY: "p2", NUMBER_KEY: "number:4"}] * 2,
      "only the direction changes in the port's settings; the port has its number")
check(shapes[205][0][1] == {**before[206][0][1], NUMBER_KEY: "number:5"}, "an in-plane port is as drawn")
check(shapes[206][0][1] == {}, "a port without settings has none in the export")

# ---------- 1b. the same layout as a split region ----------
region = cell.shapes(ly.layer(*EM_REGION))
region.insert(um(-10, -10, 150, 110))
region.insert(um(150, -10, 310, 110))
number_pieces(ly, cell)
cell.shapes(ly.layer(205, 0)).clear()       # port 5 again without the owner tag, which is for ports at a cut
port(5, (290, 45, 290, 55), PortSettings("Z", "Metal2", "Metal5", voltage=0))
split = os.path.join(OUT, "split_em.gds")
result = export_pieces(ly, cell, st, split, technology, seeds=seeds)
check(not result["problems"], f"split region: no problems {result['problems']}")
check(same_ports(split, "split region, whole") == wanted, "split region: the same directions")
got = {name: same_ports(r["gds"], f"split region, {name}") for name, r in sorted(result["pieces"].items())}
check(got == {"p1": {1: "Z", 2: "Z", 3: "-X"}, "p2": {1: "-Z", 2: "-Z"}}, f"directions of the pieces: {got}")

# ---------- 3. real layouts ----------
for name, reversed_ports in (("1_St_Core_v1.gds", [3]), ("1_St_Core_v1_forEM.gds", []),
                             ("BM_Ardavan_Rahimian_with_ports_partial.gds", [])):
    design = pya.Layout()
    design.read(layout_file(name))
    core = max((c for c in design.top_cells() if not c.name.startswith("$$$")), key=lambda c: c.bbox().area())
    before = port_shapes(design, core)
    gds = os.path.join(OUT, os.path.splitext(name)[0] + "_em.gds")
    export_em(design, core, st, gds, tech.for_layout(design)[0], box=marker_box(design, core, EM_REGION))
    directions = same_ports(gds, name)
    check([n for n, d in directions.items() if d == "-Z"] == reversed_ports, f"{name}: {directions}")
    check(port_shapes(design, core) == before, f"{name}: the layout's own ports are as they were")

print("FAILED: " + "; ".join(failed) if failed else "all ok")
