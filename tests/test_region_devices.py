# Batch test (KLayout -z -nc -rx -r): a replaced device outside the EM region is still there. The export dialog, the
# panel and the headless status compare the device ports of the cell with the devices of the whole cell, not only with
# those of the region; a device that was moved or deleted is reported, inside and outside the region. Cascode
# (tests/data/cascode.gds). Needs the PDK (tests/pdk_env.py). Environment: OUT.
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
from klayout_em_export.devices import replace
from klayout_em_export.panel import EMPanel
from klayout_em_export.pipeline import NoUndo   # a standalone layout in batch mode has no undo manager
from klayout_em_export.stackup import Stackup

OUT = out_dir("region_devices")
GONE = "no longer there"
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
inside = next(d for d in devices if not any(d.bbox.overlaps(o.bbox) for o in devices if o is not d))
region = ly.layer(*gui.EM_REGION)
cell.shapes(region).insert(inside.bbox)
in_region = [d.id for d in gui.find_layout_devices(ly, cell, st, inside.bbox)[0]]
check(in_region == [inside.id] and len(devices) > 2, f"{len(devices)} devices replaced, in the region: {in_region}")


def reported():
    """{where: its lines about devices that are gone}"""
    box, source, _ = gui.region_source(view, cv)
    dialog = gui.ExportDialog(cv, box, source, None)
    panel = EMPanel()
    path = os.path.join(OUT, "cascode_region.gds")
    options = pya.SaveLayoutOptions()
    options.format = "GDS2"
    ly.write(path, options)
    request = {"gds": path, "cell": cell.name, "stackup": STACKUP}
    status = cli.cmd_status(request, ly, cell)["export_checks"]["problems"]
    return {"export dialog": [t for t in dialog.ports.text.split("<br>") if GONE in t],
            "panel": [t for t in panel.devices_detail.text.split("\n") if GONE in t],
            "panel, short": [t for t in panel.devices_step.summary.text.split(", ") if GONE in t],
            "headless": [t for t in status if GONE in t]}


for where, lines in reported().items():
    check(not lines, f"{where}: all devices are there {lines}")

# the variants of a PDK cell get other names when a file is opened: still the same device, also outside the region
outside = next(d for d in devices if d.id not in in_region and d.is_resistor)
of_outside = ly.cell(outside.cell_index)
name = of_outside.name
of_outside.name = name + "$7"
if of_outside.name != name:
    check(any(d.id.startswith(name + "$7@") or d.id == outside.id for d in gui.find_layout_devices(ly, cell, st)[0]),
          f"{name} is now {of_outside.name}")
    for where, lines in reported().items():
        check(not lines, f"{where}: a renamed cell outside the region is no missing device {lines}")
    of_outside.name = name

# a device outside the region is moved, then also the one inside: each is reported
for wanted, device in ((1, outside), (2, inside)):
    inst = next(i for i in cell.each_inst() if i.cell_index == device.cell_index and i.bbox().overlaps(device.bbox))
    inst.transform(pya.Trans(0, 200000))
    for where, lines in reported().items():
        names = [t for t in lines if device.id.split("@")[0] in t]
        check(f"of {wanted} device(s)" in lines[0] if where == "panel, short" and lines else
              len(lines) == wanted and bool(names), f"{where}: {wanted} moved {lines}")

print("FAILED: " + "; ".join(failed).encode("ascii", "replace").decode() if failed else "all ok")
