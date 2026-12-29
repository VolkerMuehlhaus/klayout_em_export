# Batch test (KLayout -z -nc -rx -r): cuts of one piece of metal at the EM region's edge get one port, not one each
# (boundary.CutGroup). Which cuts are grouped (a supply plane, around a corner) and which are not (a line through the
# region, a bend, a T, an inductor's feeds); a port under or over another cut metal is not its port; the choice of the cut
# in the panel's table, with the EM Port tool and on the command line; Move Port Here. Metal1 is the ground plane.
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from testpaths import STACKUP, out_dir

import pya
from klayout_em_export import cli, gui, tool
from klayout_em_export.boundary import create_ports, find_crossings, movable_port, move_port, port_wall_sides
from klayout_em_export.connectivity import check_ground
from klayout_em_export.panel import EMPanel
from klayout_em_export.pipeline import NoUndo
from klayout_em_export.ports import collect_ports, settings_of
from klayout_em_export.stackup import Stackup

M1, M3, TM2 = 8, 30, 134
st = Stackup(STACKUP)
failed = 0


def check(text, ok, found=""):
    global failed
    failed += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {text}" + (f": {found}" if found != "" and not ok else ""))


def um(v):
    return round(v * 1000)


def make(shapes, layout=None):
    """A cell with a Metal1 plane larger than the region, marked as ground, and shapes [(layer, x1, y1, x2, y2)]"""
    layout = layout or pya.Layout()
    layout.dbu = 0.001
    cell = layout.create_cell("top")
    for layer, *box in [(M1, -50, -50, 450, 450)] + shapes:
        cell.shapes(layout.layer(layer, 0)).insert(pya.Box(*[um(v) for v in box]))
    return layout, cell


def cuts(layout, cell, box):
    box = pya.Box(*[um(v) for v in box])
    ground = check_ground(layout, cell, st, box, [(M1, pya.Point(um(1), um(1)))],
                          collect_ports(layout, cell, box, stackup=st))
    return [c for c in find_crossings(layout, cell, st, box, ground) if not c.ground]


def port(layout, number):
    shapes = [s for s in layout.top_cell().shapes(layout.layer(200 + number, 0)).each()]
    return [(str(s.bbox().to_dtype(0.001)), settings_of(s).encode()) for s in shapes]


BOX = (0, 0, 200, 200)
cases = [
    ("line through the region", [(TM2, -20, 95, 220, 105)], 2),
    ("wide short line (60 wide, 50 long)", [(TM2, -20, 70, 70, 130)], 2, (0, 0, 50, 200)),
    ("bend, 10 wide", [(TM2, -20, 95, 105, 105), (TM2, 95, -20, 105, 105)], 2),
    ("T junction", [(TM2, -20, 95, 220, 105), (TM2, 95, -20, 105, 105)], 3),
    ("one winding, both feeds at one side", [(TM2, -20, 90, 100, 100), (TM2, -20, 108, 100, 118), (TM2, 90, 90, 100, 118)], 2),
    ("two lines side by side", [(TM2, -20, 90, 220, 100), (TM2, -20, 102, 220, 112)], 4),
    ("lines on two metals at one place", [(TM2, -20, 90, 100, 100), (M3, -20, 90, 100, 100)], 2),
    ("metal around a corner", [(TM2, -20, 150, 80, 220)], 1),
    ("plane with a slit at the edge", [(TM2, -20, 20, 100, 90), (TM2, -20, 100, 100, 170), (TM2, 10, 20, 100, 170)], 1),
    ("plane over a whole side and around both corners", [(TM2, 100, -20, 220, 220)], 1),
    ("plane over the whole region", [(TM2, -20, -20, 220, 220)], 0),
]
for text, shapes, expected, *box in cases:
    layout, cell = make(shapes)
    found = cuts(layout, cell, box[0] if box else BOX)
    for wall in (False, True):
        n = sum(c.needs(wall) for c in found)
        check(f"{text}: {expected} port(s){' as port walls' if wall else ''}", n == expected, n)
    check(f"{text}: created", len(create_ports(NoUndo(), cell, st, found)) == expected)
    left = [c.status() for c in cuts(layout, cell, box[0] if box else BOX) if c.needs()]
    check(f"{text}: nothing more proposed", not left, left)

# metal around a corner: the longest cut is picked; another one can be chosen, and the port moved
corner = [(TM2, -20, 150, 80, 220)]
layout, cell = make(corner)
found = {c.side: c for c in cuts(layout, cell, BOX)}
check("corner: the longer cut (top, 80 µm) is picked", found["top"].needs() and not found["left"].needs())
check("corner: status of the other cut", "same metal as the TopMetal2 cut at the top edge" in found["left"].status(),
      found["left"].status())
