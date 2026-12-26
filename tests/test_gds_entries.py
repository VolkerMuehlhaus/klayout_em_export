# Batch test (KLayout -z -nc -rx -r): the entries of an EM export in its GDS (gds_entries.py). read_model() below takes
# the model from the GDS alone, as another program would, and it must be the model of the .simcfg.
#  1. Whole cell, region box with port walls, selected shapes, a split region.
#  2. Ports: a stackup layer between the port layers, several shapes of one port, ports without settings.
#  3. An export opened in KLayout and exported again, also with a port deleted.
#  4. Stackup names that can't be stored; real layouts.
# Output: OUT (default: a temp folder, see testpaths.py).
import json
import os
import shutil
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from testpaths import GDS2PALACE, STACKUP, layout_file, out_dir

import pya
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
from klayout_em_export import tech
from klayout_em_export.boundary import create_ports, find_crossings
from klayout_em_export.connectivity import check_ground
from klayout_em_export.export import EM_REGION, marker_box
from klayout_em_export.gds_entries import MODEL_KEY, NUMBER_KEY, STACKUP_KEY, model_entries
from klayout_em_export.pieces import export_pieces, piece_ports, split_state
from klayout_em_export.pipeline import NoUndo, export_em
from klayout_em_export.ports import PROP_KEY, PortSettings
from klayout_em_export.regions import PIECE_KEY, cuts_of, number_pieces
from klayout_em_export.selection import Selection
from klayout_em_export.stackup import Stackup

OUT = out_dir("gds_entries")
M1, TM2 = 8, 134
st = Stackup(STACKUP)
failed = []


def check(ok, text):
    print("ok   " if ok else "FAIL ", text)
    if not ok:
        failed.append(text)


def out(name):
    return os.path.join(OUT, name)


def values_of(text, prefix):
    """{key: value} of an entry like 'model:v=1;kind=em', None if it is not one of prefix."""
    if not isinstance(text, str) or not text.startswith(prefix):
        return None
    return dict(item.split("=", 1) for item in text[len(prefix):].split(";"))


def read_model(gds):
    """The model from the GDS alone: {boxes: {piece name or None: box in um}, seal, stackup, ports, unnumbered}."""
    ly = pya.Layout()
    ly.read(gds)
    cell = ly.top_cell()
    model = {"cell": cell.name, "boxes": {}, "seal": None, "stackup": None, "ports": [], "unnumbered": []}
    seals, stackups, ports = set(), set(), {}
    for li in ly.layer_indexes():
        info = ly.get_info(li)
        for shape in cell.shapes(li).each():
            props = dict(ly.properties(shape.prop_id)) if shape.prop_id else {}
            if (info.layer, info.datatype) == EM_REGION:
                model["boxes"][props.get(PIECE_KEY)] = str(shape.bbox().to_dtype(ly.dbu))
                seals.add(props.get(MODEL_KEY))
                stackups.add(props.get(STACKUP_KEY))
            elif 201 <= info.layer <= 299 and info.datatype == 0 and (props or info.layer != 250):
                if NUMBER_KEY in props:
                    s = PortSettings.decode(props[PROP_KEY])
                    ports.setdefault(int(props[NUMBER_KEY].split(":")[1]), set()).add(
                        (info.layer, s.direction, s.from_layer, s.to_layer, s.target, s.z0, s.voltage))
                else:
                    model["unnumbered"].append(info.layer)
    assert len(seals) <= 1 and len(stackups) <= 1, "all region boxes have the same entries"
    if seals:
        model["seal"] = values_of(seals.pop(), "model:")
        name = stackups.pop()
        model["stackup"] = name and name[len("stackup:"):]
    # all shapes of a port say the same, and the numbers are 1..N in the order of the layers
    assert all(len(rows) == 1 for rows in ports.values()), ports
    model["ports"] = [(number, *next(iter(rows))) for number, rows in sorted(ports.items())]
    assert [p[0] for p in model["ports"]] == list(range(1, len(ports) + 1)), ports
    assert [p[1] for p in model["ports"]] == sorted(p[1] for p in model["ports"]), ports
    return model


