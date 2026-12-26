"""Write a setupEM settings file (*.simcfg) for an exported layout.

A new file gets only the files, the cell and the ports; setupEM fills every other setting from its own preferences,
as it does for older settings files. An existing setupEM file is updated instead: the export sets the files, the
cell, the purpose and the ports, and keeps everything else (frequencies, mesh, ...) as last saved in setupEM. The
layout defines the ports; one that the designer changed in setupEM can stay changed (port_changes.py).

Other settings files in the folder that read the same exported layout are variants of the model, e.g. with a finer mesh
or for another simulator. An export again updates them too (update_variants).
"""
import copy
import json
import os

from .modelcheck import port_signature


def port_entry(portnumber, source_layernum, direction, target_layername=None, from_layername=None,
               to_layername=None, port_Z0=50.0, voltage=1.0):
    """One port as setupEM stores it. Via ports (direction Z or -Z) use from/to layers, in-plane ports a target."""
    via = "Z" in direction.upper()
    return {"portnumber": int(portnumber), "source_layernum": int(source_layernum),
            "target_layername": None if via else target_layername,
            "from_layername": from_layername if via else None,
            "to_layername": to_layername if via else None,
            "direction": direction, "port_Z0": float(port_Z0), "voltage": float(voltage)}


def own_setup_files(layout_file, suffixes=(".simcfg", ".tsimcfg"), exclude=()):
    """[(path, data)] of the user's own setupEM / setupThermal files for a layout, newest first: the files with one
    of the suffixes next to layout_file whose GdsFile is that file, not one of exclude (the export's own)."""
    if not layout_file:
        return []
    key = os.path.normcase(os.path.abspath(layout_file))
    folder = os.path.dirname(key)
    skip = {os.path.normcase(os.path.abspath(p)) for p in exclude}
    found = []
    for name in os.listdir(folder) if os.path.isdir(folder) else ():
        path = os.path.join(folder, name)
        if not name.lower().endswith(tuple(suffixes)) or os.path.normcase(path) in skip:
            continue
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            gds = data["saved_values"]["GdsFile"]
        except (OSError, ValueError, KeyError, TypeError):
            continue
        # a relative path is relative to the settings file, as setupEM reads it (the export writes relative paths)
        if gds and os.path.normcase(os.path.abspath(os.path.join(folder, gds))) == key:
            found.append((os.path.getmtime(path), path, data))
    return [(path, data) for _, path, data in sorted(found, key=lambda f: f[0], reverse=True)]


def merged_purposes(*datas):
    """The purposes (datatypes) of setupEM / setupThermal file data together, e.g. (0, 4, 35) for CuPillar shapes on
    41/35; (0,) if none of them has any."""
    purposes = set()
    for data in datas:
        purpose = ((data or {}).get("saved_values") or {}).get("purpose")
        if isinstance(purpose, list) and all(isinstance(p, int) for p in purpose):
            purposes |= set(purpose)
    return tuple(sorted(purposes)) or (0,)


def em_export_purposes(simcfg_path, layout_file):
    """(purposes, source file names) for the EM export: the purposes of the export's previous .simcfg (where setupEM
    keeps the user's choice) and of the user's own setupEM / setupThermal files for the layout together, (0,) without
    any; the names of the user's files that gave some."""
    own = own_setup_files(layout_file)
    sources = [os.path.basename(path) for path, data in own if (data.get("saved_values") or {}).get("purpose")]
    return merged_purposes(read_simcfg(simcfg_path), *(data for _, data in own)), sources


def read_simcfg(path):
    """The setupEM data in path, or None if there is no such file (or it is not a setupEM settings file)."""
    try:
        with open(path) as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("application") != "setupEM" or \
            not isinstance(data.get("saved_values"), dict):
        return None
    return data


SIDES = ("xmin", "xmax", "ymin", "ymax", "zmin", "zmax")     # order of settings['boundary']


def with_port_walls(boundary, sides):
    """settings['boundary'] (6 values, a single value or missing) with 'PORTWALL' on sides; the other sides as
    they were (missing: 'ABC', gds2palace's default)."""
    if isinstance(boundary, (list, tuple)) and len(boundary) == 6:
        values = list(boundary)
    else:
        values = [boundary if isinstance(boundary, str) and boundary else "ABC"] * 6
    for side in sides:
        values[SIDES.index(side)] = "PORTWALL"
    return values


def _most_common(values):
    return max(values, key=values.count) if values else None


