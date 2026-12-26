# Batch test (KLayout -z -nc -rx -r): ports that the designer changed in the .simcfg after an export (port_changes.py).
# The next export asks before it writes over them, and only once.
#  1. Unchanged ports, a changed Z0 and direction, the four answers.  2. Removed ports and ports without settings.
#  3. The layout was changed too, ports with other layers, changes in the model script.  4. Port maps of 0.9.1.  5. What can't be kept, split regions.
# Output: OUT (default: a temp folder, see testpaths.py).
import json
import os
import shutil
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from testpaths import STACKUP, layout_file, out_dir

import pya
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
from klayout_em_export import gui, tech
from klayout_em_export.boundary import create_ports, find_crossings
from klayout_em_export.connectivity import check_ground
from klayout_em_export.pieces import export_pieces, piece_ports, split_state
from klayout_em_export.pipeline import EM_REGION, NoUndo, export_em, region_ports
from klayout_em_export.port_changes import DROP, KEEP, TAKE, Change, describe_port_changes, question, split_changes, split_question
from klayout_em_export.ports import PROP_KEY, PortSettings
from klayout_em_export.regions import cuts_of, number_pieces
from klayout_em_export.stackup import Stackup

OUT = out_dir("port_changes")
st = Stackup(STACKUP)
failed = []


def check(ok, text):
    print("ok   " if ok else "FAIL ", text)
    if not ok:
        failed.append(text)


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
        self.asked = []

    def draw(self, layer, x, settings):
        """A port on a pad of its own on TopMetal2"""
        self.cell.shapes(self.layout.layer(134, 0)).insert(pya.DBox(max(x - 8, 0), 0, min(x + 8, 200), 10))
        shape = self.cell.shapes(self.layout.layer(layer, 0)).insert(pya.DBox(x, 0, x, 10))
        if settings is not None:
            shape.set_property(PROP_KEY, settings.encode())

    def port(self, layer):
        return next(self.cell.shapes(self.layout.layer(layer, 0)).each())

    def setting(self, layer):
        return PortSettings.decode(self.port(layer).property(PROP_KEY))

    def export(self, answer=KEEP):
        """answer: of the designer, 'not asked' to fail when there is a question"""
        def ask(changes, lost):
            self.asked.append(([change.text() for change in changes], list(lost)))
            return KEEP if answer == "not asked" else answer
        self.asked = []
        self.result = export_em(self.layout, self.cell, st, self.gds, tech.for_layout(self.layout)[0], changed_ports=ask)
        if answer == "not asked":
            check(not self.asked, f"      no question {self.asked or ''}")
        return self.result

    def read(self, path=None):
        with open(path or self.simcfg) as f:
            return json.load(f)

    def ports(self):
        """{port number: (layer, direction, from, to, target, Z0, voltage)} of the .simcfg"""
        return {p["portnumber"]: (p["source_layernum"], p["direction"], p["from_layername"], p["to_layername"],
                                  p["target_layername"], p["port_Z0"], p["voltage"]) for p in self.read()["ports"]}

    def change(self, function):
        """What a designer does in setupEM: function gets {port number: entry} and changes it"""
        data = self.read()
        ports = {p["portnumber"]: p for p in data["ports"]}
        function(ports)
        data["ports"] = list(ports.values())
        with open(self.simcfg, "w") as f:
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
        return found

    def rows(self):
        return {row["layout_layer"]: row for row in self.read(self.portmap)["ports"]}


def set_value(number, **values):
    return lambda ports: ports[number].update(values)


VIA = ("Metal1", "TopMetal2", None)

print("--- 1. a changed port")
m = Model("changed")
m.export("not asked")
first = m.ports()
print("      exported:", first)
check(len(first) == 4 and m.result["port_changes"] == {"kept": [], "lost": [], "layout": {}}, "first export")
turned = "-Z" if first[1][1] == "Z" else "Z"
m.export("not asked")
check(m.ports() == first, "exported again: the same ports")
m.change(lambda ports: (ports[1].update(direction=turned), ports[2].update(port_Z0=75.0)))
before = {path: open(path, "rb").read() for path in (m.gds, m.simcfg, m.portmap)}
check(m.export(None) is None and len(m.asked) == 1 and
      all(open(path, "rb").read() == content for path, content in before.items()), "Cancel: nothing is written")
print("      asked:", m.asked)
check(m.asked[0][0] == [f"port 1: direction {turned}, the layout has direction {first[1][1]}",
                        "port 2: Z0 75 Ohm, the layout has Z0 50 Ohm"], "the question names both changes")

