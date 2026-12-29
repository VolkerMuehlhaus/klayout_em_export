# Batch test (KLayout -z -nc -rx -r): the settings file (.simcfg) holds the model (port_changes.py). An export adds what is
# new in the layout, and never overwrites a port that the designer changed or removed there.
#  1. Changed and removed ports.  2. The layout is changed too, also back in the port settings dialog.  3. Ports with other
#  layers.  4. Changes in the model script, port maps of 0.9.1.  5. The other settings files.  6. What can't be kept.
#  7. A split region.
# Output: OUT (default: a temp folder, see testpaths.py).
import json
import os
import shutil
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from testpaths import STACKUP, out_dir

import pya
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
from klayout_em_export import gui, tech
from klayout_em_export.boundary import create_ports, find_crossings
from klayout_em_export.connectivity import check_ground
from klayout_em_export.pieces import export_pieces, piece_ports, split_state
from klayout_em_export.pipeline import EM_REGION, NoUndo, export_em, region_ports, shown_ports
from klayout_em_export.port_changes import DROP, describe_port_changes, next_values
from klayout_em_export.ports import PROP_KEY, SET_KEY, PortSettings
from klayout_em_export.regions import cuts_of, number_pieces
from klayout_em_export.simcfg import LAYOUT_PORTS
from klayout_em_export.stackup import Stackup

OUT = out_dir("port_changes")
st = Stackup(STACKUP)
failed = []
gui._load_settings, gui._save_settings, gui.backup_original = lambda: {}, lambda settings: None, lambda layout: None


def check(ok, text):
    print("ok   " if ok else "FAIL ", text)
    if not ok:
        failed.append(text)


class View:
    """What gui.edit_ports needs of a cell view"""

    def __init__(self, layout, cell):
        self.cell, self._layout = cell, layout

    def layout(self):
        return self._layout

    def filename(self):
        return ""


