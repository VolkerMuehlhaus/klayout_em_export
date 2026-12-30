# Batch test (KLayout -z -nc -rx -r): PDK cells drawn in another size than their parameters say. The PDK's callbacks
# redraw a cmim, rppd or rhigh in a wrong size when a file is opened (IHP-Open-PDK issue 1129); the EM panel, the export
# dialog and the headless status and export name such cells. No false alarm for right cells of many sizes. The callbacks
# need Tk and are bypassed in batch mode, so the test puts in their effect. Needs the PDK (tests/pdk_env.py).
# Environment: OUT.
import itertools
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from testpaths import STACKUP, TESTS_DIR, out_dir

import pya
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, TESTS_DIR)
sys.path.insert(0, os.path.join(HERE, "..", "python"))   # not via salt here
from pdk_env import load_pdk
redrawn = {}        # {pcell: {parameter: drawn value}}: what the PDK's callbacks change when they redraw a cell


def coerce(self, layout, values):
    change = redrawn.get(self.name(), {})
    return [change.get(p.name, v) for p, v in zip(self._paramDecls, values)]


load_pdk(coerce=coerce)
from klayout_em_export import cli, gui
from klayout_em_export.panel import EMPanel
from klayout_em_export.pipeline import size_warnings
from klayout_em_export.tech import generic, ihp_sg13

OUT = out_dir("drawn_size")
failed = []


def check(ok, text):
    print(("ok    " if ok else "FAIL  ") + text.encode("ascii", "replace").decode())
    if not ok:
        failed.append(text)


ly = pya.Layout()
ly.technology_name = "sg13g2"


def device(name, **parameters):
    return ly.create_cell(name, "SG13_dev", parameters)


# right cells: no warning, whatever the size (also off the grid) and the number of bends
count, wrong = 0, []
for name in ("cmim", "rfcmim"):
    for w, l in itertools.product((1.14, 1.145, 5.003, 14.08, 50), repeat=2):
        count += 1
        wrong += [(name, w, l)] if ihp_sg13.wrong_size(device(name, w=f"{w}u", l=f"{l}u")) else []
for name in ("rsil", "rppd", "rhigh"):
    for w, l, b, ps in itertools.product((0.5, 2.005, 10), (0.96, 8, 33.33), (0, 1, 2, 3), ("0.18u", "1u")):
        count += 1
        wrong += [(name, w, l, b, ps)] if ihp_sg13.wrong_size(device(name, w=f"{w}u", l=f"{l}u", b=b, ps=ps)) else []
check(count == 266 and not wrong, f"{count} right cells, no false alarm {wrong[:3]}")
check([ihp_sg13._microns(v) for v in ("14.08u", "960n", "1.408e-05", 2.5, "", None, "a")] ==
      [14.08, 0.96, 14.08, 2.5, None, None, None], "lengths with and without a unit")

# wrong cells
redrawn.update({"cmim": {"w": "6.99u", "l": "6.99u"}, "rppd": {"l": "7.69u"}, "rhigh": {"l": "2.79u"},
                "rfcmim": {"w": "7u"}})
for name, parameters, drawn in (("cmim", {"w": "14.08u", "l": "18.2u"}, (6.99, 6.99)),
                                ("rfcmim", {"w": "10u", "l": "20u"}, (7.0, 20.0)),
                                ("rppd", {"w": "5u", "l": "8u", "b": 0}, (5.0, 7.69)),
                                ("rhigh", {"w": "5u", "l": "8u", "b": 1}, (5.0, 2.79))):
    found = ihp_sg13.wrong_size(device(name, **parameters))
    stored = tuple(float(parameters[k][:-1]) for k in "wl")
    check(found is not None and found[1] == stored and tuple(round(v, 3) for v in found[2]) == drawn,
          f"{name} {parameters}: {found}")

# an amplifier's supply capacitors in a layout with a region, saved with the wrong size
_load_settings = gui._load_settings
gui._load_settings = lambda: dict(_load_settings(), panel_mode="em")    # the EM steps, whatever the user last chose
view = pya.LayoutView(True)
cv = view.cellview(view.create_layout("sg13g2", True))
ly = cv.layout()
ly.add_meta_info(pya.LayoutMetaInfo(gui.META_STACKUP, STACKUP, "", True))
cv.cell = cell = ly.create_cell("TOP")
sub = ly.create_cell("BLOCK")
small = device("cmim", w="14.08u", l="14.08u")
sub.insert(pya.DCellInstArray(small.cell_index(), pya.DTrans(pya.DVector(10, 10))))
cell.insert(pya.DCellInstArray(sub.cell_index(), pya.DTrans(1, False, 100, 0)))     # turned by 90 degrees
cell.insert(pya.DCellInstArray(small.cell_index(), pya.DTrans(pya.DVector(200, 0))))
far = device("cmim", w="18.2u", l="18.2u")
cell.insert(pya.DCellInstArray(far.cell_index(), pya.DTrans(pya.DVector(1000, 0))))
texts = size_warnings(ly, cell, ihp_sg13)
check(len(texts) == 2 and texts[0].startswith("2 x cmim drawn with 6.99 x 6.99") and "14.08 x 14.08" in texts[0] and
      texts[1].startswith("1 x cmim") and "18.2 x 18.2" in texts[1] and "Calculate to C" in texts[1], f"{texts}")
box = pya.DBox(50, -20, 250, 50)
check(size_warnings(ly, cell, ihp_sg13, box) == texts[:1], "only those in the region")
check(size_warnings(ly, cell, ihp_sg13, pya.DBox(0, -20, 20, 0)) == [], "a region without them")
check(size_warnings(ly, cell, generic) == [], "no check without a known technology")

cell.shapes(ly.layer(*gui.EM_REGION)).insert(box)
EMPanel._view = lambda self: (view, view.active_cellview())
SIZE = "drawn with 6.99"


def reported(path, layout, top):
    box, source, _ = gui.region_source(view, cv)
    dialog = gui.ExportDialog(cv, box, source, None)
    panel = EMPanel()
    request = {"gds": path, "cell": "TOP", "stackup": STACKUP}
    status = cli.cmd_status(request, layout, top)["export_checks"]["problems"]
    export = cli.cmd_export(dict(request, out=os.path.join(OUT, "sizes_em.gds")), layout, top)["checks"]["problems"]
    return {"export dialog": SIZE in dialog.ports.text, "panel": SIZE in panel.devices_detail.text,
            "panel, short": "drawn in a wrong size" in panel.devices_step.summary.text,
            "status": any(SIZE in t for t in status), "export": any(SIZE in t for t in export)}


path = os.path.join(OUT, "sizes.gds")
options = pya.SaveLayoutOptions()
options.format = "GDS2"
ly.write(path, options)
# a port, or the export dialog stops at "no ports in the region"
cli.cmd_add_via_port({"gds": path, "stackup": STACKUP, "x": 200, "y": 3, "tol": 3, "output": os.path.join(OUT, "port.gds")}, ly, cell)
for where, there in reported(path, ly, cell).items():
    check(there, f"reported in: {where}")

# the saved file without the PDK library: KLayout keeps the wrong shapes of the file (not tested here: with the library,
# this process would take the wrongly drawn cells it still has; a new one draws them in the stored size)
again = pya.Layout()
again.read(path)
texts = size_warnings(again, again.cell("TOP"), ihp_sg13)
check(len(texts) == 2, f"opened without the PDK library: {len(texts)} warning(s)")

print("FAILED: " + "; ".join(failed).encode("ascii", "replace").decode() if failed else "all ok")
