"""The ports of a model after another export: its settings file (.simcfg) holds the model, and an export never overwrites
what the designer set there.

The port map of an export (<name>_portmap.json) says what it wrote, so three versions of a port are compared at the next
one (next_values):

  exported   what the last export wrote (port map: "exported", in older port maps "settings" and "direction")
  model      what the settings file has now, or the model script, if setupEM saved the change there (_saved_ports)
  layout     what the layout gives now

Compared are the values of a port: direction, layers, Z0 and excitation. One that was changed in the model stays, unless
the layout got another one since. A port that was removed in the model stays removed, until it is changed in the layout.

The comparison can't see that a port was set back in KLayout to what the last export wrote. So the port settings dialog,
which shows the values of the model, leaves a mark on the port (ports.SET_KEY, mark_of): the designer has seen these
values, and what the layout has now is the answer to them. The mark counts for the next export only, and no longer if the
model was changed again.

Port numbers always are those of the layout, because the port map and Create Circuit go by them.
"""
import datetime
import hashlib
import json
import os

from .modelcheck import linked_scripts, script_ports
from .ports import SET_KEY, PortSettings
from .simcfg import LAYOUT_PORTS, port_entry, read_simcfg

KEYS = ("connection", "port_Z0", "voltage")
# changed ports of the model: they stay / the layout's ports again
KEEP, DROP = "keep", "drop"


def values_of(entry):
    """{key: value} of a port as the .simcfg has it, None for no port"""
    if entry is None:
        return None
    layers = [entry.get(key) or None for key in ("from_layername", "to_layername", "target_layername")]
    voltage = entry.get("voltage", 1)
    return {"connection": (str(entry.get("direction") or "").upper(), *layers),
            "port_Z0": float(f"{float(entry.get('port_Z0', 50)):g}"),
            "voltage": None if voltage is None else float(voltage)}


def settings_values(settings):
    """values_of for the PortSettings of a port shape, None for None"""
    return None if settings is None else values_of(port_entry(
        0, 0, settings.direction, settings.target, settings.from_layer, settings.to_layer, settings.z0, settings.voltage))


def values_settings(values):
    """The PortSettings of values_of"""
    direction, from_layer, to_layer, target = values["connection"]
    voltage = values["voltage"]
    return PortSettings(direction, from_layer or "", to_layer or "", target or "", values["port_Z0"],
                        1.0 if voltage is None else voltage)


def entry_of(number, layer, values):
    """values_of as a .simcfg has them"""
    settings = values_settings(values)
    return port_entry(number, layer, settings.direction, settings.target, settings.from_layer, settings.to_layer,
                      settings.z0, settings.voltage)


def is_via(values):
    return "Z" in values["connection"][0]


def _same(key, a, b):
    if key == "voltage" and None in (a, b):     # an older port map only says that the port is excited
        return (a is None or a != 0) and (b is None or b != 0)
    return a == b


def same_port(a, b):
    return a is b if None in (a, b) else all(_same(key, a[key], b[key]) for key in KEYS)


def _merge(key, exported, model, layout):
    if key == "connection" and len({"Z" in value[0] for value in (exported, model, layout)}) == 1:
        # the same kind of port in all three: direction and layers are two changes
        return (_merge("direction", exported[0], model[0], layout[0]), *_merge("layers", exported[1:], model[1:], layout[1:]))
    return model if _same(key, layout, exported) else layout


def _same_drawn(a, b):
    """same_port, but not by the direction of a via port: the export chooses that one, not the designer"""
    if None not in (a, b) and is_via(a) and is_via(b):
        b = {**b, "connection": (a["connection"][0], *b["connection"][1:])}
    return same_port(a, b)


def next_values(exported, model, layout):
    """The values of a port in the next export, None: not in the model. See the module's text."""
    if exported is None:                # the last export left it out, without settings in the layout
        return model if layout is None else layout
    if model is None:                   # removed
        return None if _same_drawn(exported, layout) else layout
    if layout is None:                  # its settings are gone in the layout
        return None if same_port(exported, model) else model
    return {key: _merge(key, exported[key], model[key], layout[key]) for key in KEYS}


def _exported(row):
    """The .simcfg entry that an export wrote for a row of its port map, None if the port was left out"""
    if "exported" in row:
        return row["exported"]
    settings = PortSettings.from_text(row.get("settings")) if row.get("in_simcfg") else None
    if settings is None:
        return None
    entry = port_entry(row["port"], row["layer"], row.get("direction") or settings.direction, settings.target,
                       settings.from_layer, settings.to_layer, settings.z0, settings.voltage)
    if settings.voltage:
        entry["voltage"] = None
    return entry