m.export(KEEP)
kept = m.ports()
check(kept[1] == (201, turned, *VIA, 50.0, 1.0) and kept[2][5] == 75 and kept[3] == first[3], "Keep: they stay in the .simcfg")
check(m.in_gds()[201].direction == first[1][1] and m.in_gds()[202].z0 == 50, "Keep: the GDS has the ports of the layout")
check(len(m.result["port_changes"]["kept"]) == 2 and not m.result["port_changes"]["layout"] and
      describe_port_changes(m.result["port_changes"]) == "; 2 port change(s) of this model kept", "Keep: said in the result")
m.export("not asked")
check(m.ports() == kept and len(m.result["port_changes"]["kept"]) == 2, "the next export keeps them without a question")
m.change(set_value(3, voltage=0.0))
m.export(DROP)
check(len(m.asked[0][0]) == 3 and "port 3: not excited, the layout has excited" in m.asked[0][0], "one more change: asked again")
check(m.ports() == first and len(m.result["port_changes"]["lost"]) == 3, "Use Layout's Ports")
m.export("not asked")
check(m.ports() == first, "nothing is left of them")

m.change(lambda ports: (ports[1].update(direction=turned), ports[2].update(port_Z0=75.0),
                        ports[3].update(from_layername="Metal2")))
m.export(TAKE)
taken = m.result["port_changes"]["layout"]
print("      for the layout:", {layer: s.encode() for layer, s in taken.items()}, "kept:", m.result["port_changes"]["kept"])
check(set(taken) == {202, 203} and taken[202].z0 == 75 and taken[203].from_layer == "Metal2" and taken[202].direction == "Z",
      "Take into Layout: Z0 and layers, with the direction as drawn")
check(m.in_gds()[202].z0 == 75 and m.in_gds()[203].from_layer == "Metal2" and m.in_gds()[201].direction == first[1][1],
      "Take into Layout: the GDS has them already")
model = m.ports()
check(model[1][1] == turned and model[2][5] == 75 and model[3][2] == "Metal2" and len(m.result["port_changes"]["kept"]) == 1,
      "Take into Layout: the direction of a via port stays a change of the model")
gui.backup_original = lambda layout: None       # only for a layout in a file
gui._store_ports(NoUndo(), m.layout, region_ports(m.layout, m.cell, st), taken)
check(m.setting(202).z0 == 75 and m.setting(203).from_layer == "Metal2" and m.setting(201).encode() ==
      PortSettings("Z", *VIA[:2]).encode(), "the port shapes in the layout have them")
m.export("not asked")
check(m.ports() == model, "after that, the layout and the model agree")

print("--- 2. removed ports, ports without settings")
m = Model("removed")
m.draw(205, 190, None)
m.export("not asked")
check(sorted(m.ports()) == [1, 2, 3, 4] and not m.rows()[205]["in_simcfg"], "a port without settings is left out")
m.change(lambda ports: (ports.pop(2), ports.update({5: dict(ports[1], portnumber=5, source_layernum=205)})))
m.export(KEEP)
check(m.asked[0][0] == ["port 2: removed, the layout has it",
                        f"port 5: via Metal1 -> TopMetal2 ({first[1][1]}), the layout has no settings for it"], str(m.asked[0][0]))
check(sorted(m.ports()) == [1, 3, 4, 5] and [row["in_simcfg"] for row in m.rows().values()] == [True, False, True, True, True],
      "Keep: the .simcfg and the port map have the ports of the model")
m.export("not asked")
check(sorted(m.ports()) == [1, 3, 4, 5], "without a question the next time")
m.change(lambda ports: ports[5].update(port_Z0=30.0))
m.export(TAKE)
check(set(m.result["port_changes"]["layout"]) == {205} and sorted(m.ports()) == [1, 3, 4, 5] and m.ports()[5][5] == 30 and
      m.in_gds()[205].z0 == 30, "Take into Layout: a port without settings gets them, a removed one stays removed")
m.change(lambda ports: ports.clear())
m.export("not asked")
check(sorted(m.ports()) == [1, 2, 3, 4], "a settings file without any port: nothing that a designer changed")

m = Model("wall", 1)
region = m.cell.shapes(m.layout.layer(*EM_REGION)).insert(pya.DBox(0, -30, 200, 40))
m.cell.shapes(m.layout.layer(134, 0)).insert(pya.DBox(100, 0, 200, 10))
wall = m.cell.shapes(m.layout.layer(202, 0)).insert(pya.DBox(200, 0, 200, 10))
wall.set_property(PROP_KEY, PortSettings("-X", target="TopMetal2").encode())
m.export("not asked")
check(m.read()["saved_values"]["boundary"][1] == "PORTWALL" and m.result["port_walls"] == ["xmax"], "a port wall at xmax")
m.change(lambda ports: ports.pop(2))
m.export(KEEP)
check("PORTWALL" not in m.read()["saved_values"]["boundary"] and not m.result["port_walls"], "its port removed: no port wall")

