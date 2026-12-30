"""KLayout menu: Tools > EM Export.

One stackup per layout, chosen once (menu, port dialog or export dialog) and used by every step. It is stored in the
layout's meta info, so it is saved with the layout, and as the default for new layouts.
"""
import copy
import html
import json
import os
import shutil
import subprocess

import pya

from .export import PORT_LAYERS, marker_box
from .locate import create_layers, drawn_metals, metals_at, via_layers
from .pipeline import EM_REGION, META_GROUND, META_OUTPUT, META_STACKUP, export_checks, export_em
from .ports import DIRECTIONS, PROP_KEY, SET_KEY, PortSettings, check_ports, collect_ports, ports_of, settings_of
from .selection import Selection
from . import layernames, pipeline
from .port_changes import describe_port_changes, is_via
from .simcfg import describe_variants, em_export_purposes, own_setup_files
from .layers import polygon_at, region as layer_region
from .stackup import Stackup, key_text
from .thermal import (describe_footprints, describe_markers, export_thermal, footprint_summary, heat_sources,
                      heat_target, marker_preview, target_names)

# remembered choices; KLAYOUT_EM_EXPORT_SETTINGS moves the file (the tests use their own, never the user's)
SETTINGS_FILE = (os.environ.get("KLAYOUT_EM_EXPORT_SETTINGS")
                 or os.path.join(os.path.expanduser("~"), ".klayout_em_export.json"))
PORT_ICON = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icons", "em_port.png")
GROUND_ICON = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icons", "em_ground.png")
SPLIT_ICON = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icons", "em_split.png")
REGION_ICON = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icons", "em_region.png")


