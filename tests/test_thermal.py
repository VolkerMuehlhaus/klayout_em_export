# Batch test (KLayout -z -nc -rx -r): thermal export (thermal.py) of the user's cascode 1_St_Core_v1_forEM.gds.
# Each device becomes one heat source on a marker layer of its own, from the PDK's HeatTrans/HeatRes shapes, in the
# z range of the stackup's heat target layer for its kind (Activ in a stackup without them); the devices stay as drawn; EM ports and REF patches are left out; an export again keeps the
# powers, the instance names and the boundaries set in setupThermal. Needs the PDK, run like test_devices.py.
# Output: OUT (default: a temp folder, see testpaths.py).
import json
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from testpaths import DATA_DIR, STACKUP, TESTS_DIR, out_dir, layout_file

import pya
sys.path.insert(0, TESTS_DIR)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))   # not via salt here
from pdk_env import load_pdk
from klayout_em_export import tech
from klayout_em_export.stackup import Stackup
from klayout_em_export.thermal import export_thermal, heat_sources, heat_target, marker_layers

OUT = out_dir("thermal")
failed = []


def check(ok, text):
    print("ok   " if ok else "FAIL ", text)
    if not ok:
        failed.append(text)


read_back = []      # the layouts read: a Region from a shape iterator needs its layout alive


def shapes(path):
    """{(layer, datatype): Region} of the exported GDS."""
    ly = pya.Layout()
    ly.read(path)
    read_back.append(ly)
    top = ly.top_cell()
    return {(ly.get_info(li).layer, ly.get_info(li).datatype): pya.Region(top.begin_shapes_rec(li))
            for li in ly.layer_indexes()}, ly.dbu


load_pdk()
st = Stackup(STACKUP)
ly = pya.Layout()
ly.technology_name = "sg13g2"
ly.read(layout_file("1_St_Core_v1_forEM.gds"))
cell = next(c for c in ly.top_cells() if c.name.startswith("Cascode"))
technology = tech.for_layout(ly)[0]
check(heat_target(st, technology) == "Activ", "heat sources in Activ, which has a thickness in the stackup")
# the heat target layers of the stackup (gds2palace 0.10.0): one per device kind; an older stackup has none
HEAT_LAYER_NAMES = ("HEAT_TRANSISTOR", "HEAT_RESISTOR")
has_targets = all(st.layer(name) is not None for name in HEAT_LAYER_NAMES)
print("stackup with heat target layers:", has_targets)


def expected_target(pcell, with_targets):
    if not with_targets:
        return "Activ"
    return "HEAT_RESISTOR" if pcell in technology.RESISTOR_PCELLS else "HEAT_TRANSISTOR"


# the PDK's heat shapes in the layout: what the export must reproduce, device by device
pdk_heat = pya.Region()
for layer, datatype in technology.HEAT_LAYERS:
    li = ly.find_layer(layer, datatype)
    if li is not None:
        pdk_heat += pya.Region(cell.begin_shapes_rec(li))
print("PDK heat shapes in the cell:", pdk_heat.count(), "area", pdk_heat.area() * ly.dbu ** 2, "um2")

used = {l.layer for l in st.layers} | set(st.gds_layers())
many = marker_layers(st, 120)
check(not set(many) & used and many[0] == 201 and len(many) == 120 and max(many) > 299,
      f"marker layers continue past 299 and skip the stackup's own ({sorted(used & set(range(201, 330)))})")

gds = os.path.join(OUT, "cascode_thermal.gds")
for suffix in (".tsimcfg", "_thermalmap.json"):
    if os.path.exists(gds[:-4] + suffix):
        os.remove(gds[:-4] + suffix)
result = export_thermal(ly, cell, st, gds, technology)
print(result["report"])
thermal_map = json.load(open(result["thermalmap"]))
rows = thermal_map["sources"]
print("sources:", [(r["layer"], r["device"], r["area_um2"], r["polygons"]) for r in rows])
check(result["sources"] == len(rows) == 5, f"one heat source per device: {len(rows)}")
check(not result["bounding_box"] and all(r["heat_area_from"] == "shapes" for r in rows),
      "every heat area from the PDK's shapes")
check(abs(sum(r["area_um2"] for r in rows) - pdk_heat.area() * ly.dbu ** 2) < 1e-6,
      "the heat areas add up to the PDK's heat shapes")
check(thermal_map["outline_layer"] == 201 and [r["layer"] for r in rows] == list(range(202, 207)),
      "region outline on 201, sources on 202..206")

out, dbu = shapes(gds)
check(all((r["layer"], 0) in out and abs(out[(r["layer"], 0)].area() * dbu ** 2 - r["area_um2"]) < 1e-6
          for r in rows), "the GDS has each heat area on its layer")