print("--- 3. other settings files, the layout was changed too")
# one with the layout's ports follows the layout, a copy of the changed file follows that one
m = Model("variants", 3)
m.cell.shapes(m.layout.layer(*EM_REGION)).insert(pya.DBox(0, -30, 200, 40))
m.cell.shapes(m.layout.layer(134, 0)).insert(pya.DBox(130, 0, 200, 10))
m.cell.shapes(m.layout.layer(204, 0)).insert(pya.DBox(200, 0, 200, 10)).set_property(
    PROP_KEY, PortSettings("-X", target="TopMetal2").encode())
m.export("not asked")
fine, copied, own = (os.path.join(m.folder, name) for name in ("fine.simcfg", "copied.simcfg", "own.simcfg"))
shutil.copy(m.simcfg, fine)
m.change(lambda ports: (ports[1].update(port_Z0=75.0), ports.pop(4)))
shutil.copy(m.simcfg, copied)
with open(own, "w") as f:
    json.dump({**m.read(), "ports": m.read()["ports"][:1]}, f)
m.export(KEEP)


def z0(path):
    return {p["portnumber"]: p["port_Z0"] for p in m.read(path)["ports"]}


def walls(path):
    return m.read(path)["saved_values"]["boundary"].count("PORTWALL")


check(z0(m.simcfg) == z0(copied) == {1: 75, 2: 50, 3: 50} and z0(fine) == {1: 50, 2: 50, 3: 50, 4: 50} and
      (walls(m.simcfg), walls(copied), walls(fine)) == (0, 0, 1) and not m.result["variants"]["left"],
      f"each has its ports and port walls {m.result['variants']}")
m.draw(205, 190, PortSettings("Z", "Metal1", "TopMetal2", z0=20))
m.export("not asked")
check(z0(m.simcfg) == z0(copied) == {1: 75, 2: 50, 3: 50, 5: 20} and z0(fine) == {1: 50, 2: 50, 3: 50, 4: 50, 5: 20} and
      (walls(m.simcfg), walls(copied), walls(fine)) == (0, 0, 1), "a new port in the layout: all of them get it")
check(sorted(m.result["variants"]["updated"]) == ["copied.simcfg", "fine.simcfg"] and
      m.result["variants"]["left"] == ["own.simcfg"], f"one with ports of its own is named {m.result['variants']}")
m.cell.shapes(m.layout.layer(204, 0)).clear()
m.export("not asked")
check((walls(copied), walls(fine)) == (0, 0) and len(z0(fine)) == 4, "the port wall is gone in the layout")

m = Model("both")
m.export()
m.change(set_value(2, port_Z0=75.0))
m.port(202).set_property(PROP_KEY, PortSettings("Z", "Metal2", "TopMetal2").encode())
m.export(KEEP)
check(m.ports()[2][2:6] == ("Metal2", "TopMetal2", None, 75.0), "Z0 from the model, layers from the layout")
m.port(202).set_property(PROP_KEY, PortSettings("Z", "Metal2", "TopMetal2", z0=60).encode())
m.export(KEEP)
check(m.asked and m.asked[0][0] == ["port 2: Z0 75 Ohm, the layout has Z0 60 Ohm now, before it was Z0 50 Ohm"],
      f"the same value was changed in the layout: asked again {m.asked}")
m.port(202).set_property(PROP_KEY, PortSettings("Z", "Metal2", "TopMetal2", z0=75).encode())
m.export("not asked")
check(m.ports()[2][5] == 75 and not m.result["port_changes"]["kept"], "the layout has the same value now")

# direction and layers are two changes, but not between a via port and an in-plane port
def merged(exported, model, layout):
    change = Change(201, 1, *({"connection": c, "port_Z0": 50.0, "voltage": 1.0} for c in (exported, model, layout)), None)
    return change.wanted["connection"], change.conflict


up, down, thick, plane = ("Z", *VIA), ("-Z", *VIA), ("Z", "Metal2", *VIA[1:]), ("X", None, None, "TopMetal2")
check(merged(up, thick, down) == (("-Z", *thick[1:]), False), "layers changed in the model: the direction follows the layout")
check(merged(up, down, thick) == (("-Z", *thick[1:]), False), "direction changed in the model: the layers follow the layout")
check(merged(up, plane, thick) == (plane, True) and merged(up, plane, up) == (plane, False) and
      merged(up, down, plane) == (down, True), "another kind of port is one change")

