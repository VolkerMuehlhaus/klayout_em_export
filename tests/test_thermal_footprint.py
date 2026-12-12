# Batch test (KLayout -z -nc -rx -r): footprints for coarse thermal models in the thermal export (thermal.py,
# tech/ihp_sg13.py footprint_area). Each npn gets the TRANS rectangle the PDK draws around it as its footprint in the
# thermal map; without TRANS, its heat area's bounding box grown to 5 um. The exported GDS and .tsimcfg don't change.
# The map of an npn13G2 Nx = 4 must equal tests/data/thermalmap_footprints.json, which gds2palace has as the same file
# (its tests/data; gds2palace's tests/test_sibling_copies.py keeps them equal). Needs the PDK, run like
# test_devices.py. Output: OUT (default: a temp folder, see testpaths.py).
import json
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from testpaths import DATA_DIR, STACKUP, TESTS_DIR, out_dir

import pya
sys.path.insert(0, TESTS_DIR)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))   # not via salt here
from pdk_env import load_pdk
from klayout_em_export import tech
from klayout_em_export.stackup import Stackup
from klayout_em_export.thermal import export_thermal

OUT = out_dir("thermal_footprint")
failed = []


def check(ok, text):
    print("ok   " if ok else "FAIL ", text)
    if not ok:
        failed.append(text)


def layout_of(name, places):
    """A layout with cell name and SG13_dev pcells: places = [(pcell, params, x, y)] in um."""
    ly = pya.Layout()
    ly.dbu = 0.001
    ly.technology_name = "sg13g2"
    top = ly.create_cell(name)
    for pcell, params, x, y in places:
        ci = ly.add_pcell_variant(lib, lib.layout().pcell_declaration(pcell).id(), params)
        top.insert(pya.DCellInstArray(ci, pya.DTrans(x, y)))
    return ly, top


def export(ly, top, name, box=None):
    gds = os.path.join(OUT, name + ".gds")
    for suffix in (".tsimcfg", "_thermalmap.json"):
        if os.path.exists(gds[:-4] + suffix):
            os.remove(gds[:-4] + suffix)
    technology = tech.for_layout(ly)[0]
    result = export_thermal(ly, top, st, gds, technology, box=box)
    with open(result["thermalmap"]) as f:
        return result, json.load(f)


def files_without_map(result):
    """The exported GDS's shapes per layer and the .tsimcfg, for comparing two exports."""
    ly = pya.Layout()
    ly.read(result["gds"])
    top = ly.top_cell()
    shapes = {(ly.get_info(li).layer, ly.get_info(li).datatype): pya.Region(top.begin_shapes_rec(li)).area()
              for li in ly.layer_indexes()}
    with open(result["tsimcfg"]) as f:
        cfg = json.load(f)
    return shapes, cfg["thermal"]


load_pdk()
lib = pya.Library.library_by_name("SG13_dev", "sg13g2")
st = Stackup(STACKUP)
technology = tech.load("ihp_sg13")

# 1. npn13G2 Nx = 4: the TRANS rectangle, as in the study (testcase_tools.trans_footprints) and gds2palace's fixture
ly, top = layout_of("npn13G2_Nx4", [("npn13G2", {"Nx": 4}, 0.0, 0.0)])
result, thermal_map = export(ly, top, "thermal_npn13G2_Nx4")
row = thermal_map["sources"][0]
print("footprint:", row.get("footprint"))
check(row.get("footprint") == {"rect_um": [-2.45, -2.43, 8.0, 2.88], "target_layer": "Activ", "from": "shape"},
      "npn13G2 Nx = 4: footprint = its TRANS rectangle on Activ")
with open(os.path.join(DATA_DIR, "thermalmap_footprints.json")) as f:
    fixture = json.load(f)
# "source" (the layout exported from, the plug-in version) differs per run and version: checked in
# test_thermal_map_keys.py, not part of the fixture
check("source" in thermal_map, "the map says which layout it was exported from")
thermal_map = {key: value for key, value in thermal_map.items() if key != "source"}
check(thermal_map == fixture, "the map equals tests/data/thermalmap_footprints.json (gds2palace's fixture)")
if thermal_map != fixture:
    for key in sorted(set(thermal_map) | set(fixture)):
        if thermal_map.get(key) != fixture.get(key):
            print("  differs:", key, thermal_map.get(key), "vs", fixture.get(key))
