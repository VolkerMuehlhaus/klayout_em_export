"""Thermal export: the region as a model for setupThermal / gds2palace's Elmer thermal mode.

The PDK devices stay as drawn, since their metal, contacts and vias conduct heat. Each device in the region gets one
heat source: its heat area (the technology's heat_area, for IHP the PDK's HeatTrans/HeatRes shapes) on a marker
layer of its own, in the z range of the stackup layer the technology gives for it (heat_target). One power per device: gds2palace
spreads a source's power over all its polygons by volume, so a device's fingers share it by area. Devices that
dissipate no power (the technology's is_heat_source, for IHP the MOS capacitors and the varactor) get none.

Resistors can be left out as heat sources (resistors=False; the technology's is_resistor): for a chip with many
resistors of little power, where each one costs model size and time but changes no temperature. They then get no
heat source, and their polysilicon (heated body and heads) is not drawn; their metal and contacts stay as drawn.

A resistor's polysilicon outside its heated body (the heads under the contacts, without the contacts' footprints) is
drawn on the stackup's heat target layer for resistors as plain, unheated geometry (the technology's unheated_poly and
UNHEATED_TARGET): it carries heat from the body into the contacts. Only with a stackup that has that layer; with an
older one, whose resistors heat Activ, it is left out.

An npn13G2's emitter is connected to Metal1 directly over its emitter windows, without Cont: they are drawn on the
stackup's contact layer, next to the layout's own contacts (the technology's emitter_contacts and
EMITTER_CONTACT_TARGETS: the first of these layers that the stackup has), so the heat has that path up into the
wiring.

For a coarse thermal model (gds2palace's device_heat_sources = 'coarse'), the map also gives each device that has one
its footprint (the technology's footprint_area and FOOTPRINT_TARGET): the rectangle that replaces its heat shapes in
such a model. The GDS and the .tsimcfg don't change: gds2palace builds the footprints from the map.

Boundaries (constant temperatures) are chosen in setupThermal, since no default fits every assembly. The export
writes the region outline on the first marker layer, as geometry a boundary can use, and a constant-temperature row on
it without a target layer: a placeholder that setupThermal lists and refuses to mesh until the target is chosen.

Writes <name>.gds, <name>.tsimcfg (setupThermal) and <name>_thermalmap.json: which device each heat source layer
belongs to, for the powers from a circuit simulation and the temperatures back. With an LVS database, each heat
source gets the name of its schematic instance (lvs.py). An export again keeps setupThermal's own settings, the
boundaries, and the power and instance name of every device that is still in the region.
"""
import copy
import hashlib
import json
import os

import pya

from .devices import REF_NAME, take_ids
from .export import PORT_LAYERS, export_flat
from .lvs import assign_names, read_lvs_devices
from .pipeline import EM_REGION, _clip, layout_devices
from .ports import settings_of
from .simcfg import follow_files, merged_purposes, own_setup_files

FIRST_LAYER = 201           # marker layers: the region outline, then one per heat source, skipping stackup layers
MAP_FORMAT = 1
MAP_NOTE_NO_RESISTORS = "resistors = false: the export left the resistors out (no heat source, polysilicon not drawn). "
MAP_NOTE = ("layer = marker layer of the heat source in the exported GDS and the .tsimcfg; device = the layout "
            "device (pcell name@x,y in dbu of its cell); instance = its name in the schematic (from LVS), if known, "
            "lvs_name = the same as in the LVS database (no element letters, upper case). "
            "area_um2 = heat area; heat_area_from: shapes (the PDK's heat shapes), rule (none drawn, e.g. an older "
            "PDK: the same rectangles from the device's layers) or bbox (the device's bounding box: a larger area, a "
            "lower peak temperature); from_pdk = not bbox. "
            "outline_layer: the region outline, for boundaries chosen in setupThermal. "
            "unheated_poly_um2 = a resistor's polysilicon outside its heated body (the heads, without the contacts), "
            "drawn unheated on its target layer; 0 when not drawn (other devices, or a stackup without that layer). "
            "emitter_contact_um2 = an npn's emitter windows, drawn on the stackup's contact layer (the "
            "emitter's direct connection to Metal1), emitter_contact_layer = that layer; 0 and null when not drawn "
            "(other devices, or a stackup without a contact layer). footprint (only devices with one) = the rectangle that replaces the heat shapes in a coarse "
            "thermal model: rect_um in the exported GDS's coordinates, target_layer, from: shape (a shape the PDK "
            "draws, for IHP TRANS) or bbox (the heat shapes' bounding box grown to a minimum size); cut_by_region "
            "only when the region cut it (no coarse model for that device). "
            "source = the layout this was exported from (file, cell, its size, time of change in seconds since "
            "1970 and SHA-256 when exported, the region in um or null for the whole cell, the plug-in version).")