m = Model("renumbered")
m.export()
m.change(set_value(3, port_Z0=75.0))
swap = {201: 203, 203: 201}                     # Renumber Ports: the shapes get other layers
texts = {layer: m.port(layer).property(PROP_KEY) for layer in swap}
boxes = {layer: m.port(layer).dbbox() for layer in swap}
for layer, new in swap.items():
    m.cell.shapes(m.layout.layer(new, 0)).clear()
    m.cell.shapes(m.layout.layer(new, 0)).insert(boxes[layer]).set_property(PROP_KEY, texts[layer])
m.export(KEEP)
check(m.asked[0][0] == ["port 1: Z0 75 Ohm, the layout has Z0 50 Ohm"] and m.ports()[1][5] == 75 and m.ports()[3][5] == 50,
      "a port with another number keeps its own change")
m.port(201).transform(pya.DTrans(5, 0))
m.export("not asked")
check(m.ports()[1][5] == 75, "a port that was moved is found by its layer")
m.cell.shapes(m.layout.layer(201, 0)).clear()
m.export(KEEP)
check(m.asked == [([], ["port 1: it is not in the exported layout any more"])] and
      {number: port[5] for number, port in m.ports().items()} == {1: 50, 2: 50, 3: 50}, "a deleted port: said, and no other port gets its change")

print("--- 3b. the change is in the model script")
# after Create Model, setupEM edits the script, and Save writes only that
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
    m.export("not asked")
    link(m, **{key: name})
    turned = [dict(p) for p in m.read()["ports"]]
    script(m, turned, 5, name)
    m.export("not asked")
    turned[1].update(direction="-Z", port_Z0=75.0)
    script(m, turned, -5, name)
    m.export("not asked")
    check(m.ports()[2][5] == 50, "a script from before the last export: its ports are no changes")
    shutil.copy(m.simcfg, os.path.join(m.folder, "other.simcfg"))
    script(m, turned, 5, name)
    m.export(KEEP)
    check(m.asked and m.asked[0][0] == ["port 2: direction -Z, the layout has direction Z; Z0 75 Ohm, the layout has Z0 50 Ohm"],
          f"{key}: the change in the script is found {m.asked}")
    check(m.ports()[2] == (202, "-Z", *VIA, 75.0, 1.0) and m.in_gds()[202].direction == "Z",
          "Keep: now the .simcfg has it, from which setupEM updates the script")
    check(m.read(os.path.join(m.folder, "other.simcfg"))["ports"][1]["direction"] == "Z",
          "a settings file with the ports of the layout doesn't get it")
    script(m, turned, -5, name)
    m.export("not asked")
    check(m.ports()[2][1] == "-Z", "without a question the next time")
    script(m, turned, 5, name)
    m.export("not asked")
    turned[2].update(port_Z0=30.0)
    script(m, turned, 5, name)
    m.export(DROP)
    check(len(m.asked[0][0]) == 2 and m.ports()[2][1] == "Z" and m.ports()[3][5] == 50, "Use Layout's Ports")
    script(m, turned, -5, name)
    m.export("not asked")
    check(m.ports()[2][1] == "Z", "the old script doesn't bring them back")

m = Model("script_others")
m.export("not asked")
turned = [dict(p, direction="-Z") for p in m.read()["ports"]]
script(m, turned, 5)
m.export("not asked")
check(m.ports()[1][1] == "Z", "a script that is not linked to the settings file")
link(m, written_with="line_em.py")
script(m, turned, 5, more="for n in (5, 6):\n    simulation_setup.simulation_port(portnumber=n, voltage=1, port_Z0=50, "
       "source_layernum=200 + n, target_layername='Metal1', direction='X')")
m.export("not asked")
script(m, [], 5, more="ports = simulation_setup.ports_from_gds('line_em.gds', settings)")
m.export("not asked")
check(sorted(m.ports()) == [1, 2, 3, 4], "ports that can't be read from the script: the settings file counts")
script(m, turned, 5)
m.change(set_value(1, port_Z0=33.0))
time = os.stat(m.portmap).st_mtime + 10
os.utime(m.simcfg, (time, time))
m.export(KEEP)
check(m.asked[0][0] == ["port 1: Z0 33 Ohm, the layout has Z0 50 Ohm"], f"the file that was saved last counts {m.asked}")