def without_port_walls(saved, sides):
    """Take the port wall off sides (xmin, ...) in saved (setupEM saved_values), in place: a port wall without an
    in-plane port on it stops gds2palace ("port wall ... has no port"). The side gets the boundary, dielectric
    margin and air of the other sides (setupEM set 0 on a port wall: an absorbing boundary there would sit on the
    metal), and its port wall settings (extension, reference plane shift) are dropped."""
    boundary = saved.get("boundary")
    if not (isinstance(boundary, (list, tuple)) and len(boundary) == 6):
        return
    values = list(boundary)
    others = [values[i] for i, side in enumerate(SIDES) if values[i] != "PORTWALL"]
    for side in sides:
        values[SIDES.index(side)] = _most_common(others) or "ABC"
    saved["boundary"] = values
    walls = {side for side, value in zip(SIDES, values) if value == "PORTWALL"}
    for key, order in (("margin", SIDES[:4]), ("air_around", SIDES)):
        per_side = saved.get(key)
        if not (isinstance(per_side, list) and len(per_side) == len(order)):
            continue            # one value for all sides: setupEM did not change it for the port wall
        rest = [v for side, v in zip(order, per_side) if side not in walls and side not in sides]
        default = _most_common(rest)
        if default is not None:
            saved[key] = [default if side in sides else v for side, v in zip(order, per_side)]
    for key in ("port_wall_extension", "reference_plane_shift"):
        if isinstance(saved.get(key), dict):
            for side in sides:
                saved[key].pop(side, None)
            if not saved[key]:
                del saved[key]


def write_simcfg(path, gds_file, stackup_file, cellname, ports=(), purpose=(0,), port_walls=()):
    """Write or update path. port_walls: sides (xmin, ...) that get gds2palace's port wall; a side that has one in
    the existing file but is not in port_walls loses it (without_port_walls); the other sides keep their boundary.
    Returns True if an existing setupEM file was updated (its other settings kept)."""
    data = read_simcfg(path)
    updated = data is not None
    if data is None:
        data = {"application": "setupEM", "data_format": "1.0", "saved_values": {"unit": 1e-06}}
    data["saved_values"].update({
        "purpose": list(purpose),
        "GdsFile": os.path.abspath(gds_file).replace("\\", "/"),
        "SubstrateFile": os.path.abspath(stackup_file).replace("\\", "/"),
        "cellname": cellname,
    })
    boundary = data["saved_values"].get("boundary")
    if isinstance(boundary, (list, tuple)) and len(boundary) == 6:
        stale = [side for side, value in zip(SIDES, boundary) if value == "PORTWALL" and side not in port_walls]
        without_port_walls(data["saved_values"], stale)
    if port_walls:
        data["saved_values"]["boundary"] = with_port_walls(data["saved_values"].get("boundary"), port_walls)
    data["ports"] = list(ports)
    with open(path, "w") as f:
        json.dump(data, f, indent=4)
    return updated


def same_path(a, b, folder_a, folder_b):
    """Whether two paths of settings files (a relative one is relative to its file's folder) are the same file."""
    if not a or not b:
        return False
    return os.path.normcase(os.path.abspath(os.path.join(folder_a, a))) == \
        os.path.normcase(os.path.abspath(os.path.join(folder_b, b)))


def follow_files(saved, old, new, folder, export_folder):
    """Give a variant (saved: its saved_values) the stackup, cell and purpose of the new export (new), each only where it
    had the one of the export before (old): a stackup chosen for this variant stays."""
    if same_path(saved.get("SubstrateFile"), old.get("SubstrateFile"), folder, export_folder) and \
            not same_path(saved.get("SubstrateFile"), new["SubstrateFile"], folder, export_folder):
        saved["SubstrateFile"] = new["SubstrateFile"]
    for key in ("cellname", "purpose"):
        if key in saved and saved[key] == old.get(key):
            saved[key] = new[key]


def _wall_sides(saved):
    boundary = saved.get("boundary")
    if not (isinstance(boundary, (list, tuple)) and len(boundary) == 6):
        return set()
    return {side for side, value in zip(SIDES, boundary) if value == "PORTWALL"}


def _ports_by_number(ports, values=False):
    """{port number: what the port is}; values: with impedance and excitation."""
    found = {}
    for port in ports or []:
        found[int(port["portnumber"])] = port_signature(port) + (
            (float(port.get("port_Z0", 50)), float(port.get("voltage", 1))) if values else ())
    return found


