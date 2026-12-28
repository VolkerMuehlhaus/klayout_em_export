# Batch test (KLayout -z -nc -rx -r): the EM region cuts a replaced device, so that only some of its ports are exported:
# the panel, the export dialog and the headless status and export say which device and which terminals. Nothing is said
# with all ports inside, or when the device is outside. Cascode (tests/data/cascode.gds). Needs the PDK
# (tests/pdk_env.py). Environment: OUT.
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from testpaths import STACKUP, TESTS_DIR, layout_file, out_dir

import pya
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, TESTS_DIR)
sys.path.insert(0, os.path.join(HERE, "..", "python"))   # not via salt here
from pdk_env import load_pdk
load_pdk()
from klayout_em_export import cli, gui
from klayout_em_export.devices import port_lines, replace
from klayout_em_export.panel import EMPanel
from klayout_em_export.pipeline import NoUndo   # a standalone layout in batch mode has no undo manager
from klayout_em_export.stackup import Stackup

OUT = out_dir("cut_device")
CUT = "put this device back"
failed = []


def check(ok, text):
    print(("ok    " if ok else "FAIL  ") + text.encode("ascii", "replace").decode())
    if not ok:
        failed.append(text)


_load_settings = gui._load_settings
gui._load_settings = lambda: dict(_load_settings(), panel_mode="em")    # the EM steps, whatever the user last chose

st = Stackup(STACKUP)
view = pya.LayoutView(True)
cv = view.cellview(view.load_layout(layout_file("cascode.gds"), "sg13g2", True))
ly = cv.layout()
ly.add_meta_info(pya.LayoutMetaInfo(gui.META_STACKUP, STACKUP, "", True))
cv.cell = cell = next(c for c in ly.top_cells() if c.name.startswith("Cascode"))
EMPanel._view = lambda self: (view, view.active_cellview())

devices = gui.find_layout_devices(ly, cell, st)[0]
replace(NoUndo(), cell, st, devices, include_resistors=True)
resistor = next(d for d in devices if d.is_resistor and not any(d.bbox.overlaps(o.bbox) for o in devices if o is not d))
boxes = {t: sum((line for line in port_lines(resistor, t)), pya.Box()) for t in resistor.terminals}
kept, lost = sorted(boxes)
whole = pya.Box(resistor.bbox)
half = pya.Box(whole)
gap = boxes[lost].center() - boxes[kept].center()
if abs(gap.x) > abs(gap.y):         # the edge halfway between the two ports
    middle = boxes[kept].center().x + gap.x // 2
    half = pya.Box(whole.left, whole.bottom, middle, whole.top) if gap.x > 0 else \
        pya.Box(middle, whole.bottom, whole.right, whole.top)
else:
    middle = boxes[kept].center().y + gap.y // 2
    half = pya.Box(whole.left, whole.bottom, whole.right, middle) if gap.y > 0 else \
        pya.Box(whole.left, middle, whole.right, whole.top)
region = ly.layer(*gui.EM_REGION)


def reported(box):
    """{where: its lines about a cut device} with this EM region"""
    cell.shapes(region).clear()
    cell.shapes(region).insert(box)
    at, source, _ = gui.region_source(view, cv)
    dialog = gui.ExportDialog(cv, at, source, None)
    panel = EMPanel()
    path = os.path.join(OUT, "cascode_cut.gds")
    options = pya.SaveLayoutOptions()
    options.format = "GDS2"
    ly.write(path, options)
    request = {"gds": path, "cell": cell.name, "stackup": STACKUP}
    status = cli.cmd_status(request, ly, cell)["export_checks"]["problems"]
    exported = cli.cmd_export(dict(request, out=os.path.join(OUT, "cut_em.gds")), ly, cell)["checks"]["problems"]
    return {"export dialog": [t for t in dialog.ports.text.split("<br>") if CUT in t],
            "panel": [t for t in panel.devices_detail.text.split("\n") if CUT in t],
            "panel, short": [t for t in panel.devices_step.summary.text.split(", ") if "cut by the region" in t],
            "headless status": [t for t in status if CUT in t], "headless export": [t for t in exported if CUT in t]}


for where, lines in reported(whole).items():
    check(not lines, f"{where}: the whole device is in the region {lines}")
for where, lines in reported(half).items():
    named = where == "panel, short" or (len(lines) == 1 and resistor.id.split("@")[0] in lines[0] and
                                        f"{lost} is not" in lines[0] and f"{kept} (port" in lines[0])
    check(len(lines) == 1 and named, f"{where}: {lost} is outside {lines}")
print("FAILED: " + "; ".join(failed).encode("ascii", "replace").decode() if failed else "all ok")