class Model:
    """A layout with four ports, and its exports with one name. A new folder each."""

    def __init__(self, name, ports=4):
        self.folder = os.path.join(OUT, name)
        shutil.rmtree(self.folder, ignore_errors=True)
        os.makedirs(self.folder)
        self.gds = os.path.join(self.folder, "line_em.gds")
        self.simcfg, self.portmap = self.gds[:-4] + ".simcfg", self.gds[:-4] + "_portmap.json"
        self.layout = pya.Layout()
        self.cell = self.layout.create_cell("line")
        for metal in (8, 10):                       # Metal1 (ground) and Metal2
            self.cell.shapes(self.layout.layer(metal, 0)).insert(pya.DBox(0, 0, 200, 40))
        for i in range(ports):
            self.draw(201 + i, 10 + 40 * i, PortSettings("Z", "Metal1", "TopMetal2"))
        gui.set_layout_value(self.layout, gui.META_STACKUP, STACKUP, "")
        gui.set_layout_value(self.layout, gui.META_OUTPUT, self.gds, "")

    def draw(self, layer, x, settings):
        """A port on a pad of its own on TopMetal2"""
        self.cell.shapes(self.layout.layer(134, 0)).insert(pya.DBox(max(x - 8, 0), 0, min(x + 8, 200), 10))
        shape = self.cell.shapes(self.layout.layer(layer, 0)).insert(pya.DBox(x, 0, x, 10))
        if settings is not None:
            shape.set_property(PROP_KEY, settings.encode())

    def port(self, layer):
        return next(self.cell.shapes(self.layout.layer(layer, 0)).each())

    def set_layout(self, layer, **values):
        """The port's settings in the layout, without the dialog (e.g. a generator script)"""
        settings = PortSettings.decode(self.port(layer).property(PROP_KEY))
        for key, value in values.items():
            setattr(settings, key, value)
        self.port(layer).set_property(PROP_KEY, settings.encode())

    def dialog(self, *layers, **values):
        """Port Settings on these ports, with these values changed; returns what the dialog showed"""
        shown = []

        class Dialog:
            def __init__(self, layout, available, current, count):
                shown.append(current)
                self.stackup, self.available = st, ["Metal1", "Metal2", "TopMetal2"]

            def exec_(self):
                return True

            def result_settings(self):
                new = PortSettings.decode(shown[0].encode())
                for key, value in values.items():
                    setattr(new, key, value)
                return new
        original, gui.PortDialog = gui.PortDialog, Dialog
        try:
            gui.edit_ports(NoUndo(), View(self.layout, self.cell), [(self.port(layer), pya.ICplxTrans()) for layer in layers])
        finally:
            gui.PortDialog = original
        return shown[0]

    def shown(self):
        return shown_ports(self.layout, self.cell, region_ports(self.layout, self.cell, st), self.gds)[0]

    def export(self, **kwargs):
        """Every export writes the ports that the panel has shown before"""
        shown = {layer: port.values for layer, port in self.shown().items()}
        self.result = export_em(self.layout, self.cell, st, self.gds, tech.for_layout(self.layout)[0], **kwargs)
        for name in os.listdir(self.folder):        # script() makes them newer than the export was
            if name.endswith(".py"):
                os.utime(os.path.join(self.folder, name), (0, 0))
        if not kwargs:
            after = {layer: port.values for layer, port in self.shown().items()}
            different = {layer: (values, after[layer]) for layer, values in shown.items()
                         if None in (values, after[layer]) and values is not after[layer] or
                         values and {**values, "connection": values["connection"][1:]} !=
                         {**after[layer], "connection": after[layer]["connection"][1:]}}
            check(not different, f"      exported as shown {different or ''}")
        return self.result

    def read(self, path=None):
        with open(path or self.simcfg) as f:
            return json.load(f)

    def ports(self, path=None):
        """{port number: (layer, direction, from, to, target, Z0, voltage)} of the .simcfg"""
        return {p["portnumber"]: (p["source_layernum"], p["direction"], p["from_layername"], p["to_layername"],
                                  p["target_layername"], p["port_Z0"], p["voltage"]) for p in self.read(path)["ports"]}

    def z0(self, path=None):
        return {number: port[5] for number, port in self.ports(path).items()}

    def change(self, function, path=None):
        """What a designer does in setupEM: function gets {port number: entry} and changes it"""
        data = self.read(path)
        ports = {p["portnumber"]: p for p in data["ports"]}
        function(ports)
        data["ports"] = list(ports.values())
        with open(path or self.simcfg, "w") as f:
            json.dump(data, f)

    def in_gds(self):
        """{layer: settings} of the exported GDS"""
        ly = pya.Layout()
        ly.read(self.gds)
        found = {}
        for li in ly.layer_indexes():
            for shape in ly.top_cell().shapes(li).each():
                settings = PortSettings.decode(shape.property(PROP_KEY))
                if settings is not None:
                    found[ly.get_info(li).layer] = settings
                check(shape.property(SET_KEY) is None, "      no mark in the export") if shape.property(SET_KEY) else None
        return found

    def rows(self):
        return {row["layout_layer"]: row for row in self.read(self.portmap)["ports"]}

    def gds_fits(self):
        """The GDS and the .simcfg have the same ports"""
        ports = {port[0]: (port[1], port[2] or "", port[3] or "", port[4] or "", port[5], port[6]) for port in self.ports().values()}
        gds = {layer: (s.direction, s.from_layer, s.to_layer, s.target, s.z0, s.voltage) for layer, s in self.in_gds().items()}
        return ports == gds


def set_value(number, **values):
    return lambda ports: ports[number].update(values)


VIA = ("Metal1", "TopMetal2", None)

print("--- 1. changed and removed ports")
m = Model("changed")
check(m.shown() == {}, "nothing to show before the first export")
m.export()
first = m.ports()
print("      exported:", first)
check(len(first) == 4 and m.result["port_changes"] == {"kept": [], "lost": []} and m.gds_fits(), "first export")
turned = "-Z" if first[1][1] == "Z" else "Z"
state = m.read()
m.export()
check(m.read() == state, "exported again: the same settings file")
check(all(port.changed == "" for port in m.shown().values()), "the ports are shown as in the layout")
m.change(lambda ports: (ports[1].update(direction=turned), ports[2].update(port_Z0=75.0), ports[3].update(voltage=0.0),
                        ports.pop(4)))