def update_variants(path, previous, layout=None):
    """After an export wrote path (a .simcfg): update the other settings files in its folder that read the same layout.
    previous: the content of path before the export, None if there was none.
    layout: the ports of the layout, if they can differ from those in path (port_changes.py): (ports of the last export or
    None, ports of this one, sides with port walls of this one).

    A variant whose ports are those of the previous export gets the new ones, and the new stackup, cell, purpose and
    port walls where it had the previous ones. One with the layout's ports of the last export gets those of the layout,
    without the changes that the designer keeps in path. Everything else is its own. A variant with other ports, also with
    another impedance or excitation, is not changed. The pieces of a split region are exported themselves, and a copy of
    a split region's file has a list of pieces of its own: neither is touched.

    Returns {"updated": [file names], "left": [file names]}; left: not changed, and its ports are not those of the
    layout any more. Only told when this export changed the ports: after that it is the designer's choice."""
    result = {"updated": [], "left": []}
    new = read_simcfg(path)
    folder = os.path.dirname(os.path.abspath(path))
    new_ports = _ports_by_number(new["ports"])
    old_ports = None if previous is None else _ports_by_number(previous.get("ports"))
    layout_before, layout_now, layout_walls = layout or (None, new["ports"], ())
    if layout_before is None:
        ports_changed = old_ports != new_ports
    else:
        ports_changed = _ports_by_number(layout_before) != _ports_by_number(layout_now)
    for other, data in own_setup_files(new["saved_values"]["GdsFile"], (".simcfg",), exclude=(path,)):
        if data.get("application") != "setupEM" or "piece_of" in data:
            continue
        name = os.path.basename(other)
        try:
            whole = previous is not None and "pieces" not in data
            # the layout first: a change that the designer keeps can come from a script, then path had the layout's ports
            of_layout = whole and layout_before is not None and \
                _ports_by_number(data.get("ports"), True) == _ports_by_number(layout_before, True)
            follows = whole and not of_layout and \
                _ports_by_number(data.get("ports"), True) == _ports_by_number(previous.get("ports"), True)
            fits = _ports_by_number(data.get("ports")) in (new_ports, _ports_by_number(layout_now))
        except (KeyError, TypeError, ValueError):       # a port list that nobody can read
            follows = of_layout = fits = False
        if not follows and not of_layout and not fits and ports_changed:
            result["left"].append(name)
        if previous is None or "pieces" in data or not (follows or of_layout or fits):
            continue
        before = copy.deepcopy(data)
        saved, old = data["saved_values"], previous["saved_values"]
        ports = layout_now if of_layout else new["ports"]
        if (follows or of_layout) and _ports_by_number(data.get("ports"), True) != _ports_by_number(ports, True):
            data["ports"] = copy.deepcopy(ports)
        follow_files(saved, old, new["saved_values"], folder, folder)
        if data.get("simulator") in (None, "palace", "elmer"):      # only these have the setting 'boundary'
            own_walls, old_walls = _wall_sides(saved), _wall_sides(old)
            walls = set(layout_walls) if of_layout else _wall_sides(new["saved_values"])
            as_before = [side for side in SIDES[:4] if (side in own_walls) == (side in old_walls)]
            without_port_walls(saved, [side for side in SIDES[:4] if side in own_walls - walls and
                                       (side in as_before or of_layout)])
            added = [side for side in as_before if side in walls - own_walls]
            if added:
                saved["boundary"] = with_port_walls(saved.get("boundary"), added)
        if data != before:
            with open(other, "w") as f:
                json.dump(data, f, indent=4)
            result["updated"].append(name)
    return result


def describe_variants(variants):
    """For the status line after an export, '' if there is nothing to say: '; also updated: coil_fine.simcfg'."""
    return "".join(f"; {what}: {', '.join(sorted(variants[key]))}" for key, what in
                   (("updated", "also updated"), ("left", "not updated")) if variants[key])


def left_message(variants, main, program="setupEM", what="ports"):
    """The text about the variants that an export left as they are (update_variants), '' if there are none."""
    names = sorted(variants["left"])
    if not names:
        return ""
    one = len(names) == 1
    return (f"{', '.join(names)} read{'s' if one else ''} this layout too. {'Its' if one else 'Their'} {what} differ from "
            f"this export, and {'it was' if one else 'they were'} not updated. Before you simulate {'it' if one else 'them'}, "
            f"check the {what} in {program}: {main} has those of this export.")
