# Batch test (KLayout -z -nc -rx -r): the output that the export dialogs propose for a layout, and the names for the
# layouts of Door (<cell>.layout.room), which must not write over the export of another layout.
import json
import os
import sys
import tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import pya
from klayout_em_export import gui
from klayout_em_export.gui import default_output, native_path
from klayout_em_export.pipeline import META_OUTPUT

failed = []


def check(ok, text):
    print(("ok    " if ok else "FAIL  ") + text)
    if not ok:
        failed.append(text)


folder = tempfile.mkdtemp()


def proposed(name, suffix="_em.gds"):
    path = default_output(os.path.join(folder, name), suffix)
    check(os.path.dirname(path) == native_path(folder), f"{name}: next to the layout")
    return os.path.basename(path)


def write(name, source=None):
    with open(os.path.join(folder, name), "w") as f:
        json.dump({"source": {"layout": source}} if source else {}, f)


for name, em, thermal in (("cascode.gds", "cascode_em.gds", "cascode_thermal.gds"),
                          ("cascode.layout.room", "cascode_em.gds", "cascode_thermal.gds"),
                          ("cascode.Layout.ROOM", "cascode_em.gds", "cascode_thermal.gds"),
                          ("x.room", "x_em.gds", "x_thermal.gds"), ("x.layout.gds", "x.layout_em.gds", "x.layout_thermal.gds"),
                          (".layout.room", ".layout_em.gds", ".layout_thermal.gds")):
    check((proposed(name), proposed(name, "_thermal.gds")) == (em, thermal), f"{name}: {em}, {thermal}")

# the short name is the export of another layout
room, gds = (os.path.join(folder, name).replace("\\", "/") for name in ("cascode.layout.room", "cascode.gds"))
for path in (room, gds):
    open(path, "w").close()
for suffix, end, settings in (("_em", "_portmap.json", ".simcfg"), ("_thermal", "_thermalmap.json", ".tsimcfg")):
    short, long = f"cascode{suffix}.gds", f"cascode.layout{suffix}.gds"
    write(short)
    check(proposed("cascode.layout.room", suffix + ".gds") == long, f"{short} is there, nobody knows from which layout: {long}")
    write(f"cascode{suffix}{end}", gds)
    check(proposed("cascode.layout.room", suffix + ".gds") == long, f"{short} was made from cascode.gds: {long}")
    check(proposed("cascode.gds", suffix + ".gds") == short, f"cascode.gds: {short}")
    write(f"cascode{suffix}{end}", room)
    check(proposed("cascode.layout.room", suffix + ".gds") == short, f"{short} was made from this layout: {short}")
    write(f"cascode{suffix}{end}", "D:/another/computer/cascode.layout.room")
    check(proposed("cascode.layout.room", suffix + ".gds") == short, "the same, before the folder was moved")
    write(f"cascode{suffix}{end}", "D:/another/computer/cascode.gds")
    check(proposed("cascode.layout.room", suffix + ".gds") == long, "another layout, before the folder was moved")
    os.remove(os.path.join(folder, short))
    write("cascode" + suffix + settings)
    check(proposed("cascode.layout.room", suffix + ".gds") == long, f"only cascode{suffix}{settings} is there: {long}")

# the output of the last export wins, in the dialog's own function
layout = pya.Layout()
layout.create_cell("cascode")


class View:
    def filename(self):
        return room


class Dialog:
    em_layout, cell = layout, layout.top_cell()


for dialog, meta, end in ((gui.ExportDialog, META_OUTPUT, "_em"), (gui.ThermalExportDialog, gui.META_THERMAL_OUTPUT, "_thermal")):
    check(os.path.basename(dialog._default_output(Dialog, View())) == f"cascode.layout{end}.gds", f"{dialog.__name__}: proposed")
    last = native_path(os.path.join(folder, "my" + end + ".gds"))
    layout.add_meta_info(pya.LayoutMetaInfo(meta, last))
    check(dialog._default_output(Dialog, View()) == last, f"{dialog.__name__}: the output of the last export")

print("all ok" if not failed else f"FAILED: {'; '.join(failed)}")
sys.exit(1 if failed else 0)