def settings_file(gds):
    """The same from the .simcfg."""
    with open(os.path.splitext(gds)[0] + ".simcfg") as f:
        data = json.load(f)
    saved = data["saved_values"]
    walls = [s for s, b in zip(("xmin", "xmax", "ymin", "ymax"), saved.get("boundary") or []) if b == "PORTWALL"]
    ports = [(p["portnumber"], p["source_layernum"], p["direction"], p["from_layername"] or "", p["to_layername"] or "",
              p["target_layername"] or "", p["port_Z0"], p["voltage"]) for p in data["ports"]]
    return {"cell": saved["cellname"], "purpose": saved["purpose"], "walls": walls, "ports": ports,
            "stackup": os.path.basename(saved["SubstrateFile"])}


def same_model(gds, title):
    """The GDS alone gives the model of the .simcfg. Returns read_model's result."""
    model, saved = read_model(gds), settings_file(gds)
    seal = model["seal"] or {}
    got = {"cell": model["cell"], "purpose": [int(p) for p in seal.get("purpose", "").split(",") if p],
           "walls": [w for w in seal.get("walls", "").split(",") if w], "ports": model["ports"],
           "stackup": model["stackup"]}
    different = {key: (got[key], saved[key]) for key in saved if got[key] != saved[key]}
    check(not different and seal.get("v") == "1" and seal.get("kind") == "em"
          and (seal.get("needs") == "walls") == bool(saved["walls"]),
          f"{title}: the GDS alone gives the model of the .simcfg ({len(saved['ports'])} ports, walls {saved['walls']})"
          + (f"\n        (GDS, .simcfg) {different} {seal}" if different else ""))
    return model


# ---------- 1. a coplanar line with ports at both ends ----------
ly = pya.Layout()
ly.dbu = 0.001
cell = ly.create_cell("line")
um = lambda *v: pya.Box(*[round(x / ly.dbu) for x in v])


def port(layout, target, layer, box, settings, *more):
    target.shapes(layout.layer(layer, 0)).insert(
        um(*box), layout.properties_id(([[PROP_KEY, settings.encode()]] if settings else []) + list(more)))


for box in ((0, 15, 480, 55), (0, -55, 480, -15), (0, -5, 480, 5)):
    cell.shapes(ly.layer(TM2, 0)).insert(um(*box))
cell.shapes(ly.layer(M1, 0)).insert(um(-30, -80, 480, 80))
port(ly, cell, 202, (0, -5, 0, 5), PortSettings("Z", "Metal1", "TopMetal2"))
port(ly, cell, 204, (480, -5, 480, 5), PortSettings("-X", target="TopMetal2"))      # on the right edge: a port wall
port(ly, cell, 205, (100, -5, 100, 5), PortSettings("Z", "Metal1", ""))             # no upper metal: not simulated
port(ly, cell, 206, (200, -5, 200, 5), None)
seeds = [(M1, pya.Point(-20000, 0))]
technology = tech.for_layout(ly)[0]
before = sorted(str(s) for li in ly.layer_indexes() for s in cell.shapes(li).each())

gds = out("whole.gds")
result = export_em(ly, cell, st, gds, technology, seeds=seeds)
model = same_model(gds, "whole cell")
check(model["boxes"] == {None: "(-30,-80;480,80)"}, f"the region box is the cell's area: {model['boxes']}")
check(model["seal"] == {"v": "1", "kind": "em", "purpose": "0", "walls": "xmax", "needs": "walls"}, f"{model['seal']}")
check(sorted(model["unnumbered"]) == [203, 204], "ports without complete settings have no number")
check(result["notes"] == [], "nothing left out")

