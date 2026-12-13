# Batch test (KLayout -z -nc -rx -r): device ports in layouts made from designs, where the devices themselves are
# gone: an exported EM model and an assembly of dies (chiplet_xml_composer). Cascode (tests/data/cascode.gds), its
# three resistors replaced. Needs the PDK (tests/pdk_env.py), run like test_devices.py. Environment: OUT.
#  1. Replace writes the device's pcell and parameters (DEVICE_INFO_KEY) on its ports and its REF patch.
#  2. Export for EM: the port map has the devices table and the "source" record of the layout.
#  3. The exported model, exported again: no orphan problems, and the devices table comes from the ports.
#  4. The same shapes in an assembly layout (a composer .lyp next to it): no orphans there; in a design they still
#     are orphans (a device moved after Replace).
import json
import os
import shutil
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from testpaths import STACKUP, TESTS_DIR, layout_file, out_dir

import pya

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, TESTS_DIR)
from pdk_env import load_pdk
load_pdk()
sys.path.insert(0, os.path.join(HERE, "..", "python"))
from klayout_em_export import tech
from klayout_em_export.devices import find_devices, orphaned_tags, replace, replaced_elsewhere_tags
from klayout_em_export.layernames import MARK
from klayout_em_export.pipeline import NoUndo, export_checks, export_em, region_ports
from klayout_em_export.ports import DEVICE_INFO_KEY, DEVICE_KEY, device_info
from klayout_em_export.stackup import Stackup

OUT = out_dir("assembly_devices")
failed = []


def check(ok, text):
    print(("ok    " if ok else "FAIL  ") + text)
    if not ok:
        failed.append(text)


def tagged(layout, cell):
    """[(layer, DEVICE_KEY value, info)] of the tagged shapes in cell."""
    out = []
    for li in layout.layer_indexes():
        for shape in cell.shapes(li).each():
            value = shape.property(DEVICE_KEY)
            if isinstance(value, str) and value.startswith("device:"):
                out.append((layout.get_info(li).layer, value, device_info(shape.property(DEVICE_INFO_KEY))))
    return out


st = Stackup(STACKUP)
design = os.path.join(OUT, "cascode.gds")
shutil.copyfile(layout_file("cascode.gds"), design)
ly = pya.Layout()
ly.technology_name = "sg13g2"
ly.read(design)
cell = next(c for c in ly.top_cells() if c.name.startswith("Cascode"))
technology = tech.for_layout(ly)[0]
devices = find_devices(ly, cell, st)[0]
resistors = [d for d in devices if d.is_resistor]
done = replace(NoUndo(), cell, st, resistors, include_resistors=True)
check(len(done) == 3, f"three resistors replaced: {sorted(done)}")

# 1. the device info on every tagged shape: 6 ports and 3 patches
tags = tagged(ly, cell)
check(len(tags) == 9, f"9 tagged shapes (6 port lines or more, 3 patches): {len(tags)}")
check(all(info is not None and info["pcell"] in ("rsil", "rhigh") for _, _, info in tags),
      "each carries its pcell: " + ", ".join(sorted({info["pcell"] for _, _, info in tags if info})))
check(all(len(json.dumps(info, separators=(",", ":"))) <= 126 for _, _, info in tags if info),
      "the info fits in 126 characters")
ly.write(design)

# 2. Export for EM of the whole cell
exported = os.path.join(OUT, "cascode_em.gds")
result = export_em(ly, cell, st, exported, technology, layout_file=design)
pm = json.load(open(result["portmap"]))
check(len(pm["devices"]) == 3, f"port map: 3 devices ({sorted(pm['devices'])})")
source = pm.get("source") or {}
check(source.get("cell") == cell.name and source.get("sha256") and source.get("region_um") is None,
      f"port map: source of the whole cell ({source.get('cell')}, region {source.get('region_um')})")
device_rows = [r for r in pm["ports"] if "device" in r]
check(len(device_rows) == 6, f"6 device ports in the port map ({len(device_rows)})")

# 3. the exported model, exported again (its .simcfg names it: an exported model)
ex = pya.Layout()
ex.technology_name = "sg13g2"
ex.read(exported)
ex_cell = ex.top_cell()
ex_devices = find_devices(ex, ex_cell, st)[0]
check(not ex_devices, f"no devices in the exported model ({len(ex_devices)})")
ports = region_ports(ex, ex_cell, st)
checks = export_checks(ex, ex_cell, st, ports, ex_devices, layout_file=exported)
check(not any("no longer there" in p for p in checks["problems"]), f"no orphan problems: {checks['problems']}")
check(any("no longer there" in p for p in export_checks(ex, ex_cell, st, ports, ex_devices)["problems"]),
      "without its file it would be taken for a design")
again = export_em(ex, ex_cell, st, os.path.join(OUT, "cascode_em_again.gds"), technology, layout_file=exported)
pm2 = json.load(open(again["portmap"]))
check(pm2["devices"] == pm["devices"], f"the devices table again, from the ports' info ({sorted(pm2['devices'])})")

# 4. an assembly of dies: the exported shapes, with a composer layer file next to them
assembly = os.path.join(OUT, "assembly.gds")
shutil.copyfile(exported, assembly)
with open(os.path.join(OUT, "assembly.lyp"), "wb") as f:
    f.write(b"<?xml version=\"1.0\" encoding=\"utf-8\"?>\n<!-- " + MARK + b" -->\n<layer-properties/>\n")
asm = pya.Layout()
asm.read(assembly)
asm_cell = asm.top_cell()
check(len(replaced_elsewhere_tags(asm, asm_cell, [])) == 3, "assembly: 3 devices replaced in the dies' layouts")
check(not orphaned_tags(asm, asm_cell, [], replaced_elsewhere=True), "assembly: no orphans")
asm_checks = export_checks(asm, asm_cell, st, region_ports(asm, asm_cell, st), [], layout_file=assembly)
check(not any("no longer there" in p for p in asm_checks["problems"]), f"assembly export: {asm_checks['problems']}")
check(len(orphaned_tags(asm, asm_cell, [])) == 3, "a design with the same shapes: 3 orphans")

print("FAILED: " + "; ".join(failed) if failed else "all ok")
