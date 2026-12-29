# Batch test (KLayout -z -nc -rx -r): the last export of a layout when the plug-in remembers none, because it was made
# with the headless interface: found next to the layout by its port map or thermal map (gui.last_output). Create
# Circuit's port map, Open in setupEM, the ports as in the model and the export dialog's output use it.
import json
import os
import shutil
import sys
import tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from testpaths import STACKUP

import pya
from klayout_em_export import circuit, cli, gui
from klayout_em_export.gui import META_OUTPUT, last_output, last_simcfg, last_tsimcfg, native_path
from klayout_em_export.ports import PROP_KEY, PortSettings, collect_ports
from klayout_em_export.stackup import Stackup

failed = []


def check(ok, text):
    print(("ok    " if ok else "FAIL  ") + text)
    if not ok:
        failed.append(text)


folder = tempfile.mkdtemp()
path = {"file": os.path.join(folder, "line.gds")}
gui._layout_file = lambda layout: path["file"]          # batch mode has no window that knows a layout's file


def at(name):
    return os.path.join(folder, name)


def same(found, name):
    return found == native_path(at(name))


layout = pya.Layout()
cell = layout.create_cell("line")
for layer, box in ((8, pya.DBox(-20, -40, 220, 60)), (134, pya.DBox(0, 0, 200, 10))):
    cell.shapes(layout.layer(layer, 0)).insert(box)
for layer, x in ((201, 0), (202, 200)):
    cell.shapes(layout.layer(layer, 0)).insert(pya.DBox(x, 0, x, 10).to_itype(layout.dbu), layout.properties_id(
        [[PROP_KEY, PortSettings("Z", "Metal1", "TopMetal2").encode()]]))
layout.write(path["file"])


def export(out, gds=path["file"], command="export"):
    return cli.run({"command": command, "gds": gds, "stackup": STACKUP, "out": at(out)})


check(last_output(layout) == "" and last_simcfg(layout) is None, "no export yet")
export("line_em.gds")
check(layout.meta_info_value(META_OUTPUT) is None and "layouts" not in gui._load_settings(), "the command remembers nothing")
check(same(last_output(layout), "line_em.gds"), f"found next to the layout: {last_output(layout)}")
check(same(last_simcfg(layout), "line_em.simcfg"), "Open in setupEM opens it")
check(last_output(layout, thermal=True) == "", "it is no thermal export")

# the panel's table and the port settings show the values of the model
with open(at("line_em.simcfg")) as f:
    data = json.load(f)
data["ports"][0]["port_Z0"] = 75.0
with open(at("line_em.simcfg"), "w") as f:
    json.dump(data, f)
st = Stackup(STACKUP)
shown = gui.shown_ports(layout, cell, collect_ports(layout, cell, stackup=st), st)[0]
check(shown and shown[201].settings.z0 == 75, "the port as changed in setupEM")

# Create Circuit's dialog gets the port map
given = []


class Dialog:
    def __init__(self, portmap, technology):
        given.append(portmap)

    def exec_(self):
        return 0


class View:
    def layout(self):
        return layout

    def filename(self):
        return path["file"]


circuit.CircuitDialog, gui._current = Dialog, lambda: (None, View())
circuit.create_circuit()
check(same(given[0], "line_em_portmap.json"), f"Create Circuit: {given[0]}")

# several exports: the newest one, and never that of another layout
export("line_variant.gds")
os.utime(at("line_em_portmap.json"), (1e9, 1e9))
check(same(last_output(layout), "line_variant.gds"), "two exports: the newest one, whatever its name")
shutil.copy(path["file"], at("other.gds"))
export("other_em.gds", at("other.gds"))
check(same(last_output(layout), "line_variant.gds"), "the export of another layout is not taken")
with open(at("broken_portmap.json"), "w") as f:
    f.write("{")
shutil.copy(path["file"], at("broken.gds"))
check(same(last_output(layout), "line_variant.gds"), "a port map that can't be read is skipped")
os.remove(at("line_variant.gds"))
check(same(last_output(layout), "line_em.gds"), "an export without its .gds is not taken")


class ExportDialog:
    em_layout = layout
    cell = layout.top_cell()


check(same(gui.ExportDialog._default_output(ExportDialog, View()), "line_em.gds"), "the export dialog proposes it")

# what the plug-in remembers goes first
export("chosen.gds")
os.utime(at("chosen_portmap.json"), (1e9 - 10, 1e9 - 10))
layout.add_meta_info(pya.LayoutMetaInfo(META_OUTPUT, at("chosen.gds"), "", True))
check(same(last_output(layout), "chosen.gds"), "a remembered export goes before a newer one")
os.remove(at("chosen.gds"))
check(same(last_simcfg(layout), "chosen.simcfg"), "also when only its .simcfg is left")
os.remove(at("chosen.simcfg"))
check(same(last_simcfg(layout), "line_em.simcfg"), "its files are gone: the one next to the layout")
check(same(gui.ExportDialog._default_output(ExportDialog, View()), "chosen.gds"),
      "the export dialog still proposes the remembered name")
layout.remove_meta_info(META_OUTPUT)

# the folder is moved together with the export
moved = os.path.join(folder, "moved")
os.mkdir(moved)
for name in ("line.gds", "line_em.gds", "line_em.simcfg", "line_em_portmap.json"):
    shutil.move(at(name), os.path.join(moved, name))
path["file"] = os.path.join(moved, "line.gds")
check(last_output(layout) == native_path(os.path.join(moved, "line_em.gds")), "a folder moved together with its export")
path["file"] = ""
check(last_output(layout) == "", "a layout that was never saved")

# the thermal export
path["file"] = os.path.join(moved, "line.gds")
shutil.copy(os.path.join(moved, "line_em_portmap.json"), os.path.join(moved, "heat_thermalmap.json"))
for name in ("heat.gds", "heat.tsimcfg"):
    open(os.path.join(moved, name), "w").close()
check(last_tsimcfg(layout) == native_path(os.path.join(moved, "heat.tsimcfg")), "a thermal export is found by its thermal map")

print("all ok" if not failed else f"FAILED: {'; '.join(failed)}")
