# Batch test (KLayout -z -nc -rx -r): KLayout gives the variants of a PDK cell new names when it opens a file: without
# the first variant nmos, nmos$1 becomes nmos. The device is the same: it stays replaced, and a new thermal export
# keeps its power. Needs the PDK (tests/pdk_env.py). Environment: OUT.
import json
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
from klayout_em_export import tech
from klayout_em_export.devices import find_devices, mark_replaced, orphaned_tags, replace, unreplace
from klayout_em_export.pipeline import NoUndo   # a standalone layout in batch mode has no undo manager
from klayout_em_export.stackup import Stackup
from klayout_em_export.thermal import export_thermal

OUT = out_dir("renamed_cells")
failed = []


def check(ok, text):
    print(("ok    " if ok else "FAIL  ") + text)
    if not ok:
        failed.append(text)


def look():
    devices = mark_replaced(ly, cell, find_devices(ly, cell, st)[0])
    return {d.id: d for d in devices}, sorted(orphaned_tags(ly, cell, devices))


st = Stackup(STACKUP)
ly = pya.Layout()
ly.technology_name = "sg13g2"
ly.read(layout_file("t1_test.gds"))
cell = ly.cell("TOP")

# the nmos$1 stays, the three nmos go, with all device ports made after that
for inst in list(cell.each_inst()):
    if inst.cell.name == "nmos":
        inst.delete()
devices = find_devices(ly, cell, st)[0]
B = next(d.id for d in devices if d.id.startswith("nmos$1@"))
replace(NoUndo(), cell, st, devices)
before, orphans = look()
check(before[B].replaced and not orphans, f"{B} replaced")
gds = os.path.join(OUT, "t1_thermal.gds")
technology = tech.for_layout(ly)[0]
base = os.path.splitext(gds)[0]
for name in (gds, base + ".tsimcfg", base + "_thermalmap.json"):
    if os.path.exists(name):
        os.remove(name)


def rows():
    with open(base + "_thermalmap.json", encoding="utf-8") as f:
        sources = json.load(f)["sources"]
    with open(base + ".tsimcfg", encoding="utf-8") as f:
        cfg = json.load(f)
    powers = {t["source_layernum"]: t.get("power") for t in cfg["thermal"] if t["type"] == "source"}
    return {(r["pcell"], round(r["bbox_um"][0])): powers[r["layer"]] for r in sources}, cfg


export_thermal(ly, cell, st, gds, technology)
wanted, cfg = rows()
wanted = {k: 0.001 * (n + 1) for n, k in enumerate(sorted(wanted))}       # as set in setupThermal
with open(base + "_thermalmap.json", encoding="utf-8") as f:
    layers = {r["layer"]: (r["pcell"], round(r["bbox_um"][0])) for r in json.load(f)["sources"]}
for t in cfg["thermal"]:
    if t["type"] == "source":
        t["power"] = wanted[layers[t["source_layernum"]]]
with open(base + ".tsimcfg", "w", encoding="utf-8") as f:
    json.dump(cfg, f)

# what KLayout does when it opens the saved file
ly.rename_cell(before[B].cell_index, "nmos")
after, orphans = look()
check(not orphans, f"no orphaned ports after the cell got another name: {orphans}")
check(len(after) == 3 and all(d.replaced for d in after.values()), f"still replaced: {sorted(after)}")
check(after.get(B) is not None and after[B].ports == before[B].ports, "with the same ports")
export_thermal(ly, cell, st, gds, technology)
check(rows()[0] == wanted, f"a new thermal export keeps the powers: {rows()[0]} (set: {wanted})")

# not replaced: found by its position in the thermal export only
unreplace(NoUndo(), cell)
devices, orphans = look()
check(not orphans and not any(d.replaced for d in devices.values()), "Undo Replace removes all ports")
export_thermal(ly, cell, st, gds, technology)
check(rows()[0] == wanted, f"the powers stay without device ports, too: {rows()[0]}")

# another device in the same place is no renamed one: its ports have to be made again
replace(NoUndo(), cell, st, list(devices.values()))
old = next(i for i in cell.each_inst() if i.cell.name == "nmos")
trans = old.trans
params = old.pcell_parameters_by_name()
params.update(w="3u")
other = ly.create_cell("nmos", "SG13_dev", params)
old.delete()
cell.insert(pya.CellInstArray(other.cell_index(), trans))
devices, orphans = look()
check(len(orphans) == 1 and orphans[0].startswith("nmos@"), f"another width in the same place: ports reported {orphans}")

print("FAILED: " + "; ".join(failed) if failed else "all ok")