check(json.load(open(result["tsimcfg"]))["saved_values"]["purpose"] == [0, 20] and (1, 20) in out and
      (1, 20) not in result["left_out"],
      "Activ.mask (1/20, the silicon around the npn emitters) is kept, and the .tsimcfg reads datatypes 0 and 20")
ref = st.layer("REF_FOR_TRANSISTOR").layer
check((ref, 0) not in out, "no REF_FOR_TRANSISTOR patches (left from the EM replacement)")
em_ports = {key for key in out if 201 <= key[0] <= 299} - {(r["layer"], 0) for r in rows} - {(201, 0)}
check(not em_ports, f"no EM port shapes ({sorted(em_ports)})")
cont = st.layer("Cont").layer
devices_box = pya.Region()
for r in rows:
    devices_box += pya.Region(pya.DBox(*r["bbox_um"]).to_itype(dbu))
check(not (out[(cont, 0)] & devices_box).is_empty(), "the devices' contacts are kept (heat paths)")

# a resistor's polysilicon outside its heated body (the heads under the contacts) is drawn unheated on HEAT_RESISTOR,
# without the contacts' footprints, so it joins the body to its contacts; other devices get none
res_rows = [r for r in rows if r["pcell"] in technology.RESISTOR_PCELLS]
heat_res = st.layer("HEAT_RESISTOR")
drawn = out.get((heat_res.layer, 0), pya.Region()) if heat_res is not None else pya.Region()
if has_targets:
    check(res_rows and all(r["unheated_poly_um2"] > 0 for r in res_rows)
          and all(r["unheated_poly_um2"] == 0 for r in rows if r not in res_rows),
          f"unheated poly for the {len(res_rows)} resistor(s) only: {[r['unheated_poly_um2'] for r in rows]}")
    check(abs(drawn.area() * dbu ** 2 - sum(r["unheated_poly_um2"] for r in res_rows)) < 1e-6,
          "HEAT_RESISTOR in the GDS holds exactly that poly")
    check((drawn & out[(cont, 0)]).is_empty(), "no poly under the contacts (Cont passes through, at the hole walls)")
    res_heat = pya.Region()
    for r in res_rows:
        res_heat += out[(r["layer"], 0)]
    check((drawn & res_heat).is_empty() and not (drawn.sized(1) & res_heat).is_empty(),
          "the poly does not overlap the heated bodies but touches them")
    check(not (drawn.sized(1) & out[(cont, 0)]).is_empty(), "the poly reaches the contacts (at the hole walls)")
else:
    check(drawn.is_empty(), "no heat target layers in the stackup: no unheated poly")

# an npn13G2's emitter is connected to Metal1 directly over its emitter windows (IHP's LVS deck, no Cont): they are
# drawn on Cont, next to the layout's own contacts; other devices get none
npn_rows = [r for r in rows if r["pcell"] == "npn13G2"]
drawn_cont = pya.Region(cell.begin_shapes_rec(ly.layer(*technology.CONT_LAYER))).merged()
emitters = out[(cont, 0)] - drawn_cont
check(st.layer("EMITTER_CONTACT") is None, "the stackup has no separate emitter contact layer")
check(npn_rows and all(r["emitter_contact_um2"] > 0 and r["emitter_contact_layer"] == "Cont" for r in npn_rows)
      and all(r["emitter_contact_um2"] == 0 and r["emitter_contact_layer"] is None for r in rows if r not in npn_rows),
      f"emitter contacts for the {len(npn_rows)} npn13G2 only, on Cont: {[r['emitter_contact_um2'] for r in rows]}")
check(abs(emitters.area() * dbu ** 2 - sum(r["emitter_contact_um2"] for r in npn_rows)) < 1e-6
      and emitters.count() == 8 * len(npn_rows),
      f"Cont holds the emitter windows next to the drawn contacts, 8 per npn13G2 (Nx = 8): {emitters.count()}")
check(((drawn_cont & out[(201, 0)]) - out[(cont, 0)]).is_empty(), "the drawn contacts are all still there")
npn_heat = pya.Region()
for r in npn_rows:
    npn_heat += out[(r["layer"], 0)]
check((emitters - npn_heat).is_empty() and (emitters - out[(8, 0)]).is_empty(),
      "each emitter window lies in its heat source and under Metal1")

cfg = json.load(open(result["tsimcfg"]))
sources = [t for t in cfg["thermal"] if t["type"] == "source"]
check(cfg["application"] == "setupThermal" and len(sources) == 5 and
      all(t["power"] == 0.0 for t in sources), ".tsimcfg: 5 sources, power 0 W")
by_layer = {t["source_layernum"]: t["target_layername"] for t in sources}
check(all(by_layer[r["layer"]] == r["target_layer"] == expected_target(r["pcell"], has_targets) for r in rows),
      f"each heat source in the target layer of its device kind: {sorted(set(by_layer.values()))}")
