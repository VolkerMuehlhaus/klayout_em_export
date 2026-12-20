# Batch test (KLayout -z -nc -rx -r): an export again also updates the other settings files that read the exported
# layout (simcfg.update_variants): a variant with a finer mesh, one for another simulator, one with ports of its own.
# The .tsimcfg files: test_thermal.py. Output: OUT (default: a temp folder, see testpaths.py).
import json
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from testpaths import STACKUP, layout_file, out_dir

import pya
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
from klayout_em_export import tech
from klayout_em_export.boundary import create_ports, find_crossings
from klayout_em_export.connectivity import check_ground
from klayout_em_export.modelcheck import stale_message, stale_scripts, variant_scripts
from klayout_em_export.pipeline import NoUndo, export_em
from klayout_em_export.ports import PROP_KEY, PortSettings, collect_ports
from klayout_em_export.simcfg import describe_variants, left_message
from klayout_em_export.stackup import Stackup

OUT = out_dir("variants")
failed = []


def check(ok, text):
    print("ok   " if ok else "FAIL ", text)
    if not ok:
        failed.append(text)


def path(name):
    return os.path.join(OUT, name)


def read(name):
    with open(path(name)) as f:
        return json.load(f)


def write(name, data, **saved):
    data = json.loads(json.dumps(data))
    data["saved_values"].update(saved)
    with open(path(name), "w") as f:
        json.dump(data, f, indent=4)


for name in os.listdir(OUT):
    if name.lower().endswith((".simcfg", ".tsimcfg", ".py")):
        os.remove(path(name))
st = Stackup(STACKUP)
ly = pya.Layout()
ly.read(layout_file("OctaDiffTap_0n50_ports3.gds"))
cell = ly.top_cell()
technology = tech.for_layout(ly)[0]
for number in (201, 202, 203):      # drawn by hand, without settings
    for shape in list(cell.shapes(ly.find_layer(number, 0)).each()):
        shape.set_property(PROP_KEY, PortSettings("Z", "Metal1", "TopMetal2").encode())
gds = path("octa_em.gds")


def export(**more):
    result = export_em(ly, cell, st, gds, technology, **more)
    print("      ports", [p["portnumber"] for p in result["port_list"]], "walls", result["port_walls"], result["variants"])
    return result["variants"]


check(export() == {"updated": [], "left": []}, "first export: no other settings files")
first = read("octa_em.simcfg")
write("octa_em.simcfg", first, fstop=100.0, boundary=["ABC"] * 6, margin=[50] * 4)     # saved in setupEM
first = read("octa_em.simcfg")
check(len(first["ports"]) == 3, "three ports")

write("fine.simcfg", {**first, "written_with": "fine.py", "script_state": "sha256:1"}, fstop=200.0, refined_cellsize=1,
      GdsFile="octa_em.gds")                                                            # a relative path
write("fdtd.simcfg", {**first, "simulator": "openems"}, SubstrateFile="C:/other/SG13G2_FDTD_300um.xml",
      Boundaries=["PEC"] * 6)
fdtd = read("fdtd.simcfg")
del fdtd["saved_values"]["boundary"]
write("fdtd.simcfg", fdtd)
write("one_port.simcfg", {**first, "ports": first["ports"][:1]})
write("z100.simcfg", {**first, "ports": [{**first["ports"][0], "port_Z0": 100.0}] + first["ports"][1:]})
write("own_cell.simcfg", first, cellname="other", purpose=[0, 4], boundary=["PEC"] * 6)
write("p1.simcfg", {**first, "piece_of": "octa_em.simcfg", "piece": "p1"})
write("set.simcfg", {**first, "pieces": {"pieces": []}})
write("other_layout.simcfg", first, GdsFile=path("other.gds"))
with open(path("broken.simcfg"), "w") as f:
    f.write("{")
names = sorted(n for n in os.listdir(OUT) if n.endswith(".simcfg") and n not in ("octa_em.simcfg", "broken.simcfg"))
before = {n: read(n) for n in names}

check(export() == {"updated": [], "left": []} and {n: read(n) for n in names} == before,
      "the same ports again: nothing changed, and nothing told about the files with ports of their own")

# a region that cuts the feeds, with port walls: other ports, on one side of the region
um = lambda v: round(v / ly.dbu)
box = pya.Box(um(-50), um(-35), um(140), um(140))
metal1 = pya.Region(cell.begin_shapes_rec(ly.find_layer(8, 0))).merged()
inside = list(metal1.each())[0].decompose_trapezoids()[0].bbox().center()
ground = check_ground(ly, cell, st, box, seeds=[(8, inside)], ports=collect_ports(ly, cell, box, stackup=st))
create_ports(NoUndo(), cell, st, find_crossings(ly, cell, st, box, ground), port_wall=True)
with open(path("fine.py"), "w") as f:
    f.write("gds = 'octa_em.gds'\nsimulation_port(portnumber=1, source_layernum=209, direction='z')\n")