def _stackup_numbers(stackup):
    """The layer numbers the stackup uses: drawn, derived and boundary layers."""
    return {l.layer for l in stackup.layers} | set(stackup.gds_layers()) | set(stackup.derived)


def marker_layers(stackup, count, start=FIRST_LAYER, avoid=()):
    """count layer numbers from start on that the stackup does not use (also not as derived or boundary layer), nor
    avoid (the user's own thermal markers in the layout)."""
    used = _stackup_numbers(stackup) | set(avoid)
    layers, number = [], start
    while len(layers) < count:
        if number not in used:
            layers.append(number)
        number += 1
    return layers


def layout_thermal_config(layout_file, exclude=()):
    """(path, data) of the layout's own setupThermal file: the newest .tsimcfg next to layout_file whose GdsFile is
    that file, not one of exclude (the export's own); (None, None) if there is none."""
    for path, data in own_setup_files(layout_file, (".tsimcfg",), exclude):
        if isinstance(data.get("thermal"), list):
            return path, data
    return None, None


def user_markers(layout, cell, stackup, box=None, layout_file=None, exclude=()):
    """The thermal markers already drawn in the layout, which the export keeps on their layers: ({layer: Region in
    dbu of the cell}, the layout's setupThermal file or None). A marker layer is a layer that the layout's own
    setupThermal file uses (a heat source or boundary row, any layer number), or a layer of the EM port range 201..299
    with shapes that have no EM port settings. Stackup layers and EM port shapes (with settings) are never markers;
    only datatype 0 and the shapes touching box (DBox in µm, None: whole cell) count."""
    config_path, config = layout_thermal_config(layout_file, exclude)
    configured = {t.get("source_layernum") for t in (config or {}).get("thermal", [])}
    stackup_layers = _stackup_numbers(stackup)
    clip = _clip(layout, box)
    markers = {}
    for li in layout.layer_indexes():
        info = layout.get_info(li)
        if info.datatype != 0 or info.layer in stackup_layers or \
                (info.layer not in configured and info.layer not in PORT_LAYERS):
            continue
        region = pya.Region()
        it = cell.begin_shapes_rec(li) if clip is None else cell.begin_shapes_rec_touching(li, clip)
        while not it.at_end():
            shape = it.shape()
            if (shape.is_polygon() or shape.is_box() or shape.is_path()) and settings_of(shape) is None:
                region.insert(shape.polygon.transformed(it.trans()))
            it.next()
        if clip is not None:
            region &= pya.Region(clip)
        if not region.is_empty():
            markers[info.layer] = region
    return markers, config_path if config is not None and set(markers) & configured else None


def marker_rows(markers, previous_cfg, layout_config, previous_markers=()):
    """(rows, any from the layout's file): the setupThermal rows (heat sources, boundaries) of the user's markers.
    A marker that the previous export already kept as the user's (previous_markers, from its map) takes its row from
    the export's previous .tsimcfg, which holds the user's changes since; else, or without a usable row there, from
    the layout's own setupThermal file. Not usable: a boundary without a target layer, i.e. the export's own
    placeholder, which an export from before the markers were kept wrote on what was its region outline then."""
    previous = {t.get("source_layernum"): t for t in (previous_cfg or {}).get("thermal", [])
                if t.get("type") == "source" or t.get("target_layername")}
    own = {t.get("source_layernum"): t for t in (layout_config or {}).get("thermal", [])}
    rows, from_layout = [], False
    for layer in sorted(markers):
        if layer in previous_markers and layer in previous:
            rows.append(dict(previous[layer]))
        elif layer in own:
            rows.append(dict(own[layer]))
            from_layout = True
    return rows, from_layout


