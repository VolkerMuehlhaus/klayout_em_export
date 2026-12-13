# Batch test (KLayout -z -nc -rx -r): the thermal export's map and .tsimcfg against gds2palace's table of keys.
# chiplet_xml_composer moves the thermal export of each die into an assembly with gds2palace's
# util_thermal_map.place_export, which has a kind for every key (KEY_KINDS: marker layer, layer name, coordinates,
# device name, ...) and refuses a key it does not know. This test fails when the export writes a key that is not in
# that table: add it there (and to gds2palace's doc/file_formats/thermal_model_files.md) first.
# Also checks the map's "source" (the layout the export was made from) and that place_export takes the export.
# Needs the PDK and the gds2palace repo (GDS2PALACE, see testpaths.py). Output: OUT.
import hashlib
import importlib.util
import json
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from testpaths import DATA_DIR, GDS2PALACE, STACKUP, TESTS_DIR, out_dir, layout_file

import pya
sys.path.insert(0, TESTS_DIR)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))   # not via salt here
from pdk_env import load_pdk
from klayout_em_export import __version__, tech
from klayout_em_export.stackup import Stackup
from klayout_em_export.thermal import export_thermal

OUT = out_dir("thermal_map_keys")
LVSDB = os.path.join(DATA_DIR, "lvs_cascode", "cascode.lvsdb")
failed = []


def check(ok, text):
    print("ok   " if ok else "FAIL ", text)
    if not ok:
        failed.append(text)


path = os.path.join(GDS2PALACE, "workflow", "gds2palace", "util_thermal_map.py")
if not os.path.isfile(path):
    raise FileNotFoundError(f"No such file: {path} (set GDS2PALACE)")
spec = importlib.util.spec_from_file_location("util_thermal_map", path)
thermal_map_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(thermal_map_module)         # plain Python, no gds2palace dependencies
KEY_KINDS = getattr(thermal_map_module, "KEY_KINDS", None)
if KEY_KINDS is None:
    print("FAIL  gds2palace has no KEY_KINDS (util_thermal_map.py before 0.16.0): set GDS2PALACE to a newer one")
    sys.exit(1)


def unknown(data, kind):
    return sorted(set(data) - set(KEY_KINDS[kind]))


def check_keys(name, thermal_map, tsimcfg):
    check(not unknown(thermal_map, "map"), f"{name}: every top-level key is in gds2palace's table "
                                           f"(not: {unknown(thermal_map, 'map')})")
    source_keys = sorted({k for s in thermal_map["sources"] for k in unknown(s, "source")})
    check(not source_keys, f"{name}: every key of a source is in the table (not: {source_keys})")
    footprint_keys = sorted({k for s in thermal_map["sources"] if "footprint" in s
                             for k in unknown(s["footprint"], "footprint")})
    check(not footprint_keys, f"{name}: every key of a footprint is in the table (not: {footprint_keys})")
    row_keys = sorted({k for r in tsimcfg["thermal"] for k in unknown(r, "tsimcfg row")})
    check(not row_keys, f"{name}: every key of a .tsimcfg row is in the table (not: {row_keys})")
    names = {k: k for k in ("HEAT_TRANSISTOR", "HEAT_RESISTOR", "Activ", "Cont", "BACKSIDEGND", "Metal1")}
    try:
        placed = thermal_map_module.place_export(thermal_map, tsimcfg, "U1", 10000, names,
                                                 thermal_map_module.Placement((100.0, 200.0), 90.0, True))
        check(len(placed.sources) == len(thermal_map["sources"]),
              f"{name}: gds2palace's place_export takes the export ({len(placed.sources)} sources)")
    except ValueError as e:
        check(False, f"{name}: gds2palace's place_export takes the export ({e})")


load_pdk()
st = Stackup(STACKUP)
gds_in = layout_file("1_St_Core_v1_forEM.gds")
ly = pya.Layout()
ly.technology_name = "sg13g2"
ly.read(gds_in)
cell = next(c for c in ly.top_cells() if c.name.startswith("Cascode"))
technology = tech.for_layout(ly)[0]

# the whole cell, with resistors, footprints, emitter windows and LVS names
gds = os.path.join(OUT, "cascode_thermal.gds")
for suffix in (".tsimcfg", "_thermalmap.json"):
    if os.path.exists(gds[:-4] + suffix):
        os.remove(gds[:-4] + suffix)
result = export_thermal(ly, cell, st, gds, technology, lvsdb=LVSDB, layout_file=gds_in)
whole = json.load(open(result["thermalmap"]))
tsimcfg = json.load(open(result["tsimcfg"]))
check(any("footprint" in s for s in whole["sources"]) and any(s["instance"] for s in whole["sources"]) and
      any(s["pcell"].startswith("r") or s["target_layer"] == "HEAT_RESISTOR" for s in whole["sources"]),
      "the export has footprints, instance names and resistors: every kind of row is checked")
check_keys("whole cell", whole, tsimcfg)

source = whole.get("source") or {}
check(source.get("layout") == os.path.abspath(gds_in).replace("\\", "/") and source.get("cell") == cell.name,
      f"source: the layout and cell exported from ({source.get('layout')}, {source.get('cell')})")
with open(gds_in, "rb") as f:
    digest = hashlib.sha256(f.read()).hexdigest()
check(source.get("size_bytes") == os.path.getsize(gds_in) and
      abs(source.get("modified", 0) - os.path.getmtime(gds_in)) < 0.01 and source.get("sha256") == digest,
      "source: the layout's size, time of change and SHA-256")
check(source.get("region_um") is None and source.get("plugin_version") == __version__,
      f"source: no region (the whole cell), the plug-in's version ({source.get('plugin_version')})")

# a region that cuts the cell, without resistors, from a layout that was never saved
box = cell.dbbox()
region = pya.DBox(box.left, box.bottom, box.center().x, box.top)
gds2 = os.path.join(OUT, "cascode_half_thermal.gds")
for suffix in (".tsimcfg", "_thermalmap.json"):
    if os.path.exists(gds2[:-4] + suffix):
        os.remove(gds2[:-4] + suffix)
result2 = export_thermal(ly, cell, st, gds2, technology, box=region, resistors=False)
half = json.load(open(result2["thermalmap"]))
check_keys("region without resistors", half, json.load(open(result2["tsimcfg"])))
check(half["source"]["layout"] is None and half["source"]["size_bytes"] is None and half["source"]["sha256"] is None and
      half["source"]["region_um"] == [round(v, 4) for v in (region.left, region.bottom, region.right, region.top)],
      f"source of an unsaved layout: no file, the region in um ({half['source']})")

if failed:
    print(f"\n{len(failed)} check(s) failed")
    sys.exit(1)
print("\nall checks passed")
