"""Ports that the designer changed in the settings file of an export (.simcfg), e.g. in setupEM, after the export.

The layout defines the ports, and an export writes them into the .simcfg again. A port that has other settings there than
the export wrote is a change of the designer: the next export must not drop it without a question. The port map of the
export (<name>_portmap.json) says what was exported, so three versions of a port are compared:

  exported   what the last export wrote (port map: "exported", in older port maps "settings" and "direction")
  model      what the .simcfg has now, or the model script, if setupEM saved the change there (_saved_ports)
  layout     what this export would write

Compared are three values of a port: its connection (direction and layers), Z0 and excitation. A value that only the
designer changed can be kept, everything else comes from the layout. "kept" in the port map is a change that the designer
has decided to keep: it is not asked about again, unless the layout changed the same value.

Port numbers always are those of the layout, because the port map and Create Circuit go by them.
"""
import json
import os

from .modelcheck import linked_scripts, script_ports
from .ports import PortSettings
from .simcfg import port_entry, read_simcfg

REMOVED = "removed"                             # "kept" of a port that is in the layout but not in the model
KEYS = ("connection", "port_Z0", "voltage")
# the answers: the changes stay in this model / go into the layout, as far as it can have them / are dropped
KEEP, TAKE, DROP = "keep", "take", "drop"


def values_of(entry):
    """{key: value} of a port as the .simcfg has it, None for no port"""
    if entry is None:
        return None
    layers = [entry.get(key) or None for key in ("from_layername", "to_layername", "target_layername")]
    voltage = entry.get("voltage", 1)
    return {"connection": (str(entry.get("direction") or "").upper(), *layers),
            "port_Z0": float(f"{float(entry.get('port_Z0', 50)):g}"),
            "voltage": None if voltage is None else float(voltage)}


def _same(key, a, b):
    if key == "voltage" and None in (a, b):     # an older port map only says that the port is excited
        return (a is None or a != 0) and (b is None or b != 0)
    return a == b


def _merge(key, exported, model, layout):
    """(value, conflict): the model's value if the designer changed it, else the layout's; conflict: the layout has
    changed it too, to something else"""
    if key == "connection" and len({"Z" in value[0] for value in (exported, model, layout)}) == 1:
        # the same kind of port in all three: direction and layers are two changes
        direction, first = _merge("direction", exported[0], model[0], layout[0])
        layers, second = _merge("layers", exported[1:], model[1:], layout[1:])
        return (direction, *layers), first or second
    if _same(key, model, exported):
        return layout, False
    return model, not _same(key, layout, exported) and not _same(key, layout, model)


def same_port(a, b):
    return a is b if None in (a, b) else all(_same(key, a[key], b[key]) for key in KEYS)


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


def _saved_ports(base, simcfg):
    """The ports of the model as saved last. After Create Model, setupEM edits the model script, and Save writes only that:
    then the linked script counts. Only if it was saved after the last export and after the .simcfg: an older script has
    the ports of an export before, not changes of the designer."""
    def saved(path):
        return os.stat(path).st_mtime_ns

    newest = max(saved(base + "_portmap.json"), saved(base + ".simcfg"))
    scripts = [path for path in linked_scripts(simcfg, base + ".simcfg") if os.path.isfile(path) and saved(path) > newest]
    for path in sorted(scripts, key=saved, reverse=True):
        ports = script_ports(path, base + ".gds")
        if ports:
            return ports
    return simcfg.get("ports")