check("nothing to move without a port", movable_port(layout, cell, found["left"]) is None)
check("chosen: the port at the left", create_ports(NoUndo(), cell, st, [found["left"]], z0=30, chosen=True) == [1])
found = {c.side: c for c in cuts(layout, cell, BOX)}
check("the port at the left is not one of the cut at the top", found["left"].port == 1 and found["top"].port is None)
check("status with a port", found["top"].status() == "same metal as port 1", found["top"].status())
check("move", move_port(NoUndo(), cell, st, found["top"]) == 1)
check("moved: place, settings, number", port(layout, 1) == [("(0,200;80,200)", "port:dir=Z;from=Metal1;to=TopMetal2;z0=30;v=1")],
      port(layout, 1))
found = {c.side: c for c in cuts(layout, cell, BOX)}
check("a second port on the same metal, on request",
      create_ports(NoUndo(), cell, st, [found["left"]], chosen=True) == [2])
found = {c.side: c for c in cuts(layout, cell, BOX)}
check("both cuts have their own port", (found["top"].port, found["left"].port) == (1, 2))

# in-plane port at a port wall: moved to another side, it points into the region from there
layout, cell = make(corner)
create_ports(NoUndo(), cell, st, cuts(layout, cell, BOX), port_wall=True)
found = {c.side: c for c in cuts(layout, cell, BOX)}
move_port(NoUndo(), cell, st, found["left"])
check("port wall port moved to the left side", port(layout, 1) == [("(0,150;0,200)", "port:dir=X;target=TopMetal2;z0=50;v=1")],
      port(layout, 1))
box = pya.Box(*[um(v) for v in BOX])
check("port wall at the left", port_wall_sides(collect_ports(layout, cell, box, stackup=st), box) == ["xmin"])

# a port drawn as two shapes stays where it is
layout, cell = make(corner)
create_ports(NoUndo(), cell, st, cuts(layout, cell, BOX))
cell.shapes(layout.layer(201, 0)).insert(pya.Box(um(20), um(180), um(30), um(180)))
found = {c.side: c for c in cuts(layout, cell, BOX)}
check("a port of two shapes is not moved", movable_port(layout, cell, found["left"]) is None)

# a line's port lies over a cut plane on another metal: that is not the plane's port
layout, cell = make([(TM2, -20, 95, 100, 105), (M3, -20, 60, 100, 140)])
found = {c.name: c for c in cuts(layout, cell, BOX)}
create_ports(NoUndo(), cell, st, [found["TopMetal2"]], chosen=True)
found = {c.name: c for c in cuts(layout, cell, BOX)}
check("the port belongs to the line only", (found["TopMetal2"].port, found["Metal3"].port) == (1, None),
      (found["TopMetal2"].port, found["Metal3"].port))
check("the metal below still gets its proposal", found["Metal3"].needs())

# the panel: rows, choice by double-click, Move Port Here
view = pya.LayoutView(True)
index = view.create_layout(True)
layout, cell = make(corner + [(TM2, 100, 95, 220, 105)], view.cellview(index).layout())
view.cellview(index).cell = cell
layout.add_meta_info(pya.LayoutMetaInfo(gui.META_STACKUP, st.path, "", True))
cell.shapes(layout.layer(800, 0)).insert(box)
gui._set_ground_seeds(layout, [(M1, pya.Point(um(1), um(1)))])
EMPanel._view = lambda self: (view, view.active_cellview())
create, move = gui.create_boundary_ports, gui.move_boundary_port
gui.create_boundary_ports = lambda v, cv, *args, **kw: create(NoUndo(), cv, *args, **kw)     # no undo manager in batch mode
gui.move_boundary_port = lambda v, cv, *args: move(NoUndo(), cv, *args)
messages = []
gui._status = lambda text, seconds: messages.append(text)
panel = EMPanel()
gui._panel = panel


def rows():
    return [(kind, item.side if kind != "port" else item.number, panel.table.item(r, 4).text)
            for r, (kind, item) in enumerate(panel.rows)]


def row(kind, side):
    return next(r for r, (k, item) in enumerate(panel.rows) if (k, getattr(item, "side", None)) == (kind, side))


check("table: a proposal per piece of metal, the other cut below its own",
      [r[:2] for r in rows()] == [("proposed", "right"), ("proposed", "top"), ("same", "left")]
      or [r[:2] for r in rows()] == [("proposed", "top"), ("same", "left"), ("proposed", "right")], rows())
