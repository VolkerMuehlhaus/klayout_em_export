# Batch test (KLayout -z -nc -rx -r): add_label of the headless interface: the label's layer and datatype, the ports it
# names, and the name in the port map of the export, which Create Circuit uses for the pins. A label that would name
# nothing is refused. The technology is given (no PDK needed).
import json
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from testpaths import STACKUP, out_dir

import pya
from klayout_em_export import cli
from klayout_em_export.ports import PROP_KEY, PortSettings

OUT = out_dir("add_label")
failed = []


def check(ok, text):
    print(("ok    " if ok else "FAIL  ") + text)
    if not ok:
        failed.append(text)


def out(name):
    return os.path.join(OUT, name)


def run(name, technology="ihp_sg13", gds="lines.gds", **request):
    for old in (out(name),):
        if name != gds and os.path.exists(old):
            os.remove(old)
    try:
        return cli.run(dict(request, gds=out(gds), stackup=STACKUP, technology=technology, output=out(name)))
    except cli.RequestError as e:
        return {"ok": False, "error": str(e)}


def label(name, **request):
    return run(name, command="add_label", **request)


# two lines on TopMetal2 with a port at each end, over a Metal1 plane; the second one is in a subcell
layout = pya.Layout()
cell, sub = layout.create_cell("top"), layout.create_cell("line2")
cell.shapes(layout.layer(8, 0)).insert(pya.DBox(-20, -40, 220, 160))
cell.shapes(layout.layer(134, 0)).insert(pya.DBox(0, 0, 200, 10))
sub.shapes(layout.layer(134, 0)).insert(pya.DBox(0, 0, 200, 10))
cell.insert(pya.DCellInstArray(sub.cell_index(), pya.DTrans(pya.DVector(0, 100))))
for layer, x, y in ((201, 0, 0), (202, 200, 0), (203, 0, 100), (204, 200, 100)):
    cell.shapes(layout.layer(layer, 0)).insert(pya.DBox(x, y, x, y + 10).to_itype(layout.dbu), layout.properties_id(
        [[PROP_KEY, PortSettings("Z", "Metal1", "TopMetal2").encode()]]))
layout.write(out("lines.gds"))

r = label("one.gds", text="VIN", metal="TopMetal2", x=5, y=5)
check(r["ok"] and (r["layer"], r["ports"]) == ("134/25", [1, 2]), f"IHP: on 134/25, both ports of the line: {r}")
r = label("two.gds", gds="one.gds", text="VCC", metal="TopMetal2", x=150, y=105)
check(r["ok"] and r["ports"] == [3, 4], f"metal in a subcell: {r}")
r = label("three.gds", gds="two.gds", text="VOUT", metal="TopMetal2", x=195, y=5)
check(r["ok"] and r["ports"] == [2], f"a second label on the same net: only the port next to it: {r}")

written = pya.Layout()
written.read(out("three.gds"))
texts = [(s.text.string, f"{s.text.x},{s.text.y}") for s in written.top_cell().shapes(written.layer(134, 25)).each()]
check(sorted(texts) == [("VCC", "150000,105000"), ("VIN", "5000,5000"), ("VOUT", "195000,5000")], f"in the top cell: {texts}")

result = cli.run({"command": "export", "gds": out("three.gds"), "stackup": STACKUP, "technology": "ihp_sg13",
                  "out": out("three_em.gds")})
with open(result["portmap"]) as f:
    names = {row["port"]: row.get("net_name") for row in json.load(f)["ports"]}
check(names == {1: "VIN", 2: "VOUT", 3: "VCC", 4: "VCC"}, f"the port map: {names}")

r = label("generic.gds", technology="generic", text="VIN", metal="TopMetal2", x=5, y=5)
check(r["ok"] and (r["layer"], r["ports"]) == ("134/0", [1, 2]), f"generic technology: the metal's own layer: {r}")
r = label("alone.gds", text="GND", x=5, y=-30)
check(r["ok"] and r["metal"] == "Metal1", f"one metal there: no 'metal' needed: {r}")
r = label("region.gds", text="VIN", metal="TopMetal2", x=5, y=5, box=[50, -40, 220, 60])
check(r["ok"] and r["ports"] == [], f"outside the exported region: names no port: {r}")
r = label("number.gds", text=5, metal="TopMetal2", x=5, y=5)
check(r["ok"] and r["text"] == "5", f"a name that is a number: {r}")

for text, request, error in (
        ("several metals", dict(text="A", x=5, y=5), "several metals"),
        ("another metal there", dict(text="A", metal="TopMetal2", x=5, y=-30), "drawn there: Metal1"),
        ("no metal", dict(text="A", x=500, y=500), "no metal of the stackup"),
        ("unknown metal", dict(text="A", metal="Metal9", x=5, y=5), "not a drawn metal"),
        ("no text", dict(text=" ", x=5, y=5), "give 'text'"),
        ("no position", dict(text="A"), "give 'x' and 'y'")):
    r = label("refused.gds", **request)
    check(not r["ok"] and error in r["error"] and not os.path.exists(out("refused.gds")), f"{text}: {r.get('error')}")

print("all ok" if not failed else f"FAILED: {'; '.join(failed)}")
