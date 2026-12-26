"""The workflow without the GUI: the export, its checks and the panel's state, as data. pya and the standard library
only, so gui.py, the batch tests and the headless CLI (cli.py) share one implementation.

Nothing here reads or writes the settings file (~/.klayout_em_export.json) or the layout's meta info: the caller
passes the stackup, the ground marks (seeds) and the technology."""
import json
import os
import re

import pya

from .connectivity import check_ground, net_labels, port_net_names, port_nets
from .devices import device_shapes, find_devices, mark_replaced, orphaned_tags, unconnected_terminals
from .boundary import port_wall_sides
from .export import EM_REGION, PORT_LAYERS, export_flat   # noqa: F401  (EM_REGION is this module's public name for it)
from .gds_entries import model_entries
from .port_changes import DROP, KEEP, REMOVED, TAKE, Change, Previous, record, values_of
from .ports import (check_ports, collect_ports, device_of, export_directions, export_numbering, export_port_numbers,
                    export_properties, is_complete, port_map, ports_of, simcfg_ports)
from .regions import PIECE_KEY
from .simcfg import em_export_purposes, own_setup_files, read_simcfg, update_variants, write_simcfg

# persisted layout meta info, saved with the layout (gui.py also mirrors it into the settings file)
META_STACKUP = "klayout_em_export.stackup"
META_OUTPUT = "klayout_em_export.output"
META_GROUND = "klayout_em_export.ground"    # JSON [[GDS layer, x, y], ...] in dbu: points in marked ground shapes


class NoUndo:
    """Stand-in for a LayoutView where none is (batch, CLI): devices.replace/unreplace and boundary.create_ports
    only need transaction, commit and add_missing_layers. A standalone LayoutView crashes on transaction in batch."""

    def transaction(self, text):
        pass

    def commit(self):
        pass

    def add_missing_layers(self):
        pass


def _clip(layout, box):
    """box (DBox in µm, or None) in dbu."""
    return None if box is None else box.to_itype(layout.dbu)


def layout_devices(layout, cell, stackup, technology):
    """(devices, unknown) of cell for the technology module, with the replaced ones marked."""
    devices, unknown = find_devices(layout, cell, stackup, technology)
    return mark_replaced(layout, cell, devices), unknown


def metals_not_in_stackup(layout, cell, stackup, technology):
    """Names of the technology's wiring metals (WIRING_METALS, none for the generic technology) that cell draws
    (datatype 0, anywhere in the cell) but the stackup does not read: their shapes would be left out of the model
    without a word. A sign of a stackup for another technology or layer set."""
    read = set(stackup.gds_layers())
    missing = []
    for name, number in getattr(technology, "WIRING_METALS", ()):
        if number in read:
            continue
        li = layout.find_layer(number, 0)
        if li is not None and not cell.bbox(li).empty():
            missing.append(name)
    return missing


def stackup_warning(missing, stackup=None):
    """The text for metals_not_in_stackup's result, or None. With the stackup: if it has these metals under their name
    (or the name with _2, _3, ...) on other numbers, it is the combined stackup of an assembly of dies, made by
    chiplet_xml_composer, and the layout one of the dies: the text says so and what to do."""
    if not missing:
        return None
    moved = []
    for name in missing:
        layer = None if stackup is None else next(
            (l for l in stackup.layers if l.name == name or re.fullmatch(re.escape(name) + r"_\d+", l.name or "")), None)
        if layer is not None:
            moved.append(f"{layer.name} on {layer.layer}")
    if moved:
        return (f"{', '.join(missing)} drawn in the layout, but this stackup has them on other numbers "
                f"({', '.join(moved[:2])}): the combined stackup of an assembly of dies, which only the assembly layout "
                "fits. For this die's own layout, choose its own stackup; for the assembly, open the layout saved with "
                "this stackup")
    return (f"{', '.join(missing)} drawn in the layout but not in this stackup (a stackup for another technology?): "
            "left out of the model")


def region_ports(layout, cell, stackup, box=None, selection=None):
    """{layer: Port} of the export region: the ports of a completed selection, else those inside box (DBox, µm), else
    all of cell."""
    if selection is not None:
        return ports_of(layout, cell, selection.ports, stackup=stackup)
    return collect_ports(layout, cell, _clip(layout, box), stackup=stackup)