model = m.ports()
shown = m.shown()
print("      shown:", {layer: port.changed for layer, port in shown.items()})
check(shown[202].settings.z0 == 75 and shown[202].changed == "Z0 75 Ohm (layout: Z0 50 Ohm)" and shown[204].values is None and
      shown[204].changed == "removed in the model" and shown[203].changed == "not excited (layout: excited)" and
      shown[201].changed == f"direction {turned} (layout: direction {first[1][1]})", "shown as in the settings file")
for again in ("the next export keeps them", "and the one after that"):
    m.export()
    check(m.ports() == model and len(m.result["port_changes"]["kept"]) == 4 and not m.result["port_changes"]["lost"], again)
check(m.gds_fits() and [row["in_simcfg"] for row in m.rows().values()] == [True, True, True, False],
      "the GDS and the port map say the same")
check(describe_port_changes(m.result["port_changes"]) == "; 4 port(s) as you changed them in the model", "status line")
m.draw(205, 190, PortSettings("Z", "Metal1", "TopMetal2", z0=20))
m.export()
check(m.ports() == {**model, 5: (205, first[1][1], *VIA, 20.0, 1.0)}, "a new port in the layout is added")
m.cell.shapes(m.layout.layer(202, 0)).clear()
m.export()
check(m.z0() == {1: 50, 2: 50, 4: 20} and m.ports()[1][1] == turned and m.ports()[2][6] == 0,
      f"a port deleted in the layout is removed, the others keep their changes {m.ports()}")
m.export(changed_ports=DROP)
check(m.z0() == {1: 50, 2: 50, 3: 50, 4: 20} and m.ports()[1][1] == first[1][1] and not m.result["port_changes"]["kept"] and
      m.gds_fits(), "the layout's ports again (headless interface)")

m = Model("no_settings")
m.draw(205, 190, None)
m.export()
check(sorted(m.ports()) == [1, 2, 3, 4] and not m.rows()[205]["in_simcfg"], "a port without settings is left out")
m.change(lambda ports: ports.update({5: dict(ports[1], portnumber=5, source_layernum=205, port_Z0=30.0)}))
m.export()
check(m.z0() == {1: 50, 2: 50, 3: 50, 4: 50, 5: 30} and m.gds_fits(), "it got settings in the model")
m.port(205).set_property(PROP_KEY, PortSettings("Z", "Metal2", "TopMetal2").encode())
m.export()
check(m.ports()[5][2] == "Metal2" and m.z0()[5] == 50, "and other ones in the layout after that")
m.change(lambda ports: ports.clear())
m.export()
check(sorted(m.ports()) == [1, 2, 3, 4, 5], "a settings file without any port: as the first export")

m = Model("wall", 1)
region = m.cell.shapes(m.layout.layer(*EM_REGION)).insert(pya.DBox(0, -30, 200, 40))
m.cell.shapes(m.layout.layer(134, 0)).insert(pya.DBox(100, 0, 200, 10))
m.cell.shapes(m.layout.layer(202, 0)).insert(pya.DBox(200, 0, 200, 10)).set_property(
    PROP_KEY, PortSettings("-X", target="TopMetal2").encode())
m.export()
check(m.read()["saved_values"]["boundary"][1] == "PORTWALL" and m.result["port_walls"] == ["xmax"], "a port wall at xmax")
m.change(lambda ports: ports.pop(2))
m.export()
check("PORTWALL" not in m.read()["saved_values"]["boundary"] and not m.result["port_walls"], "its port removed: no port wall")

print("--- 2. the layout is changed too")
m = Model("both")
m.export()
m.change(set_value(2, port_Z0=75.0))
m.set_layout(202, from_layer="Metal2")
m.export()
check(m.ports()[2][2:6] == ("Metal2", "TopMetal2", None, 75.0), "Z0 from the model, layers from the layout")
m.set_layout(202, z0=60.0)
m.export()
check(m.z0()[2] == 60 and not m.result["port_changes"]["kept"], "the same value: the newer one of the layout")
m.change(set_value(2, port_Z0=75.0))
m.export()
check(m.z0()[2] == 75, "changed in the model after that: it stays again")

