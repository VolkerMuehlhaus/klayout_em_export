# Batch test (KLayout -z -nc -rx -r): the port table of the EM panel shows the ports as they are in the settings file of the
# last export (gui.shown_ports): changed and removed ports, Use in the Model Again, refresh when the file was saved in
# setupEM. In batch mode there is no main window: the panel gets the view through a stand-in for _view().
import json
import os
import sys
import time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from testpaths import STACKUP, out_dir

import pya
from klayout_em_export import gui, tech
from klayout_em_export.gui import META_OUTPUT, META_STACKUP
from klayout_em_export.panel import EMPanel, _get
from klayout_em_export.pipeline import NoUndo, export_em
from klayout_em_export.ports import PROP_KEY, PortSettings
from klayout_em_export.stackup import Stackup

OUT = out_dir("test_panel_model")
failures = []


def check(ok, text):
    print(("ok   " if ok else "FAIL ") + text)
    if not ok:
        failures.append(text)


def ascii(text):   # the Windows console of KLayout's Python cannot print the check marks and arrows
    for symbol, word in (("✓", "OK"), ("⚠", "WARN"), ("✗", "ERR"), ("→", "->"), ("–", "-"), ("Ω", "Ohm")):
        text = text.replace(symbol, word)
    return text


for name in os.listdir(OUT):
    os.remove(os.path.join(OUT, name))
ly = pya.Layout()
cell = ly.create_cell("line")
cell.shapes(ly.layer(8, 0)).insert(pya.DBox(0, 0, 200, 40))
cell.shapes(ly.layer(134, 0)).insert(pya.DBox(0, 0, 200, 10))
for i, x in enumerate((0, 100, 200)):
    cell.shapes(ly.layer(201 + i, 0)).insert(pya.DBox(x, 0, x, 10)).set_property(
        PROP_KEY, PortSettings("Z", "Metal1", "TopMetal2").encode())
path, gds = os.path.join(OUT, "line.gds"), os.path.join(OUT, "line_em.gds")
simcfg = gds[:-4] + ".simcfg"
ly.write(path)
view = pya.LayoutView(True)
idx = view.load_layout(path, True)
layout = view.cellview(idx).layout()
layout.add_meta_info(pya.LayoutMetaInfo(META_STACKUP, STACKUP, "", True))
layout.add_meta_info(pya.LayoutMetaInfo(META_OUTPUT, gds, "", True))

_load_settings = gui._load_settings
gui._load_settings = lambda: dict(_load_settings(), panel_mode="em")
gui._save_settings = lambda settings: None
gui.backup_original = lambda layout: None
EMPanel._view = lambda self: (view, view.active_cellview())
EMPanel.is_open = lambda self: True


def rows(panel):
    return [[ascii(panel.table.item(r, c).text) for c in range(panel.table.columnCount)] for r in range(panel.table.rowCount)]


def tip(panel, row):
    return ascii(panel.table.item(row, 2).toolTip)


def export():
    export_em(layout, view.active_cellview().cell, Stackup(STACKUP), gds, tech.for_layout(layout)[0])


def save(function):
    """The settings file, changed and saved in setupEM"""
    with open(simcfg) as f:
        data = json.load(f)
    function({p["portnumber"]: p for p in data["ports"]}, data["ports"])
    time.sleep(0.02)
    with open(simcfg, "w") as f:
        json.dump(data, f)


panel = EMPanel()
panel.refresh()
drawn = rows(panel)
print("      drawn:", drawn, ascii(panel.ports_step.summary.text))
check([row[2] for row in drawn] == ["Z Metal1 -> TopMetal2"] * 3 and not panel._changed(), "before the first export: the layout")
export()
check(panel._changed(), "exported: the panel notices the settings file")
panel._check_files()
check(rows(panel) == drawn and not panel._changed() and "3 port(s)" in panel.ports_step.summary.text, "the same ports")
check(_get(panel._file_timer.isActive), "the settings file is watched")

save(lambda by, ports: (by[1].update(direction="-Z" if by[1]["direction"] == "Z" else "Z"), by[2].update(port_Z0=75.0),
                        ports.remove(by[3])))
panel._check_files()
now = rows(panel)
print("      changed:", now, ascii(panel.ports_step.summary.text), [tip(panel, r) for r in range(3)], sep="\n        ")
check(now[1][2] == "Z Metal1 -> TopMetal2, 75 Ohm" and tip(panel, 1) == "as in line_em.simcfg: Z0 75 Ohm (layout: Z0 50 Ohm)",
      "Z0 as saved in setupEM")
check(now[0][2] == "-Z Metal1 -> TopMetal2" and "as in line_em.simcfg: direction -Z" in tip(panel, 0), "and the direction")
check(now[2][4] == "removed in the model" and "Use in the Model Again" in tip(panel, 2) and
      "2 port(s), 1 removed in the model" in panel.ports_step.summary.text, "and the removed port")
export()
panel.refresh()
check(rows(panel) == now, "an export keeps them")

gui_view = NoUndo()             # a standalone LayoutView crashes on transaction in batch
EMPanel._view = lambda self: (gui_view, view.active_cellview())
refresh, EMPanel.refresh = EMPanel.refresh, lambda self, run_checks=False: None
panel._use_again([port for kind, port in panel.rows if port.layer == 203])
EMPanel.refresh = refresh
EMPanel._view = lambda self: (view, view.active_cellview())
panel.refresh()
again = rows(panel)
check(again[2][4] == "ok" and "3 port(s)" in panel.ports_step.summary.text and again[:2] == now[:2], "Use in the Model Again")
export()
panel.refresh()
check(rows(panel) == again and len(json.load(open(simcfg))["ports"]) == 3, "and in the next export")

os.remove(simcfg)
panel._check_files()
check([row[2] for row in rows(panel)] == [row[2] for row in drawn], "without the settings file: the layout")
print("all passed" if not failures else f"FAILED: {'; '.join(failures)}")
sys.exit(1 if failures else 0)