def devices_replaced_elsewhere(layout_file):
    """Whether the layout of layout_file is made from designs, so that its device ports have no devices in it: an
    exported EM model (a setupEM / setupThermal file of its own names it) or an assembly of dies (chiplet_xml_composer
    wrote its layer names next to it; each die's devices were replaced in the die's own layout)."""
    from .layernames import layer_file
    return bool(layout_file) and (bool(own_setup_files(layout_file)) or layer_file(layout_file) is not None)


def export_checks(layout, cell, stackup, ports, devices, seeds=(), box=None, layout_file=None):
    """What the export dialog reports before the export, as data:
    problems: port problems, shorts, unconnected device terminals, orphaned device ports (texts; not the ports of
    devices replaced in the designs a layout_file is made from, see devices_replaced_elsewhere);
    left_out: layout port numbers without complete settings (exported as shapes, not in the .simcfg);
    renumbered: [(exported number, layout number)] if the export renumbers, else [];
    numbering_error: why the export is not possible (too many ports), else None."""
    problems = check_ports(ports, stackup)
    check = check_ground(layout, cell, stackup, _clip(layout, box), seeds, ports)
    problems += [f"port {n}: both ends are on the same net (short circuit)" for n in check.shorted]
    problems += [f"{t} of {d.pcell} {d.id.split('@')[0]} is not connected to any wiring"
                 for d, t in unconnected_terminals(layout, devices, check)]
    problems += [f"ports of {i.split('@')[0]}: that device is no longer there (moved or deleted); Undo Replace, "
                 "then Replace All" for i in sorted(orphaned_tags(layout, cell, devices,
                                                                  devices_replaced_elsewhere(layout_file)))]
    result = {"problems": problems, "left_out": [ports[layer].number for layer in sorted(ports)
                                                 if not is_complete(ports[layer])],
              "renumbered": [], "numbering_error": None}
    try:
        numbering = export_numbering(ports, stackup)
    except ValueError as e:
        result["numbering_error"] = str(e)
    else:
        numbers = export_port_numbers(numbering)
        pairs = sorted((numbers[old], ports[old].number) for old in numbering)
        if any(new != old for new, old in pairs):
            result["renumbered"] = pairs
    return result


def _port_boxes(items, dbu):
    """{port layer: set of the boxes (left, bottom, right, top) in µm} of [((layer, datatype), shape, trans, ...)]"""
    found = {}
    for (layer, _), shape, trans, *_ in items:
        box = shape.bbox().transformed(trans).to_dtype(dbu)
        found.setdefault(layer, set()).add(tuple(round(v, 4) for v in (box.left, box.bottom, box.right, box.top)))
    return found


def _exported_port_boxes(gds_path):
    """_port_boxes of the ports in an exported GDS, {} if it can't be read"""
    layout = pya.Layout()
    try:
        layout.read(gds_path)
        cells = layout.top_cells()
    except RuntimeError:
        return {}
    items = []
    for li in layout.layer_indexes() if cells else ():
        info = layout.get_info(li)
        if info.layer in PORT_LAYERS and info.datatype == 0:
            it = cells[0].begin_shapes_rec(li)
            while not it.at_end():
                items.append(((info.layer, 0), it.shape(), it.trans()))
                it.next()
    return _port_boxes(items, layout.dbu)


def _changed_ports(previous, layout, cell, ports, numbering, entries, gds_path):
    """([Change], [text]) of the ports that the designer changed in the .simcfg after the last export (previous:
    port_changes.Previous), and of the changes that can't be kept. entries: {port layer: .simcfg entry of the layout's
    port}. Reads gds_path, so it must still be the last export."""
    lost = list(previous.lost)
    if not previous.changed:
        return [], lost
    items = [((port.layer, 0), shape, trans) for port in ports.values() for shape, trans, _ in port.items]
    places = previous.new_layers(_port_boxes(items, layout.dbu), _exported_port_boxes(gds_path), cell.name)
    numbers = export_port_numbers(numbering)
    changes = []
    for old in previous.changed:
        model, row = values_of(previous.model.get(old)), previous.rows[old]
        if old in places:
            layer = places[old]
            changes.append(Change(layer, numbers[layer], previous.exported(old), model, values_of(entries[layer]),
                                  row.get("kept"), device_of(ports[layer]) is not None))
        elif model is not None:
            lost.append(f"port {row['port']}: it is not in the exported layout any more")
    return sorted((change for change in changes if not change.obsolete), key=lambda change: change.number), lost