shown = m.dialog(202)
check(shown.z0 == 75 and shown.from_layer == "Metal2", "the port settings show the value of the model")
m.export()
check(m.z0()[2] == 75 and not m.result["port_changes"]["kept"], "OK without a change: now the layout has it too")
m.change(set_value(2, port_Z0=33.0))
m.dialog(202, z0=75.0)
check(m.shown()[202].settings.z0 == 75, "set in KLayout to what the last export had: shown at once")
m.export()
check(m.z0()[2] == 75, "and exported")
m.change(set_value(2, port_Z0=33.0))
m.export()
check(m.z0()[2] == 33, "the mark on the port counts for one export")
m.dialog(202, z0=75.0)
m.change(set_value(2, port_Z0=20.0))
check(m.shown()[202].settings.z0 == 20, "changed in the model after KLayout: the model")
m.export()
check(m.z0()[2] == 20, "and exported")

m = Model("both_direction")
m.export()
drawn, turned = ("Z", "-Z") if m.ports()[1][1] == "Z" else ("-Z", "Z")
m.change(set_value(1, direction=turned))
m.export()
check(m.dialog(201).direction == turned, "the direction of the model in the port settings")
m.export()
check(m.ports()[1][1] == turned, "OK without a change: it stays")
m.dialog(201, direction=drawn)
m.export()
check(m.ports()[1][1] == drawn, "set back in the port settings")
m.change(set_value(1, direction=turned))
m.dialog(201, 202, 203, z0=40.0)
m.export()
check([port[1] for port in m.ports().values()] == [turned, drawn, drawn, drawn] and m.z0() == {1: 40, 2: 40, 3: 40, 4: 50},
      f"Z0 of several ports: each keeps its direction {m.ports()}")

m = Model("both_removed")
m.export()
m.change(lambda ports: (ports.pop(2), ports.pop(3)))
m.export()
m.set_layout(203, z0=60.0)
m.export()
check(m.z0() == {1: 50, 3: 60, 4: 50}, "a removed port that is changed in the layout is in the model again")
view = View(m.layout, m.cell)
gui.use_ports_again(NoUndo(), view, [region_ports(m.layout, m.cell, st)[202]])
check(m.shown()[202].values and m.shown()[202].changed == "", "Use in the Model Again: shown as a normal port")
m.export()
check(sorted(m.ports()) == [1, 2, 3, 4], "and exported")
m.change(lambda ports: ports.pop(2))
m.export()
check(sorted(m.ports()) == [1, 3, 4], "removed once more")
m.dialog(202)
m.export()
check(sorted(m.ports()) == [1, 2, 3, 4], "OK in its port settings brings it back too")


# direction and layers are two changes, but not between a via port and an in-plane port
def merged(exported, model, layout):
    return next_values(*({"connection": c, "port_Z0": 50.0, "voltage": 1.0} for c in (exported, model, layout)))["connection"]


up, down, thick, plane = ("Z", *VIA), ("-Z", *VIA), ("Z", "Metal2", *VIA[1:]), ("X", None, None, "TopMetal2")
check(merged(up, thick, down) == merged(up, down, thick) == ("-Z", *thick[1:]), "direction here, layers there: both")
check(merged(up, plane, thick) == thick and merged(up, plane, up) == plane and merged(up, down, plane) == plane,
      "another kind of port is one change")

print("--- 3. ports with other layers")
m = Model("renumbered")
m.export()
m.change(set_value(3, port_Z0=75.0))
swap = {201: 203, 203: 201}                     # Renumber Ports: the shapes get other layers
texts = {layer: m.port(layer).property(PROP_KEY) for layer in swap}
boxes = {layer: m.port(layer).dbbox() for layer in swap}
for layer, new in swap.items():
    m.cell.shapes(m.layout.layer(new, 0)).clear()
    m.cell.shapes(m.layout.layer(new, 0)).insert(boxes[layer]).set_property(PROP_KEY, texts[layer])