check(result["footprints"] == {"with": ["npn13G2@0,0"], "without": [], "from_bbox": [], "cut": [], "touching": []},
      f"the result lists the footprint: {result['footprints']}")

# 2. the GDS and the .tsimcfg are the same as without footprints (the technology without footprint_area)
saved = technology.footprint_area
del technology.footprint_area
try:
    plain, plain_map = export(ly, top, "thermal_npn13G2_Nx4_plain")
finally:
    technology.footprint_area = saved
check(files_without_map(plain) == files_without_map(result), "GDS shapes and .tsimcfg rows don't change")
check("footprint" not in plain_map["sources"][0] and plain["footprints"]["with"] == [],
      "without footprint_area: no footprint in the map")

# 3. every npn type has one, from its TRANS; a resistor has none
ly3, top3 = layout_of("mixed", [("npn13G2L", {"Nx": 2, "le": "2.0u"}, 0.0, 0.0),
                                ("npn13G2V", {"Nx": 1, "le": "3.0u"}, 40.0, 0.0),
                                ("rppd", {}, 80.0, 0.0)])
result3, map3 = export(ly3, top3, "thermal_mixed")
by_pcell = {r["pcell"]: r for r in map3["sources"]}
check(all(by_pcell[p].get("footprint", {}).get("from") == "shape" for p in ("npn13G2L", "npn13G2V")),
      "npn13G2L and npn13G2V: footprint from TRANS")
check("footprint" not in by_pcell["rppd"] and result3["footprints"]["without"] == [by_pcell["rppd"]["device"]],
      "rppd: no footprint (no coarse model for resistors)")
for p in ("npn13G2L", "npn13G2V"):
    x1, y1, x2, y2 = by_pcell[p]["footprint"]["rect_um"]
    b = by_pcell[p]["bbox_um"]
    check(b[0] <= x1 < x2 <= b[2] and b[1] <= y1 < y2 <= b[3], f"{p}: footprint {x2 - x1:.2f} x {y2 - y1:.2f} um "
          "inside the device's bounding box")

# 4. without TRANS (an older PDK, a static cell): the heat area's bounding box, grown to 5 um about its centre
fb_layout, _ = layout_of("fallback", [])
ci = fb_layout.add_pcell_variant(lib, lib.layout().pcell_declaration("npn13G2").id(), {"Nx": 4})
li = fb_layout.find_layer(*technology.TRANS_LAYER)
if li is not None:
    fb_layout.cell(ci).shapes(li).clear()
device = type("Device", (), {"pcell": "npn13G2", "cell_index": ci, "trans": pya.Trans(),
                             "bbox": fb_layout.cell(ci).bbox()})
heat, _how = technology.heat_area(fb_layout, device)
box, how = technology.footprint_area(fb_layout, device, heat)
hb = heat.bbox()
print("fallback:", box, how, "heat bbox", hb)
check(how == "bbox" and box.height() == 5000 and box.width() == max(hb.width(), 5000) and
      box.center() == hb.center(), "no TRANS: the heat area's bounding box grown to at least 5 um, same centre")

# 5. the region cuts the footprint but not the heat shapes: marked, so that gds2palace keeps the device detailed
result5, map5 = export(ly, top, "thermal_cut", box=pya.DBox(-1.0, -5.0, 10.0, 5.0))
fp5 = map5["sources"][0].get("footprint", {})
check(fp5.get("cut_by_region") is True and map5["sources"][0]["cut_by_region"] is False and
      result5["footprints"]["cut"] == ["npn13G2@0,0"], "footprint cut by the region, heat shapes not: marked")

# 6. two npn13G2 Nx = 1 whose TRANS rectangles touch: reported
ly6, top6 = layout_of("touching", [("npn13G2", {"Nx": 1}, 0.0, 0.0), ("npn13G2", {"Nx": 1}, 4.9, 0.0),
                                   ("npn13G2", {"Nx": 1}, 30.0, 0.0)])
result6, _ = export(ly6, top6, "thermal_touching")
print("touching:", result6["footprints"]["touching"])
check(len(result6["footprints"]["touching"]) == 1 and len(result6["footprints"]["with"]) == 3,
      "two touching footprints reported, the third apart")

# 7. the generic technology: no footprints
generic = tech.load("generic")
check(not hasattr(generic, "footprint_area"), "generic technology: no footprint_area, exports as before")
print("all passed" if not failed else f"FAILED: {'; '.join(failed)}")