def left_out_layers(layout, cell, stackup, box=None, markers=(), purposes=(0,)):
    """[(layer, datatype)] with shapes in the region that the thermal export leaves out: not a stackup layer with one
    of the purposes (datatypes), apart from EM ports, the user's markers and the plug-in's own layers."""
    kept = set(stackup.gds_layers())                                # with one of the purposes
    skipped = set(markers) | set(PORT_LAYERS) | {EM_REGION[0]}      # any datatype
    ref = stackup.layer(REF_NAME)
    if ref is not None:
        skipped.add(ref.layer)
    clip = _clip(layout, box)
    left_out = []
    for li in layout.layer_indexes():
        info = layout.get_info(li)
        if info.layer in skipped or info.layer in kept and stackup.reads(info.layer, info.datatype, purposes):
            continue
        it = cell.begin_shapes_rec(li) if clip is None else cell.begin_shapes_rec_touching(li, clip)
        if not it.at_end():
            left_out.append((info.layer, info.datatype))
    return sorted(left_out)


def heat_target(stackup, technology, device=None):
    """Name of the stackup layer that holds the heat sources, or None for a technology without devices. With a
    device: the first of the technology's layers for it (heat_targets) that the stackup has with a thickness, else
    the technology's HEAT_TARGET, as without a device (so a stackup without heat target layers still works).
    Raises ValueError if the stackup lacks HEAT_TARGET or it has no thickness (a heat source is a volume). Only the
    devices need it: a stackup without it (e.g. an interposer's) is fine for a region without devices."""
    name = getattr(technology, "HEAT_TARGET", None)
    if name is None:
        return None
    if device is not None and hasattr(technology, "heat_targets"):
        for own in technology.heat_targets(device):
            layer = stackup.layer(own)
            z = stackup.z_range(layer) if layer is not None else None
            if z is not None and z[2] > z[1]:
                return own
    layer = stackup.layer(name)
    if layer is None:
        raise ValueError(f"the stackup {os.path.basename(stackup.path)} has no layer {name}, which holds the heat "
                         "sources of the devices: choose a stackup with it")
    z = stackup.z_range(layer)
    if z is not None and z[2] <= z[1]:
        raise ValueError(f"{name} has no thickness in the stackup {os.path.basename(stackup.path)}: a heat source is "
                         "a volume and takes the thickness of its layer")
    return name


class HeatSource:
    def __init__(self, device, area, how, cut, target, unheated=None, emitter=None, footprint=None):
        self.device = device
        self.footprint = footprint  # (Box in dbu of the exported cell, how, cut by the region) or None
        self.unheated = unheated if unheated is not None else pya.Region()   # unheated poly (see the module doc)
        self.emitter = emitter if emitter is not None else pya.Region()      # emitter contacts (see the module doc)
        self.target = target        # stackup layer whose z range and material the heat source takes
        self.area = area            # Region in dbu of the exported cell
        self.how = how              # the technology's heat_area: 'shapes', 'rule' or 'bbox' (the device's bounding box)
        self.cut = cut              # partly outside the region: only the part inside is exported

    @property
    def from_pdk(self):
        return self.how != "bbox"