def ports_id(rows):
    """What says in the settings files which ports an export wrote (simcfg.LAYOUT_PORTS). The same ports: the same text, so
    another export changes nothing in the files."""
    text = json.dumps([(row["port"], row["layer"], row["layout_layer"], row["exported"]) for row in rows], sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def has_ports(data, entries):
    """Whether a settings file (its content) has just these ports ({...: .simcfg entry or None}), with number and layer"""
    try:
        there = {(int(e["portnumber"]), int(e["source_layernum"])): values_of(e) for e in data.get("ports") or []}
    except (KeyError, TypeError, ValueError):
        return False
    here = {(entry["portnumber"], entry["source_layernum"]): values_of(entry) for entry in entries.values() if entry}
    return there.keys() == here.keys() and all(same_port(there[key], here[key]) for key in here)


def _modified(path):
    return os.stat(path).st_mtime_ns


def _saved_ports(base, simcfg):
    """The ports of the model as saved last. After Create Model, setupEM edits the model script, and Save writes only that
    (up to 0.28.0): then the linked script counts. Only if it was saved after the last export and after the .simcfg: an
    older script has the ports of an export before, not changes of the designer."""
    newest = max(_modified(base + "_portmap.json"), _modified(base + ".simcfg"))
    scripts = [path for path in linked_scripts(simcfg, base + ".simcfg") if os.path.isfile(path) and _modified(path) > newest]
    for path in sorted(scripts, key=_modified, reverse=True):
        ports = script_ports(path, base + ".gds")
        if ports:
            return ports
    return simcfg.get("ports")


class LastExport:
    """The last export with this name (base: path without extension), from its port map. False if there was none, or if
    nobody can read its port map: then an export is as the first one."""

    def __init__(self, base):
        self.base, self.gds = base, base + ".gds"
        self.time = self.cell = self.id = None
        self.rows = {}              # {port layer in the layout: row of the port map}
        try:
            with open(base + "_portmap.json", encoding="utf-8") as f:
                portmap = json.load(f)
            rows = {int(row["layout_layer"]): row for row in portmap["ports"]}
            self._exported = {layer: values_of(_exported(row)) for layer, row in rows.items()}
            self._layers = {int(row["layer"]): layer for layer, row in rows.items()}
            self.numbers = {layer: int(row["port"]) for layer, row in rows.items()}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return
        self.rows = rows
        self.time = portmap.get("time")
        self.id = ports_id(portmap["ports"]) if self.time else None         # None: a version up to 0.9.1
        self.cell = (portmap.get("source") or {}).get("cell")

    def __bool__(self):
        return bool(self.rows)

    def exported(self, layer):
        """The values of a port (its layer in the layout then), None if it was left out"""
        return self._exported[layer]

    def entries(self):
        """{port layer in the layout: .simcfg entry} of the last export"""
        found = {layer: _exported(row) for layer, row in self.rows.items()}
        return {layer: entry and {**entry, "portnumber": self.numbers[layer], "source_layernum": int(self.rows[layer]["layer"])}
                for layer, entry in found.items()}

    def has_ports(self, data):
        """Whether a settings file (its content) has the ports as the last export wrote them"""
        return bool(self) and has_ports(data, self.entries())

    def wrote(self, entries):
        """Whether the last export wrote the same ports ({port layer in the layout: .simcfg entry or None})"""
        return has_ports({"ports": [entry for entry in entries.values() if entry]}, self.entries())

    def model(self, path=None):
        """The Model of a settings file: of the export's own one, or of another one of this layout (path). None if its
        ports are not those of this export with the designer's changes: no such file, no ports, or it was not there or not
        updated at the last export."""
        own = path is None
        path = path or self.base + ".simcfg"
        data = read_simcfg(path) if self else None
        if data is None:
            return None
        if LAYOUT_PORTS in data and self.id:
            in_step = data[LAYOUT_PORTS] == self.id
        else:       # saved under a new name after the export, or an export of a version up to 0.9.1
            in_step = own and self.id is None or _modified(path) >= _modified(self.base + "_portmap.json")
        try:
            entries = {int(entry["source_layernum"]): entry
                       for entry in (_saved_ports(self.base, data) if own else data.get("ports")) or []}
            return Model(self, entries, self._layers) if in_step and entries else None
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None

    def places(self, boxes, old_boxes, cell):
        """{port layer in the layout now: its layer then}. The ports can have other layers now (Renumber Ports), so a port
        is found by its shapes: boxes {layer now: set of boxes}, old_boxes {layer in the exported GDS: set of boxes}. A
        port that was moved is found by its layer, if no other port has got that layer. cell: the name of the cell; in
        another one, a layer number says nothing."""
        found = {}
        for old, row in self.rows.items():
            there = old_boxes.get(int(row["layer"]))
            same = [layer for layer, here in boxes.items() if there and here == there]
            if len(same) > 1:           # via ports on top of each other
                same = [old] if old in same else []
            if same:
                found[same[0]] = old
        if self.cell in (None, cell):
            then = set(found.values())
            found.update({old: old for old in self.rows if old not in then and old in boxes and old not in found})
        return found


class Model:
    """The ports of one settings file, with the changes of the designer after the last export.
    entries: {port layer in the exported GDS: entry}"""

    def __init__(self, last, entries, layers):
        self.last = last
        self.ports = {layers[layer]: values_of(entry) for layer, entry in entries.items() if layer in layers}
        self.changed = any(not same_port(last.exported(layer), self.ports.get(layer)) for layer in last.rows)
        self.lost = []              # texts: changes that no export can keep
        numbers = sorted((last.numbers[layers[layer]], int(entry["portnumber"])) for layer, entry in entries.items()
                         if layer in layers)
        renumbered = [f"{old} is now {new}" for old, new in numbers if old != new]
        if renumbered:
            self.lost.append(f"port numbers ({', '.join(renumbered)}): an export numbers the ports as in the layout")
        self.lost += [f"port {entry['portnumber']} on layer {layer}: no port shape there"
                      for layer, entry in sorted(entries.items()) if layer not in layers]

    def next(self, places, layout, marks=None, chosen=None):
        """{port layer now: values in the next export, None: not in the model}. layout: the same from the layout.
        marks {layer now: text on the port shapes (SET_KEY)}, chosen {layer now: values as set in the layout, with the
        direction that was seen}: a port that the designer has set in KLayout after the last export."""
        result = {}
        for layer, here in layout.items():
            old = places.get(layer)
            if old is None:
                result[layer] = here
                continue
            model = self.ports.get(old)
            if (marks or {}).get(layer) == self.mark(old):
                result[layer] = here if model is None or here is None else chosen[layer]
            else:
                result[layer] = next_values(self.last.exported(old), model, here)
        return result

    def mark(self, old):
        """The text for the port shapes that says: the designer has seen this port as it is in the model now"""
        model = self.ports.get(old)
        text = f"{self.last.time} {'removed' if model is None else values_settings(model).encode()}"
        return "set:" + hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def mark_on(port):
    """The mark on a port's shapes, None if there is none"""
    return next((text for text in (shape.property(SET_KEY) for shape, *_ in port.items) if isinstance(text, str)), None)


def _connection(value):
    direction, from_layer, to_layer, target = value
    return f"via {from_layer} -> {to_layer} ({direction})" if "Z" in direction else f"in-plane {direction} on {target}"


def _value(key, value, other):
    if key == "connection":
        return f"direction {value[0]}" if other is not None and value[1:] == other[1:] else _connection(value)
    if key == "port_Z0":
        return f"Z0 {value:g} Ohm"
    return "excited" if value in (None, 1) else f"voltage {value:g}" if value else "not excited"


def change_text(model, layout):
    """'Z0 75 Ohm (layout: Z0 50 Ohm)': what is different in the model, '' if nothing is"""
    if same_port(model, layout):
        return ""
    if model is None:
        return "removed in the model"
    if layout is None:
        return f"{_connection(model['connection'])} (layout: no settings)"
    return "; ".join(f"{_value(key, model[key], layout[key])} (layout: {_value(key, layout[key], model[key])})"
                     for key in KEYS if not _same(key, model[key], layout[key]))


def record(portmap, from_layout, in_model):
    """Write into the new port map what the next export compares with; returns ports_id. from_layout: {port layer in the
    layout: .simcfg entry of the layout's port or None}, in_model: the port layers that are in the .simcfg."""
    for row in portmap["ports"]:
        entry = from_layout[row["layout_layer"]]
        row["exported"] = None if entry is None else {key: entry[key] for key in entry
                                                      if key not in ("portnumber", "source_layernum")}
        row["in_simcfg"] = row["layout_layer"] in in_model
    portmap["time"] = datetime.datetime.now().isoformat(timespec="microseconds")
    return ports_id(portmap["ports"])


def describe_port_changes(result):
    """For the status line after an export (result: "port_changes" of export_em), '' if there is nothing to say"""
    parts = [f"{len(result['kept'])} port(s) as you changed them in the model"] if result["kept"] else []
    if result["lost"]:
        parts.append("not kept: " + ", ".join(result["lost"][:3]) + (", ..." if len(result["lost"]) > 3 else ""))
    return "".join("; " + part for part in parts)