m.export()
check(m.z0() == {1: 75, 2: 50, 3: 50, 4: 50}, "a port with another number keeps its own change")
m.port(201).transform(pya.DTrans(5, 0))
m.export()
check(m.z0()[1] == 75, "a port that was moved is found by its layer")
m.cell.shapes(m.layout.layer(201, 0)).clear()
m.export()
check(m.z0() == {1: 50, 2: 50, 3: 50}, "a deleted port: no other port gets its change")

print("--- 4. changes in the model script, port maps of 0.9.1")
# after Create Model, setupEM up to 0.28.0 edits the script, and Save writes only that
def script(m, ports, seconds, name="line_em.py", more=""):
    """The model script with these ports, saved so many seconds after the export (negative: before it)"""
    path = os.path.join(m.folder, name)
    call = "simulation_ports.add_port(simulation_setup.simulation_port(%s))"
    with open(path, "w") as f:
        f.write("\n".join(["settings['GdsFile'] = 'line_em.gds'"] + [call % ", ".join(
            f"{key}={value!r}" for key, value in port.items() if value is not None) for port in ports] + [more]))
    time = os.stat(m.portmap).st_mtime + seconds
    os.utime(path, (time, time))


def link(m, **keys):
    data = {**m.read(), **keys}
    with open(m.simcfg, "w") as f:
        json.dump(data, f)
    time = os.stat(m.portmap).st_mtime
    os.utime(m.simcfg, (time, time))


for key, name in (("written_with", "line_em.py"), ("model_script", "fine.py")):
    m = Model("script_" + key)
    m.export()
    link(m, **{key: name})
    drawn = m.ports()[2][1]
    turned = "-Z" if drawn == "Z" else "Z"
    ports = [dict(p) for p in m.read()["ports"]]
    ports[1].update(direction=turned, port_Z0=75.0)
    script(m, ports, -5, name)
    m.export()
    check(m.z0()[2] == 50, "a script from before the last export: its ports are no changes")
    script(m, ports, 5, name)
    check(m.shown()[202].settings.z0 == 75, f"{key}: the change in the script is shown")
    m.export()
    check(m.ports()[2] == (202, turned, *VIA, 75.0, 1.0) and m.gds_fits(), "now the .simcfg has it")
    script(m, ports, -5, name)
    m.export()
    check(m.ports()[2][1] == turned, "and keeps it")
    m.set_layout(202, z0=60.0)
    m.export()
    script(m, ports, -5, name)
    m.export()
    check(m.z0()[2] == 60, "the old script doesn't bring it back")

m = Model("script_others")
m.export()
ports = [dict(p, port_Z0=75.0) for p in m.read()["ports"]]
script(m, ports, 5)
m.export()
check(m.z0()[1] == 50, "a script that is not linked to the settings file")
link(m, written_with="line_em.py")
script(m, ports, 5, more="for n in (5, 6):\n    simulation_setup.simulation_port(portnumber=n, voltage=1, port_Z0=50, "
       "source_layernum=200 + n, target_layername='Metal1', direction='X')")
m.export()
script(m, [], 5, more="ports = simulation_setup.ports_from_gds('line_em.gds', settings)")
m.export()
check(m.z0() == {1: 50, 2: 50, 3: 50, 4: 50}, "ports that can't be read from the script: the settings file counts")
script(m, ports, 5)
m.change(set_value(1, port_Z0=33.0))
time = os.stat(m.portmap).st_mtime + 10
os.utime(m.simcfg, (time, time))
m.export()
check(m.z0() == {1: 33, 2: 50, 3: 50, 4: 50}, "the file that was saved last counts")


def older(m):
    """The files as an export of 0.9.1 left them"""
    data = m.read(m.portmap)
    data.pop("time")
    for row in data["ports"]:
        row.pop("exported")
    with open(m.portmap, "w") as f:
        json.dump(data, f)
    data = m.read()
    data.pop(LAYOUT_PORTS)
    with open(m.simcfg, "w") as f:
        json.dump(data, f)