def heat_sources(layout, cell, stackup, technology, box=None, resistors=True):
    """The heat sources of the devices in cell whose heat area touches box (DBox in µm, None: whole cell). Raises
    ValueError if there are any and the stackup has no layer for them (heat_target); without devices, none needed.
    resistors=False: without the resistors (the technology's is_resistor), see the module doc."""
    devices = layout_devices(layout, cell, stackup, technology)[0]
    clip = _clip(layout, box)
    sources = []
    unheated_of = getattr(technology, "unheated_poly", None)
    emitter_of = getattr(technology, "emitter_contacts", None)
    footprint_of = getattr(technology, "footprint_area", None)
    footprint_target = getattr(technology, "FOOTPRINT_TARGET", None)
    if footprint_target is not None and stackup.layer(footprint_target) is None:
        footprint_of = None     # a stackup without the footprint's layer: no coarse model possible
    is_heat_source = getattr(technology, "is_heat_source", lambda device: True)
    is_resistor = getattr(technology, "is_resistor", lambda name: False)
    for device in sorted(devices, key=lambda d: (d.bbox.left, d.bbox.bottom, d.pcell)):
        if not is_heat_source(device):
            continue            # e.g. a MOS capacitor: no power
        if not resistors and is_resistor(device.pcell):
            continue            # left out on request
        area, how = technology.heat_area(layout, device)
        unheated = unheated_of(layout, device) if unheated_of else pya.Region()
        emitter = emitter_of(layout, device) if emitter_of else pya.Region()
        footprint = footprint_of(layout, device, area) if footprint_of else None
        if footprint is not None:
            box, footprint_how = footprint
            cut_footprint = clip is not None and not (clip.contains(box.p1) and clip.contains(box.p2))
            footprint = (box, footprint_how, cut_footprint)
        cut = False
        if clip is not None:
            inside = area & pya.Region(clip)
            if inside.is_empty():
                continue
            cut = inside.area() < area.area()
            area = inside
            unheated &= pya.Region(clip)
            emitter &= pya.Region(clip)
        sources.append(HeatSource(device, area, how, cut, None, unheated, emitter, footprint))     # target below
    missing = []
    for source in sources:
        try:
            source.target = heat_target(stackup, technology, source.device)
        except ValueError as e:
            missing.append(str(e))
    if missing:
        raise ValueError(f"{len(missing)} device(s) in the region need a layer for their heat sources: {missing[0]}")
    return sources


def footprint_summary(sources):
    """About the footprints of the heat sources (coarse thermal models): {'with': [device ids], 'without': [...],
    'from_bbox': [...] (the fallback, no shape drawn), 'cut': [...] (cut by the region: no coarse model),
    'touching': [[id, id], ...] (footprints that overlap or touch: gds2palace refuses a coarse model with them)}."""
    with_fp = [s for s in sources if s.footprint is not None]
    touching = []
    for i, a in enumerate(with_fp):
        for b in with_fp[i + 1:]:
            if a.footprint[0].touches(b.footprint[0]):
                touching.append([a.device.id, b.device.id])
    return {"with": [s.device.id for s in with_fp],
            "without": [s.device.id for s in sources if s.footprint is None],
            "from_bbox": [s.device.id for s in with_fp if s.footprint[1] == "bbox"],
            "cut": [s.device.id for s in with_fp if s.footprint[2]],
            "touching": touching}


def describe_footprints(summary):
    """Lines about the footprints for a tooltip or a report; none without footprints."""
    if not summary["with"]:
        return []
    lines = [f"Footprints for coarse thermal models: {len(summary['with'])} of "
             f"{len(summary['with']) + len(summary['without'])} heat sources"]
    if summary["from_bbox"]:
        lines.append("Footprint from the heat area's bounding box (no shape drawn): " + ", ".join(summary["from_bbox"]))
    if summary["cut"]:
        lines.append("Footprint cut by the region (detailed in a coarse model): " + ", ".join(summary["cut"]))
    if summary["touching"]:
        lines.append("Footprints that overlap or touch (no coarse model): "
                     + ", ".join(f"{a} / {b}" for a, b in summary["touching"]))
    return lines


def _footprint_row(source, target, dbu):
    box, how, cut = source.footprint
    row = {"rect_um": [round(v * dbu, 4) for v in (box.left, box.bottom, box.right, box.top)],
           "target_layer": target, "from": how}
    if cut:
        row["cut_by_region"] = True
    return row


def target_names(sources, default):
    """The target layers of the heat sources as text, e.g. 'HEAT_RESISTOR, HEAT_TRANSISTOR'; default without sources."""
    return ", ".join(sorted({s.target for s in sources})) or default


def _read_json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _previous(base):
    """From an earlier export to the same name: ({device id: power}, {device id: (instance, lvs_name)}, LVS database
    path, settings file data, the layers it kept as the user's markers)."""
    old_map = _read_json(base + "_thermalmap.json") or {}
    old_cfg = _read_json(base + ".tsimcfg")
    if not isinstance(old_cfg, dict) or old_cfg.get("application") != "setupThermal" or \
            not isinstance(old_cfg.get("saved_values"), dict):
        old_cfg = None
    instances = {row["device"]: (row["instance"], row.get("lvs_name")) for row in old_map.get("sources", [])
                 if row.get("instance")}
    return (device_powers(old_map.get("sources", []), old_cfg), instances, old_map.get("lvsdb"), old_cfg,
            set(old_map.get("user_markers") or ()))