if has_targets:
    check((st.layer("HEAT_TRANSISTOR").layer, 0) not in out,
          "nothing is drawn on HEAT_TRANSISTOR (HEAT_RESISTOR: only the resistors' unheated poly, checked above)")
    # a stackup without the heat target layers (gds2palace before 0.10.0): every heat source in Activ, as before
    old_xml = os.path.join(OUT, "stackup_without_heat_targets.xml")
    with open(STACKUP, encoding="utf-8") as f:
        lines = [line for line in f if not any(f'Name="{name}"' in line for name in HEAT_LAYER_NAMES)]
    with open(old_xml, "w", encoding="utf-8") as f:
        f.writelines(lines)
    old_st = Stackup(old_xml)
    check({s.target for s in heat_sources(ly, cell, old_st, technology)} == {"Activ"},
          "a stackup without the heat target layers: every heat source in Activ")
check([t for t in cfg["thermal"] if t["type"] != "source"] ==
      [{"source_layernum": thermal_map["outline_layer"], "target_layername": "", "type": "constanttemp", "temp": 300.0}],
      ".tsimcfg: one placeholder boundary, on the region outline, without a target layer")

# a stackup without Activ (an interposer's): the layer for the devices' heat sources is only needed with devices.
# A region without devices exports (the user's own marker source stays); one with devices is refused.
interposer_xml = os.path.join(OUT, "interposer_without_activ.xml")
with open(interposer_xml, "w", encoding="utf-8") as f:
    f.write("""<?xml version="1.0" encoding="UTF-8"?>
<Stackup schemaVersion="2.0">
  <Materials>
    <Material Name="TopMetal2" Type="Conductor" Conductivity="3e7" ThermalConductivity="237"/>
    <Material Name="TFR" Type="Conductor" Conductivity="5e5" ThermalConductivity="100"/>
    <Material Name="SiO2" Type="Dielectric" Permittivity="4.1" ThermalConductivity="1"/>
    <Material Name="Si" Type="Semiconductor" Permittivity="11.9" Conductivity="0.025" ThermalConductivity="148"/>
  </Materials>
  <ELayers LengthUnit="um">
    <Dielectrics>
      <Dielectric Name="SiO2" Material="SiO2" Thickness="12"/>
      <Dielectric Name="Substrate" Material="Si" Thickness="250"/>
    </Dielectrics>
    <Layers>
      <Substrate Offset="250.0"/>
      <Layer Name="TFR" Type="conductor" Zmin="1.19" Zmax="1.27" Material="TFR" Layer="146"/>
      <Layer Name="TopMetal2" Type="conductor" Zmin="7.77" Zmax="10.77" Material="TopMetal2" Layer="134"/>
    </Layers>
  </ELayers>
</Stackup>
""")
interposer = Stackup(interposer_xml)
try:
    heat_target(interposer, technology)
    check(False, "the interposer stackup has no layer for the devices' heat sources")
except ValueError:
    pass
ip_ly = pya.Layout()
ip_ly.technology_name = "sg13g2"
ip_ly.dbu = 0.001
ip_cell = ip_ly.create_cell("Interposer")
ip_cell.shapes(ip_ly.layer(134, 0)).insert(pya.DBox(-100, -100, 100, 100).to_itype(ip_ly.dbu))
ip_cell.shapes(ip_ly.layer(146, 0)).insert(pya.DBox(-50, -10, 50, 10).to_itype(ip_ly.dbu))
ip_cell.shapes(ip_ly.layer(203, 0)).insert(pya.DBox(-50, -10, 50, 10).to_itype(ip_ly.dbu))  # user's marker
ip_gds = os.path.join(OUT, "interposer_thermal.gds")
for suffix in (".tsimcfg", "_thermalmap.json"):
    if os.path.exists(ip_gds[:-4] + suffix):
        os.remove(ip_gds[:-4] + suffix)
try:
    ip = export_thermal(ip_ly, ip_cell, interposer, ip_gds, tech.for_layout(ip_ly)[0])
    ip_map = json.load(open(ip["thermalmap"]))
    ip_out, _ = shapes(ip_gds)
    check(ip["sources"] == 0 and ip_map["target_layer"] is None and 203 in ip["markers"] and
          (146, 0) in ip_out and (203, 0) in ip_out,
          "a stackup without Activ, a region without devices: exported, TFR and the user's marker kept")
except ValueError as e:
    check(False, f"a stackup without Activ, a region without devices: export refused ({e})")
# an older stackup without the heat target layers: the resistors heat Activ, and their poly is left out
old_xml = os.path.join(OUT, "stackup_without_heat_targets.xml")
with open(STACKUP, encoding="utf-8") as f:
    lines = [line for line in f if not any(f'<Layer Name="{name}"' in line for name in HEAT_LAYER_NAMES)]