marked = pya.DBox(-30, -100, 300, 100)
cell.shapes(ly.layer(*EM_REGION)).insert(marked.to_itype(ly.dbu), ly.properties_id([[MODEL_KEY, "model:v=9"]]))
gds = out("box.gds")
result = export_em(ly, cell, st, gds, technology, box=marker_box(ly, cell, EM_REGION), seeds=seeds)
model = same_model(gds, "region box")
check(model["boxes"] == {None: "(-30,-100;300,100)"} and "walls" not in model["seal"] and "needs" not in model["seal"],
      f"one box, larger than the metal, without port walls; the layout's own box is not copied: {model['boxes']}")
check("800/0" not in result["report"], "the report does not call the region box dropped")
ly.clear_layer(ly.layer(*EM_REGION))

selection = Selection(ly, cell)
for layer in (M1, TM2):
    for shape in cell.shapes(ly.layer(layer, 0)).each():
        if layer == M1 or shape.bbox().bottom == -5000:
            selection.add_shape(shape, ly.layer(layer, 0), pya.ICplxTrans())
gds = out("selected.gds")
export_em(ly, cell, st, gds, technology, selection=selection.completed(st), seeds=seeds)
same_model(gds, "selected shapes")
check(sorted(str(s) for li in ly.layer_indexes() for s in cell.shapes(li).each()) == before,
      "the layout itself is as it was")

region = cell.shapes(ly.layer(*EM_REGION))
region.insert(um(-40, -100, 60, 100))
region.insert(um(60, -100, 480, 100))
number_pieces(ly, cell)
ground = seeds + [(TM2, pya.Point(20000, 30000)), (TM2, pya.Point(20000, -30000))]
pieces, cuts, _ = split_state(ly, cell)
for piece in pieces:                             # Create Proposed Ports at the cut
    nets = check_ground(ly, cell, st, piece.box, ground, piece_ports(ly, cell, st, piece, cuts))
    create_ports(NoUndo(), cell, st, find_crossings(ly, cell, st, piece.box, nets, piece.name,
                                                    cuts_of(cuts, piece.name)), port_wall=False)
gds = out("split.gds")
result = export_pieces(ly, cell, st, gds, technology, seeds=ground)
check(not result["problems"], f"split region exported {result['problems']}")
model = same_model(gds, "split region, whole")
check(model["boxes"] == {"p1": "(-40,-100;60,100)", "p2": "(60,-100;480,100)"}, f"a box per piece: {model['boxes']}")
for name, piece in sorted(result["pieces"].items()):
    model = read_model(piece["gds"])
    check(not model["boxes"] and model["seal"] is None and model["ports"] == settings_file(piece["gds"])["ports"],
          f"{name}: ports as in its .simcfg; no region box (setupEM takes all shapes as the metal's outline)")

# ---------- 2. ports ----------
cmos = Stackup(os.path.join(GDS2PALACE, "XML_stackup", "legacy", "SG13CMOS5L_200um.xml"))      # SUBGND on layer 210
ten = pya.Layout()
ten.dbu = 0.001
top = ten.create_cell("ten")
m1, m2 = cmos.layer("Metal1").layer, cmos.layer("Metal2").layer
for layer in (m1, m2):
    top.shapes(ten.layer(layer, 0)).insert(um(0, 0, 200, 10))
top.shapes(ten.layer(m1, 20)).insert(um(0, 20, 5, 25))
via = PortSettings("Z", "Metal1", "Metal2")
for i in range(12):
    port(ten, top, 220 + i, (5 + 9 * i, 2, 5 + 9 * i, 8), via)
port(ten, top, 220, (5, 9, 5, 10), None)                                            # a second shape without settings
port(ten, top, 221, (14, 9, 14, 10), PortSettings("Z", "Metal1", "Metal2", z0=99))  # and one with others
top.shapes(ten.layer(220, 20)).insert(um(0, 30, 5, 35))                             # not a port: another datatype
gds = out("ten.gds")
with open(out("ten.simcfg"), "w") as f:         # setupEM's file from before: datatypes 0 and 20
    json.dump({"application": "setupEM", "data_format": "1.0", "saved_values": {"purpose": [0, 20]}}, f)