class Previous:
    """The last export with this name (base: path without extension), and what became of its ports in the .simcfg."""

    def __init__(self, base):
        self.gds = base + ".gds"
        self.cell = None
        self.rows = {}              # {port layer in the layout: row of the port map}
        self.model = {}             # {port layer in the layout: its entry in the .simcfg or the model script}
        self.changed = []           # port layers in the layout whose ports are not as exported
        self.lost = []              # texts: changes that no export can keep
        try:
            with open(base + "_portmap.json", encoding="utf-8") as f:
                portmap = json.load(f)
            rows = {int(row["layout_layer"]): row for row in portmap["ports"]}
            simcfg = read_simcfg(base + ".simcfg")
            entries = _saved_ports(base, simcfg) if simcfg else None
            if not entries:         # no settings file, or one without any port: nothing that somebody changed
                return
            by_layer = {int(entry["source_layernum"]): entry for entry in entries}
            layers = {int(row["layer"]): layer for layer, row in rows.items()}
            model = {layers[layer]: entry for layer, entry in by_layer.items() if layer in layers}
            changed = [layer for layer, row in rows.items()
                       if not same_port(values_of(_exported(row)), values_of(model.get(layer)))]
            numbers = [(int(rows[layer]["port"]), int(entry["portnumber"])) for layer, entry in model.items()]
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return                  # no port map, or files that nobody can read: as for a first export
        self.rows, self.model, self.changed = rows, model, sorted(changed)
        self.cell = (portmap.get("source") or {}).get("cell")
        renumbered = [f"{old} is now {new}" for old, new in sorted(numbers) if old != new]
        if renumbered:
            self.lost.append(f"port numbers ({', '.join(renumbered)}): an export numbers the ports as in the layout. For one "
                             "port on several layers, draw its shapes on one port layer")
        self.lost += [f"port {entry['portnumber']} on layer {layer}: the last export has no port shape there"
                      for layer, entry in sorted(by_layer.items()) if layer not in layers]

    def exported(self, layer):
        """The values of a port in the last export, None if it was left out"""
        return values_of(_exported(self.rows[layer]))

    def exported_ports(self):
        """The ports of the last export as a .simcfg has them, None if that is not known (no port map, or one of the
        versions up to 0.9.1)"""
        if not self.rows or any("exported" not in row for row in self.rows.values()):
            return None
        return [{**row["exported"], "portnumber": row["port"], "source_layernum": row["layer"]}
                for row in self.rows.values() if row["exported"] is not None]

    def texts(self):
        """All changes as lines, without a new export to compare them with (a split region)"""
        return [change_text(int(self.rows[layer]["port"]), self.exported(layer), values_of(self.model.get(layer)))
                for layer in self.changed] + self.lost

    def new_layers(self, new_boxes, old_boxes, cell):
        """{old port layer in the layout: the layer of the same port now} for the changed ports. The ports can have
        other layers now (Renumber Ports), so a port is found by its shapes: new_boxes {layer now: set of boxes},
        old_boxes {layer in the exported GDS: set of boxes}. A port that was moved is found by its layer, if no other
        port has got that layer. cell: the name of the cell; in another one, a layer number says nothing."""
        found = {}
        for layer, row in self.rows.items():
            boxes = old_boxes.get(int(row["layer"]))
            same = [new for new, there in new_boxes.items() if boxes and there == boxes]
            if len(same) > 1:           # via ports on top of each other
                same = [layer] if layer in same else []
            if same:
                found[layer] = same[0]
        taken = set(found.values())
        if self.cell in (None, cell):
            found.update({layer: layer for layer in self.changed
                          if layer not in found and layer in new_boxes and layer not in taken})
        return {layer: found[layer] for layer in self.changed if layer in found}


class Change:
    """One changed port. layer: its port layer in the layout now; wanted: its values in the model, None if it was removed
    there."""

    def __init__(self, layer, number, exported, model, layout, kept, device=False):
        self.layer, self.number, self.exported, self.layout, self.device = layer, number, exported, layout, device
        self._model, self._kept = model, kept
        if model is None or exported is None or layout is None:
            self.wanted = model
            self.conflict = not same_port(exported, layout) and not same_port(model, layout)
        else:
            merged = {key: _merge(key, exported[key], model[key], layout[key]) for key in KEYS}
            self.wanted = {key: value for key, (value, _) in merged.items()}
            self.conflict = any(conflict for _, conflict in merged.values())
        self.is_new = self.conflict or not (kept == REMOVED if model is None else
                                            isinstance(kept, dict) and same_port(values_of(kept), model))
        self.obsolete = same_port(self.wanted, layout)      # the layout has the same now

    def compared_with(self, layout):
        """The same change after the layout has got other values"""
        return Change(self.layer, self.number, self.exported, self._model, layout, self._kept, self.device)

    def text(self):
        return change_text(self.number, self.layout, self.wanted, self.exported if self.conflict else False, self.device)

    def entry(self, number, layer):
        """The port as the .simcfg gets it"""
        direction, from_layer, to_layer, target = self.wanted["connection"]
        voltage = self.wanted["voltage"]
        return port_entry(number, layer, direction, target, from_layer, to_layer, self.wanted["port_Z0"],
                          1.0 if voltage is None else voltage)

    def settings(self):
        """The port as the layout gets it"""
        direction, from_layer, to_layer, target = self.wanted["connection"]
        voltage = self.wanted["voltage"]
        return PortSettings(direction, from_layer or "", to_layer or "", target or "", self.wanted["port_Z0"],
                            1.0 if voltage is None else voltage)


def _connection(value):
    direction, from_layer, to_layer, target = value
    return f"via {from_layer} -> {to_layer} ({direction})" if "Z" in direction else f"in-plane {direction} on {target}"