def _is_source(row):
    return "SOURCE" in str(row.get("type", "")).upper()


def device_powers(map_rows, cfg):
    """{device id: power} of a setupThermal file, with the map (its "sources") of the export that the file is for."""
    power_of_layer = {t.get("source_layernum"): t.get("power") for t in (cfg or {}).get("thermal", []) if _is_source(t)}
    return {row["device"]: power_of_layer[row["layer"]] for row in map_rows
            if power_of_layer.get(row.get("layer")) is not None}


PLACEHOLDER_TEMP = 300.0     # K


def placeholder_boundary(layer):
    """The boundary row the export writes when there is none yet: the region outline at a constant temperature, with
    no target layer (the height of the fixed temperature), which only the user can choose."""
    return {"source_layernum": layer, "target_layername": "", "type": "constanttemp", "temp": PLACEHOLDER_TEMP}


def write_tsimcfg(path, gds_file, stackup_file, cellname, sources, previous_cfg=None, purpose=(0,),
                  outline_layer=None, user_rows=(), marker_layers=()):
    """Write path: the files, the cell, the purpose and the heat sources [(layer, target, power)]; from
    previous_cfg (an earlier setupThermal file) everything else, including the boundaries. user_rows: the rows of
    the user's own markers (marker_rows), written as they are; previous rows on the marker_layers are not kept.
    Without any boundary, a placeholder boundary on outline_layer (if given): constant temperature, no target layer
    yet."""
    data = previous_cfg or {"application": "setupThermal", "data_format": "1.0", "saved_values": {"unit": 1e-06}}
    data["saved_values"].update({
        "purpose": list(purpose),
        "GdsFile": os.path.abspath(gds_file).replace("\\", "/"),
        "SubstrateFile": os.path.abspath(stackup_file).replace("\\", "/"),
        "cellname": cellname,
    })
    data["thermal"] = thermal_rows(data, sources, outline_layer, user_rows, marker_layers)
    with open(path, "w") as f:
        json.dump(data, f, indent=4)


def thermal_rows(data, sources, outline_layer=None, user_rows=(), marker_layers=()):
    """The rows "thermal" of a setupThermal file (data) after an export, see write_tsimcfg."""
    user_layers = {t.get("source_layernum") for t in user_rows} | set(marker_layers)
    boundaries = [t for t in data.get("thermal", []) if not _is_source(t) and t.get("source_layernum") not in user_layers]
    rows = [{"source_layernum": layer, "target_layername": target, "type": "source", "power": power}
            for layer, target, power in sources] + list(user_rows) + boundaries
    if outline_layer is not None and all(map(_is_source, rows)):
        rows.append(placeholder_boundary(outline_layer))
    return rows


