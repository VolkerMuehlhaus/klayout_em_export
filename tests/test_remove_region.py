# Batch test (KLayout -z -nc -rx -r): Remove Region and the panel after a change by hand, on
# BM_Ardavan_Rahimian_with_ports_partial.gds (ports 1-8, EM region box on 800/0 that cuts five conductors).
# - The region box deleted by hand (Del), without a panel refresh: the proposed ports of the old box must not be
#   created on its edges; the panel refreshes instead.
# - boundary.remove_region: the box (all pieces) and, by default, the ports made at its edges and cuts; ports drawn by
#   hand stay. With ports=False the ports stay.
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from testpaths import STACKUP, layout_file

import pya
from klayout_em_export import gui
from klayout_em_export.boundary import create_ports, edge_ports, remove_region
from klayout_em_export.gui import EM_REGION, META_STACKUP
from klayout_em_export.panel import EMPanel
from klayout_em_export.pipeline import NoUndo
from klayout_em_export.ports import collect_ports
from klayout_em_export.regions import read_pieces, split_piece
from klayout_em_export.stackup import Stackup

failures = []


def check(ok, text):
    print(("ok   " if ok else "FAIL ") + text)
    if not ok:
        failures.append(text)


_load_settings = gui._load_settings
gui._load_settings = lambda: dict(_load_settings(), panel_mode="em")
gui.create_boundary_ports = lambda v, c, crossings, port_wall=False, chosen=False: create_ports(
    NoUndo(), c.cell, Stackup(STACKUP), crossings, port_wall=port_wall)
gui._status = lambda text, seconds=5: print("   status:", text)
state = {}
EMPanel._view = lambda self: (state["view"], state["view"].active_cellview())


def load():
    view = pya.LayoutView(True)
    idx = view.load_layout(layout_file("BM_Ardavan_Rahimian_with_ports_partial.gds"), True)
    ly = view.cellview(idx).layout()
    ly.add_meta_info(pya.LayoutMetaInfo(META_STACKUP, STACKUP, "", True))
    state["view"] = view
    for layer in range(209, 214):       # the layout has its boundary ports 9-13 already: as before they were made
        li = ly.find_layer(layer, 0)
        if li is not None:
            ly.top_cell().shapes(li).clear()
    return ly, ly.top_cell()


def port_numbers(ly, cell):
    return sorted(l - 200 for l in collect_ports(ly, cell))


def region_count(ly, cell):
    li = ly.find_layer(*EM_REGION)
    return 0 if li is None else cell.shapes(li).size()


# ---------- the region box deleted by hand: the panel must not act on the old box ----------
ly, top = load()
panel = EMPanel()
proposed = sum(kind == "proposed" for kind, _ in panel.rows)
check(proposed == 5, f"5 ports proposed at the region edge: {proposed}")
before = port_numbers(ly, top)
top.shapes(ly.find_layer(*EM_REGION)).clear()           # Del in the layout: no refresh, only a selection change
panel._selection_changed()                              # its timer does not run in batch mode
check(panel._changed(), "the panel notices the region box is gone")
panel._create_proposed()                                # the stale "Create 5 Proposed Ports" button
check(port_numbers(ly, top) == before, f"no ports created on the deleted box's edges: {port_numbers(ly, top)}")
check(not any(kind == "proposed" for kind, _ in panel.rows), "after the refresh no proposed ports")
check(not panel.create_button.isEnabled(), "Create Proposed Ports disabled")
check("whole cell" in panel.region_step.summary.text, f"region line: {panel.region_step.summary.text}")
check(not panel._changed(), "the panel is up to date after the refresh")