export_em(ten, top, cmos, gds, technology)
model = same_model(gds, "12 ports, SUBGND on 210")
check([p[1] for p in model["ports"]] == list(range(201, 210)) + [211, 212, 213], "port 10 is on layer 211")
check(model["seal"]["purpose"] == "0,20" and not model["unnumbered"], "datatypes 0 and 20; every shape has its number")
written = pya.Layout()
written.read(gds)
check(all(not s.prop_id for s in written.top_cell().shapes(written.layer(201, 20)).each()),
      "a shape on another datatype gets no entries")

# ---------- 3. an export again ----------
again = pya.Layout()
again.read(out("box.gds"))
core = again.top_cell()
box = marker_box(again, core, EM_REGION)
check(str(box) == "(-30,-100;300,100)", f"an export opened in KLayout has its region: {box}")
gds = out("again.gds")
export_em(again, core, st, gds, technology, box=box, seeds=seeds)
first, second = read_model(out("box.gds")), same_model(gds, "exported again")
check(first == second, "exported again: the same model")
again = pya.Layout()
again.read(out("whole.gds"))
core = again.top_cell()
again.clear_layer(again.layer(201, 0))           # port 1 deleted: port 2 is the only one now
gds = out("again_less.gds")
export_em(again, core, st, gds, technology, box=marker_box(again, core, EM_REGION), seeds=seeds)
model = same_model(gds, "an export without its port 1, exported again")
check(len(model["ports"]) == 1, f"one port, number 1: {model['ports']}")

# ---------- 4. names ----------
for name, stored in (("SG13G2_Prüfaufbau_200um.xml", True), ("a;b.xml", False), ("x" * 118 + ".xml", False),
                     ("ü" * 60 + ".xml", False), ("x" * 114 + ".xml", True)):
    entries, notes = model_entries("em", (0,), [], "C:\\stackups\\" + name)
    check((dict(map(tuple, entries)).get(STACKUP_KEY) == f"stackup:{name}") == stored and bool(notes) != stored,
          f"stackup name {'stored' if stored else 'left out, with a note'}: {name[:30]}")
check(max(len(text) for key, text in model_entries("em", range(9), ["xmin", "xmax", "ymin", "ymax"], "a.xml")[0]) <= 126,
      "a full entry 209 fits into 126 characters")
special = out("SG13G2_Prüfaufbau.xml")
shutil.copyfile(STACKUP, special)
ly.clear_layer(ly.layer(*EM_REGION))
export_em(ly, cell, Stackup(special), out("umlaut.gds"), technology, seeds=seeds)
same_model(out("umlaut.gds"), "a stackup name with an umlaut")
semicolon = out("SG13G2;a.xml")
shutil.copyfile(STACKUP, semicolon)
result = export_em(ly, cell, Stackup(semicolon), out("semicolon.gds"), technology, seeds=seeds)
model = read_model(out("semicolon.gds"))
check(model["stackup"] is None and model["seal"]["kind"] == "em" and len(result["notes"]) == 1,
      f"the export says what is missing: {result['notes']}")

# ---------- real layouts ----------
for name in ("1_St_Core_v1.gds", "1_St_Core_v1_forEM.gds", "BM_Ardavan_Rahimian_with_ports_partial.gds"):
    design = pya.Layout()
    design.read(layout_file(name))
    core = max((c for c in design.top_cells() if not c.name.startswith("$$$")), key=lambda c: c.bbox().area())
    gds = out(os.path.splitext(name)[0] + "_em.gds")
    export_em(design, core, st, gds, tech.for_layout(design)[0], box=marker_box(design, core, EM_REGION))
    same_model(gds, name)

print("FAILED: " + "; ".join(failed) if failed else "all ok")