def update_variants(path, old_map, old_saved, map_rows, old_markers, markers, layout_config, outline_layer):
    """As simcfg.update_variants, for the other .tsimcfg files in the folder of path that read the same layout, e.g. the
    same devices with other powers. The heat sources move to the layers that their devices have now, with the powers
    of each file; its fixed temperatures stay. A device that is new gets 0 W.

    old_map, old_saved: the map and the saved_values of the export before this one (old_saved None: there was none).
    map_rows: the "sources" of the new map. old_markers, markers: the layers of the user's own markers then and now.
    Not changed: a file whose heat sources are on other layers than those of the previous export."""
    result = {"updated": [], "left": []}

    def places(rows):
        return {(row.get("layer"), row.get("target_layer") or old_map.get("target_layer")) for row in rows}

    old_rows = old_map.get("sources", [])
    moved = [(r.get("layer"), r["device"]) for r in old_rows] != [(r["layer"], r["device"]) for r in map_rows]
    new_saved = _read_json(path)["saved_values"]
    folder = os.path.dirname(os.path.abspath(path))
    for other, data in own_setup_files(new_saved["GdsFile"], (".tsimcfg",), exclude=(path,)):
        if data.get("application") != "setupThermal" or not isinstance(data.get("thermal"), list):
            continue
        own = {(t.get("source_layernum"), t.get("target_layername")) for t in data["thermal"]
               if _is_source(t) and t.get("source_layernum") not in old_markers | set(markers)}
        follows = old_saved is not None and own == places(old_rows)
        if not follows:
            if own != places(map_rows) and moved:
                result["left"].append(os.path.basename(other))
            continue
        before = copy.deepcopy(data)
        powers = device_powers(old_rows, data)
        sources = [(row["layer"], row["target_layer"], float(powers.get(row["device"], 0.0))) for row in map_rows]
        rows = thermal_rows(data, sources, outline_layer, marker_rows(markers, data, layout_config, old_markers)[0], markers)

        def ordered(thermal):
            return sorted(json.dumps(row, sort_keys=True) for row in thermal)
        if ordered(rows) != ordered(data["thermal"]):       # the order of the rows alone is no change
            data["thermal"] = rows
        follow_files(data["saved_values"], old_saved, new_saved, folder, folder)
        if data != before:
            with open(other, "w") as f:
                json.dump(data, f, indent=4)
            result["updated"].append(os.path.basename(other))
    return result


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def export_source(layout_file, cell, box):
    """The map's "source": the layout the export was made from, so that a later step (chiplet_xml_composer, which
    merges the thermal exports of an assembly's dies) can tell whether the export is still current. layout_file is
    None for a layout that was never saved; size, time and SHA-256 are those of the file when exported. The SHA-256
    still matches after a copy or a git checkout, which give the file a new time."""
    from . import __version__
    path = os.path.abspath(layout_file).replace("\\", "/") if layout_file else None
    stat = os.stat(layout_file) if layout_file and os.path.isfile(layout_file) else None
    return {"layout": path, "cell": cell.name, "size_bytes": stat.st_size if stat else None,
            "modified": round(stat.st_mtime, 3) if stat else None,
            "sha256": _sha256(layout_file) if stat else None,
            "region_um": [round(v, 4) for v in (box.left, box.bottom, box.right, box.top)] if box is not None else None,
            "plugin_version": __version__}


