# Batch test (KLayout -z -nc -rx -r): the stackup of an assembly's layout (chiplet_xml_composer's <name>.xml) is used
# without choosing it, and its layer names (<name>.lyp) are
# loaded when the layout is opened, in that tab only. The technology, the PDK's libraries and the other tabs stay as
# they are, and any other .lyp is left alone. Needs the PDK.
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import pya
from klayout_em_export import gui, layernames
from pdk_env import load_pdk

OUT = os.environ.get("OUT", ".")
os.makedirs(OUT, exist_ok=True)
failed = []


def check(ok, text):
    print(("ok    " if ok else "FAIL  ") + text)
    if not ok:
        failed.append(text)


def write(name, layer_file=None):
    layout = pya.Layout()
    top = layout.create_cell("TOP")
    for layer in (134, 1134, 201):
        top.shapes(layout.layer(layer, 0)).insert(pya.Box(0, 0, 10000, 10000))
    path = os.path.join(OUT, name + ".gds")
    layout.write(path)
    lyp = os.path.join(OUT, name + ".lyp")
    if os.path.exists(lyp):
        os.remove(lyp)
    if layer_file:
        with open(lyp, "w", encoding="utf-8") as f:
            f.write(layer_file)
    return path


def entries(view):
    return [(node.name, node.source_layer) for node in view.each_layer()]


def names(view):
    return [name for name, layer in entries(view)]


def libraries():
    return sorted(pya.Library.library_by_id(i).name() for i in pya.Library.library_ids())


LYP = """<?xml version="1.0" encoding="utf-8"?>
<layer-properties>
  %s
  <properties><name>TopMetal2  (interposer)</name><visible>true</visible><source>134/0@1</source></properties>
  <properties><name>TopMetal2_3  (U1)</name><visible>true</visible><source>1134/0@1</source></properties>
</layer-properties>
"""
MARKED = LYP % "<!-- made by chiplet_xml_composer -->"
OURS = ["TopMetal2  (interposer)", "TopMetal2_3  (U1)"]

load_pdk()
technology = pya.Technology.technology_by_name("sg13g2")
before = technology.to_xml(), libraries()
window = pya.Application.instance().main_window()

assembly, plain = write("assembly", MARKED), write("plain")
stackup, plain_stackup = assembly[:-4] + ".xml", plain[:-4] + ".xml"
for path in stackup, plain_stackup:
    if os.path.exists(path):
        os.remove(path)
other, damaged = write("other", LYP % ""), write("damaged", MARKED[:250])

window.load_layout(plain, "sg13g2", 1)
pdk_tab = window.current_view()
pdk = entries(pdk_tab)
layernames.watch(window)
layernames.watch(window)            # a second autorun

window.load_layout(assembly, "sg13g2", 1)
tab = window.current_view()
check(names(tab)[:2] == OURS, f"opened in a new tab: {names(tab)}")
check((len(entries(tab)), entries(tab)[-1][1]) == (3, 201), "the port layer, not in the file, stays in the list")
check(tab.cellview(0).technology == "sg13g2", "the layout keeps its technology")
check((technology.to_xml(), libraries()) == before and "SG13_dev" in libraries(), "technology and libraries unchanged")
check(entries(pdk_tab) == pdk and len(pdk) > 300, f"the other tab keeps the PDK's {len(pdk)} layers")
layout = tab.cellview(0).layout()
check(gui.stackup_source(layout) != (stackup, gui.STACKUP_ASSEMBLY), "no stackup file next to the layout")
for path in stackup, plain_stackup:
    open(path, "w").close()
check(gui.stackup_source(layout) == (stackup, gui.STACKUP_ASSEMBLY) == gui.stackup_source(layout, "thermal"),
      f"the assembly's own stackup is used: {gui.stackup_source(layout)}")
check(gui.stackup_label(layout)[:2] == (gui.OK, "assembly.xml (from chiplet_xml_composer)"), gui.stackup_label(layout)[1])
check(gui.stackup_source(pdk_tab.cellview(0).layout())[1] != gui.STACKUP_ASSEMBLY, "any other .xml is left alone")
gui.set_stackup(layout, plain_stackup)
check(gui.stackup_source(layout) == (plain_stackup, gui.STACKUP_CHOSEN), "the user can choose another one")
check(layout.create_cell("inductor2", "SG13_dev", {}) is not None, "PDK pcells can be placed in the assembly's tab")

tab.clear_layers()
tab.reload_layout(0)
check(OURS[0] not in names(tab), "Reload leaves the Layers list alone")
window.load_layout(plain, "sg13g2", 0)
check(entries(tab) == pdk, "another layout in the same tab gets the PDK's layers")
window.load_layout(assembly, "sg13g2", 0)
check(names(tab)[:2] == OURS, "the assembly opened in the same tab")
window.load_layout(plain, "sg13g2", 1)
check(entries(window.current_view()) == pdk, "a layout opened later gets the PDK's layers")
window.load_layout(assembly, "sg13g2", 2)
check(OURS[0] not in names(window.current_view()), "a tab with two layouts keeps its Layers list")
window.load_layout(other, "sg13g2", 1)
check(OURS[0] not in names(window.current_view()), "a .lyp of another origin is not loaded")
window.load_layout(damaged, "sg13g2", 1)
check(window.current_view().cellview(0).filename() == damaged, "a damaged .lyp does not keep the layout from opening")

print(f"{len(failed)} failed")
sys.exit(1 if failed else 0)