for voltage in (1.0, 0.0):
    m = Model(f"older_{voltage:g}")
    m.set_layout(202, z0=33.3, voltage=voltage)
    m.draw(205, 190, PortSettings("X", target="TopMetal2"))
    m.export()
    first = m.ports()
    older(m)
    m.export()
    check(m.ports() == first, "nothing changed after an export of 0.9.1")
    older(m)
    m.change(lambda ports: (ports[1].update(port_Z0=75.0), ports[5].update(direction="Y"), ports[2].update(voltage=1.0 - voltage)))
    m.export()
    check(m.z0()[1] == 75 and m.ports()[5][1] == "Y" and m.ports()[2][5:] == (33.3, 1 - voltage) and
          len(m.result["port_changes"]["kept"]) == 3, f"changes after an export of 0.9.1 {m.result['port_changes']}")
for s in (PortSettings("-Z", "Metal 1", "TopMetal2", z0=33.25, voltage=0), PortSettings("X", target="Metal5"),
          PortSettings("Z", "", "Metal2")):
    check(PortSettings.from_text(str(s)).encode() == s.encode(), f"read back: {s}")
check(PortSettings.from_text(None) is None and PortSettings.from_text("something") is None, "no port text")

print("--- 5. the other settings files of the layout")
m = Model("variants", 3)
m.cell.shapes(m.layout.layer(*EM_REGION)).insert(pya.DBox(0, -30, 200, 40))
m.cell.shapes(m.layout.layer(134, 0)).insert(pya.DBox(130, 0, 200, 10))
m.cell.shapes(m.layout.layer(204, 0)).insert(pya.DBox(200, 0, 200, 10)).set_property(
    PROP_KEY, PortSettings("-X", target="TopMetal2").encode())
m.export()
fine, own, old, copied = (os.path.join(m.folder, name) for name in ("fine.simcfg", "own.simcfg", "old.simcfg", "copied.simcfg"))
shutil.copy(m.simcfg, fine)
shutil.copy(m.simcfg, own)
data = m.read()
data["ports"], data[LAYOUT_PORTS] = data["ports"][:1], "an older one"       # not there at the last export
with open(old, "w") as f:
    json.dump(data, f)
m.change(lambda ports: (ports[1].update(port_Z0=75.0), ports.pop(4)))
m.change(set_value(2, port_Z0=30.0), own)


def walls(path):
    return m.read(path)["saved_values"]["boundary"].count("PORTWALL")


times = {path: os.stat(path).st_mtime_ns for path in (fine, own, old)}
m.export()
check(times == {path: os.stat(path).st_mtime_ns for path in times} and m.result["variants"] == {"updated": [], "left": []},
      f"nothing new in the layout: nobody touches the others {m.result['variants']}")
shutil.copy(m.simcfg, copied)
m.draw(205, 190, PortSettings("Z", "Metal1", "TopMetal2", z0=20))
m.export()
check(m.z0() == m.z0(copied) == {1: 75, 2: 50, 3: 50, 5: 20} and m.z0(fine) == {1: 50, 2: 50, 3: 50, 4: 50, 5: 20} and
      m.z0(own) == {1: 50, 2: 30, 3: 50, 4: 50, 5: 20}, "a new port: each file gets it, and keeps its own changes")
check((walls(m.simcfg), walls(copied), walls(fine), walls(own)) == (0, 0, 1, 1), "and its port walls")
check(sorted(m.result["variants"]["updated"]) == ["copied.simcfg", "fine.simcfg", "own.simcfg"] and
      m.result["variants"]["left"] == ["old.simcfg"], f"one with ports from before is named {m.result['variants']}")
m.cell.shapes(m.layout.layer(204, 0)).clear()
m.export()
check((walls(copied), walls(fine), walls(own)) == (0, 0, 0) and m.z0(fine) == {1: 50, 2: 50, 3: 50, 4: 20} and
      m.z0(own) == {1: 50, 2: 30, 3: 50, 4: 20}, "the port with the port wall is gone in the layout")

print("--- 6. what can't be kept")
m = Model("numbers")
m.export()
m.change(lambda ports: (ports[2].update(portnumber=1), ports[3].update(port_Z0=75.0)))
m.export()
check(m.result["port_changes"]["lost"] == ["port numbers (2 is now 1): an export numbers the ports as in the layout"] and
      m.z0() == {1: 50, 2: 50, 3: 75, 4: 50}, str(m.result["port_changes"]))