def export_thermal(layout, cell, stackup, gds_path, technology, box=None, lvsdb=None, layout_file=None,
                   resistors=True):
    """Export the region (box, a DBox in µm, else the whole cell) to gds_path, with <name>.tsimcfg and
    <name>_thermalmap.json next to it. lvsdb: an LVS database of the layout, for the schematic instance names (lvs.py);
    without it, the names of an earlier export are kept. layout_file: the layout's file, for its own setupThermal file
    (user_markers) and the map's "source" (export_source). resistors=False: no heat sources for resistors (see the module doc). The user's own thermal
    markers stay on their layers, with their rows. Returns a dict: gds, tsimcfg,
    thermalmap, cellname, sources (count), bounding_box (device ids with their bounding box as heat area), from_rule
    (device ids without PDK heat shapes, whose heat area comes from the PDK's rule), cut (device ids partly outside
    the region), footprints (footprint_summary), kept_settings, lvs (None without lvsdb, else named (count), unnamed, conflicts, outside, notes),
    markers ({layer: 'source', 'constanttemp' or None for a marker without a row}), markers_from (the layout's
    setupThermal file the rows came from, or None), left_out ([(layer, datatype)] not in the stackup), report, variants (the
    other .tsimcfg files of this exported layout, updated or left as they are: update_variants).
    Raises ValueError if the region has devices and the stackup no usable layer for their heat sources, or lvsdb is
    unusable."""
    sources = heat_sources(layout, cell, stackup, technology, box, resistors)
    try:
        target = heat_target(stackup, technology)
    except ValueError:
        target = None           # no devices in the region (else heat_sources raised): the stackup needs no such layer
    base = os.path.splitext(gds_path)[0]
    old_map = _read_json(base + "_thermalmap.json") or {}
    # a device keeps its power and name when KLayout gave its cell another name
    pcells = {row["device"]: row.get("pcell") for row in old_map.get("sources", [])}
    take_ids([s.device for s in sources], pcells, lambda device, i: pcells[i] == device.pcell)
    powers, instances, old_lvsdb, old_cfg, old_markers = _previous(base)
    old_saved = dict(old_cfg["saved_values"]) if old_cfg is not None else None      # write_tsimcfg changes old_cfg
    markers, markers_from = user_markers(layout, cell, stackup, box, layout_file, exclude=(base + ".tsimcfg",))
    layout_rows = _read_json(markers_from) if markers_from else None
    user_rows, from_layout = marker_rows(markers, old_cfg, layout_rows, old_markers)
    if not from_layout:
        markers_from = None         # no row came from the layout's own setupThermal file
    purposes = export_purposes(old_cfg, layout_thermal_config(layout_file, (base + ".tsimcfg",))[1], technology)
    left_out = left_out_layers(layout, cell, stackup, box, markers, purposes)
    lvs_report = None
    if lvsdb:
        lvs_devices, notes = read_lvs_devices(lvsdb, layout, cell)
        instances, lvs_report = assign_names(sources, lvs_devices, technology, layout.dbu)
        lvs_report.update(named=len(instances), notes=notes)
    else:
        lvsdb = old_lvsdb
    layers = marker_layers(stackup, len(sources) + 1, avoid=markers)
    outline_layer, source_layers = layers[0], layers[1:]
    clip = _clip(layout, box)
    extra = {(outline_layer, 0): pya.Region(clip if clip is not None else cell.bbox())}
    for layer, source in zip(source_layers, sources):
        extra[(layer, 0)] = source.area
    unheated_name = getattr(technology, "UNHEATED_TARGET", None)
    unheated_layer = stackup.layer(unheated_name) if unheated_name else None
    unheated = pya.Region()
    for source in sources:
        if source.target == unheated_name:         # not with an older stackup, whose resistors heat Activ
            unheated += source.unheated
    if unheated_layer is not None and not unheated.is_empty():
        extra[(unheated_layer.layer, 0 if unheated_layer.datatype is None else unheated_layer.datatype)] = unheated.merged()
    # added to the layout's own shapes on that layer (export_flat inserts extra after them)
    emitter_layer = next((layer for layer in map(stackup.layer, getattr(technology, "EMITTER_CONTACT_TARGETS", ()))
                          if layer is not None), None)
    emitter = pya.Region()
    if emitter_layer is not None:
        for source in sources:
            emitter += source.emitter
    if not emitter.is_empty():
        extra[(emitter_layer.layer, 0 if emitter_layer.datatype is None else emitter_layer.datatype)] = emitter.merged()
    for layer, region in markers.items():
        extra[(layer, 0)] = region
    ref = stackup.layer(REF_NAME)       # patches of an EM export's replaced devices: no part of a thermal model
    result = export_flat(layout, cell, stackup, gds_path, box=box, purposes=purposes, with_ports=False,
                         drop=(ref.layer,) if ref is not None else (), extra=extra)

    write_tsimcfg(base + ".tsimcfg", gds_path, stackup.path, result.cellname,
                  [(layer, s.target, float(powers.get(s.device.id, 0.0))) for layer, s in zip(source_layers, sources)],
                  previous_cfg=old_cfg, purpose=purposes, outline_layer=outline_layer, user_rows=user_rows,
                  marker_layers=markers)
    um2 = layout.dbu ** 2
    rows = [{"layer": layer, "device": s.device.id, "pcell": s.device.pcell,
             "params": {k: str(v) for k, v in s.device.params.items()},
             "bbox_um": [round(v * layout.dbu, 4) for v in (s.device.bbox.left, s.device.bbox.bottom,
                                                            s.device.bbox.right, s.device.bbox.top)],
             "area_um2": round(s.area.area() * um2, 6), "polygons": s.area.count(), "heat_area_from": s.how,
             "target_layer": s.target,
             "unheated_poly_um2": round(s.unheated.area() * um2, 6) if s.target == unheated_name else 0.0,
             "emitter_contact_um2": round(s.emitter.area() * um2, 6) if emitter_layer is not None else 0.0,
             "emitter_contact_layer": emitter_layer.name if emitter_layer is not None and not s.emitter.is_empty() else None,
             "from_pdk": s.from_pdk,
             "cut_by_region": s.cut, "instance": instances.get(s.device.id, (None, None))[0],
             "lvs_name": instances.get(s.device.id, (None, None))[1]}
            for layer, s in zip(source_layers, sources)]
    footprint_target = getattr(technology, "FOOTPRINT_TARGET", None)
    for row, s in zip(rows, sources):
        if s.footprint is not None:
            row["footprint"] = _footprint_row(s, footprint_target, layout.dbu)
    # the "resistors" entry only when they are left out: a map with them is as before
    thermal_map = {"note": MAP_NOTE if resistors else MAP_NOTE_NO_RESISTORS + MAP_NOTE, "format": MAP_FORMAT, "technology": technology.NAME,
                   "gds": os.path.basename(gds_path), "cellname": result.cellname, "target_layer": target,
                   "outline_layer": outline_layer, "lvsdb": lvsdb and os.path.abspath(lvsdb).replace("\\", "/"),
                   "user_markers": sorted(markers), "sources": rows}
    if not resistors:
        thermal_map["resistors"] = False
    thermal_map["source"] = export_source(layout_file, cell, box)
    with open(base + "_thermalmap.json", "w") as f:
        json.dump(thermal_map, f, indent=2)
    variants = update_variants(base + ".tsimcfg", old_map, old_saved, rows, old_markers, markers, layout_rows, outline_layer)
    return {"gds": gds_path, "tsimcfg": base + ".tsimcfg", "thermalmap": base + "_thermalmap.json",
            "cellname": result.cellname, "sources": len(sources), "resistors": bool(resistors),
            "bounding_box": [s.device.id for s in sources if not s.from_pdk],
            "from_rule": [s.device.id for s in sources if s.how == "rule"],
            "cut": [s.device.id for s in sources if s.cut], "kept_settings": old_cfg is not None,
            "lvs": lvs_report, "markers": marker_kinds(markers, user_rows), "markers_from": markers_from,
            "left_out": left_out, "footprints": footprint_summary(sources), "report": result.report(),
            "variants": variants}


