"""The workflow without the GUI: the export, its checks and the panel's state, as data. pya and the standard library
only, so gui.py, the batch tests and the headless CLI (cli.py) share one implementation.

Nothing here reads or writes the settings file (~/.klayout_em_export.json) or the layout's meta info: the caller
passes the stackup, the ground marks (seeds) and the technology."""
import json
import os
import re

import pya

from . import tech
from .connectivity import check_ground, net_labels, port_net_names, port_nets
from .devices import (cut_device_text, cut_devices, device_shapes, devices_in, find_devices, mark_replaced,
                      orphaned_tags, touching_patches, unconnected_terminals)
from .boundary import port_wall_sides
from .export import EM_REGION, PORT_LAYERS, export_flat   # noqa: F401  (EM_REGION is this module's public name for it)
from .modelcheck import linked_scripts
from .port_changes import (DROP, KEEP, LastExport, change_text, entry_of, has_ports, is_via, mark_on, record, same_port,
                           settings_values, values_of, values_settings)
from .ports import (check_ports, collect_ports, export_directions, export_numbering, export_port_numbers,
                    export_properties, is_complete, port_map, ports_of, simcfg_ports)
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


def patch_warnings(layout, cell, stackup, box=None):
    """Texts about the REF patches in the region (box) that touch or overlap: the EM model gets one reference there."""
    return [f"REF patches of {a.split('@')[0]} and {b.split('@')[0]} touch: one shared reference in the EM model; "
            "try Undo Replace, then Replace All"
            for a, b in touching_patches(layout, cell, stackup, _clip(layout, box))]


def size_warnings(layout, cell, technology, box=None):
    """Texts about the PDK cells in the region (box: DBox, µm) that are drawn in another size than their parameters say
    (technology.wrong_size), one per size: the EM model has the drawn one."""
    wrong = {}
    for ci in cell.called_cells():
        found = technology.wrong_size(layout.cell(ci))
        if found is not None:
            wrong[ci] = found
    if not wrong:
        return []
    clip = _clip(layout, box)
    places = {}
    it = pya.RecursiveInstanceIterator(layout, cell) if clip is None else \
        pya.RecursiveInstanceIterator(layout, cell, clip, False)
    it.targets = list(wrong)
    while not it.at_end():
        ci = it.inst_cell().cell_index()
        if ci in wrong:
            center = layout.cell(ci).bbox().transformed(it.trans() * it.inst_trans()).center()
            places.setdefault(wrong[ci], []).append((center.x * layout.dbu, center.y * layout.dbu))
        it.next()
    size = lambda wl: f"{wl[0]:.5g} x {wl[1]:.5g} µm"
    texts = []
    for (name, stored, drawn, remedy), at in sorted(places.items()):
        x, y = min(at)
        texts.append(f"{len(at)} x {name} drawn with {size(drawn)}, but w x l is {size(stored)} (at {x:.2f}, {y:.2f}"
                     f"{', ...' if len(at) > 1 else ''}): the EM model gets the drawn size. The PDK can redraw a cell in a "
                     f"wrong size when the file is opened; {remedy}")
    return texts


def export_checks(layout, cell, stackup, ports, devices, seeds=(), box=None, layout_file=None, technology=None):
    """What the export dialog reports before the export, as data (devices: those of the whole cell, box: the region;
    technology: None = found from the layout):
    problems: port problems, shorts, unconnected device terminals, devices with only some of their ports in the region,
    touching REF patches, PDK cells drawn in a wrong size, orphaned device ports (texts;
    not the ports of devices replaced in the designs a layout_file is made from, see devices_replaced_elsewhere);
    left_out: layout port numbers without complete settings (exported as shapes, not in the .simcfg);
    renumbered: [(exported number, layout number)] if the export renumbers, else [];
    numbering_error: why the export is not possible (too many ports), else None."""
    problems = check_ports(ports, stackup)
    check = check_ground(layout, cell, stackup, _clip(layout, box), seeds, ports)
    problems += [f"port {n}: both ends are on the same net (short circuit)" for n in check.shorted]
    problems += [f"{t} of {d.pcell} {d.id.split('@')[0]} is not connected to any wiring"
                 for d, t in unconnected_terminals(layout, devices_in(devices, _clip(layout, box)), check)]
    problems += [cut_device_text(*cut) for cut in cut_devices(devices, ports)]
    problems += patch_warnings(layout, cell, stackup, box)
    problems += size_warnings(layout, cell, technology or tech.for_layout(layout)[0], box)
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


_boxes_read = {}            # {path of an exported GDS: (time and size, _port_boxes)}: the panel asks at each refresh


def _exported_port_boxes(gds_path):
    """_port_boxes of the ports in an exported GDS, {} if it can't be read"""
    try:
        stat = os.stat(gds_path)
    except OSError:
        return {}
    state = (stat.st_mtime_ns, stat.st_size)
    if gds_path in _boxes_read and _boxes_read[gds_path][0] == state:
        return _boxes_read[gds_path][1]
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
    if len(_boxes_read) > 50:
        _boxes_read.clear()
    _boxes_read[gds_path] = (state, _port_boxes(items, layout.dbu))
    return _boxes_read[gds_path][1]