print("--- 4. port maps of 0.9.1")
for voltage in (1.0, 0.0):
    m = Model(f"older_{voltage:g}")
    m.port(202).set_property(PROP_KEY, PortSettings("Z", "Metal1", "TopMetal2", z0=33.3, voltage=voltage).encode())
    m.draw(205, 190, PortSettings("X", target="TopMetal2"))
    m.export()

    def older():
        data = m.read(m.portmap)
        for row in data["ports"]:
            row.pop("exported")
            row.pop("kept", None)
        with open(m.portmap, "w") as f:
            json.dump(data, f)
    older()
    m.export("not asked")
    older()
    m.change(lambda ports: (ports[1].update(port_Z0=75.0), ports[5].update(direction="Y"), ports[2].update(voltage=1.0 - voltage)))
    m.export(KEEP)
    check(len(m.asked[0][0]) == 3 and m.ports()[1][5] == 75 and m.ports()[5][1] == "Y" and m.ports()[2][6] == 1 - voltage and
          m.ports()[2][5] == 33.3, f"changes are found with an older port map: {m.asked[0][0]}")
for s in (PortSettings("-Z", "Metal 1", "TopMetal2", z0=33.25, voltage=0), PortSettings("X", target="Metal5"),
          PortSettings("Z", "", "Metal2")):
    check(PortSettings.from_text(str(s)).encode() == s.encode(), f"read back: {s}")
check(PortSettings.from_text(None) is None and PortSettings.from_text("something") is None, "no port text")

print("--- 5. what can't be kept")
m = Model("numbers")
m.export()
m.change(lambda ports: (ports[2].update(portnumber=1), ports[3].update(port_Z0=75.0)))
m.export(KEEP)
check(m.asked[0][1][0].startswith("port numbers (2 is now 1)") and sorted(m.ports()) == [1, 2, 3, 4] and m.ports()[3][5] == 75,
      str(m.asked[0][1]))
m = Model("no_shape")
m.export()
m.change(lambda ports: ports.update({9: dict(ports[1], portnumber=9, source_layernum=209)}))
m.export(KEEP)
check(m.asked == [([], ["port 9 on layer 209: the last export has no port shape there"])], str(m.asked))
for broken in ("{", '{"ports": [{}]}', "[]"):
    with open(m.portmap, "w") as f:
        f.write(broken)
    m.export("not asked")
    check(sorted(m.ports()) == [1, 2, 3, 4], f"a port map that can't be read: {broken}")

text, details, buttons = question([], ["port 9 on layer 209: ..."], "line_em.simcfg")
check([answer for _, answer in buttons] == [KEEP] and "port 9" in details, "only a loss: Export or Cancel")
m.export()
m.change(set_value(1, port_Z0=75.0))
captured = []
export_em(m.layout, m.cell, st, m.gds, tech.for_layout(m.layout)[0], changed_ports=lambda c, l: captured.append((c, l)))
text, details, buttons = question(*captured[0], "line_em.simcfg")
print(text, details, buttons, sep="\n")
check([answer for _, answer in buttons] == [KEEP, TAKE, DROP] and "line_em.simcfg keeps the changes" in details, "the question")


class Button:
    def __init__(self, text):
        self.text = text


check([gui._answer_of(button and Button(button), buttons) for button in
       ("Keep for This Model", "&Take into Layout", "Use Layout's Ports", "Cancel", None)] == [KEEP, TAKE, DROP, None, None],
      "the clicked button")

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
for piece in pieces:                                # Create Proposed Ports at the cut
    nets = check_ground(m.layout, m.cell, st, piece.box, ground, piece_ports(m.layout, m.cell, st, piece, cuts))
    create_ports(NoUndo(), m.cell, st, find_crossings(m.layout, m.cell, st, piece.box, nets, piece.name,
                                                      cuts_of(cuts, piece.name)), port_wall=False)
result = export_pieces(m.layout, m.cell, st, m.gds, technology, seeds=ground)
check(not result["problems"], f"split region exported {result['problems']}")
check(split_changes(m.gds) == {}, "split region: nothing changed")
piece = os.path.join(m.folder, "line_em_pieces", "p2.simcfg")
data = m.read(piece)
data["ports"][0]["port_Z0"] = 75.0
with open(piece, "w") as f:
    json.dump(data, f)
changed = split_changes(m.gds)
print("     ", split_question(changed))
check(list(changed) == ["p2.simcfg"] and "Z0 75 Ohm, the layout has Z0 50 Ohm" in changed["p2.simcfg"][0], str(changed))
result = export_pieces(m.layout, m.cell, st, m.gds, technology, seeds=ground)
check(m.read(piece)["ports"][0]["port_Z0"] == 50 and split_changes(m.gds) == {}, "exported again with the layout's ports")

print("all ok" if not failed else f"FAILED: {'; '.join(failed)}")
sys.exit(1 if failed else 0)