with open(old_xml, "w", encoding="utf-8") as f:
    f.writelines(lines)
old_gds = os.path.join(OUT, "old_stackup_thermal.gds")
old_result = export_thermal(ly, cell, Stackup(old_xml), old_gds, technology)
old_rows = json.load(open(old_result["thermalmap"]))["sources"]
old_out, _ = shapes(old_gds)
check(all(r["unheated_poly_um2"] == 0 and r["target_layer"] == "Activ" for r in old_rows)
      and not any(key[0] == st.layer("HEAT_RESISTOR").layer for key in old_out),
      "an older stackup without heat target layers: no unheated poly drawn (resistors heat Activ)")
# a stackup with EMITTER_CONTACT (gds2palace 0.13.2 and 0.13.3, a copy of Cont on GDS 322): the emitter windows go
# there, as before, and Cont holds the drawn contacts only
em_xml = os.path.join(OUT, "stackup_with_emitter_contact.xml")
with open(STACKUP, encoding="utf-8") as f:
    text = f.read()
check(text.count('<Layer Name="HEAT_TRANSISTOR"') == 1, "the stackup has HEAT_TRANSISTOR once (to add a row before it)")
with open(em_xml, "w", encoding="utf-8") as f:
    f.write(text.replace('<Layer Name="HEAT_TRANSISTOR"',
                         '<Layer Name="EMITTER_CONTACT" Type="via" Reference="Activ" ReferenceEdge="Top" '
                         'Material="Cont" Layer="322" Zmin="0.0000" Zmax="0.6400" />\n      <Layer Name="HEAT_TRANSISTOR"'))
em_gds = os.path.join(OUT, "emitter_contact_thermal.gds")
em_rows = json.load(open(export_thermal(ly, cell, Stackup(em_xml), em_gds, technology)["thermalmap"]))["sources"]
em_out, _ = shapes(em_gds)
check(all(r["emitter_contact_layer"] == "EMITTER_CONTACT" for r in em_rows if r["pcell"] == "npn13G2")
      and (em_out[(322, 0)] ^ emitters).is_empty() and (em_out[(cont, 0)] ^ (out[(cont, 0)] - emitters)).is_empty(),
      "a stackup with EMITTER_CONTACT: the emitter windows on that layer, Cont as drawn")

no_activ_xml = os.path.join(OUT, "stackup_without_activ.xml")
with open(STACKUP, encoding="utf-8") as f:
    lines = [line for line in f if not any(f'<Layer Name="{name}"' in line
                                           for name in ("Activ",) + HEAT_LAYER_NAMES)]
with open(no_activ_xml, "w", encoding="utf-8") as f:
    f.writelines(lines)
try:
    export_thermal(ly, cell, Stackup(no_activ_xml), os.path.join(OUT, "no_activ_thermal.gds"), technology)
    check(False, "a stackup without Activ, a region with devices: export refused")
except ValueError as e:
    check("5 device(s)" in str(e), f"a stackup without Activ, a region with devices: export refused ({e})")

# setupThermal: the boundary's target, powers and a setting; the map: an instance name; export again
for t in cfg["thermal"]:
    if t["type"] == "source":
        t["power"] = 0.001 * (t["source_layernum"] - 200)
cfg["thermal"][-1]["target_layername"] = "BACKSIDEGND"
cfg["saved_values"]["my_setting"] = 42
json.dump(cfg, open(result["tsimcfg"], "w"))
thermal_map["sources"][0]["instance"] = "XQ1"
json.dump(thermal_map, open(result["thermalmap"], "w"))
again = export_thermal(ly, cell, st, gds, technology)
cfg2 = json.load(open(again["tsimcfg"]))
map2 = json.load(open(again["thermalmap"]))
check(again["kept_settings"] and cfg2["saved_values"].get("my_setting") == 42, "export again: settings kept")
check([t["power"] for t in cfg2["thermal"] if t["type"] == "source"] == [0.002, 0.003, 0.004, 0.005, 0.006],
      "export again: powers kept per device")
check([t for t in cfg2["thermal"] if t["type"] == "constanttemp"] == [cfg["thermal"][-1]], "export again: boundary kept")
check(map2["sources"][0]["instance"] == "XQ1", "export again: instance name kept")

# other .tsimcfg files that read the same exported layout: the sources follow their devices, each with its own powers
var_gds = os.path.join(OUT, "variants", "core_th.gds")
os.makedirs(os.path.dirname(var_gds), exist_ok=True)
for name in os.listdir(os.path.dirname(var_gds)):
    os.remove(os.path.join(os.path.dirname(var_gds), name))