variants = export(box=box.to_dtype(ly.dbu))
main = read("octa_em.simcfg")
walls = [s for s, b in zip(("xmin", "xmax", "ymin", "ymax"), main["saved_values"]["boundary"]) if b == "PORTWALL"]
check(walls == ["ymin"] and main["ports"] != first["ports"], "the export has a port wall and other ports")
check(sorted(variants["updated"]) == ["fdtd.simcfg", "fine.simcfg", "own_cell.simcfg"], "the variants are updated")
check(sorted(variants["left"]) == ["one_port.simcfg", "set.simcfg", "z100.simcfg"], "files with other ports are named")
for name in ("one_port.simcfg", "z100.simcfg", "set.simcfg", "p1.simcfg", "other_layout.simcfg"):
    check(read(name) == before[name], f"{name} is as it was")
fine, saved = read("fine.simcfg"), read("fine.simcfg")["saved_values"]
check(fine["ports"] == main["ports"] and saved["boundary"] == main["saved_values"]["boundary"],
      "fine.simcfg: new ports and the port wall")
check((saved["fstop"], saved["refined_cellsize"], saved["GdsFile"]) == (200.0, 1, "octa_em.gds")
      and (fine["written_with"], fine["script_state"]) == ("fine.py", "sha256:1"),
      "its own frequencies, mesh, path and the keys of other programs stay")
saved = read("fdtd.simcfg")["saved_values"]
check(read("fdtd.simcfg")["ports"] == main["ports"] and "FDTD" in saved["SubstrateFile"] and "boundary" not in saved
      and saved["Boundaries"] == ["PEC"] * 6 and read("fdtd.simcfg")["simulator"] == "openems",
      "openEMS variant: new ports, its stackup and boundaries stay, no port wall")
saved = read("own_cell.simcfg")["saved_values"]
check((saved["cellname"], saved["purpose"]) == ("other", [0, 4]) and saved["boundary"].count("PORTWALL") == 1
      and saved["boundary"].count("PEC") == 5, "cell, purpose and the other boundaries of a variant stay")

# what the designer is told
check(describe_variants(variants) == "; also updated: fdtd.simcfg, fine.simcfg, own_cell.simcfg; not updated: "
      "one_port.simcfg, set.simcfg, z100.simcfg" and describe_variants({"updated": [], "left": []}) == "", "status line")
text = left_message(variants, "octa_em.simcfg")
print("     ", text)
check(text.startswith("one_port.simcfg, set.simcfg, z100.simcfg read this layout too"), "message")
check(left_message({"left": ["a.simcfg"]}, "octa_em.simcfg").startswith("a.simcfg reads this layout too. Its ports differ "
      "from this export, and it was not updated. Before you simulate it, check the ports in setupEM: octa_em.simcfg has"),
      "one file")
stale = stale_scripts(gds, main["ports"], [OUT])
text, info, details = stale_message(stale, set(), variants=variant_scripts(gds, variants["updated"]))
print("     ", info)
check(info == "fine.py: open fine.simcfg, which has the new ports, and press Create Model before you simulate.",
      "the script of a variant is made again from its own settings file")

# another stackup: the variants with the previous one follow
other = path("stackup_copy.xml")
with open(STACKUP, "rb") as f, open(other, "wb") as g:
    g.write(f.read())
st = Stackup(other)
variants = export(box=box.to_dtype(ly.dbu))
check(sorted(variants["updated"]) == ["fine.simcfg", "own_cell.simcfg"] and not variants["left"]
      and read("fine.simcfg")["saved_values"]["SubstrateFile"].endswith("stackup_copy.xml")
      and "FDTD" in read("fdtd.simcfg")["saved_values"]["SubstrateFile"], "another stackup, not for the openEMS variant")

# the whole cell again without a region: the port wall goes; a side that setupEM set to 0 gets the margin of the others
data = read("fine.simcfg")
write("fine.simcfg", data, margin=[50, 50, 0, 50], reference_plane_shift={"ymin": 5})
for layer, port in list(collect_ports(ly, cell, stackup=st).items()):
    if not port.settings.is_via:
        for shape, _, _ in port.items:
            shape.delete()
variants = export()
saved = read("fine.simcfg")["saved_values"]
check("PORTWALL" not in saved["boundary"] and saved["margin"] == [50] * 4 and "reference_plane_shift" not in saved
      and read("fine.simcfg")["ports"] == read("octa_em.simcfg")["ports"] and "fine.simcfg" in variants["updated"],
      "port wall gone: boundary and margin of the other sides")

# without the export's own file, nothing says what the others had
os.remove(path("octa_em.simcfg"))
write("stale.simcfg", {**main})
fine = read("fine.simcfg")
variants = export()
check(variants["updated"] == [] and "stale.simcfg" in variants["left"] and read("fine.simcfg") == fine
      and "fine.simcfg" not in variants["left"], "no previous export: files that fit are fine, the others are named")
print(f"{len(failed)} failed" if failed else "all ok")
sys.exit(1 if failed else 0)