check("button", panel.create_button.text == "Create 2 Proposed Port(s)", panel.create_button.text)
panel._activate(row("same", "left"))
check("double-click on the other cut: the port is there", port(layout, 1)[0][0] == "(0,150;0,200)", port(layout, 1))
check("then the rest is proposed", [r[:2] for r in rows()] == [("port", 1), ("proposed", "right"), ("same", "top")], rows())
check("the other cut names the port", "same metal as port 1" in rows()[-1][2], rows()[-1])
panel._activate(row("same", "top"))
check("double-click with a port already: no second one, a hint", [r[0] for r in rows()] == ["port", "proposed", "same"]
      and "right-click" in messages[-1], messages[-1:])
panel._move_here(panel.rows[row("same", "top")][1])
check("Move Port Here", port(layout, 1)[0][0] == "(0,200;80,200)" and rows()[-1][:2] == ("same", "left"), rows())
panel._create_proposed()
check("Create Proposed Ports for the rest", [r[:2] for r in rows()] == [("port", 1), ("port", 2), ("same", "left")], rows())
check("Ports line without anything open", "proposed" not in panel.ports_step.summary.text, panel.ports_step.summary.text)

# the EM Port tool: the metal goes on outside the region, so only the panel's cuts give a port at its edge
for number in (1, 2):
    cell.shapes(layout.layer(200 + number, 0)).clear()
panel.refresh()
view.zoom_box(pya.DBox(-20, -20, 220, 220))


def at(x, y, layers=None, buttons=0):
    found = tool.candidate(view, st, pya.DPoint(x, y), buttons, layers)
    return None if found is None else found[:2]


check("tool: a cut at the edge of the region", at(0.2, 175) == ("cut", "TopMetal2"), at(0.2, 175))
check("tool: a metal edge stays a metal edge", at(40, 150.2) == ("via", "TopMetal2"), at(40, 150.2))
check("tool: hidden metal is not found", at(0.2, 175, {M3}) is None, at(0.2, 175, {M3}))
check("tool: no cut inside the region", at(30, 175) is None, at(30, 175))
check("tool: not at the ground plane's cut", at(0.2, 60) is None, at(0.2, 60))
gui.create_port_at_cut(tool.candidate(view, st, pya.DPoint(0.2, 175), 0, None)[3])
check("tool: the port at the chosen cut", port(layout, 1)[0][0] == "(0,150;0,200)" and len(rows()) == 3, rows())
gui.create_port_at_cut(tool.candidate(view, st, pya.DPoint(40, 200.2), 0, None)[3])
check("tool: the metal has a port already: a hint", "same metal as port 1" in messages[-1] and len(rows()) == 3, messages[-1:])

# the command line: the list, one port per piece of metal, the choice
out = os.path.join(out_dir("cut_groups"), "ports.gds")


def run(**request):
    layout, cell = make(corner + [(TM2, 100, 95, 220, 105)])
    gui.ground_seeds, seeds = (lambda layout: [(M1, pya.Point(um(1), um(1)))]), gui.ground_seeds
    cli_seeds, cli.ground_seeds = cli.ground_seeds, gui.ground_seeds
    if os.path.exists(out):
        os.remove(out)
    try:
        result = cli.cmd_boundary_ports(dict(request, gds="in.gds", stackup=st.path, box=list(BOX), output=out), layout, cell)
    except cli.RequestError as e:
        return str(e), layout
    finally:
        gui.ground_seeds, cli.ground_seeds = seeds, cli_seeds
    return result, layout


listed = {c["side"]: c for c in run()[0]["crossings"] if c["metal"] == "TopMetal2"}
check("cli: cuts of the same metal name each other", listed["left"]["same_metal"] == [listed["top"]["cut"]]
      and listed["top"]["same_metal"] == [listed["left"]["cut"]] and listed["right"]["same_metal"] == [], listed)
result, layout = run(create=True)
check("cli: one port per piece of metal", result["created"] == [1, 2], result)
result, layout = run(create=True, cuts=[listed["left"]["cut"]])
check("cli: the chosen cut", result["created"] == [1] and port(layout, 1)[0][0] == "(0,150;0,200)", result)
result, _ = run(create=True, cuts=[99])
check("cli: a wrong cut number", "'cuts' must be" in result, result)
result, _ = run(cuts=[0])
check("cli: cuts without create", "give both" in result, result)
print("all passed" if not failed else f"FAIL: {failed}")