def var_file(name, data=None):
    path = os.path.join(os.path.dirname(var_gds), name)
    if data is None:
        return json.load(open(path))
    with open(path, "w") as f:
        json.dump(data, f)


base = export_thermal(ly, cell, st, var_gds, technology)
check(base["variants"] == {"updated": [], "left": []}, "first export: no other .tsimcfg files")
cfg = var_file("core_th.tsimcfg")
cfg["saved_values"]["GdsFile"] = "core_th.gds"
for t in cfg["thermal"]:
    if t["type"] == "source":
        t["power"] = 0.01 * (t["source_layernum"] - 200)
    else:
        t.update(target_layername="BACKSIDEGND", temp=350.0)
cfg["saved_values"]["my_setting"] = 43
cfg["thermal"].reverse()
var_file("hot.tsimcfg", cfg)
var_file("two_sources.tsimcfg", {**cfg, "thermal": cfg["thermal"][:3]})
var_file("em.simcfg", {**cfg, "application": "setupEM"})
check(export_thermal(ly, cell, st, var_gds, technology)["variants"] == {"updated": [], "left": []} and
      var_file("hot.tsimcfg") == cfg, "the same devices again: the other files are as they were")
var_map = var_file("core_th_thermalmap.json")["sources"]
var_powers = {r["device"]: round(0.01 * (r["layer"] - 200), 6) for r in var_map}
# without the resistors, the transistors move to the first layers
fewer = export_thermal(ly, cell, st, var_gds, technology, resistors=False)
print("      ", fewer["variants"])
check(fewer["variants"] == {"updated": ["hot.tsimcfg"], "left": ["two_sources.tsimcfg"]}, "one follows, one is named")
new_map, hot = var_file("core_th_thermalmap.json")["sources"], var_file("hot.tsimcfg")
check(0 < len(new_map) < len(var_map) and [r["layer"] for r in new_map] != [r["layer"] for r in var_map if
      r["device"] in {n["device"] for n in new_map}], "the remaining devices are on other layers")
check({(t["source_layernum"], t["target_layername"], round(t["power"], 6)) for t in hot["thermal"] if t["type"] == "source"}
      == {(r["layer"], r["target_layer"], var_powers[r["device"]]) for r in new_map}, "each device keeps its power")
check([t for t in hot["thermal"] if t["type"] == "constanttemp"] == [t for t in cfg["thermal"] if
      t["type"] == "constanttemp"] and hot["saved_values"]["my_setting"] == 43 and
      hot["saved_values"]["GdsFile"] == "core_th.gds", "fixed temperature and settings stay")
check(len(var_file("two_sources.tsimcfg")["thermal"]) == 3 and len(var_file("em.simcfg")["thermal"]) == len(cfg["thermal"]),
      "the others are as they were")
check(export_thermal(ly, cell, st, var_gds, technology)["variants"]["updated"] == ["hot.tsimcfg"] and
      sorted(t["power"] > 0 for t in var_file("hot.tsimcfg")["thermal"] if t["type"] == "source") ==
      [False] * (len(var_map) - len(new_map)) + [True] * len(new_map), "devices that come back get 0 W")

# schematic names from LVS: IHP's deck on this cell against a schematic written for the test (Q1, Q2, R1..R3; a
# substrate tap inside Q2's box, a MIM capacitor), flat and with Q1, Q2 in a subcircuit instance Xcore
lvs_dir = os.path.join(DATA_DIR, "lvs_cascode")
for lvsdb, names in (("cascode.lvsdb", ["R1", "R2", "R3", "Q1", "Q2"]),
                     ("cascode_hier.lvsdb", ["R1", "R2", "R3", "XCORE.Q1", "XCORE.Q2"])):
    named = export_thermal(ly, cell, st, gds, technology, lvsdb=os.path.join(lvs_dir, lvsdb))
    map3 = json.load(open(named["thermalmap"]))
    check([r["instance"] for r in map3["sources"]] == names and named["lvs"]["named"] == 5 and
          not named["lvs"]["unnamed"] and not named["lvs"]["conflicts"] and not named["lvs"]["notes"],
          f"{lvsdb}: instance names {[r['instance'] for r in map3['sources']]}, {named['lvs']}")
    check(map3["lvsdb"].endswith(lvsdb), f"{lvsdb}: the map records the LVS database")
print("lvs_name:", [r["lvs_name"] for r in map3["sources"]])
cfg3 = json.load(open(named["tsimcfg"]))
check([t["power"] for t in cfg3["thermal"] if t["type"] == "source"] == [0.002, 0.003, 0.004, 0.005, 0.006],
      "export with LVS names: powers kept")
again = export_thermal(ly, cell, st, gds, technology)
check([r["instance"] for r in json.load(open(again["thermalmap"]))["sources"]] == names,
      "export again without the LVS database: its names kept")