m = Model("no_shape")
m.export()
m.change(lambda ports: ports.update({9: dict(ports[1], portnumber=9, source_layernum=209)}))
m.export()
check(m.result["port_changes"]["lost"] == ["port 9 on layer 209: no port shape there"] and sorted(m.ports()) == [1, 2, 3, 4],
      str(m.result["port_changes"]))
for broken in ("{", '{"ports": [{}]}', "[]"):
    with open(m.portmap, "w") as f:
        f.write(broken)
    m.export()
    check(sorted(m.ports()) == [1, 2, 3, 4], f"a port map that can't be read: {broken}")

print("--- 7. a split region")
m = Model("split", 0)
m.cell.shapes(m.layout.layer(134, 0)).insert(pya.DBox(0, 0, 200, 10))
m.draw(201, 0, PortSettings("Z", "Metal1", "TopMetal2"))
m.draw(202, 200, PortSettings("Z", "Metal1", "TopMetal2"))
for x in (0, 100):
    m.cell.shapes(m.layout.layer(*EM_REGION)).insert(pya.DBox(x, -20, x + 100, 60))
number_pieces(m.layout, m.cell)
technology = tech.for_layout(m.layout)[0]
ground = [(8, pya.Point(50000, 30000)), (8, pya.Point(150000, 30000))]
pieces, cuts, _ = split_state(m.layout, m.cell)
for piece in pieces:        # ports at the cut only: Metal2 below the line has no port at the outer edges
    nets = check_ground(m.layout, m.cell, st, piece.box, ground, piece_ports(m.layout, m.cell, st, piece, cuts))
    found = find_crossings(m.layout, m.cell, st, piece.box, nets, piece.name, cuts_of(cuts, piece.name))
    create_ports(NoUndo(), m.cell, st, [c for c in found if c.cut is not None], port_wall=False)


def export_split(**kwargs):
    result = export_pieces(m.layout, m.cell, st, m.gds, technology, seeds=ground, **kwargs)
    check(not result["problems"], f"      split region exported {result['problems'] or ''}")
    return result


def shown_split():
    return gui.shown_ports(m.layout, m.cell, region_ports(m.layout, m.cell, st), st)[0]


result = export_split()
p2 = os.path.join(m.folder, "line_em_pieces", "p2.simcfg")
outer = {row["layout_layer"]: row["port"] for row in m.read(p2[:-7] + "_portmap.json")["ports"]}[202]
cuts = [number for number in m.ports(p2) if number != outer]        # Metal2 and TopMetal2
cut = cuts[0]
at_cuts = {number: 50 for number in cuts}
check(result["port_changes"] == {"kept": [], "lost": []}, "nothing changed")
m.change(lambda ports: (ports[outer].update(port_Z0=75.0), ports[cut].update(port_Z0=30.0)), p2)
shown = shown_split()
check(shown[202].settings.z0 == 75 and sorted(shown) == [201, 202], f"shown as in p2.simcfg {sorted(shown)}")
result = export_split()
check(m.z0(p2) == {outer: 75, **at_cuts} and result["port_changes"] == {
    "kept": [f"p2, port {outer}: Z0 75 Ohm (layout: Z0 50 Ohm)"], "lost": []},
    f"the outer port keeps its value, the one at the cut is that of the layout {result['port_changes']}")
m.change(lambda ports: ports.pop(outer), p2)
result = export_split()
check(m.z0(p2) == {outer: 50, **at_cuts} and result["port_changes"]["lost"] == [
    f"p2, port {outer}: removed in the model, but a split region needs all its ports"], str(result["port_changes"]))
m.change(set_value(outer, port_Z0=75.0), p2)
result = export_split(changed_ports=DROP)
check(m.z0(p2) == {outer: 50, **at_cuts}, "the layout's ports again (headless interface)")

print("all ok" if not failed else f"FAILED: {'; '.join(failed)}")
sys.exit(1 if failed else 0)