def _value(key, value, other):
    if key == "connection":
        return f"direction {value[0]}" if other is not None and value[1:] == other[1:] else _connection(value)
    if key == "port_Z0":
        return f"Z0 {value:g} Ohm"
    return "excited" if value in (None, 1) else f"voltage {value:g}" if value else "not excited"


def change_text(number, layout, model, before=False, device=False):
    """'port 2: Z0 75 Ohm, the layout has Z0 50 Ohm'. before: the port as exported last time, if the layout has changed
    it too, else False. device: the port of a replaced device."""
    if model is None:
        text = "removed, the layout has it"
    elif layout is None:
        text = f"{_connection(model['connection'])}, the layout has no settings for it"
    else:
        parts = []
        for key in KEYS:
            if not _same(key, model[key], layout[key]):
                parts.append(f"{_value(key, model[key], layout[key])}, the layout has {_value(key, layout[key], model[key])}")
                if before and not _same(key, before[key], layout[key]):
                    parts[-1] += f" now, before it was {_value(key, before[key], layout[key])}"
                if device and key == "connection":
                    parts[-1] += " (a device is connected here: Create Circuit needs the layout's direction)"
        text = "; ".join(parts)
    return f"port {number}: {text}"


def split_changes(gds_path):
    """{settings file name: [texts]} of the ports changed in the settings files of a split region, the whole region's and
    those of its pieces. Its export writes all ports again, it can't keep a change."""
    base = os.path.splitext(gds_path)[0]
    folder = base + "_pieces"
    bases = [base] + [os.path.join(folder, name[:-len("_portmap.json")]) for name in
                      (sorted(os.listdir(folder)) if os.path.isdir(folder) else ()) if name.endswith("_portmap.json")]
    found = {os.path.basename(path) + ".simcfg": Previous(path).texts() for path in bases}
    return {name: texts for name, texts in found.items() if texts}


def record(rows, from_layout, model, kept):
    """Write into the rows of the new port map what the next export compares with. from_layout: {port layer in the
    layout: .simcfg entry of the layout's port or None}, model: the same as written into the .simcfg, kept: {port layer in
    the layout: entry or REMOVED} of the changes that the designer keeps."""
    for row in rows:
        layer = row["layout_layer"]
        entry = from_layout[layer]
        row["exported"] = None if entry is None else {key: entry[key] for key in entry
                                                      if key not in ("portnumber", "source_layernum")}
        row["in_simcfg"] = model[layer] is not None
        if layer in kept:
            row["kept"] = kept[layer]


def question(changes, lost, name):
    """(text, details, buttons) before the export writes over changes that the designer has not decided about. changes:
    [Change], lost: texts, name: the .simcfg. buttons: [(label, answer)], the first one is the default."""
    lines = [change.text() for change in changes]
    shown = "\n".join("- " + line for line in lines[:10]) + (f"\n- ... ({len(lines) - 10} more)" if len(lines) > 10 else "")
    gone = "This can't be kept:\n" + "\n".join("- " + line for line in lost[:10]) if lost else ""
    if not changes:
        return "Changes of the ports in setupEM get lost with this export.", gone, [("Export", KEEP)]
    help_text = (f"Keep for This Model: {name} keeps the changes, also at the next export. The layout stays as it is.\n\n"
                 "Take into Layout: the ports in the layout get them. What a layout can't have stays a change of this model: "
                 "a removed port, and the direction of a via port, which the export chooses.\n\n"
                 "Use Layout's Ports: the changes are lost.")
    return ("Ports of this model were changed in setupEM after the last export.",
            "\n\n".join(part for part in (shown, gone, help_text) if part),
            [("Keep for This Model", KEEP), ("Take into Layout", TAKE), ("Use Layout's Ports", DROP)])


def split_question(changed):
    """question() for a split region. changed: from split_changes"""
    lines = [f"- {name}, {text}" for name, texts in changed.items() for text in texts]
    return ("Ports of this split region were changed in setupEM after the last export.",
            "\n".join(lines[:12]) + (f"\n- ... ({len(lines) - 12} more)" if len(lines) > 12 else "") +
            "\n\nThe export of a split region always takes the ports of the layout. To keep these changes, make them in the "
            "layout first.", [("Use Layout's Ports", DROP)])


def describe_port_changes(result):
    """For the status line after an export (result: "port_changes" of export_em), '' if there is nothing to say"""
    parts = [f"{len(result['kept'])} port change(s) of this model kept"] if result["kept"] else []
    if result["layout"]:
        parts.append(f"{len(result['layout'])} port(s) changed in the layout")
    return "".join("; " + part for part in parts)