try:
    export_thermal(ly, cell, st, gds, technology, lvsdb=os.path.join(lvs_dir, "cascode_extracted.cir"))
    check(False, "an unreadable LVS database is refused")
except ValueError as e:
    check(True, f"an unreadable LVS database is refused: {e}")

# the user's own thermal markers stay: a heat source on 410 and a boundary on 420 from the layout's setupThermal file,
# an unmarked shape on 203 (EM port range, no port settings); an EM port with settings on 204 is left out
from klayout_em_export.ports import PROP_KEY, PortSettings
from klayout_em_export.thermal import user_markers
marker_boxes = {410: pya.DBox(-40, -10, -35, -5), 420: pya.DBox(-60, -40, 40, 30), 203: pya.DBox(-45, -10, -42, -7),
                204: pya.DBox(-20, 15, -18, 17)}
for layer, b in marker_boxes.items():
    s = cell.shapes(ly.layer(layer, 0)).insert(b.to_itype(dbu))
    if layer == 204:
        s.set_property(PROP_KEY, PortSettings("Z", "Metal1", "Metal2").encode())
metal1_35 = pya.DBox(-30, -10, -25, -5)          # Metal1 with datatype 35: kept only with purpose [0, 35]
cell.shapes(ly.layer(st.layer("Metal1").layer, 35)).insert(metal1_35.to_itype(dbu))
layout_file = os.path.join(OUT, "markers_layout.gds")
ly.write(layout_file)
own_rows = [{"source_layernum": 410, "target_layername": "Activ", "type": "source", "power": 0.3},
            {"source_layernum": 420, "target_layername": "BACKSIDEGND", "type": "constanttemp", "temp": 300.0},
            {"source_layernum": 999, "target_layername": "Activ", "type": "source", "power": 1.0}]   # not drawn
json.dump({"application": "setupThermal", "data_format": "1.0", "thermal": own_rows,
           "saved_values": {"GdsFile": layout_file, "sim_path": "/elsewhere", "model_basename": "own",
                            "purpose": [0, 35]}},
          open(os.path.join(OUT, "markers_layout.tsimcfg"), "w"))
markers, markers_from = user_markers(ly, cell, st, None, layout_file)
check(sorted(markers) == [203, 410, 420] and markers_from.endswith("markers_layout.tsimcfg"),
      f"user markers 203, 410, 420 (not the EM port on 204): {sorted(markers)}")
marked_gds = os.path.join(OUT, "markers_thermal.gds")
for suffix in (".tsimcfg", "_thermalmap.json"):
    if os.path.exists(marked_gds[:-4] + suffix):
        os.remove(marked_gds[:-4] + suffix)
marked = export_thermal(ly, cell, st, marked_gds, technology, layout_file=layout_file)
check(marked["markers"] == {203: None, 410: "source", 420: "constanttemp"} and
      marked["markers_from"].endswith("markers_layout.tsimcfg"), f"result: markers {marked['markers']}")
out_m, _ = shapes(marked_gds)
check(all(out_m.get((l, 0)) is not None and (out_m[(l, 0)] ^ pya.Region(marker_boxes[l].to_itype(dbu))).is_empty()
          for l in (203, 410, 420)), "the markers are in the exported GDS on their layers, unchanged")
port_box = marker_boxes[204].to_itype(dbu)
check(not any(p.bbox() == port_box for p in out_m.get((204, 0), pya.Region()).each()),
      "the EM port on 204 is left out (204 may carry one of the export's own heat sources)")
map_m = json.load(open(marked["thermalmap"]))
used = {map_m["outline_layer"]} | {r["layer"] for r in map_m["sources"]}
check(not used & {203, 410, 420} and map_m["user_markers"] == [203, 410, 420],
      f"the export's own layers avoid the markers: outline {map_m['outline_layer']}, sources "
      f"{[r['layer'] for r in map_m['sources']]}")
cfg_m = json.load(open(marked["tsimcfg"]))
rows_m = {t["source_layernum"]: t for t in cfg_m["thermal"]}
check(rows_m[410] == own_rows[0] and rows_m[420] == own_rows[1] and 999 not in rows_m and
      not any(t["type"] == "constanttemp" and not t["target_layername"] for t in cfg_m["thermal"]) and
      cfg_m["saved_values"].get("sim_path") is None,
      "the .tsimcfg has the markers' rows from the layout's file (not its model folder), no placeholder")
rows_m[410]["power"] = 0.7
json.dump(cfg_m, open(marked["tsimcfg"], "w"))
again_m = export_thermal(ly, cell, st, marked_gds, technology, layout_file=layout_file)
power_again = [t["power"] for t in json.load(open(again_m["tsimcfg"]))["thermal"] if t["source_layernum"] == 410]
check(power_again == [0.7] and again_m["markers_from"] is None,
      f"export again: the marker rows come from the export's own .tsimcfg ({power_again})")