def _places(last, layout, cell, ports):
    """LastExport.places of these ports. Reads the exported GDS, so it must still be that of the last export."""
    items = [((port.layer, 0), shape, trans) for port in ports.values() for shape, trans, _ in port.items]
    return last.places(_port_boxes(items, layout.dbu), _exported_port_boxes(last.gds), cell.name)


def _marks(ports, layout_values):
    """(marks, chosen) for port_changes.Model.next: the ports that the designer set in KLayout after an export, and what they
    set. For a via port with the direction that they saw: the one from the layout is chosen by the export."""
    marks = {layer: mark_on(port) for layer, port in ports.items()}
    marks = {layer: mark for layer, mark in marks.items() if mark}
    chosen = {layer: settings_values(ports[layer].settings) if ports[layer].settings and is_via(settings_values(ports[layer].settings))
              else layout_values[layer] for layer in marks}
    return marks, chosen


class ShownPort:
    """A port as the next export writes it, for the panel and the port settings. values: port_changes.values_of, None if it
    is not in the model; changed: text about what is different from the layout, else ''; model: the file name of its
    settings file; mark: for the port shapes, when the designer sets the port here."""

    def __init__(self, values, changed, model, mark):
        self.values, self.changed, self.model, self.mark = values, changed, model, mark

    @property
    def settings(self):
        return None if self.values is None else values_settings(self.values)


def shown_ports(layout, cell, ports, gds_path):
    """({port layer: ShownPort}, [files that this was read from]): ports ({layer: Port}) that the last export to gds_path
    wrote, with the values of its settings file. The other ones are as drawn."""
    base = os.path.splitext(gds_path)[0]
    files = [base + "_portmap.json", base + ".simcfg"]
    last = LastExport(base)
    model = last.model() if last and last.cell in (None, cell.name) else None
    if model is None:
        return {}, files
    files += [path for path in linked_scripts(read_simcfg(files[1]), files[1]) if os.path.isfile(path)]
    places = _places(last, layout, cell, ports)
    now = {}
    for layer, port in ports.items():
        values = settings_values(port.settings)
        then = last.exported(places[layer]) if layer in places else None
        if None not in (values, then) and is_via(values) and is_via(then) and values["connection"][1:] == then["connection"][1:]:
            values = {**values, "connection": then["connection"]}      # the direction that the export has chosen
        now[layer] = values if is_complete(port) else None
    planned = model.next(places, now, *_marks(ports, now))
    return {layer: ShownPort(planned[layer], change_text(planned[layer], now[layer]) if now[layer] or planned[layer] else "",
                             os.path.basename(files[1]), model.mark(places[layer])) for layer in ports if layer in places}, files