def export_em(layout, cell, stackup, gds_path, technology, box=None, selection=None, seeds=(), layout_file=None,
              ports=None, pieces=None, changed_ports=KEEP):
    """Export the region (selection: a completed selection.Selection, else box, a DBox in µm, else the whole cell)
    to gds_path, with <name>.simcfg and <name>_portmap.json next to it. technology: the tech module (its NAME goes
    into the port map, Create Circuit reads it). Returns a dict: gds, simcfg, portmap, cellname, ports (in the
    region), simcfg_ports (complete ones, in the .simcfg), kept_settings (setupEM's own settings kept),
    port_list (the .simcfg ports), purposes (the datatypes kept, em_export_purposes: the previous .simcfg's and those of
    the user's own setup files for layout_file), report (what export_flat kept and dropped), variants (the other
    settings files of this exported layout, updated or left as they are: simcfg.update_variants), notes (texts: what the
    GDS could not store, gds_entries), port_changes (see below).
    Raises ValueError if the ports can't be numbered (export_numbering).
    changed_ports: what happens to ports that were changed in the .simcfg after the last export (port_changes): KEEP,
    TAKE or DROP, or a function that gets ([Change], lost texts) and returns one of them, or None for no export: then
    export_em returns None, and nothing was written. The function is only called for something new. port_changes in the
    result: kept (texts), lost (texts), layout ({port layer: PortSettings} that the caller has to store in the layout,
    for TAKE: this export has them already). The exported GDS always has the ports of the layout, a kept change is only
    in the .simcfg.
    ports ({layer: Port}): the ports of this export, instead of all ports touching the region (a split region,
    export_pieces); only their layers are written then. pieces ([regions.Piece]): with ports, the pieces of the whole
    region, for its region boxes. Without pieces, the export is a piece, and its GDS gets no region box: setupEM
    (0.28.0, piece_set.ports_on_edge) takes the bounding box of all its shapes as the edge of the metal."""
    given = ports is not None
    if not given:
        ports = region_ports(layout, cell, stackup, box, selection)
    devices = layout_devices(layout, cell, stackup, technology)[0]
    remove = device_shapes(layout, devices, stackup)    # replaced devices: their shapes below the pins
    base = os.path.splitext(gds_path)[0]
    purposes = em_export_purposes(base + ".simcfg", layout_file)[0]

    def settle():
        numbering = export_numbering(ports, stackup)     # ports 1..N without gaps, see export_numbering
        check = check_ground(layout, cell, stackup, _clip(layout, box), seeds, ports)
        net_shapes = {}
        nets = port_nets(ports, check, net_shapes)
        # the designer's net labels (Cas_in, VCC, ...) become the pin names of Create Circuit
        labels = net_labels(layout, cell, set(check.metals), getattr(technology, "NET_LABEL_DATATYPES", None))
        net_names = port_net_names(ports, nets, net_shapes, labels)
        directions = export_directions(ports, nets, stackup)    # every via port: signal metal on the same end
        entries = {entry["source_layernum"]: entry for entry in simcfg_ports(ports, numbering, directions)}
        return numbering, nets, net_names, directions, {layer: entries.get(new) for layer, new in numbering.items()}
    # from_layout: {port layer in the layout: its .simcfg entry, None without complete settings}
    numbering, nets, net_names, directions, from_layout = settle()

    # ports that the designer changed in the .simcfg after the last export: not for a piece, see port_changes.split_changes
    previous, answer, to_layout = Previous(base), DROP if given else changed_ports, {}
    changes, lost = ([], previous.texts()) if given else \
        _changed_ports(previous, layout, cell, ports, numbering, from_layout, gds_path)
    if callable(answer):
        asked = lost or any(change.is_new for change in changes)
        answer = answer(changes, lost) if asked else KEEP
        if answer is None:
            return None
    if answer == TAKE:
        for change in changes:
            if change.wanted is not None:
                port = ports[change.layer]
                to_layout[change.layer] = (port.settings, port.conflict)
                port.settings, port.conflict = change.settings(), False
        numbering, nets, net_names, directions, from_layout = settle()
        for layer, (drawn, several) in list(to_layout.items()):
            settings = ports[layer].settings
            if layer in directions and drawn is not None and drawn.is_via:
                settings.direction = drawn.direction        # the export chooses it, whatever is drawn
            if drawn is not None and not several and drawn.encode() == settings.encode():
                del to_layout[layer]
            else:
                to_layout[layer] = settings
        changes = [change.compared_with(values_of(from_layout[change.layer])) for change in changes]
    model = dict(from_layout)       # the same for the .simcfg, None: not there
    kept = {}
    for change in changes if answer != DROP else ():
        if not change.obsolete:
            entry = None if change.wanted is None else change.entry(export_port_numbers(numbering)[change.layer],
                                                                    numbering[change.layer])
            model[change.layer], kept[change.layer] = entry, entry or REMOVED
    if answer == DROP and not given:
        lost += [change.text() for change in changes]
    port_list = sorted((entry for entry in model.values() if entry is not None), key=lambda entry: entry["portnumber"])
    # in-plane ports on the region's edge: those sides are port walls (ports made with Create Proposed Ports as
    # port walls, or drawn by hand there)
    region = (selection.bbox() if selection is not None else box.to_itype(layout.dbu) if box is not None
              else cell.bbox())
    walls = port_wall_sides(ports, region)
    # what a program needs that reads only the GDS: the ports as in the .simcfg, and the region box with the entries
    region_boxes, notes = [], []
    if (pieces or not given) and region.width() and region.height():
        entries, notes = model_entries("em", purposes, walls, stackup.path)
        region_boxes = ([(piece.box, [[PIECE_KEY, piece.name]] + entries) for piece in pieces] if pieces
                        else [(region, entries)])
    more = {"purposes": purposes, "port_layers": numbering, "remove": remove, "region_boxes": region_boxes,
            "port_properties": export_properties(ports, numbering, directions)}
    if selection is not None:
        result = export_flat(layout, cell, stackup, gds_path, selection=selection, **more)
    else:
        result = export_flat(layout, cell, stackup, gds_path, box=box, numbered_ports_only=given, **more)
    simcfg_before = read_simcfg(base + ".simcfg")
    # a port wall without a port stops gds2palace: not in the .simcfg if the designer has removed its ports there
    model_walls = port_wall_sides({layer: port for layer, port in ports.items() if kept.get(layer) != REMOVED}, region)
    updated = write_simcfg(base + ".simcfg", gds_path, stackup.path, result.cellname, ports=port_list, purpose=purposes,
                           port_walls=model_walls)
    # the other settings files of this exported layout; not for a piece, whose file setupEM makes from the region's
    variants = {"updated": [], "left": []} if given else update_variants(
        base + ".simcfg", simcfg_before,
        (previous.exported_ports(), sorted((entry for entry in from_layout.values() if entry is not None),
                                           key=lambda entry: entry["portnumber"]), walls))
    from .thermal import export_source      # not at the top: thermal imports this module
    portmap = port_map(ports, numbering, devices, nets, directions, technology.NAME, net_names,
                       export_source(layout_file, cell, region.to_dtype(layout.dbu) if box is not None or
                                     selection is not None else None))
    record(portmap["ports"], from_layout, model, kept)
    with open(base + "_portmap.json", "w") as f:
        json.dump(portmap, f, indent=2)
    return {"gds": gds_path, "simcfg": base + ".simcfg", "portmap": base + "_portmap.json",
            "cellname": result.cellname, "ports": len(ports), "simcfg_ports": len(port_list),
            "kept_settings": updated, "port_list": port_list, "purposes": list(purposes), "report": result.report(),
            "port_walls": model_walls, "variants": variants, "notes": notes,
            "port_changes": {"kept": [change.text() for change in changes if change.layer in kept], "lost": lost,
                             "layout": to_layout}}