# an export from before the markers were kept: its map has no user_markers, its .tsimcfg the outline placeholder on
# 410 and datatype 0 only; those are not the user's, so the rows and purposes come from the layout's file again
# (with and without user_markers in its map: the next export after one from before still has its rows)
for keep_list in (False, True):
    old_map = json.load(open(again_m["thermalmap"]))
    if not keep_list:
        old_map.pop("user_markers", None)
    json.dump(old_map, open(again_m["thermalmap"], "w"))
    old_cfg_m = json.load(open(again_m["tsimcfg"]))
    old_cfg_m["thermal"] = [{"source_layernum": 410, "target_layername": "", "type": "constanttemp", "temp": 300.0}]
    old_cfg_m["saved_values"]["purpose"] = [0]
    json.dump(old_cfg_m, open(again_m["tsimcfg"], "w"))
    fixed = export_thermal(ly, cell, st, marked_gds, technology, layout_file=layout_file)
    cfg_f = json.load(open(fixed["tsimcfg"]))
    rows_f = {t["source_layernum"]: t for t in cfg_f["thermal"]}
    check(rows_f.get(410) == own_rows[0] and rows_f.get(420) == own_rows[1] and
          cfg_f["saved_values"]["purpose"] == [0, 20, 35] and fixed["markers_from"].endswith("markers_layout.tsimcfg"),
          f"after an export from before (user_markers in its map: {keep_list}): rows and purposes from the "
          f"layout's file ({rows_f.get(410)}, {cfg_f['saved_values']['purpose']})")
print("left out:", marked["left_out"])
check((204, 0) not in marked["left_out"] and all(l not in (203, 410, 420) for l, _ in marked["left_out"]),
      "left out: neither the EM port nor the markers")
m1 = st.layer("Metal1").layer
check((m1, 35) in out_m and cfg_m["saved_values"]["purpose"] == [0, 20, 35] and (m1, 35) not in marked["left_out"],
      "the purposes of the layout's setupThermal file ([0, 35]) and IHP's 20: Metal1/35 is kept, the .tsimcfg says so")
# the EM export takes the same purposes: the layout's own setup files, plus what setupEM keeps in its .simcfg
from klayout_em_export.pipeline import export_em
em_gds = os.path.join(OUT, "markers_em.gds")
for suffix in (".simcfg", "_portmap.json"):
    if os.path.exists(em_gds[:-4] + suffix):
        os.remove(em_gds[:-4] + suffix)
em = export_em(ly, cell, st, em_gds, technology, layout_file=layout_file)
out_em, _ = shapes(em_gds)
em_cfg = json.load(open(em["simcfg"]))
check((m1, 35) in out_em and em["purposes"] == [0, 35] and em_cfg["saved_values"]["purpose"] == [0, 35],
      f"EM export: Metal1/35 kept, purposes {em['purposes']} from the layout's setupThermal file")
em_cfg["saved_values"]["purpose"] = [0, 7, 35]      # changed in setupEM
json.dump(em_cfg, open(em["simcfg"], "w"))
em2 = export_em(ly, cell, st, em_gds, technology, layout_file=layout_file)
check(json.load(open(em2["simcfg"]))["saved_values"]["purpose"] == [0, 7, 35],
      "EM export again: the purposes set in setupEM are kept (before, every export reset them to [0])")
for layer in marker_boxes:
    cell.shapes(ly.layer(layer, 0)).clear()
cell.shapes(ly.layer(m1, 35)).clear()

# the guide's EM region: the bias resistor and the transistors inside, the outline is the box
box = pya.DBox(-28.9, -11.275, 21.595, 20.63)
boxed = export_thermal(ly, cell, st, os.path.join(OUT, "cascode_thermal_region.gds"), technology, box=box)
out_box, _ = shapes(boxed["gds"])
check(out_box[(201, 0)].bbox() == box.to_itype(dbu), "region export: outline = region box")
print("region export:", boxed["sources"], "source(s), cut by the region:", boxed["cut"])

# a PDK before the heat shapes (March 2025 and older) draws none: the PDK's rule gives the same rectangles from the
# device's own layers (npn emitter windows + 0.05 um, resistor bodies on PolyRes)
with_shapes = heat_sources(ly, cell, st, technology)
check(all(s.how == "shapes" for s in with_shapes), "with the PDK's heat shapes: how = shapes")
for layer in technology.HEAT_LAYERS:
    li = ly.find_layer(*layer)
    for c in ly.each_cell():
        c.shapes(li).clear()