def export_em(layout, cell, stackup, gds_path, technology, box=None, selection=None, seeds=(), layout_file=None,
              ports=None, cut_ports=(), changed_ports=KEEP):
    """Export the region (selection: a completed selection.Selection, else box, a DBox in µm, else the whole cell)
    to gds_path, with <name>.simcfg and <name>_portmap.json next to it. technology: the tech module (its NAME goes
    into the port map, Create Circuit reads it). Returns a dict: gds, simcfg, portmap, cellname, ports (in the
    region), simcfg_ports (complete ones, in the .simcfg), kept_settings (setupEM's own settings kept),
    port_list (the .simcfg ports), purposes (the datatypes kept, em_export_purposes: the previous .simcfg's and those of
    the user's own setup files for layout_file), report (what export_flat kept and dropped), variants (the other
    settings files of this exported layout, updated or left as they are: simcfg.update_variants), port_changes (see below).
    Raises ValueError if the ports can't be numbered (export_numbering).
    changed_ports: ports that were changed in the .simcfg after the last export stay as they are there (KEEP,
    port_changes.next_values), or they are those of the layout again (DROP). port_changes in the result: kept, lost
    (texts). The exported GDS has the ports of the .simcfg.
    ports ({layer: Port}): the ports of this export, instead of all ports touching the region (a split region,
    export_pieces); only their layers are written then. None of them can be removed in the model, because the joined result
    needs them all. cut_ports: the port layers at the cuts between the pieces, they are always those of the layout."""
    given = ports is not None
    if not given:
        ports = region_ports(layout, cell, stackup, box, selection)
    devices = layout_devices(layout, cell, stackup, technology)[0]
    numbering = export_numbering(ports, stackup)     # ports 1..N without gaps, see export_numbering
    numbers = export_port_numbers(numbering)
    check = check_ground(layout, cell, stackup, _clip(layout, box), seeds, ports)
    net_shapes = {}
    nets = port_nets(ports, check, net_shapes)
    # the designer's net labels (Cas_in, VCC, ...) become the pin names of Create Circuit
    labels = net_labels(layout, cell, set(check.metals), getattr(technology, "NET_LABEL_DATATYPES", None))
    net_names = port_net_names(ports, nets, net_shapes, labels)
    remove = device_shapes(layout, devices, stackup)    # replaced devices: their shapes below the pins
    base = os.path.splitext(gds_path)[0]
    purposes = em_export_purposes(base + ".simcfg", layout_file)[0]
    directions = export_directions(ports, nets, stackup)    # every via port: signal metal on the same end
    entries = {entry["source_layernum"]: entry for entry in simcfg_ports(ports, numbering, directions)}
    # {port layer in the layout: its .simcfg entry as the layout gives it, None without complete settings}
    from_layout = {layer: entries.get(new) for layer, new in numbering.items()}
    layout_values = {layer: values_of(entry) for layer, entry in from_layout.items()}
    # in-plane ports on the region's edge: those sides are port walls (ports made with Create Proposed Ports as
    # port walls, or drawn by hand there)
    region = (selection.bbox() if selection is not None else box.to_itype(layout.dbu) if box is not None
              else cell.bbox())

    last, lost = LastExport(base), []
    marks, chosen = _marks(ports, layout_values)
    places = None

    def next_ports(model):
        """({port layer: .simcfg entry}, {port layer: values}) of a settings file after this export"""
        nonlocal places
        planned = dict(layout_values)
        if model is not None and changed_ports != DROP and (model.changed or marks):
            if places is None:
                places = _places(last, layout, cell, ports)
            planned = model.next(places, layout_values, marks, chosen)
        for layer in planned if given else ():
            if layer in cut_ports or planned[layer] is None:
                planned[layer] = layout_values[layer]
        entries = {layer: from_layout[layer] if same_port(values, layout_values[layer]) else
                   entry_of(numbers[layer], numbering[layer], values) for layer, values in planned.items() if values}
        return entries, planned

    def walls(planned):
        """A port wall without a port stops gds2palace: not for a port that the designer has removed in the model"""
        return port_wall_sides({layer: port for layer, port in ports.items()
                                if planned[layer] is not None or layout_values[layer] is None}, region)

    def port_list_of(entries):
        return sorted(entries.values(), key=lambda entry: entry["portnumber"])

    model = last.model()
    if given and model is not None and changed_ports != DROP:
        lost += [f"port {last.numbers[old]}: removed in the model, but a split region needs all its ports"
                 for old in last.rows if last.exported(old) and old not in model.ports]
    in_model, planned = next_ports(model)
    if model is not None:
        lost += model.lost
    texts = {layer: change_text(planned[layer], layout_values[layer]) for layer in planned}
    kept = [f"port {numbers[layer]}: {texts[layer]}" for layer in sorted(texts, key=numbers.get) if texts[layer]]
    port_list, model_walls = port_list_of(in_model), walls(planned)
    simcfg_before = read_simcfg(base + ".simcfg")
    # the other settings files of this layout, each with the changes in it; before the GDS is written, see _places
    others = {}
    for path, data in [] if given else own_setup_files(gds_path, (".simcfg",), exclude=(base + ".simcfg",)):
        other = last.model(path)
        if other is None and not last.has_ports(data) and not has_ports(data, from_layout):
            continue
        in_other, planned_other = next_ports(other)
        others[os.path.normcase(os.path.abspath(path))] = port_list_of(in_other), walls(planned_other)

    more = {"purposes": purposes, "port_layers": numbering, "remove": remove, "port_properties": export_properties(
        ports, directions, {layer: in_model.get(layer) for layer in texts if texts[layer]})}
    if selection is not None:
        result = export_flat(layout, cell, stackup, gds_path, selection=selection, **more)
    else:
        result = export_flat(layout, cell, stackup, gds_path, box=box, numbered_ports_only=given, **more)
    from .thermal import export_source      # not at the top: thermal imports this module
    portmap = port_map(ports, numbering, devices, nets, directions, technology.NAME, net_names,
                       export_source(layout_file, cell, region.to_dtype(layout.dbu) if box is not None or
                                     selection is not None else None))
    ports_id = record(portmap, from_layout, in_model)
    updated = write_simcfg(base + ".simcfg", gds_path, stackup.path, result.cellname, ports=port_list, purpose=purposes,
                           port_walls=model_walls, ports_id=ports_id)
    # not for a piece, whose file setupEM makes from the region's
    variants = {"updated": [], "left": []} if given else update_variants(
        base + ".simcfg", simcfg_before, lambda path: others.get(os.path.normcase(os.path.abspath(path))),
        not last or not last.wrote(from_layout))
    with open(base + "_portmap.json", "w") as f:
        json.dump(portmap, f, indent=2)
    return {"gds": gds_path, "simcfg": base + ".simcfg", "portmap": base + "_portmap.json",
            "cellname": result.cellname, "ports": len(ports), "simcfg_ports": len(port_list),
            "kept_settings": updated, "port_list": port_list, "purposes": list(purposes), "report": result.report(),
            "port_walls": model_walls, "variants": variants, "port_changes": {"kept": kept, "lost": lost}}