def marker_preview(layout, cell, stackup, box, layout_file, gds_path, technology=None):
    """What an export to gds_path would keep and leave out, for the dialog and the panel: (markers {layer: kind, see
    marker_kinds}, where their rows come from (text), left_out [(layer, datatype)])."""
    base = os.path.splitext(gds_path)[0] if gds_path else None
    old_cfg, old_markers = _previous(base)[3:] if base else (None, set())
    exclude = (base + ".tsimcfg",) if base else ()
    markers, markers_from = user_markers(layout, cell, stackup, box, layout_file, exclude)
    rows, from_layout = marker_rows(markers, old_cfg, _read_json(markers_from) if markers_from else None,
                                    old_markers)
    purposes = export_purposes(old_cfg, layout_thermal_config(layout_file, exclude)[1], technology)
    origin = (os.path.basename(markers_from) if from_layout and markers_from else
              "the earlier export" if rows else None)
    return marker_kinds(markers, rows), origin, left_out_layers(layout, cell, stackup, box, markers, purposes)


def describe_markers(kinds, origin):
    """One line about the user's markers that the export keeps, e.g. '201 (heat source), 203 (boundary), rows from
    x.tsimcfg'."""
    words = {"source": "heat source", "constanttemp": "boundary", None: "no row yet, define it in setupThermal"}
    text = ", ".join(f"{layer} ({words[kind]})" for layer, kind in kinds.items())
    return text + (f", rows from {origin}" if origin and any(kinds.values()) else "")


def export_purposes(previous_cfg, layout_config, technology=None):
    """The datatypes the export keeps: the purposes of the export's previous .tsimcfg and of the layout's own
    setupThermal file together (e.g. [0, 4, 35] for CuPillar shapes on 41/35), (0,) without either, and always the
    technology's THERMAL_PURPOSES (IHP: Activ.mask on 20). Together, since an earlier export may have written only [0]
    before the layout's purposes were taken over."""
    return tuple(sorted(set(merged_purposes(previous_cfg, layout_config)) |
                        set(getattr(technology, "THERMAL_PURPOSES", (0,)))))


def marker_kinds(markers, rows):
    """{marker layer: 'source', 'constanttemp' or None (no row yet: to be defined in setupThermal)}."""
    kind = {t.get("source_layernum"): "source" if "SOURCE" in str(t.get("type", "")).upper() else "constanttemp"
            for t in rows}
    return {layer: kind.get(layer) for layer in sorted(markers)}