def _load_settings():
    try:
        with open(SETTINGS_FILE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save_settings(settings):
    try:
        with open(SETTINGS_FILE, "w") as f:
            json.dump(settings, f, indent=2)
    except OSError:
        pass


def _status(text, seconds=5):
    pya.Application.instance().main_window().message(text, seconds * 1000)


def _current():
    view = pya.Application.instance().main_window().current_view()
    if view is None or view.active_cellview().layout() is None:
        pya.MessageBox.critical("EM Export", "No layout is loaded.", pya.MessageBox.Ok)
        return None, None
    return view, view.active_cellview()


# ---------- values per layout ----------
# Stored twice: in the layout's meta info (saved with the layout) and in the settings file under the layout's file
# name. Adding meta info does not mark the layout as modified, so KLayout does not ask to save it on close; the
# settings file keeps the value when the layout is closed without saving.

def _layout_file(layout):
    """File name of layout, found through the open views (a pya.Layout does not know it), or ""."""
    main_window = pya.Application.instance().main_window()
    if layout is None or main_window is None:
        return ""
    for i in range(main_window.views()):
        view = main_window.view(i)
        for j in range(view.cellviews()):
            if view.cellview(j).layout() is layout:
                return view.cellview(j).filename()
    return ""


BACKUP_SUFFIX = ".bak"              # <layout file>.bak: the original, before the plug-in's first change
_backup_checked = set()             # layout files checked in this session (backed up, or not an original)


def has_em_data(layout):
    """Whether layout holds anything the plug-in stores: its meta info, shapes with its properties (port settings
    200, boundary tag 201, device tag 202) on the port layers and the REF layer 300, or the EM region box. A layout
    without any of it is an original that the plug-in has never changed."""
    from .boundary import BOUNDARY_KEY
    from .ports import DEVICE_KEY
    if any(layout.meta_info_value(key) for key in (META_STACKUP, META_OUTPUT, META_GROUND)):
        return True
    keys = {PROP_KEY, BOUNDARY_KEY, DEVICE_KEY}
    for li in layout.layer_indexes():
        info = layout.get_info(li)
        region = (info.layer, info.datatype) == tuple(EM_REGION)
        if not (region or info.layer in PORT_LAYERS or info.layer == 300):
            continue
        for c in layout.each_cell():
            for shape in c.shapes(li).each():
                if region:
                    return True
                if shape.prop_id and any(key in keys for key, _ in layout.properties(shape.prop_id)):
                    return True
    return False


def backup_original(layout):
    """Before the plug-in changes layout: if its file is an original (has_em_data is false, so saving would write the
    plug-in's data into it), copy the file as it is on disk to <file>.bak - never over an existing one, which keeps
    the oldest original. Checked once per file and session. Returns the backup's path, or None."""
    path = _layout_file(layout)
    if not path or path in _backup_checked:
        return None
    _backup_checked.add(path)
    backup = path + BACKUP_SUFFIX
    if not os.path.isfile(path) or os.path.exists(backup) or has_em_data(layout):
        return None
    try:
        shutil.copy2(path, backup)
    except OSError as e:
        _status(f"No backup of the original layout: {e}", 10)
        return None
    _status(f"Original layout kept as {backup}", 10)
    return backup


def native_path(path):
    """path with one kind of separator. KLayout's Python joins with "/" also on Windows (os.sep is "/" there), so a
    Windows path can come out as D:\\work\\guide/cascode_em.gds; decided by the path itself, not by os.sep: one with a
    drive letter or a UNC path (\\\\server\\share) gets backslashes throughout, any other path stays as it is (on Linux
    a backslash can be part of a file name)."""
    if path and (len(path) > 1 and path[1] == ":" and path[0].isalpha() or path.startswith("\\\\")):
        return path.replace("/", "\\")
    return path


def writable_output(path):
    """True if path (native_path) is a file in an existing folder here. A layout saved on another machine remembers
    that machine's output path: on Linux a Windows path D:\\... is a relative file name with backslashes, which the
    export would write into KLayout's working folder."""
    return bool(path) and os.path.isabs(path) and os.path.isdir(os.path.dirname(path))


# Door (IHP's design environment) saves the layout of a cell as <cell>/<cell>.layout.room
DOOR_LAYOUT = ".layout.room"


def default_output(layout_file, suffix):
    """The output proposed for the first export of layout_file: its name without the extension + suffix ("_em.gds" or
    "_thermal.gds"). <cell>.layout.room gives <cell>_em.gds as <cell>.gds does, but <cell>.layout_em.gds if there is an
    export with the short name already that was not made from this layout."""
    base = os.path.splitext(layout_file)[0]
    short = layout_file[:-len(DOOR_LAYOUT)]
    if layout_file.lower().endswith(DOOR_LAYOUT) and os.path.basename(short) and _free_for(short + suffix, layout_file):
        base = short
    return native_path(base + suffix)


def _free_for(gds, layout_file):
    """True if there is no export gds yet, or if it was made from layout_file (the "source" in its port or thermal map).
    One without that information counts as the export of another layout: it is not proposed to write over it."""
    base = os.path.splitext(gds)[0]
    if not any(os.path.exists(base + ext) for ext in (".gds", ".simcfg", ".tsimcfg")):
        return True
    return any(_made_from(base + name, layout_file) for name in (PORTMAP, THERMALMAP))


PORTMAP, THERMALMAP = "_portmap.json", "_thermalmap.json"     # an export's map: the name of its .gds with this ending
_map_sources = {}               # {map file: (time and size, its source layout)}: the panel asks at each refresh


def _map_source(path):
    """The layout that a port map or thermal map was made from (its "source"), None if the map doesn't tell."""
    try:
        stat = os.stat(path)
        state = (stat.st_mtime_ns, stat.st_size)
        if _map_sources.get(path, (None,))[0] != state:
            _map_sources[path] = (state, None)
            with open(path, encoding="utf-8") as f:
                source = json.load(f)["source"]["layout"]
            _map_sources[path] = (state, source if isinstance(source, str) else None)
        return _map_sources[path][1]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _made_from(path, layout_file):
    """Whether the export with this port map or thermal map was made from layout_file."""
    source = _map_source(path)
    if not source:
        return False
    # or the folder was moved or copied from another computer, together with the export
    return (_file_key(source) == _file_key(layout_file) or
            not os.path.exists(source) and source.replace("\\", "/").split("/")[-1] == os.path.basename(layout_file))


def _find_export(layout_file, ending):
    """The newest export (.gds) in the folder of layout_file that was made from it, by its map (ending: PORTMAP or
    THERMALMAP), else "". """
    folder, found = os.path.dirname(os.path.abspath(layout_file)), []
    try:
        names = [name for name in os.listdir(folder) if name.endswith(ending)]
    except OSError:
        return ""
    for name in names:
        path = os.path.join(folder, name)
        gds = path[:-len(ending)] + ".gds"
        if os.path.isfile(gds) and _made_from(path, layout_file):
            found.append((os.stat(path).st_mtime_ns, gds))
    return max(found)[1] if found else ""


def last_output(layout, thermal=False):
    """The .gds of this layout's last EM or thermal export, "" if there was none. The one that the plug-in remembers
    (layout_value); without one, or if its files are gone, an export next to the layout that was made from it: the
    headless interface (cli.py) remembers nothing, because it changes neither the layout nor the settings file."""
    remembered = native_path(layout_value(layout, META_THERMAL_OUTPUT if thermal else META_OUTPUT) or "")
    base = os.path.splitext(remembered)[0]
    if os.path.isabs(remembered) and any(os.path.isfile(base + end) for end in (
            ".gds", ".tsimcfg" if thermal else ".simcfg")):
        return remembered
    path = _layout_file(layout)
    return native_path(_find_export(path, THERMALMAP if thermal else PORTMAP) if path else "") or remembered


def _file_key(path):
    return os.path.normcase(os.path.abspath(path))


def layout_value(layout, meta_name):
    """Value stored for this layout: its meta info, else the settings file's record for its file, else None."""
    value = layout.meta_info_value(meta_name) if layout is not None else None
    if value:
        return value
    path = _layout_file(layout)
    return _load_settings().get("layouts", {}).get(_file_key(path), {}).get(meta_name) if path else None


def set_layout_value(layout, meta_name, value, description):
    backup_original(layout)
    if layout is None:
        return
    layout.add_meta_info(pya.LayoutMetaInfo(meta_name, value, description, True))
    path = _layout_file(layout)
    if path:
        settings = _load_settings()
        settings.setdefault("layouts", {}).setdefault(_file_key(path), {})[meta_name] = value
        _save_settings(settings)


# ---------- stackup, one per layout ----------

STACKUP_CHOSEN, STACKUP_LAST, STACKUP_ASSEMBLY = "chosen", "last used", "chiplet_xml_composer"


def _config_stackup(layout_file, suffix):
    """(SubstrateFile, file name) of the newest setupEM (.simcfg) / setupThermal (.tsimcfg) file next to the layout
    file whose GdsFile is that file, or None."""
    for path, data in own_setup_files(layout_file, (suffix,)):
        xml = (data.get("saved_values") or {}).get("SubstrateFile")
        if xml and not os.path.isabs(xml):
            xml = os.path.join(os.path.dirname(path), xml)     # relative: to the settings file, as setupEM reads it
        if xml and os.path.isfile(xml):
            return xml, os.path.basename(path)
    return None


def exported_model(layout, layout_file=None):
    """The file name of the newest setupEM / setupThermal file whose GdsFile is this layout's file, else None. With
    device ports whose devices are all gone (panel), that makes the layout an exported EM model, not a design."""
    found = own_setup_files(layout_file or _layout_file(layout))
    return os.path.basename(found[0][0]) if found else None


def stackup_source(layout, kind="em", layout_file=None):
    """(path, how) of the stackup the plug-in uses for layout. how: STACKUP_CHOSEN (chosen for this layout),
    STACKUP_ASSEMBLY (an assembly of dies: chiplet_xml_composer saved it with the layout), the file
    name of the layout's own setupThermal / setupEM file whose stackup it is (kind 'thermal' looks at .tsimcfg first,
    'em' at .simcfg), STACKUP_LAST (the last one chosen, for another layout); ("", "") if there is none.
    layout_file: the layout's file (default: found through the open views)."""
    path = layout_value(layout, META_STACKUP)
    if path and os.path.isfile(path):
        return path, STACKUP_CHOSEN
    layout_file = layout_file or _layout_file(layout)
    path = layernames.stackup_file(layout_file)
    if path:
        return path, STACKUP_ASSEMBLY
    for suffix in ((".tsimcfg", ".simcfg") if kind == "thermal" else (".simcfg", ".tsimcfg")):
        found = _config_stackup(layout_file, suffix)
        if found:
            return found
    path = _load_settings().get("stackup", "")
    return (path, STACKUP_LAST) if os.path.isfile(path) else ("", "")


def stackup_path(layout, kind="em", layout_file=None):
    """The layout's stackup (stackup_source), or "" if there is none (or the file is gone)."""
    return stackup_source(layout, kind, layout_file)[0]


def stackup_label(layout, kind="em", layout_file=None):
    """(state, text, tooltip) for a Stackup row: the file name, and where it comes from unless chosen."""
    path, how = stackup_source(layout, kind, layout_file)
    name = os.path.basename(path)
    if how == STACKUP_LAST:
        return WARN, f"{name} (last used, not chosen for this layout)", path
    if how and how != STACKUP_CHOSEN:
        return OK, f"{name} (from {how})", path
    return OK, name, path


def set_stackup(layout, path):
    set_layout_value(layout, META_STACKUP, path, "stackup for EM export")
    settings = _load_settings()
    settings["stackup"] = path
    _save_settings(settings)


def ask_stackup(layout):
    path = pya.FileDialog.ask_open_file_name("gds2palace stackup (XML)", stackup_path(layout),
                                             "Stackup XML (*.xml);;All files (*)")
    if path:
        set_stackup(layout, path)
    return path


def read_stackup(path):
    """(Stackup, None) or (None, error text)."""
    try:
        return Stackup(path), None
    except Exception as e:      # missing file, StackupError, XML syntax error
        return None, str(e)


def choose_stackup():
    view, cv = _current()
    if view is not None and ask_stackup(cv.layout()):
        _status(f"EM stackup: {stackup_path(cv.layout())}", 10)


# ---------- ground ----------

def ground_seeds(layout):
    """[(GDS layer, Point)] of the marked ground shapes of this layout."""
    try:
        return [(int(l), pya.Point(int(x), int(y))) for l, x, y in json.loads(layout_value(layout, META_GROUND) or "[]")]
    except (TypeError, ValueError):
        return []


def _set_ground_seeds(layout, seeds):
    set_layout_value(layout, META_GROUND, json.dumps([[l, p.x, p.y] for l, p in seeds]),
                     "EM export: points in the marked ground shapes")


def mark_ground():
    """Mark the selected metal shapes as ground (added to earlier marks). A point inside each shape is stored."""
    view, cv = _current()
    if view is None:
        return
    layout = cv.layout()
    path = stackup_path(layout)
    stackup = read_stackup(path)[0] if path else None
    if stackup is None:
        pya.MessageBox.warning("EM Export", "Choose a stackup first.", pya.MessageBox.Ok)
        return
    from .connectivity import wiring
    traced = wiring(stackup)[0]
    region = marker_box(layout, cv.cell, EM_REGION)     # the point goes inside it, where the check looks
    region = None if region is None else pya.Region(region.to_itype(layout.dbu))
    seeds, skipped, shapes = ground_seeds(layout), 0, 0
    for obj in view.each_object_selected():
        if obj.cv_index != view.active_cellview_index or obj.is_cell_inst() or obj.shape.is_text():
            skipped += 1
            continue
        info = layout.get_info(obj.layer)
        # the stackup layers read from these shapes: the drawn one, and the derived metals computed from them (a
        # shape on the 8/0 frame counts for Metal1 = 8/0 NOT 8/24)
        keys = [k for k in [stackup.key_of(info.layer, info.datatype)] + stackup.derived_keys_of(info.layer, info.datatype)
                if k in traced]
        if not keys:
            skipped += 1
            continue
        shapes += 1
        drawn = pya.Region(obj.shape.polygon.transformed(obj.trans()))
        if region is not None:                          # its part in the EM region box, if it has one
            drawn = (drawn & region) if not (drawn & region).is_empty() else drawn
        for key in keys:
            part = drawn
            if key in stackup.derived_spec:             # the derived metal inside the shape (not in a slit)
                computed = layer_region(layout, cv.cell, stackup, key, drawn.bbox())
                part = drawn & computed if computed is not None else pya.Region()
            polygon = next((p.dup() for p in part.each()), None)
            if polygon is None:
                continue
            inside = polygon.decompose_trapezoids()[0].bbox().center()    # a trapezoid is convex: its center is inside
            if (key, inside) not in seeds:              # marking the same shape again adds nothing
                seeds.append((key, inside))
    if not shapes:
        pya.MessageBox.warning("EM Export", "Select one or more metal shapes of the ground first (shapes, not "
                               "instances; on the stackup's wiring layers).", pya.MessageBox.Ok)
        return
    _set_ground_seeds(layout, seeds)
    _status(f"{len(seeds)} ground mark(s)" + (f"; {skipped} selected object(s) skipped" if skipped else ""), 10)


def _shapes_at_point(layout, cell, stackup, point):
    """[(layer key, name, polygon in cell coordinates)] of the traced metals with a shape containing point (Point
    in dbu), through the hierarchy of cell, top metal first; one shape per metal."""
    from .connectivity import wiring
    traced = wiring(stackup)[0]
    out = []
    for l in stackup.layers:
        if l.key not in traced:
            continue
        polygon = polygon_at(layout, cell, stackup, l.key, point)     # a derived metal computed from its operands
        if polygon is not None:
            out.append((l.key, l.name, polygon))
    return out


def layers_at_point(layout, cell, point):
    """'layer/datatype' of every drawn layer with a shape containing point (Point in dbu), through the hierarchy:
    tells why a click found no traced metal (a derived layer, a pin datatype, a marker layer)."""
    out = []
    for li in layout.layer_indexes():
        it = cell.begin_shapes_rec_touching(li, pya.Box(point, point))
        while not it.at_end():
            shape = it.shape()
            if not shape.is_text() and shape.polygon is not None and shape.polygon.transformed(it.trans()).inside(point):
                info = layout.get_info(li)
                out.append(f"{info.layer}/{info.datatype}")
                break
            it.next()
    return out


def metals_at_point(layout, cell, stackup, point):
    """[(GDS layer, name)] of the traced metals with a shape containing point (Point in dbu), through the
    hierarchy of cell, top metal first."""
    return [(layer, name) for layer, name, polygon in _shapes_at_point(layout, cell, stackup, point)]


def mark_ground_at(layout, cell, stackup, point):
    """Mark every traced metal drawn at point (Point in dbu, through the hierarchy) as ground, added to the
    layout's marks. The stored point is the click; when the shape reaches into the EM region box, one point in each
    part of it inside the box (the ground check looks there): a chip's ground plane can enter the box in several
    parts that join only outside it, and each part is ground. Returns the metals' names."""
    region = marker_box(layout, cell, EM_REGION)
    region = None if region is None else pya.Region(region.to_itype(layout.dbu))
    seeds, names = ground_seeds(layout), []
    for layer, name, polygon in _shapes_at_point(layout, cell, stackup, point):
        points = [point]
        if region is not None:
            parts = list((pya.Region(polygon) & region).each())
            if parts:
                points = [point if part.inside(point) else part.decompose_trapezoids()[0].bbox().center()
                          for part in parts]
        for inside in points:
            if (layer, inside) not in seeds:
                seeds.append((layer, inside))
        names.append(name)
    _set_ground_seeds(layout, seeds)
    return names


def unmark_ground_at(layout, cell, stackup, point):
    """Remove the ground marks that lie in the shapes drawn at point (Point in dbu): the marks of a shape you
    marked by a click or by Mark Selected. Returns the names of the metals unmarked."""
    names = stackup.names()
    kept, removed = [], []
    at_point = {}                       # layer key -> the polygon at the click (computed once per layer)
    for layer, seed in ground_seeds(layout):
        if layer not in at_point:
            at_point[layer] = polygon_at(layout, cell, stackup, layer, point)
        hit = at_point[layer] is not None and at_point[layer].inside(seed)
        if hit:
            removed.append(names.get(layer, key_text(layer)))
        else:
            kept.append((layer, seed))
    if removed:
        _set_ground_seeds(layout, kept)
    return removed


def ground_tool():
    view, cv = _current()
    if view is not None:
        view.switch_mode("em_ground_tool")


def clear_ground():
    """Forget the marked ground shapes: the ground is found from the via ports again."""
    view, cv = _current()
    if view is not None:
        _set_ground_seeds(cv.layout(), [])


def remove_dummy_fill():
    """Remove the dummy metal fill of the current cell, in one undo step (dummyfill.py)."""
    view, cv = _current()
    if view is None:
        return
    layout = cv.layout()
    stackup = read_stackup(stackup_path(layout))[0] if stackup_path(layout) else None
    if stackup is None:
        pya.MessageBox.warning("EM Export", "Choose a stackup first.", pya.MessageBox.Ok)
        return
    from .dummyfill import MINCOUNT, remove_dummy_fill as remove
    names = stackup.names()
    _status("Removing dummy fill...", 0)
    backup_original(layout)
    view.transaction("Remove dummy fill")
    try:
        removed, cells = remove(layout, cv.cell, stackup)
    finally:
        view.commit()
    if not removed:
        pya.MessageBox.info("EM Export", f"No dummy fill found in {cv.cell.name}: no floating shapes on a stackup "
                            f"metal that repeat {MINCOUNT} times or more.", pya.MessageBox.Ok)
        return
    lines = [f"{names.get(stackup.key_of(l, d), names.get(l, l))} ({l}/{d}): {n}" for (l, d), n in sorted(removed.items())]
    pya.MessageBox.info("EM Export", f"Removed {sum(removed.values())} dummy fill shapes from {cv.cell.name}" +
                        (f" ({cells} empty fill cells deleted)" if cells else "") + ":\n" + "\n".join(lines) +
                        "\n\nFill is a floating shape on a stackup metal (no via, label, port or device touching "
                        f"it) whose size repeats {MINCOUNT} times or more; vias are never removed. Edit > Undo takes "
                        "it back.", pya.MessageBox.Ok)


def fill_and_merge():
    """Fill the density holes and merge the metal of the current cell, in one undo step (density.py)."""
    view, cv = _current()
    if view is None:
        return
    layout = cv.layout()
    stackup = read_stackup(stackup_path(layout))[0] if stackup_path(layout) else None
    if stackup is None:
        pya.MessageBox.warning("EM Export", "Choose a stackup first.", pya.MessageBox.Ok)
        return
    from .density import MINCOUNT, fill_and_merge as convert
    backup_original(layout)
    view.transaction("Fill density holes and merge metal")
    try:
        done, cells = convert(layout, cv.cell, stackup)
    finally:
        view.commit()
    lines = [f"{name}: {r.filled} holes filled" + (f" ({r.kept} other kept)" if r.kept else "") +
             f", {r.before} -> {r.after} polygons" for name, r in done.items() if r.filled or r.after != r.before]
    head = (f"{sum(r.filled for r in done.values())} density holes filled (a hole size found {MINCOUNT} times or "
            f"more), metal merged in {cv.cell.name}" +
            (f", with the metal of {cells} subcell(s) (repeated, or holding filled holes; their vias stay)"
             if cells else "") + ":")
    pya.MessageBox.info("EM Export", head + "\n" + ("\n".join(lines) or "nothing to change") +
                        "\n\nEdit > Undo takes it back. Do not tape out this layout once saved: the fill breaks "
                        "the density rules.", pya.MessageBox.Ok)


def create_boundary_ports(view, cv, crossings, port_wall=False, chosen=False):
    from .boundary import create_ports
    stackup = read_stackup(stackup_path(cv.layout()))[0]
    backup_original(cv.layout())
    return create_ports(view, cv.cell, stackup, crossings, port_wall=port_wall, chosen=chosen)


def move_boundary_port(view, cv, crossing):
    from .boundary import move_port
    stackup = read_stackup(stackup_path(cv.layout()))[0]
    backup_original(cv.layout())
    return move_port(view, cv.cell, stackup, crossing)


def panel_cut_at(view, point, tol, layers=None):
    """The cut of the EM panel's Ports table at point (dbu, within tol) in view, for the EM Port tool: see
    EMPanel.cut_at. None without an open panel."""
    return None if _panel is None else _panel.cut_at(view, point, tol, layers)


def create_port_at_cut(crossing):
    if _panel is not None:
        _panel.choose_cut(crossing)


# ---------- region ----------

def layout_technology(layout):
    """(technology module, reason) of the layout: the settings file's "technology" if set, else from the layout
    (tech.for_layout)."""
    from .tech import for_layout
    return for_layout(layout, _load_settings().get("technology"))


def find_layout_devices(layout, cell, stackup, clip=None):
    """(devices, unknown) of cell, with the replaced ones marked (devices.find_devices, mark_replaced); with clip
    (Box, dbu) only the devices that reach into it."""
    from .devices import devices_in, find_devices, mark_replaced
    devices, unknown = find_devices(layout, cell, stackup, layout_technology(layout)[0])
    return devices_in(mark_replaced(layout, cell, devices), clip), unknown


def device_clip(layout, cell):
    """Where devices count and are replaced: the EM region box (all pieces of a split region), else None (the
    whole cell). A large design has more device terminals than port layers 201..299; outside the region they
    would only use them up."""
    box = marker_box(layout, cell, EM_REGION)
    return None if box is None else box.to_itype(layout.dbu)


def replace_devices(view, cv, include_resistors=False, ids=None):
    """Replace the devices of the region by ports (Replace All), or only those with the ids given (the device table's
    right-click menu; a chosen resistor is replaced whatever include_resistors says)."""
    from .devices import replace
    layout, cell = cv.layout(), cv.cell
    stackup = read_stackup(stackup_path(layout))[0]
    if stackup is None:
        return {}
    backup_original(layout)
    devices = find_layout_devices(layout, cell, stackup, device_clip(layout, cell))[0]
    if ids is not None:
        devices = [d for d in devices if d.id in set(ids)]
        include_resistors = True
    try:
        return replace(view, cell, stackup, devices, include_resistors)
    except ValueError as e:
        pya.MessageBox.warning("EM Export", str(e), pya.MessageBox.Ok)
        return {}


def unreplace_devices(view, cv, ids=None):
    """Undo the replacement of all devices, or of those with the ids given."""
    from .devices import unreplace
    backup_original(cv.layout())
    return unreplace(view, cv.cell, ids)


def region_source(view, cv):
    """What the export uses as its region: (DBox or None for the whole cell, description, Selection or None).
    The selection counts only if it holds something besides port shapes: a selected port line (e.g. from
    clicking a port) never defines a region. Else the EM region box, else the whole cell."""
    layout, cell = cv.layout(), cv.cell
    where = cell_note(cv)
    selection = Selection.from_view(view, cv)
    if selection.regions:
        return selection.bbox().to_dtype(layout.dbu), "bounding box of the selected shapes" + where, selection
    box = marker_box(layout, cell, EM_REGION)
    from .regions import read_pieces
    pieces = read_pieces(layout, cell)[0]
    if len(pieces) > 1:
        names = ", ".join(p.name or "(new)" for p in sorted(pieces, key=lambda p: p.number or 0))
        return box, f"{len(pieces)} EM region pieces ({names}), each exported as its own model" + where, None
    if box is not None:
        return box, f"EM region box (layer {EM_REGION[0]}/{EM_REGION[1]})" + where, None
    whole = f"whole cell {cell.name} (nothing selected, no EM region box)"
    return None, (whole + where.replace(f" in cell {cell.name}", "", 1) if descended_from(cv) else whole), None


def region_layer_shown(view, cv):
    """Whether the EM region layer has a visible entry in the Layers list (its group visible too). Deleting the entry
    there, or hiding it, leaves the box in the layout: the export still uses it, unseen. True without a region box."""
    layout = cv.layout()
    li = layout.find_layer(*EM_REGION)
    if li is None or cv.cell is None or cv.cell.shapes(li).is_empty():
        return True
    it = view.begin_layers()
    while not it.at_end():
        node = it.current()
        if node.cellview() == cv.index() and node.layer_index() == li:
            up, shown = it.dup(), True
            while shown:
                shown = up.current().visible
                if up.at_top():
                    break
                up = up.parent()
            if shown:
                return True
        it.next()
    return False


def descended_from(cv):
    """The name of the cell shown around the active cell when you descended into an instance, else None."""
    try:
        context = cv.ctx_cell()
    except Exception:       # noqa: BLE001 - a KLayout without ctx_cell: no descend to tell about
        return None
    if context is None or cv.cell is None or context.cell_index() == cv.cell.cell_index():
        return None
    return context.name


def cell_note(cv):
    """' in cell X' for the Region line; after Descend, that X is the instance's cell and the export takes it."""
    context = descended_from(cv)
    if context:
        return (f" in cell {cv.cell.name}, the instance you descended into: the export takes this cell "
                f"(Ascend for {context})")
    return f" in cell {cv.cell.name}"


def mark_region():
    """Draw the bounding box of the selected shapes on the EM_REGION layer, to keep the region for re-export."""
    view, cv = _current()
    if view is None:
        return
    selection = Selection.from_view(view, cv)
    box = selection.bbox() if selection.regions else None      # port lines alone are no region
    if box is None:
        pya.MessageBox.warning("EM Export", "Select one or more shapes first: their bounding box becomes the EM "
                               f"region (layer {EM_REGION[0]}/{EM_REGION[1]}).", pya.MessageBox.Ok)
        return
    layout = cv.layout()
    from .regions import read_pieces
    count = len(read_pieces(layout, cv.cell)[0])
    if count > 1 and pya.MessageBox.question(
            "EM Export", f"The EM region is split into {count} pieces. Replace them by one region box from the "
            "selection?", pya.MessageBox.Yes | pya.MessageBox.No) != pya.MessageBox.Yes:
        return
    backup_original(layout)
    create_layers(layout, [EM_REGION])          # before the undo step (locate.create_layers)
    view.transaction("Mark EM region")
    try:
        li = layout.layer(*EM_REGION)
        cv.cell.shapes(li).clear()
        cv.cell.shapes(li).insert(box)
        view.add_missing_layers()  # inside the step: after it, KLayout 0.29.4 clears the undo list
    finally:
        view.commit()


def check_for_updates():
    """Check for Updates: compares the installed version with the latest release (update.py) and says how to update.
    Installs nothing."""
    from . import update
    _status("Checking for a newer release of klayout_em_export ...", 10)
    result = update.check()
    title = "EM Export: Check for Updates"
    if result.error:
        pya.MessageBox.warning(title, f"Could not check for a newer release ({result.error}).\n\nReleases: "
                               f"{update.RELEASES_PAGE}", pya.MessageBox.Ok)
        return
    if not result.newer:
        text = (f"klayout_em_export {result.installed} is the newest release." if not result.ahead else
                f"klayout_em_export {result.installed} is newer than the latest release ({result.latest}): a "
                "development version.")
        pya.MessageBox.info(title, text, pya.MessageBox.Ok)
        return
    box = update_dialog(result)
    if box.exec_() == pya.QMessageBox.Yes:
        pya.QDesktopServices.openUrl(pya.QUrl(result.url))


def update_dialog(result):
    """The message box for a newer release, kept short: the version and how to update; the change log only under
    Show Details (collapsed, scrolls)."""
    from . import update
    box = pya.QMessageBox(pya.Application.instance().main_window())
    box.setWindowTitle("EM Export: Check for Updates")
    box.setIcon(pya.QMessageBox.Information)
    box.setText(f"klayout_em_export {result.latest} is out (installed: {result.installed}).")
    box.setInformativeText(update.how_to_update(result) + "\n\nOpen the release page?")
    if result.changes:
        box.setDetailedText(update.plain(result.changes))
    box.setStandardButtons(pya.QMessageBox.Yes | pya.QMessageBox.No)
    box.setDefaultButton(pya.QMessageBox.Yes)
    return box


def remove_region():
    """Remove the EM region box (all pieces of a split region), and by default the ports made at its edges and cuts.
    Also after the box was deleted by hand: then it offers to delete the ports left at the old edges."""
    view, cv = _current()
    if view is None:
        return
    layout, cell = cv.layout(), cv.cell
    from .boundary import edge_ports, remove_region as remove
    from .regions import region_shapes
    boxes = len(region_shapes(layout, cell))
    numbers = sorted({layer - 200 for layer, _ in edge_ports(layout, cell)})
    ports = ", ".join(map(str, numbers))
    if not boxes and not numbers:
        pya.MessageBox.info("EM Export", f"Cell {cell.name} has no EM region box (layer {EM_REGION[0]}/"
                            f"{EM_REGION[1]}).", pya.MessageBox.Ok)
        return
    with_ports = False
    if numbers:
        what = (f"the EM region ({boxes} pieces)" if boxes > 1 else "the EM region box") if boxes else None
        text = (f"Remove {what}?\n\n" if what else
                "There is no EM region box, but ports made at the edge of an earlier one are still there.\n\n")
        text += (f"Port(s) {ports} were made at the region's edge or cuts. Without the region they no longer lie on "
                 "its edge: a via port sits in the middle of a line, a port wall port is on no wall.\n\n"
                 f"Yes: delete port(s) {ports}{' too' if what else ''}. "
                 + ("No: remove the region only, keep the ports." if what else "No: keep them."))
        answer = pya.MessageBox.question("EM Export", text,
                                         pya.MessageBox.Yes | pya.MessageBox.No | pya.MessageBox.Cancel)
        if answer == pya.MessageBox.Cancel or (answer == pya.MessageBox.No and not what):
            return
        with_ports = answer == pya.MessageBox.Yes
    backup_original(layout)
    view.transaction("Remove EM region")
    try:
        removed, deleted = remove(layout, cell, ports=with_ports)
    finally:
        view.commit()
    parts = ["EM region removed"] if removed else []
    if deleted:
        parts.append(f"port(s) {', '.join(map(str, deleted))} deleted")
    _status(", ".join(parts) + " (Undo restores)", 10)


# ---------- port numbers: a port is the shapes on layer 200 + its number ----------

def port_numbers(layout):
    """The port layers that can hold ports for this layout's stackup (201..299 without the stackup's own layers)."""
    from .export import port_layer_numbers
    stackup = read_stackup(stackup_path(layout))[0] if stackup_path(layout) else None
    return list(port_layer_numbers(stackup))


def renumber_port(view, cv, layer, target):
    """Give the port on GDS layer `layer` the number of `target` (a port layer): the ports from target up to (or
    down to) the moved one shift by one place to make room, in the order of the usable port layers. Move Up / Move
    Down is a target next to the port: a swap. The shapes move with their properties (settings, device and cut
    tags), in every cell. Returns {old layer: new layer} of the moves."""
    from .ports import move_port_layers, renumber_mapping
    layout = cv.layout()
    mapping = renumber_mapping(port_numbers(layout), layer, target)
    if not mapping:
        return {}
    backup_original(layout)
    create_layers(layout, [(l, 0) for l in mapping.values()])
    view.transaction("Renumber ports")
    try:
        move_port_layers(layout, mapping)
        view.add_missing_layers()
    finally:
        view.commit()
    return mapping


def region_tool():
    view, cv = _current()
    if view is not None:
        view.switch_mode("em_region_tool")


def set_region_box(view, cv, dbox, add=False):
    """The EM region box from a drawn rectangle (DBox in the coordinates of the view): replaces the region (asks
    first when it is split into pieces), or with add one more box, a piece of a split region. Returns True when set."""
    layout, cell = cv.layout(), cv.cell
    # the view shows the context cell when you descended into an instance: the box goes into the cell itself
    try:
        dbox = dbox.transformed(cv.context_dtrans().inverted())
    except Exception:           # noqa: BLE001 - an older KLayout without context_dtrans: not descended anyway
        pass
    from .regions import read_pieces
    count = len(read_pieces(layout, cell)[0])
    if not add and count > 1 and pya.MessageBox.question(
            "EM Export", f"The EM region is split into {count} pieces. Replace them by the box you drew? (Shift+drag "
            "adds a box instead.)", pya.MessageBox.Yes | pya.MessageBox.No) != pya.MessageBox.Yes:
        return False
    backup_original(layout)
    create_layers(layout, [EM_REGION])
    view.transaction("Draw EM region" if not add else "Add EM region box")
    try:
        li = layout.layer(*EM_REGION)
        if not add:
            cell.shapes(li).clear()
        cell.shapes(li).insert(dbox.to_itype(layout.dbu))
        view.add_missing_layers()
    finally:
        view.commit()
    return True


# ---------- setupEM / setupSim / EMStudio ----------

# The programs that open the exported .simcfg and .tsimcfg. setupSim opens both. EMStudio imports it as a Palace or OpenEMS model (it asks which;
# File > Import setupEM Config, from IHP-GmbH/EMStudio PR #53, not merged);
# when <name>.py exists next to it, EMStudio updates only that model's ports, layout file, stackup, cell and purpose.
# EMSTUDIO = False hides EMStudio from the user (export dialog, menu, panel; a remembered choice gives setupEM)
# until EMStudio has the import; the code stays, so True brings it back.
EMSTUDIO = False
ALL_TOOLS = ("setupEM", "setupSim", "EMStudio")
TOOLS = tuple(tool for tool in ALL_TOOLS if EMSTUDIO or tool != "EMStudio")
THERMAL_TOOLS = ("setupThermal", "setupSim")
META_THERMAL_OUTPUT = "klayout_em_export.thermal_output"
META_LVSDB = "klayout_em_export.lvsdb"     # the LVS database for the thermal export's instance names
META_THERMAL_RESISTORS = "klayout_em_export.thermal_resistors"     # "no": the thermal export leaves the resistors out
_TOOL_HINT = {"setupEM": "e.g. <venv>\\Scripts\\setupEM.exe or <venv>/bin/setupEM",
              "setupThermal": "e.g. <venv>\\Scripts\\setupThermal.exe or <venv>/bin/setupThermal",
              "setupSim": "e.g. <venv>\\Scripts\\setupSim.exe or <venv>/bin/setupSim",
              "EMStudio": "e.g. C:\\Program Files\\EMStudio\\EMStudio.exe or <EMStudio folder>/EMStudio"}


def open_with(settings=None, thermal=False):
    """The program that opens exports, as last chosen in the export dialog; EM and thermal exports each have their own
    choice. Without one, and for a program that is not offered (EMStudio while EMSTUDIO is False): setupEM, setupThermal."""
    key, tools = ("open_with_thermal", THERMAL_TOOLS) if thermal else ("open_with", TOOLS)
    tool = (settings if settings is not None else _load_settings()).get(key)
    return tool if tool in tools else tools[0]


def _open_row(tools, checked, tool):
    """(check box, list of programs) of an export dialog: open the export, and in which program"""
    box = pya.QCheckBox("Open in")
    box.setChecked(checked)
    programs = pya.QComboBox()
    programs.addItems(list(tools))
    programs.setCurrentIndex(tools.index(tool))
    programs.setToolTip("Remembered for the next export, separately for EM and thermal exports" +
                        (".\nEMStudio imports the .simcfg as a Palace or OpenEMS model (it asks which); when <name>.py exists "
                         "next to it, only that model's ports, layout file, stackup, cell and purpose are updated"
                         if "EMStudio" in tools else ""))
    return box, programs


def launch_command(tool, exe, simcfg_path):
    """Command line that opens simcfg_path in tool (EMStudio: the file itself, the others: -simcfg <file>)."""
    return [exe, simcfg_path] if tool == "EMStudio" else [exe, "-simcfg", simcfg_path]


def _program(tool, settings):
    """Path of tool's program: the one chosen before, else on PATH, else asked for (and remembered)."""
    exe = settings.get(tool) or shutil.which(tool) or shutil.which(tool + ".bat")
    if exe and os.path.isfile(exe):
        return exe
    programs = "Programs (*.exe *.bat);;All files (*)" if os.name == "nt" else "All files (*)"
    exe = pya.FileDialog.ask_open_file_name(f"Where is {tool}? ({_TOOL_HINT[tool]})", "", programs)
    if exe:
        settings[tool] = exe
        _save_settings(settings)
    return exe


# where a KLayout with its own libraries, such as the one of Door, sets its folder: lists of folders, and single folders
# or files (SSL_CERT_FILE: KLayout on Windows, if the user has not set it)
_LIBRARY_PATHS = ("LD_LIBRARY_PATH", "QT_PLUGIN_PATH", "RUBYLIB")
_LIBRARY_FOLDERS = ("TCL_LIBRARY", "TK_LIBRARY", "KLAYOUT_PYTHONHOME", "SSL_CERT_FILE")


def program_env(env=None, klayout=None, windows=os.name == "nt"):
    """The environment for a program that KLayout starts, without KLayout's own Python and libraries: a program would
    load them in place of its own. Only what is in the folder of this KLayout is taken out; other entries, for example
    those of the user's openEMS or Palace, stay. (env, klayout, windows: for the tests)"""
    env = dict(os.environ if env is None else env)
    env.pop("PYTHONHOME", None)
    env.pop("PYTHONPATH", None)
    folder = _path_parts(klayout or pya.Application.instance().inst_path(), windows)
    if len(folder) < 2:                 # unknown, or the root
        return env

    def own(path):
        return bool(path) and _path_parts(path, windows)[:len(folder)] == folder
    separator = ";" if windows else ":"
    # PATH only on Windows, where programs find their DLLs with it. On Linux, KLayout can be in /usr/bin
    for name in _LIBRARY_PATHS + (("PATH",) if windows else ()):
        entries = env.get(name, "").split(separator)
        if any(own(entry) for entry in entries):
            # an empty entry is what is left of "<folder>:$LD_LIBRARY_PATH", and means the current folder
            env[name] = separator.join(entry for entry in entries if entry and not own(entry))
            if not env[name]:
                del env[name]
    for name in _LIBRARY_FOLDERS:
        if own(env.get(name)):
            del env[name]
    return env


def _path_parts(path, windows):
    """The folder names of path, to compare whole names: /x/klayout doesn't contain /x/klayout-home"""
    path = os.path.realpath(path) if path else ""
    if windows:                         # KLayout's Python there takes and gives / too
        path = path.replace("\\", "/").lower()
    return path.rstrip("/").split("/")


def open_simcfg(simcfg_path, tool=None):
    """Open simcfg_path in tool (default: open_with()). The program starts in the folder of the file: KLayout's current
    folder can be its own program folder, where Windows looks for programs before the PATH."""
    simcfg_path = native_path(os.path.abspath(simcfg_path))     # a relative path no longer fits in the other folder
    settings = _load_settings()
    tool = tool or open_with(settings)
    exe = _program(tool, settings)
    if not exe:
        return
    try:
        process = subprocess.Popen(launch_command(tool, native_path(os.path.abspath(exe)), simcfg_path),
                                   env=program_env(), cwd=os.path.dirname(simcfg_path))
    except OSError as e:
        pya.MessageBox.critical("EM Export", f"Failed to start {tool}:\n{e}", pya.MessageBox.Ok)
        return
    # a program that cannot open the file ends at once with an error code (an EMStudio without the .simcfg
    # import exits with 1), which would go unnoticed: look again after QUICK_EXIT_MS, without blocking KLayout
    timer = pya.QTimer()
    timer.setSingleShot(True)

    def check():
        _timers.remove(timer)
        text = quick_exit_text(tool, process.poll())
        if text:
            pya.MessageBox.warning("EM Export", text, pya.MessageBox.Ok)
    timer.timeout += check
    _timers.append(timer)               # kept alive until it fires
    timer.start(QUICK_EXIT_MS)


QUICK_EXIT_MS = 2000
_timers = []


def quick_exit_text(tool, returncode):
    """The message for a program that ended at once (returncode from poll(): None while it runs), else None."""
    if returncode is None or returncode == 0:
        return None
    return f"{tool} ended at once (exit code {returncode}): this {tool} cannot open the export"


def last_simcfg(layout):
    """The .simcfg of this layout's last export, or None if there was none (or it is gone)."""
    gds = last_output(layout)
    # a path remembered on another machine (D:\... on Linux) is relative here: it must not find a file by chance
    path = os.path.splitext(gds)[0] + ".simcfg" if gds and os.path.isabs(gds) else None
    return path if path and os.path.isfile(path) else None


def last_tsimcfg(layout):
    """The .tsimcfg of this layout's last thermal export, or None if there was none (or it is gone)."""
    gds = last_output(layout, thermal=True)
    path = os.path.splitext(gds)[0] + ".tsimcfg" if gds and os.path.isabs(gds) else None
    return path if path and os.path.isfile(path) else None


def open_last_thermal_export(tool=None):
    """Open the last thermal export of the current layout in tool (default: open_with()), without exporting again."""
    view, cv = _current()
    if view is None:
        return
    path = last_tsimcfg(cv.layout())
    if path is None:
        pya.MessageBox.warning("EM Export", "This layout has no thermal export yet (or its .tsimcfg is gone). "
                               "Use Export for Thermal first.", pya.MessageBox.Ok)
        return
    tool = tool or open_with(thermal=True)
    open_simcfg(path, tool)
    _status(f"{tool}: {path}", 10)


def thermal_resistors(layout):
    """Whether this layout's thermal export has heat sources for the resistors (the default) or leaves them out."""
    return layout_value(layout, META_THERMAL_RESISTORS) != "no"


def set_thermal_resistors(layout, on):
    if on != thermal_resistors(layout):
        set_layout_value(layout, META_THERMAL_RESISTORS, "yes" if on else "no",
                         "thermal export: heat sources for the resistors")


THERMAL_RESISTORS_TIP = ("resistors get a heat source like the transistors. Off: none, and their polysilicon is not drawn, for a chip whose resistors carry little power: a smaller model that is built faster. They are then not in the thermal model's tables. Check their power first: load and emitter resistors can carry a large share")
_resistors_action = None    # the menu's check mark, see sync_thermal_resistors


def sync_thermal_resistors():
    """Set the menu's check mark to the current layout's setting (checked without a layout: the default)."""
    if _resistors_action is None:
        return
    view = pya.Application.instance().main_window().current_view()
    layout = view.active_cellview().layout() if view is not None else None
    _resistors_action.checked = thermal_resistors(layout) if layout is not None else True


def toggle_thermal_resistors():
    """EM > Thermal > Resistors as Heat Sources: switch the current layout's setting."""
    view, cv = _current()
    if view is None:
        sync_thermal_resistors()
        return
    set_thermal_resistors(cv.layout(), not thermal_resistors(cv.layout()))
    sync_thermal_resistors()


def lvsdb_path(layout):
    """The layout's LVS database for the thermal export's instance names, or "" if none is set."""
    return native_path(layout_value(layout, META_LVSDB) or "")


def ask_lvsdb(layout):
    """Ask for the layout's LVS database; returns the path, or "" if cancelled."""
    path = pya.FileDialog.ask_open_file_name("LVS database", lvsdb_path(layout), "LVS database (*.lvsdb);;All files (*)")
    if path:
        set_layout_value(layout, META_LVSDB, native_path(path), "LVS database for the thermal export's instance names")
    return path


def clear_lvsdb(layout):
    set_layout_value(layout, META_LVSDB, "", "LVS database for the thermal export's instance names")


def open_last_export(tool=None):
    """Open the last export of the current layout in tool (default: open_with()), without exporting again."""
    view, cv = _current()
    if view is None:
        return
    path = last_simcfg(cv.layout())
    if path is None:
        pya.MessageBox.warning("EM Export", "This layout has not been exported yet (or its .simcfg is gone). "
                               "Use Export for EM first.", pya.MessageBox.Ok)
        return
    tool = tool or open_with()
    open_simcfg(path, tool)
    _status(f"{tool}: {path}", 10)


# ---------- export ----------

OK, WARN, ERROR = ("✓", "#1a8f1a"), ("⚠", "#c87800"), ("✗", "#c00000")     # status marks, also in the panel


def _marked(state, text, detail=""):
    """Rich text: the status mark (none for OK), the text and, if given, a smaller grey line below (plain text)."""
    mark = html.escape(text) if state == OK else \
        f'<span style="color:{state[1]}; font-weight:bold">{state[0]}</span>&nbsp; {html.escape(text)}'
    if detail:
        mark += f'<br><span style="color:#777">{html.escape(detail).replace(chr(10), "<br>")}</span>'
    return mark


def add_form_row(dialog, form, *args):
    """form.addRow(*args), with the dialog keeping the widgets and layouts of the row. KLayout 0.30.12 deletes a
    widget or layout that Python no longer refers to, also after addRow (0.30.5 kept it): rows went missing, and a
    combo box was left over the whole dialog."""
    dialog._form_rows = getattr(dialog, "_form_rows", []) + [args]
    form.addRow(*args)


def _count(n, word):
    """'1 device', '5 devices'."""
    return f"{n} {word}" + ("" if n == 1 else "s")


def fit_height(dialog, width=640):
    """Give the dialog the height its form needs at its width (at least width). Qt sizes a row with a word-wrapped
    label before its text is final, so the grey second lines were cut (KLayout 0.30.12 on Windows and Linux)."""
    layout = dialog.layout() if callable(dialog.layout) else dialog.layout
    layout.invalidate()
    layout.activate()
    width = max(dialog.width() if callable(dialog.width) else dialog.width, width)
    dialog.resize(width, layout.heightForWidth(width))


def _stackup_row(dialog, form, on_change, title="Stackup"):
    """Stackup label + Change... button as a form row; returns the label."""
    label = pya.QLabel()
    change = pya.QPushButton("Change...")
    change.clicked += on_change
    row = pya.QHBoxLayout()
    row.addWidget(label, 1)
    row.addWidget(change)
    add_form_row(dialog, form, title, row)
    return label


class ExportDialog(pya.QDialog):
    """Everything about one export in one window: region, stackup, output file, layers, ports, the program to open.
    With a selection, the region is either its bounding box (cut at the box) or the selected shapes only."""

    def __init__(self, cv, box, source, selection=None):
        super().__init__(pya.Application.instance().main_window())
        self.em_layout, self.cell, self.box, self.source = cv.layout(), cv.cell, box, source
        self.layout_file = cv.filename() or None     # for the datatypes of the user's own setup files
        self.selection = selection if selection is not None and not selection.is_empty() else None
        self.completed = None       # the selection with vias and ports added, for the current stackup
        self.stackup = None
        self.setWindowTitle("Export for EM")
        self.resize(640, 0)
        form = pya.QFormLayout(self)
        form.setLabelAlignment(pya.Qt.AlignRight | pya.Qt.AlignTop)
        self.mode_box = self.mode_shapes = None
        if self.selection is not None:
            # a selection means "these shapes": that is the default, the bounding box is the deliberate choice
            self.mode_shapes = pya.QRadioButton("Selected shapes only (+ connecting vias and ports)")
            self.mode_box = pya.QRadioButton("Everything inside their bounding box (cut at the box)")
            self.mode_shapes.setChecked(True)
            self.mode_box.toggled += lambda checked: self._refresh()
            column = pya.QVBoxLayout()
            column.addWidget(self.mode_shapes)
            column.addWidget(self.mode_box)
            add_form_row(self, form, "<b>Export</b>", column)
        self.region = pya.QLabel()
        self.region.setWordWrap(True)
        add_form_row(self, form, "<b>Region</b>", self.region)
        self.stackup_label = _stackup_row(self, form, self._change_stackup, "<b>Stackup</b>")
        self.datatypes = pya.QLabel()
        self.datatypes.setToolTip("The GDS datatypes (purposes) the export keeps: those of the settings file of "
                                  "this export and of your own settings files (.simcfg, .tsimcfg) for this layout")
        add_form_row(self, form, "<b>Datatypes</b>", self.datatypes)
        self.output = pya.QLineEdit(self._default_output(cv))
        self.output.setToolTip(f"The .simcfg (for {' and '.join(TOOLS)}) and the port map are written next to it, "
                               "with the same name")
        browse = pya.QPushButton("Browse...")
        browse.clicked += self._browse
        row = pya.QHBoxLayout()
        row.addWidget(self.output, 1)
        row.addWidget(browse)
        add_form_row(self, form, "<b>Output</b>", row)
        companions = pya.QLabel('<span style="color:#777">+ .simcfg and _portmap.json with the same name</span>')
        add_form_row(self, form, "", companions)
        self.ports = pya.QLabel()
        self.ports.setWordWrap(True)
        add_form_row(self, form, "<b>Ports</b>", self.ports)
        line = pya.QFrame()
        line.setFrameShape(pya.QFrame.HLine)
        line.setFrameShadow(pya.QFrame.Sunken)
        add_form_row(self, form, line)
        settings = _load_settings()
        self.open_after, self.open_tool = _open_row(TOOLS, settings.get("open_setupem", True), open_with(settings))
        buttons = pya.QDialogButtonBox(self)
        self.export_button = buttons.addButton("Export", pya.QDialogButtonBox.AcceptRole)
        buttons.addButton(pya.QDialogButtonBox.Cancel)
        buttons.accepted += self.accept
        buttons.rejected += self.reject
        row = pya.QHBoxLayout()
        row.addWidget(self.open_after)
        row.addWidget(self.open_tool)
        row.addStretch(1)
        row.addWidget(buttons)
        add_form_row(self, form, row)
        self._refresh()

    def shapes_only(self):
        return self.mode_shapes is not None and self.mode_shapes.isChecked()

    def _default_output(self, cv):
        remembered = native_path(layout_value(self.em_layout, META_OUTPUT) or "") or last_output(self.em_layout)
        if writable_output(remembered):     # not a path remembered on another machine
            return remembered
        return default_output(cv.filename() or os.path.join(os.path.expanduser("~"), self.cell.name + ".gds"), "_em.gds")

    def _browse(self):
        path = pya.FileDialog.ask_save_file_name("Export EM layout", self.output.text, "GDSII (*.gds)")
        if path:
            self.output.setText(native_path(path))

    def _change_stackup(self):
        if ask_stackup(self.em_layout):
            self._refresh()

    def _region_text(self):
        """(headline, detail) of the region: the source's parenthesis goes into the detail line."""
        head, _, rest = self.source.partition(" (")
        detail = rest.rstrip(")")
        if self.box is not None:
            size = f"{self.box.width():g} × {self.box.height():g} µm"
            detail = f"{size} at ({self.box.left:g}, {self.box.bottom:g})" + (f", {detail}" if detail else "")
        return head[:1].upper() + head[1:], detail

    def _refresh(self):
        self._fill()
        fit_height(self)

    def _fill(self):
        shapes_only = self.shapes_only()
        head, detail = ("Selected shapes", "") if shapes_only else self._region_text()
        self.region.setText(_marked(OK, head, detail))
        path = stackup_path(self.em_layout)
        self.stackup, error = read_stackup(path) if path else (None, "no stackup chosen yet")
        self.export_button.setEnabled(self.stackup is not None)
        if self.stackup is None:
            self.stackup_label.setText(_marked(ERROR, error))
            self.ports.setText(_marked(ERROR, "choose a stackup first"))
            return
        state, text, tip = stackup_label(self.em_layout)
        self.stackup_label.setText(_marked(state, text))
        self.stackup_label.setToolTip(tip)
        purposes, sources = em_export_purposes(os.path.splitext(native_path(self.output.text.strip()))[0] + ".simcfg",
                                               self.layout_file)
        from_file = f" (from {sources[0]})" if sources else ""
        self.datatypes.setText(_marked(OK, ", ".join(map(str, purposes)) + from_file))
        if shapes_only:
            self.completed = self.selection.completed(self.stackup)
            ports = ports_of(self.em_layout, self.cell, self.completed.ports, stackup=self.stackup)
            names = self.stackup.names()
            added = [f"{n} {names.get(layer, key_text(layer))}" for layer, n in sorted(self.completed.added_vias.items())]
            if self.completed.added_ports:
                added.append(f"{self.completed.added_ports} port shape(s)")
            if self.completed.added_patches:
                added.append(f"{self.completed.added_patches} REF patch(es) of replaced devices")
            self.region.setText(_marked(OK, head, "added: " + (", ".join(added) or "nothing (no vias between the "
                                                                                    "selected metals, no ports)")))
        else:
            clip = None if self.box is None else self.box.to_itype(self.em_layout.dbu)
            ports = collect_ports(self.em_layout, self.cell, clip, stackup=self.stackup)
        devices = find_layout_devices(self.em_layout, self.cell, self.stackup)[0]
        checks = export_checks(self.em_layout, self.cell, self.stackup, ports, devices,
                               ground_seeds(self.em_layout), self.box, self.layout_file,
                               layout_technology(self.em_layout)[0])
        problems, left_out = checks["problems"], checks["left_out"]
        if not ports:
            self.ports.setText(_marked(WARN, "no ports in the region", "add them with the EM Port tool"))
            return
        notes = []
        if left_out:
            notes.append(f"port(s) {', '.join(map(str, left_out))}: no settings, left out of the .simcfg "
                         "(their shapes are exported)")
        # "no port settings" of a left-out port is already said in the line above
        notes += [p for p in problems if not p.endswith(": no port settings")]
        if checks["numbering_error"]:
            notes.append(f"{checks['numbering_error']}: the export is not possible")
            self.export_button.setEnabled(False)
        elif checks["renumbered"]:
            notes.append("renumbered for the export (.snp port ← layout port): " +
                         ", ".join(f"{new} ← {old}" for new, old in checks["renumbered"]))
        state = ERROR if checks["numbering_error"] else WARN if problems or left_out else OK
        headline = f"{len(ports)} port(s)" + ("" if problems or left_out else ", all complete")
        self.ports.setText(_marked(state, headline, "\n".join("• " + n for n in notes)))


def export_region():
    view, cv = _current()
    if view is None:
        return
    layout, cell = cv.layout(), cv.cell
    box, source, selection = region_source(view, cv)

    dialog = ExportDialog(cv, box, source, selection)
    while True:
        if not dialog.exec_():
            return
        gds_path = native_path(dialog.output.text.strip())
        problem = None
        if not gds_path.lower().endswith(".gds"):
            problem = "The output file must end with .gds."
        elif not writable_output(gds_path):
            problem = f"{gds_path} is not in an existing folder. Choose the output file with Browse..."
        elif cv.filename() and os.path.normcase(os.path.abspath(gds_path)) == os.path.normcase(os.path.abspath(cv.filename())):
            problem = "The output file is the layout itself. Choose another file."
        if problem is None:
            if (os.path.exists(gds_path) and gds_path != native_path(layout_value(layout, META_OUTPUT)) and
                    pya.MessageBox.question("EM Export", f"{gds_path} exists. Overwrite it?",
                                            pya.MessageBox.Yes | pya.MessageBox.No) != pya.MessageBox.Yes):
                continue
            break
        pya.MessageBox.warning("EM Export", problem, pya.MessageBox.Ok)

    from .regions import is_split
    if selection is None and is_split(layout, cell):
        _export_pieces(view, cv, dialog, gds_path)
        return
    selected = dialog.completed if dialog.shapes_only() else None
    result = export_em(layout, cell, dialog.stackup, gds_path, layout_technology(layout)[0], box=box,
                       selection=selected, seeds=ground_seeds(layout), layout_file=cv.filename() or None)
    simcfg_path, port_list, kept = result["simcfg"], result["port_list"], result["kept_settings"]
    set_layout_value(layout, META_OUTPUT, gds_path, "EM export output file")
    settings = _load_settings()
    open_after = dialog.open_after.isChecked()
    tool = TOOLS[dialog.open_tool.currentIndex]
    settings["open_setupem"] = open_after               # "open after the export", whichever program
    settings["open_with"] = tool
    settings.pop("export_mode", None)      # no longer remembered: a selection always starts as "selected shapes"
    _save_settings(settings)
    _status(f"Exported {gds_path} and {os.path.basename(simcfg_path)} ({len(port_list)} of {result['ports']} port(s) "
            "in the .simcfg" + ("; port walls " + ", ".join(result["port_walls"]) if result["port_walls"] else "") +
            ("; the other settings kept" if kept else "") + ")" + describe_port_changes(result["port_changes"]) +
            describe_variants(result["variants"]) +
            describe_old_scripts(gds_path, simcfg_path, port_list, result["variants"]), 10)
    if open_after:
        open_simcfg(simcfg_path, tool)


def _export_pieces(view, cv, dialog, gds_path):
    """Export All of a split region (pieces.export_pieces): the whole region and every piece; the problems stop it."""
    from .pieces import export_pieces, stale_piece_folders
    layout, cell = cv.layout(), cv.cell
    result = export_pieces(layout, cell, dialog.stackup, gds_path, layout_technology(layout)[0],
                           seeds=ground_seeds(layout), layout_file=cv.filename() or None)
    if result["problems"]:
        pya.MessageBox.warning("EM Export", "The split region was not exported:\n\n- " +
                               "\n- ".join(result["problems"][:15]), pya.MessageBox.Ok)
        return
    whole = result["whole"]
    set_layout_value(layout, META_OUTPUT, gds_path, "EM export output file")
    settings = _load_settings()
    open_after = dialog.open_after.isChecked()
    tool = TOOLS[dialog.open_tool.currentIndex]
    settings["open_setupem"] = open_after
    settings["open_with"] = tool
    _save_settings(settings)
    names = ", ".join(p["name"] for p in result["set"]["pieces"])
    _status(f"Exported {len(result['set']['pieces'])} pieces ({names}) into {os.path.basename(result['folder'])}, "
            f"and the whole region {os.path.basename(gds_path)} ({len(result['set']['external'])} ports of the "
            "joined result)" + describe_port_changes(result["port_changes"]) + describe_variants(whole["variants"]) +
            describe_old_scripts(gds_path, whole["simcfg"], whole["port_list"], whole["variants"]), 10)
    if result["warnings"]:
        pya.MessageBox.info("EM Export", "Exported. Please check:\n\n- " + "\n- ".join(result["warnings"]),
                            pya.MessageBox.Ok)
    stale = stale_piece_folders(result["folder"], result["set"])
    if stale and pya.MessageBox.question(
            "EM Export", "These files and model folders belong to pieces that are no longer in the region:\n\n" +
            "\n".join(os.path.basename(p) for p in stale[:20]) + ("\n..." if len(stale) > 20 else "") +
            "\n\nRemove them? (Their results can then no longer be reused.)",
            pya.MessageBox.Yes | pya.MessageBox.No) == pya.MessageBox.Yes:
        for path in stale:
            if os.path.isdir(path):
                shutil.rmtree(path, ignore_errors=True)
            elif os.path.isfile(path):
                os.remove(path)
    if open_after:
        open_simcfg(whole["simcfg"], tool)


def split_tool():
    view, cv = _current()
    if view is not None:
        view.switch_mode("em_split_tool")


def number_pieces(view, cv):
    """Give the EM region boxes without a piece number one (regions.number_pieces), in one undo step."""
    from .regions import needs_numbers, number_pieces as number
    layout = cv.layout()
    if not needs_numbers(layout, cv.cell):
        return []
    view.transaction("Number EM region pieces")
    try:
        return number(layout, cv.cell)
    finally:
        view.commit()


def import_pieces():
    """Import Pieces: the EM region boxes (with their numbers), the stackup and the ground marks of an earlier
    export's .simcfg (pieces.read_set), then the warnings of what no longer fits."""
    from .pieces import apply_set, import_warnings, read_set
    from .regions import region_shapes
    view, cv = _current()
    if view is None:
        return
    layout, cell = cv.layout(), cv.cell
    last = last_simcfg(layout)
    start = os.path.dirname(last) if last else os.path.dirname(cv.filename() or "") or "."
    path = pya.FileDialog.ask_open_file_name("Import Pieces from an EM Export", start, "setupEM files (*.simcfg)")
    if not path:
        return
    try:
        imported = read_set(path)
    except (OSError, ValueError, KeyError, TypeError) as e:
        pya.MessageBox.warning("EM Export", f"{os.path.basename(path)} can't be imported: {e}", pya.MessageBox.Ok)
        return
    if region_shapes(layout, cell) and pya.MessageBox.question(
            "EM Export", "Replace the EM region box(es) of this layout by the imported pieces?",
            pya.MessageBox.Yes | pya.MessageBox.No) != pya.MessageBox.Yes:
        return
    backup_original(layout)
    create_layers(layout, [EM_REGION])
    view.transaction("Import EM region pieces")
    try:
        seeds = apply_set(layout, cell, imported)
        view.add_missing_layers()
    finally:
        view.commit()
    if imported.get("stackup") and os.path.isfile(imported["stackup"]):
        set_stackup(layout, imported["stackup"])
    if seeds:
        _set_ground_seeds(layout, seeds)
    stackup = read_stackup(stackup_path(layout))[0] if stackup_path(layout) else None
    devices = find_layout_devices(layout, cell, stackup)[0] if stackup is not None else []
    warnings = import_warnings(layout, cell, stackup, imported, devices)
    count = len(imported["pieces"])
    text = (f"Imported {count} piece(s)" if count > 1 else "Imported the EM region box") + \
        f" and {len(seeds)} ground mark(s) from {os.path.basename(path)}." + \
        (" Create Proposed Ports puts the ports at the cuts back." if count > 1 else "")
    if warnings:
        pya.MessageBox.warning("EM Export", text + "\n\nPlease check:\n- " + "\n- ".join(warnings), pya.MessageBox.Ok)
    else:
        _status(text, 10)


class ThermalExportDialog(pya.QDialog):
    """The thermal export (thermal.py): region, stackup, output file, the heat sources, the program to open."""

    def __init__(self, cv, box, source):
        super().__init__(pya.Application.instance().main_window())
        self.em_layout, self.cell, self.box, self.source = cv.layout(), cv.cell, box, source
        self.layout_file = cv.filename() or None     # for the layout's own setupThermal file (its markers)
        self.stackup = None
        self.setWindowTitle("Export for Thermal")
        self.resize(640, 0)
        form = pya.QFormLayout(self)
        form.setLabelAlignment(pya.Qt.AlignRight | pya.Qt.AlignTop)
        self.region = pya.QLabel()
        self.region.setWordWrap(True)
        add_form_row(self, form, "<b>Region</b>", self.region)
        self.stackup_label = _stackup_row(self, form, self._change_stackup, "<b>Stackup</b>")
        self.output = pya.QLineEdit(self._default_output(cv))
        self.output.setToolTip(f"The .tsimcfg (for {' and '.join(THERMAL_TOOLS)}) and the thermal map are written next to it, "
                               "with the same name")
        browse = pya.QPushButton("Browse...")
        browse.clicked += self._browse
        row = pya.QHBoxLayout()
        row.addWidget(self.output, 1)
        row.addWidget(browse)
        add_form_row(self, form, "<b>Output</b>", row)
        self.sources = pya.QLabel()
        add_form_row(self, form, "<b>Heat sources</b>", self.sources)
        self.boundaries = pya.QLabel()
        add_form_row(self, form, "<b>Boundaries</b>", self.boundaries)
        self.left_out = pya.QLabel()
        add_form_row(self, form, "<b>Left out</b>", self.left_out)
        self.lvsdb = pya.QLabel()
        self.lvsdb.setWordWrap(True)
        change_lvs = pya.QPushButton("Change...")
        change_lvs.clicked += self._change_lvsdb
        clear_lvs = pya.QPushButton("Clear")
        clear_lvs.clicked += self._clear_lvsdb
        row = pya.QHBoxLayout()
        row.addWidget(self.lvsdb, 1)
        row.addWidget(change_lvs)
        row.addWidget(clear_lvs)
        add_form_row(self, form, "<b>Instance names</b>", row)
        line = pya.QFrame()
        line.setFrameShape(pya.QFrame.HLine)
        line.setFrameShadow(pya.QFrame.Sunken)
        add_form_row(self, form, line)
        settings = _load_settings()
        self.open_after, self.open_tool = _open_row(THERMAL_TOOLS, settings.get("open_setupthermal", True),
                                                    open_with(settings, thermal=True))
        buttons = pya.QDialogButtonBox(self)
        self.export_button = buttons.addButton("Export", pya.QDialogButtonBox.AcceptRole)
        buttons.addButton(pya.QDialogButtonBox.Cancel)
        buttons.accepted += self.accept
        buttons.rejected += self.reject
        row = pya.QHBoxLayout()
        row.addWidget(self.open_after)
        row.addWidget(self.open_tool)
        row.addStretch(1)
        row.addWidget(buttons)
        add_form_row(self, form, row)
        self._refresh()

    def _default_output(self, cv):
        remembered = (native_path(layout_value(self.em_layout, META_THERMAL_OUTPUT) or "") or
                      last_output(self.em_layout, thermal=True))
        if writable_output(remembered):
            return remembered
        return default_output(cv.filename() or os.path.join(os.path.expanduser("~"), self.cell.name + ".gds"),
                              "_thermal.gds")

    def _browse(self):
        path = pya.FileDialog.ask_save_file_name("Export thermal layout", self.output.text, "GDSII (*.gds)")
        if path:
            self.output.setText(native_path(path))

    def _change_lvsdb(self):
        if ask_lvsdb(self.em_layout):
            self._refresh()

    def _clear_lvsdb(self):
        clear_lvsdb(self.em_layout)
        self._refresh()

    def _change_stackup(self):
        if ask_stackup(self.em_layout):
            self._refresh()

    def _refresh(self):
        self._fill()
        fit_height(self)

    def _fill(self):
        lvsdb = lvsdb_path(self.em_layout)
        if not lvsdb:
            self.lvsdb.setText(_marked(OK, "none (optional)"))
        elif os.path.isfile(lvsdb):
            self.lvsdb.setText(_marked(OK, os.path.basename(lvsdb)))
        else:
            self.lvsdb.setText(_marked(ERROR, f"{os.path.basename(lvsdb)} not found"))
        self.lvsdb.setToolTip(lvsdb or "From KLayout's LVS of this layout against your schematic: each heat source "
                              "gets the name of its schematic instance, so the powers of your circuit simulation can "
                              "be assigned by name. Without it, the names of an earlier export are kept.")
        head, _, rest = self.source.partition(" (")
        detail = rest.rstrip(")")
        if self.box is not None:
            detail = f"{self.box.width():g} × {self.box.height():g} µm at ({self.box.left:g}, {self.box.bottom:g})" + \
                (f", {detail}" if detail else "")
        self.region.setText(_marked(OK, head[:1].upper() + head[1:]))
        self.region.setToolTip(detail)
        path = stackup_path(self.em_layout, "thermal")
        self.stackup, error = read_stackup(path) if path else (None, "no stackup chosen yet")
        self.export_button.setEnabled(False)
        for label in (self.sources, self.boundaries, self.left_out):
            label.setText("")
            label.setToolTip("")
        if self.stackup is None:
            self.stackup_label.setText(_marked(ERROR, error))
            self.sources.setText(_marked(ERROR, "choose a stackup first"))
            return
        state, text, tip = stackup_label(self.em_layout, "thermal")
        self.stackup_label.setText(_marked(state, text))
        self.stackup_label.setToolTip(tip)
        technology = layout_technology(self.em_layout)[0]
        try:
            sources = heat_sources(self.em_layout, self.cell, self.stackup, technology, self.box,
                                   thermal_resistors(self.em_layout))
        except ValueError as e:     # devices in the region, but the stackup has no layer for their heat sources
            self.sources.setText(_marked(ERROR, "no layer for the heat sources"))
            self.sources.setToolTip(str(e))
            return
        try:
            target = heat_target(self.stackup, technology)
        except ValueError:
            target = None           # no devices, so no such layer needed
        self.export_button.setEnabled(True)
        kinds, origin, left_out = marker_preview(self.em_layout, self.cell, self.stackup, self.box,
                                                 self.layout_file, native_path(self.output.text.strip()), technology)
        # one short line per row; the details are in the tooltips
        own_sources = [l for l, k in kinds.items() if k == "source"]
        own_boundaries = [l for l, k in kinds.items() if k == "constanttemp"]
        unset = [l for l, k in kinds.items() if k is None]
        fallback = [s.device.id for s in sources if not s.from_pdk]
        cut = [s.device.id for s in sources if s.cut]
        parts = [_count(len(sources), "device")] if sources else []
        if own_sources:
            parts.append(f"{len(own_sources)} from your layout")
        if fallback:
            parts.append(f"{len(fallback)} without heat area")
        if cut:
            parts.append(f"{len(cut)} cut by the region")
        if unset:
            parts.append(_count(len(unset), "marker") + " without settings")
        if not thermal_resistors(self.em_layout):
            parts.append("resistors left out")
        tips = [f"One per device, in the z range of {target_names(sources, target or 'its heat target layer')}; "
                "power 0 W until set "
                "after the export (Load powers...)."]
        if fallback:
            tips.append("Without heat area, the bounding box is used (a lower peak temperature): " + ", ".join(fallback))
        from_rule = [s.device.id for s in sources if s.how == "rule"]
        if from_rule:
            tips.append("From the PDK's rule (this PDK draws no heat shapes): " + ", ".join(from_rule))
        if cut:
            tips.append("Partly outside the region: " + ", ".join(cut))
        tips.extend(describe_footprints(footprint_summary(sources)))
        if not thermal_resistors(self.em_layout):
            tips.append("Resistors are left out: no heat source, polysilicon not drawn (EM > Thermal > Resistors as "
                        "Heat Sources, or the panel's Sources step).")
        if kinds:
            tips.append("Your own markers stay on their layers: " + describe_markers(kinds, origin))
        self.sources.setText(_marked(WARN if fallback or cut or unset or not parts else OK,
                                     ", ".join(parts) or "none: add them after the export"))
        self.sources.setToolTip("\n".join(tips))
        self.boundaries.setText(_marked(OK, f"{len(own_boundaries)} from your layout" if own_boundaries else
                                        "set after the export"))
        self.boundaries.setToolTip("Without a boundary, the export adds a placeholder on the region outline; choose "
                                   "its target layer after the export.")
        self.left_out.setText(_marked(OK, _count(len(left_out), "layer") + " not in the stackup" if left_out else "none"))
        self.left_out.setToolTip(", ".join(f"{l}/{d}" for l, d in left_out) +
                                 " (many here can mean the wrong stackup)" if left_out else "")


def export_thermal_region():
    """Export the region for setupThermal / gds2palace's Elmer thermal mode (thermal.py)."""
    view, cv = _current()
    if view is None:
        return
    layout, cell = cv.layout(), cv.cell
    box, source, _selection = region_source(view, cv)       # a selection counts by its bounding box
    dialog = ThermalExportDialog(cv, box, source)
    while True:
        if not dialog.exec_():
            return
        gds_path = native_path(dialog.output.text.strip())
        problem = None
        if not gds_path.lower().endswith(".gds"):
            problem = "The output file must end with .gds."
        elif not writable_output(gds_path):
            problem = f"{gds_path} is not in an existing folder. Choose the output file with Browse..."
        elif cv.filename() and os.path.normcase(os.path.abspath(gds_path)) == os.path.normcase(os.path.abspath(cv.filename())):
            problem = "The output file is the layout itself. Choose another file."
        if problem is None:
            if (os.path.exists(gds_path) and gds_path != native_path(layout_value(layout, META_THERMAL_OUTPUT)) and
                    pya.MessageBox.question("EM Export", f"{gds_path} exists. Overwrite it?",
                                            pya.MessageBox.Yes | pya.MessageBox.No) != pya.MessageBox.Yes):
                continue
            break
        pya.MessageBox.warning("EM Export", problem, pya.MessageBox.Ok)
    lvsdb = lvsdb_path(layout)
    if lvsdb and not os.path.isfile(lvsdb):
        pya.MessageBox.warning("EM Export", f"The LVS database {lvsdb} does not exist.", pya.MessageBox.Ok)
        return
    try:
        result = export_thermal(layout, cell, dialog.stackup, gds_path, layout_technology(layout)[0], box=box,
                                lvsdb=lvsdb or None, layout_file=cv.filename() or None,
                                resistors=thermal_resistors(layout))
    except ValueError as e:
        pya.MessageBox.warning("EM Export", str(e), pya.MessageBox.Ok)
        return
    set_layout_value(layout, META_THERMAL_OUTPUT, gds_path, "thermal export output file")
    lvs = result["lvs"]
    if lvs and (lvs["unnamed"] or lvs["conflicts"] or lvs["notes"]):
        lines = [f"{lvs['named']} of {result['sources']} heat source(s) got their schematic name from LVS."]
        lines += lvs["notes"]
        if lvs["unnamed"]:
            lines.append("No LVS device: " + ", ".join(lvs["unnamed"]))
        if lvs["conflicts"]:
            lines.append("Several LVS devices with different names (none used): " + "; ".join(lvs["conflicts"]))
        pya.MessageBox.warning("EM Export", "\n\n".join(lines), pya.MessageBox.Ok)
    settings = _load_settings()
    tool = THERMAL_TOOLS[dialog.open_tool.currentIndex]
    settings["open_setupthermal"] = dialog.open_after.isChecked()
    settings["open_with_thermal"] = tool
    _save_settings(settings)
    _status(f"Exported {gds_path} and {os.path.basename(result['tsimcfg'])} ({result['sources']} heat source(s)" +
            (f", {lvs['named']} named from LVS" if lvs else "") +
            ("; the other settings kept" if result["kept_settings"] else "") + ")" +
            describe_variants(result["variants"]), 10)
    if dialog.open_after.isChecked():
        open_simcfg(result["tsimcfg"], tool)


def describe_old_scripts(gds_path, simcfg_path, port_list, variants):
    """For the status line after an export: '; old ports: my_line.py', '' if there are none. Only the scripts that no
    program updates, e.g. a script written by hand. For the others, setupEM and setupSim take care when they open the
    settings file, so the export asks and explains nothing."""
    from .modelcheck import linked_scripts, old_scripts, variant_scripts
    folders = [os.path.dirname(os.path.abspath(gds_path))]
    data = {}
    try:
        with open(simcfg_path) as f:
            data = json.load(f)
        sim_path = data.get("saved_values", {}).get("sim_path")
        if sim_path:
            folders.append(sim_path)
    except (OSError, ValueError, AttributeError):
        pass
    handled = linked_scripts(data, simcfg_path) | set(variant_scripts(gds_path, variants["updated"]))
    names = old_scripts(gds_path, port_list, folders, handled)
    return "; old ports: " + ", ".join(names) if names else ""


# ---------- ports ----------

class PortDialog(pya.QDialog):
    """Port settings for one or more port shapes. Layer choices: the metals drawn at the port(s), or all stackup
    metals. available(stackup) gives the metals at the port; the stackup can be changed here."""

    def __init__(self, layout, available, current, count):
        super().__init__(pya.Application.instance().main_window())
        self.em_layout, self.available_for, self.current = layout, available, current
        self.setWindowTitle("Port Settings")
        form = pya.QFormLayout(self)
        add_form_row(self, form, pya.QLabel(f"{count} port shape(s)"))
        self.stackup_label = _stackup_row(self, form, self._change_stackup)
        self.at_port = pya.QLabel()
        self.at_port.setWordWrap(True)
        add_form_row(self, form, "Drawn at the port" if count == 1 else f"Drawn at all {count} shapes", self.at_port)
        self.show_all = pya.QCheckBox("offer all stackup metals")
        self.show_all.toggled += lambda checked: self._fill()
        add_form_row(self, form, "", self.show_all)
        self.direction = pya.QComboBox()
        self.direction.addItems(list(DIRECTIONS))
        self.from_layer, self.to_layer, self.target = pya.QComboBox(), pya.QComboBox(), pya.QComboBox()
        self.z0 = pya.QLineEdit(f"{current.z0:g}")
        self.excited = pya.QCheckBox("excited (voltage 1)")
        self.excited.setChecked(current.voltage != 0)
        add_form_row(self, form, "Direction", self.direction)
        add_form_row(self, form, "From layer (via port)", self.from_layer)
        add_form_row(self, form, "To layer (via port)", self.to_layer)
        add_form_row(self, form, "Target layer (in-plane port)", self.target)
        add_form_row(self, form, "Z0 (Ohm)", self.z0)
        add_form_row(self, form, "", self.excited)
        buttons = pya.QDialogButtonBox(self)
        buttons.addButton(pya.QDialogButtonBox.Ok)
        buttons.addButton(pya.QDialogButtonBox.Cancel)
        buttons.accepted += self.accept
        buttons.rejected += self.reject
        add_form_row(self, form, buttons)
        if current.direction in DIRECTIONS:
            self.direction.setCurrentText(current.direction)
        self.direction.currentIndexChanged += lambda index: self._update()
        self.stackup, self.available = None, []
        self._load_stackup()
        self._update()

    def _load_stackup(self):
        path = stackup_path(self.em_layout)
        self.stackup, error = read_stackup(path) if path else (None, "no stackup chosen yet")
        if self.stackup is None:
            self.available = []
            self.stackup_label.setText(f"<b>{error}</b>")
            self.at_port.setText("")
        else:
            state, text, tip = stackup_label(self.em_layout)
            self.stackup_label.setText(_marked(state, text))
            self.stackup_label.setToolTip(tip)
            self.available = self.available_for(self.stackup)
            self.at_port.setText(", ".join(self.available) or "no stackup metal (check the port position)")
        self._fill(initial=True)

    def _change_stackup(self):
        if ask_stackup(self.em_layout):
            self._load_stackup()

    def _fill(self, initial=False):
        available = self.available
        if self.stackup is None:
            names = []
        else:
            # a via port needs two metals: with fewer at the port, offer them all
            names = self.stackup.metal_names() if self.show_all.isChecked() or len(available) < 2 else available
        # keep the user's choice; else the stored from and to if both are offered and differ; else as the EM Port
        # tool: from the top metal at the port down to the next metal below (at the port, else in the stackup)
        top = available[0] if available else ""
        start, end = via_layers(available, top) if top else ("", "")
        if top and not end and self.stackup is not None:
            start, end = via_layers(self.stackup.metal_names(), top)
        stored_from, stored_to = self.current.from_layer, self.current.to_layer
        if stored_from == stored_to or stored_from not in names or stored_to not in names:
            stored_from = stored_to = ""
        for box, stored, default in ((self.from_layer, stored_from, start),
                                     (self.to_layer, stored_to, end),
                                     (self.target, self.current.target, top)):
            chosen = "" if initial else box.currentText
            wanted = next((n for n in (chosen, stored, default) if n and n in names), names[0] if names else "")
            box.clear()
            box.addItems(names)
            box.setCurrentText(wanted)

    def _update(self):
        via = "Z" in self.direction.currentText
        self.from_layer.setEnabled(via)
        self.to_layer.setEnabled(via)
        self.target.setEnabled(not via)

    def result_settings(self):
        try:
            z0 = float(self.z0.text)
        except ValueError:
            z0 = 50.0
        return PortSettings(self.direction.currentText, self.from_layer.currentText, self.to_layer.currentText,
                            self.target.currentText, z0, (self.current.voltage or 1.0) if self.excited.isChecked() else 0.0)


def _selected_port_shapes(view, cv):
    """[(shape, trans into the current cell)] of the selected port shapes."""
    layout = cv.layout()
    shapes = []
    for obj in view.each_object_selected():
        if obj.cv_index != view.active_cellview_index or obj.is_cell_inst():
            continue
        info = layout.get_info(obj.layer)
        if info.layer in PORT_LAYERS and info.datatype == 0:
            shapes.append((obj.shape, obj.trans()))
    return shapes


def shown_ports(layout, cell, ports, stackup=None):
    """({port layer: pipeline.ShownPort}, [files that this was read from]): the ports ({layer: Port}) of the last export
    with the values of its settings file (.simcfg), which holds the model. ({}, []) without an export."""
    gds_path = last_output(layout) if ports else ""
    if not ports or not gds_path or not os.path.isabs(gds_path):
        return {}, []
    from .regions import is_split
    if is_split(layout, cell):
        from .pieces import shown_piece_ports
        return shown_piece_ports(layout, cell, stackup, ports, gds_path)
    return pipeline.shown_ports(layout, cell, ports, gds_path)


def _shown_at(layout, cell):
    """shown_ports of all ports of cell"""
    path = stackup_path(layout)
    stackup = read_stackup(path)[0] if path else None
    return shown_ports(layout, cell, collect_ports(layout, cell, stackup=stackup), stackup)[0]


def use_ports_again(view, cv, ports):
    """Ports that were removed in the model come back with the next export. ports: [Port]"""
    shown = _shown_at(cv.layout(), cv.cell)
    backup_original(cv.layout())
    view.transaction("Use ports in the model again")
    try:
        for port in ports:
            for shape, _, _ in port.items if port.layer in shown else ():
                shape.set_property(SET_KEY, shown[port.layer].mark)
    finally:
        view.commit()


def edit_ports(view, cv, shapes, current=None):
    """Open the port dialog for [(shape, trans)] and store the result on the shapes. Returns True if applied. current: the
    settings of a new port. Without it, the dialog shows the ports as they are in the model (shown_ports), and what is set
    here goes into the model with the next export."""
    layout, cell = cv.layout(), cv.cell
    if not stackup_path(layout) and not ask_stackup(layout):
        return False

    def available(stackup):
        common = None
        for shape, trans in shapes:
            here = metals_at(layout, cell, stackup, shape.bbox().transformed(trans))
            common = here if common is None else [n for n in common if n in here]
        return common or []

    settings = _load_settings()
    layers = [layout.get_info(shape.layer).layer for shape, _ in shapes]
    shown = _shown_at(layout, cell) if current is None else {}
    current = current or (shown[layers[0]].settings if layers[0] in shown else None) or settings_of(shapes[0][0])
    if current is None:     # the last port's direction, Z0 and excitation; its layers belong to another place
        last = PortSettings.decode(settings.get("last_port")) or PortSettings()
        current = PortSettings(last.direction, z0=last.z0, voltage=last.voltage)
    dialog = PortDialog(layout, available, current, len(shapes))
    if not dialog.exec_():
        return False
    new = dialog.result_settings()
    backup_original(layout)
    view.transaction("Port settings")
    try:
        for (shape, _), layer in zip(shapes, layers):
            here = copy.copy(new)
            port = shown.get(layer)
            if port is not None:
                if port.values is not None and is_via(port.values) and new.is_via and new.direction == current.direction:
                    here.direction = port.settings.direction    # not changed in the dialog: each port keeps its own
                shape.set_property(SET_KEY, port.mark)
            shape.set_property(PROP_KEY, here.encode())
    finally:
        view.commit()
    settings["last_port"] = new.encode()
    _save_settings(settings)
    if dialog.stackup is None:
        problems = ["no readable stackup: the layers were not checked"]
    else:
        drawn = {name for name, _ in drawn_metals(dialog.stackup)}
        problems = new.problems(dialog.stackup.metal_names())
        problems += [f"{n} is not drawn at the port" for n in new.layer_names()
                     if n in drawn and n not in dialog.available]
    if problems:
        pya.MessageBox.warning("EM Export", "\n".join(problems), pya.MessageBox.Ok)
    return True


def port_settings():
    view, cv = _current()
    if view is None:
        return
    shapes = _selected_port_shapes(view, cv)
    if not shapes:
        pya.MessageBox.warning("EM Export", "Select one or more port shapes first (layers 201..299, datatype 0), "
                               "or create one with the EM Port tool.", pya.MessageBox.Ok)
        return
    edit_ports(view, cv, shapes)


def port_overview():
    view, cv = _current()
    if view is None:
        return
    path = stackup_path(cv.layout())
    stackup = read_stackup(path)[0] if path else None
    ports = collect_ports(cv.layout(), cv.cell, stackup=stackup)
    if not ports:
        pya.MessageBox.info("EM Export", f"Cell {cv.cell.name} has no port shapes on layers 201..299.", pya.MessageBox.Ok)
        return
    shown = shown_ports(cv.layout(), cv.cell, ports, stackup)[0]
    lines = [f"Ports in cell {cv.cell.name}:"]
    for layer in sorted(ports):
        port = ports[layer]
        settings = shown[layer].settings if layer in shown else port.settings
        lines.append(f"  port {port.number:2d} (layer {layer}, {port.shapes} shape(s)): "
                     + (str(settings) if settings else shown[layer].changed if layer in shown and shown[layer].changed else
                        "no settings"))
    if stackup is not None:
        problems = check_ports(ports, stackup)
        lines += ["", f"Checked against {os.path.basename(stackup.path)}:"] + (problems or ["all complete"])
    pya.MessageBox.info("EM Export", "\n".join(lines), pya.MessageBox.Ok)


def port_tool():
    view, cv = _current()
    if view is not None:
        view.switch_mode("em_port_tool")


# ---------- menu ----------

_actions = []    # keep references, or the menu entries lose their handlers
_panel = None    # the EM panel (panel.EMPanel) in its dock, once created
_dock = None


def refresh_panel():
    if _panel is not None:
        _panel.refresh()


def _panel_open():
    """The EM panel is open: shown, or a tab behind another dock (Layers). Closed (X), it is EM switched off: no
    checks until EM > EM Panel opens it again."""
    return _dock is not None and _dock.toggleViewAction().isChecked()


def show_panel():
    """Show the EM panel, docked at the right of the main window (created on first use)."""
    global _panel, _dock
    main_window = pya.Application.instance().main_window()
    if _dock is None:
        from .panel import EMPanel
        from . import __version__
        _dock = pya.QDockWidget(f"EM Export {__version__}", main_window)    # the version a bug report needs
        _dock.setObjectName("klayout_em_export_panel")
        # in a scroll area: a dock shorter than the open details gets a scrollbar instead of squeezed buttons
        _dock._scroll = pya.QScrollArea(_dock)
        _dock._scroll.setWidgetResizable(True)
        _dock._scroll.setFrameShape(pya.QFrame.NoFrame)
        _panel = EMPanel(_dock._scroll, is_open=_panel_open)
        _dock._scroll.setWidget(_panel)
        _dock.setWidget(_dock._scroll)
        main_window.addDockWidget(pya.Qt.RightDockWidgetArea, _dock)
        # the EM tools' toolbar icons follow the panel: closed (X), they go; EM > EM Panel brings both back. The
        # toggle-view action tells closed from merely hidden behind another tab (Layers), which keeps them
        _dock.toggleViewAction().toggled += _show_tools
        _dock.show()
        # KLayout restores its saved window layout before the plug-in creates this dock, and Qt then gives the late
        # dock a default, squeezed place. The saved layout has the panel's place and size from the last exit: apply it
        # again now that the panel exists. The first time (no saved layout with the panel yet): half the window height
        if not _restore_window_state(main_window):
            _dock._size_timer = pya.QTimer(_dock)
            _dock._size_timer.singleShot = True
            _dock._size_timer.timeout = _first_panel_size
            _dock._size_timer.start(300)
    _dock.show()
    _show_tools(True)
    _panel.refresh()


TOOL_ENTRIES = ("@toolbar.em_port_tool", "@toolbar.em_ground_tool", "@toolbar.em_split_tool", "@toolbar.em_region_tool")
TOOL_MODES = tuple(name.split(".", 1)[1] for name in TOOL_ENTRIES)


def _show_tools(shown):
    """The EM tools in the toolbar while the EM panel is open, not when it is closed (working on other things, with
    other plug-ins' icons); they stay in the EM menu. An EM tool still active when the panel closes gives way to
    Select. The next KLayout start keeps it that way: a closed panel is not created (install_menu)."""
    settings = _load_settings()
    if settings.get("panel_open", True) != bool(shown):
        settings["panel_open"] = bool(shown)
        _save_settings(settings)
    main_window = pya.Application.instance().main_window()
    menu = main_window.menu()
    for name in TOOL_ENTRIES:
        if menu.is_valid(name):
            menu.action(name).visible = bool(shown)
    if not shown:
        view = main_window.current_view()
        try:
            if view is not None and view.mode_name() in TOOL_MODES:
                view.switch_mode("select")
        except Exception:       # noqa: BLE001 - a KLayout without mode_name: the tool stays, harmless
            pass


def _restore_window_state(main_window):
    """KLayout's saved window layout (config 'window-state'), applied again if it has the EM panel in it. Returns
    True when it was applied."""
    import base64
    try:
        state = pya.Application.instance().get_config("window-state")
        data = base64.b64decode(state) if state else b""
    except Exception:           # noqa: BLE001 - no saved layout, or one KLayout writes otherwise: the default size
        return False
    if "klayout_em_export_panel".encode("utf-16-be") not in data:     # the panel's objectName, as Qt saves it
        return False
    try:
        return bool(main_window.restoreState(data))
    except Exception:           # noqa: BLE001
        return False


def _first_panel_size():
    """The panel's size the first time: half the window's height, 520 px wide (it can then be changed, and KLayout
    keeps it with its window layout)."""
    if _dock is None or _dock.isFloating():
        return
    main_window = pya.Application.instance().main_window()
    h = main_window.height() if callable(main_window.height) else main_window.height
    try:
        main_window.resizeDocks([_dock], [max(560, int(h * 0.5))], pya.Qt.Vertical)
        main_window.resizeDocks([_dock], [520], pya.Qt.Horizontal)
    except Exception:           # noqa: BLE001 - only a size
        pass


def _with_refresh(handler):
    def run():
        handler()
        refresh_panel()
    return run


def _create_circuit():
    from .circuit import create_circuit
    create_circuit()


def _start_panel():
    """The EM panel at KLayout start: open if it was open at the last exit. Closed then (EM switched off), it is not
    created, and nothing of the plug-in runs when a layout is opened; EM > EM Panel switches it on."""
    if _load_settings().get("panel_open", True):
        show_panel()
    else:
        _show_tools(False)


def install_menu():
    if _actions:
        _start_panel()      # installed already (a second autorun, a reloaded macro): the menu stays as it is
        return
    from . import layernames
    from .tool import GroundToolFactory, PortToolFactory, RegionToolFactory, SplitToolFactory
    layernames.watch(pya.Application.instance().main_window())
    _actions.append(PortToolFactory())     # registers the EM Port tool in the toolbar
    _actions.append(GroundToolFactory())   # and the EM Ground tool
    _actions.append(SplitToolFactory())    # and the Split Region tool
    _actions.append(RegionToolFactory())   # and the Draw Region tool
    menu = pya.Application.instance().main_window().menu()
    if not menu.is_valid("em_menu"):
        menu.insert_menu("help_menu", "em_menu", "EM")    # own menu in the menu bar, before Help
    # in the order of the panel's steps; the tools' how-to is their tooltip and their status bar hint
    entries = (("show_panel", "EM Panel", show_panel, None),
               None,
               ("choose_stackup", "Stackup...", choose_stackup, None),
               ("em_cleanup", "Clean Up Layout", [
                   ("remove_dummy_fill", "Remove Dummy Fill", remove_dummy_fill, None),
                   ("fill_and_merge", "Fill Density Holes and Merge Metal", fill_and_merge, None)]),
               None,
               ("em_region", "Region", [
                   ("region_tool", "Draw Region Tool", region_tool,
                    "drag a rectangle: the EM region box; Shift+drag: one more box (a piece)"),
                   ("mark_region", "Region from Selection", mark_region,
                    "the bounding box of the selected shapes becomes the EM region box"),
                   ("split_tool", "Split Region Tool", split_tool,
                    "click in the EM region: cut it there into two pieces; Shift+click: a horizontal cut"),
                   ("remove_region", "Remove Region", remove_region,
                    "remove the EM region box (all pieces) and the ports made at its edges"),
                   ("import_pieces", "Import Pieces from an Export...", import_pieces,
                    "the region boxes, their names and the ground marks of an earlier export's .simcfg")]),
               ("em_ground", "Ground", [
                   ("ground_tool", "Ground Tool", ground_tool,
                    "click metal: mark it as ground (every metal under the click); Shift+click: unmark"),
                   ("mark_ground", "Mark Selected as Ground", mark_ground, "mark the selected metal shapes as ground"),
                   ("clear_ground", "Use Ports (Forget the Marks)", clear_ground,
                    "forget the ground marks: ground is the net that most via ports reach")]),
               ("em_ports", "Ports", [
                   ("port_tool", "Port Tool", port_tool,
                    "click a metal edge: via port; Shift+click into a gap: in-plane port"),
                   ("port_settings", "Port Settings...", port_settings, "settings of the selected port shapes"),
                   ("port_overview", "Port Overview", port_overview, "all ports of the cell, checked")]),
               None,
               ("export_region", "Export for EM...", export_region, None),
               *(("open_" + tool.lower(), f"Open Last Export in {tool}", lambda tool=tool: open_last_export(tool), None)
                 for tool in TOOLS),
               ("create_circuit", "Create Circuit from EM Result...", _create_circuit,
                "the EM result with the PDK devices put back, for your circuit simulator"),
               None,
               ("em_thermal", "Thermal", [
                   ("thermal_resistors", "Resistors as Heat Sources", toggle_thermal_resistors, THERMAL_RESISTORS_TIP),
                   ("export_thermal", "Export for Thermal...", export_thermal_region, None),
                   *(("open_thermal_" + tool.lower(), f"Open Last Export in {tool}",
                      lambda tool=tool: open_last_thermal_export(tool), None) for tool in THERMAL_TOOLS)]),
               None,
               ("check_updates", "Check for Updates...", check_for_updates,
                "is a newer release of klayout_em_export out? Says how to update; installs nothing"))
    icons = {"port_tool": PORT_ICON, "ground_tool": GROUND_ICON, "split_tool": SPLIT_ICON, "region_tool": REGION_ICON}

    def add(path, items):
        for n, entry in enumerate(items):
            if entry is None:
                menu.insert_separator(path + ".end", f"separator{n}")
            elif isinstance(entry[2], list):
                name, title, children = entry
                if not menu.is_valid(path + "." + name):
                    menu.insert_menu(path + ".end", name, title)
                add(path + "." + name, children)
            else:
                name, title, handler, tip = entry
                action = pya.Action()
                action.title = title
                if name in icons:
                    action.icon = icons[name]
                if tip:
                    action.tool_tip = tip
                action.on_triggered = _with_refresh(handler)
                if name == "thermal_resistors":
                    global _resistors_action
                    action.checkable = True
                    _resistors_action = action
                    if hasattr(action, "on_menu_opening"):
                        action.on_menu_opening = sync_thermal_resistors     # another layout may be current now
                    sync_thermal_resistors()
                _actions.append(action)
                menu.insert_item(path + ".end", name, action)
    add("em_menu", entries)
    _start_panel()