# ---------- Remove Region: the box and the ports made at its edges ----------
ly, top = load()
panel = EMPanel()
panel._create_proposed()
made = sorted(set(port_numbers(ly, top)) - set(before))
check(made == [9, 10, 11, 12, 13], f"edge ports made: {made}")
edge = sorted({l - 200 for l, _ in edge_ports(ly, top)})
check(edge == made, f"edge_ports finds the ports made at the edge: {edge}")
removed, deleted = remove_region(ly, top)
check(removed == 1 and region_count(ly, top) == 0, f"region box removed: {removed}")
check(deleted == made, f"edge ports deleted by default: {deleted}")
check(port_numbers(ly, top) == before, f"the hand-drawn ports stay: {port_numbers(ly, top)}")
panel.refresh()
check(not any(kind == "proposed" for kind, _ in panel.rows) and "whole cell" in panel.region_step.summary.text,
      "panel after Remove Region: no region, nothing proposed")

# keep the ports (No in the question)
ly, top = load()
panel = EMPanel()
panel._create_proposed()
removed, deleted = remove_region(ly, top, ports=False)
check(removed == 1 and deleted == [] and port_numbers(ly, top) == before + made,
      f"ports=False keeps the edge ports: {port_numbers(ly, top)}")
# the box was deleted by hand earlier: Remove Region still finds the ports left at its edge
removed, deleted = remove_region(ly, top)
check(removed == 0 and deleted == made, f"ports left by a box deleted by hand: {deleted}")

# ---------- a split region: all pieces and the ports at the cut ----------
ly, top = load()
box = read_pieces(ly, top)[0][0].box
split_piece(ly, top, box.center(), vertical=True)
panel = EMPanel()
check(len(panel.pieces) == 2, f"split into {len(panel.pieces)} pieces")
panel._create_proposed()
owners = [s.property(204) for _, s in edge_ports(ly, top)]
check(any(isinstance(o, str) for o in owners), f"cut ports made (owner): {sorted(o for o in owners if o)}")
removed, deleted = remove_region(ly, top)
check(removed == 2 and region_count(ly, top) == 0, f"both pieces removed: {removed}")
check(not edge_ports(ly, top) and port_numbers(ly, top) == before,
      f"edge and cut ports deleted, hand-drawn ports kept: {port_numbers(ly, top)}")
panel.refresh()
check(not panel.pieces and not panel.piece_label.isVisible(), "panel: no pieces after Remove Region")

# ---------- the region layer deleted in the Layers list: the box stays, but is not shown ----------
ly, top = load()
view = state["view"]
view.add_missing_layers()
panel = EMPanel()
check("NOT SHOWN" not in panel.region_step.summary.text, f"region shown: {panel.region_step.summary.text}")
calls = []
panel._selection_changed = lambda: calls.append(1)     # what the layer list event calls (bound in _bind)
panel._bound.clear()
panel._bind(view)
li = ly.find_layer(*EM_REGION)
it = view.begin_layers()
while not it.at_end() and it.current().layer_index() != li:
    it.next()
view.delete_layer(it)                                   # the Layers list's Delete: only the entry goes
check(bool(calls), "deleting the entry in the Layers list is noticed (on_layer_list_changed)")
del panel._selection_changed
panel._update_region()
check(region_count(ly, top) == 1, "the box is still in the layout")
check("NOT SHOWN" in panel.region_step.summary.text and "EM region box" in panel.region_step.summary.text,
      f"region line says it is not shown: {panel.region_step.summary.text}")
check("still in the layout" in panel.region_detail.text, "the details explain it and name Remove Region")
view.add_missing_layers()
panel._update_region()
check("NOT SHOWN" not in panel.region_step.summary.text, "shown again after Add Other Layer Entries")
# Edit > Layer > Delete Layer: the box goes with its layer
ly.delete_layer(ly.find_layer(*EM_REGION))
check(panel._changed(), "the panel notices the deleted layer")
panel._check_changed()                                  # the timer started by the layer list event
check("whole cell" in panel.region_step.summary.text and not any(k == "proposed" for k, _ in panel.rows),
      f"after Delete Layer: {panel.region_step.summary.text}")

print("FAILED:" if failures else "all ok", len(failures))