without = heat_sources(ly, cell, st, technology)
check([s.how for s in without] == ["rule"] * 5, f"without them: from the rule ({[s.how for s in without]})")
check(all((a.area ^ b.area).is_empty() for a, b in zip(with_shapes, without)),
      "the rule gives exactly the PDK's heat shapes: " +
      ", ".join(f"{b.device.pcell} {b.area.area() * dbu ** 2:.4g} um2" for b in without))
ruled = export_thermal(ly, cell, st, os.path.join(OUT, "cascode_thermal_rule.gds"), technology)
rows_rule = json.load(open(ruled["thermalmap"]))["sources"]
check(ruled["from_rule"] == [s.device.id for s in without] and not ruled["bounding_box"] and
      all(r["heat_area_from"] == "rule" and r["from_pdk"] for r in rows_rule), "the map and the result say so")

# MOSFETs (none in the cascode): the rule equals the pcell's HeatTrans (gate fingers with end caps); the rf MOSFETs
# draw none in any PDK version, so no rule: bounding box
lib = pya.Library.library_by_name("SG13_dev", "sg13g2")
mos_layout = pya.Layout()
mos_layout.technology_name = "sg13g2"
for pcell, params in (("nmos", {"ng": 2}), ("pmosHV", {"ng": 3}), ("rfnmos", {})):
    ci = mos_layout.add_pcell_variant(lib, lib.layout().pcell_declaration(pcell).id(), params)
    device = type("Device", (), {"pcell": pcell, "cell_index": ci, "trans": pya.Trans(),
                                 "bbox": mos_layout.cell(ci).bbox()})
    li = mos_layout.find_layer(51, 0)
    # merged(): a copy, the Region reads the layout lazily
    pdk_heat = pya.Region(mos_layout.cell(ci).begin_shapes_rec(li)).merged() if li is not None else pya.Region()
    if li is not None:
        mos_layout.cell(ci).shapes(li).clear()
    area, how = technology.heat_area(mos_layout, device)
    if pcell == "rfnmos":
        check(pdk_heat.is_empty() and how == "bbox", "rfnmos: no PDK heat shapes, no rule: bounding box")
    else:
        check(how == "rule" and (area ^ pdk_heat).is_empty() and not area.is_empty(),
              f"{pcell}: the rule gives the PDK's HeatTrans ({pdk_heat.count()} fingers)")

# resistors left out on request (a chip with many resistors of little power): no heat source for them and no
# polysilicon on HEAT_RESISTOR; the other devices as before
ly2 = pya.Layout()
ly2.technology_name = "sg13g2"
from testpaths import layout_file as data_file      # layout_file is a path by now
ly2.read(data_file("1_St_Core_v1_forEM.gds"))
cell2 = next(c for c in ly2.top_cells() if c.name.startswith("Cascode"))
nores_gds = os.path.join(OUT, "cascode_thermal_nores.gds")
for suffix in (".tsimcfg", "_thermalmap.json"):
    if os.path.exists(nores_gds[:-4] + suffix):
        os.remove(nores_gds[:-4] + suffix)
full = json.load(open(export_thermal(ly2, cell2, st, os.path.join(OUT, "cascode_thermal_full.gds"), technology)["thermalmap"]))
nores = export_thermal(ly2, cell2, st, nores_gds, technology, resistors=False)
nores_map = json.load(open(nores["thermalmap"]))
full_other = [r for r in full["sources"] if r["pcell"] not in technology.RESISTOR_PCELLS]
check(len(full_other) < len(full["sources"]), "the cascode has resistors")
check("resistors" not in full and nores_map["resistors"] is False and nores["resistors"] is False,
      "the map says so (no entry in a map with the resistors), and the result")
check([(r["device"], r["area_um2"], r["target_layer"]) for r in nores_map["sources"]] ==
      [(r["device"], r["area_um2"], r["target_layer"]) for r in full_other] and nores["sources"] == len(full_other),
      f"resistors=False: the {len(full_other)} other devices only, unchanged")
check([r["layer"] for r in nores_map["sources"]] == list(range(202, 202 + len(full_other))),
      "their marker layers follow each other from 202")
nores_out, nores_dbu = shapes(nores_gds)
if has_targets:
    hr = st.layer("HEAT_RESISTOR")
    check((hr.layer, hr.datatype or 0) not in nores_out, "no resistor polysilicon on HEAT_RESISTOR")
tsim = json.load(open(nores["tsimcfg"]))
check(sum(t["type"] == "source" for t in tsim["thermal"]) == len(full_other), "and no rows for them in the .tsimcfg")
check(len(heat_sources(ly2, cell2, st, technology, resistors=False)) == len(full_other) and
      len(heat_sources(ly2, cell2, st, technology)) == len(full["sources"]), "heat_sources() follows the option")
print("all passed" if not failed else f"FAILED: {'; '.join(failed)}")
