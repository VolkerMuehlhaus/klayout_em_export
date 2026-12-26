"""Model scripts (setupEM or hand-written gds2palace *.py) that read an exported GDS, and whether their ports still
match the export.

A re-export writes the same GDS file again, and numbers the ports 1..N without gaps, so adding, removing or
replacing one port can renumber others. A model script made before still reads that file, with its old port list:
its port 3 may now sit on another layer, and the S-parameters no longer belong to the port map. This module finds
such scripts so the export can warn. Scripts are read with ast (never run): a script is for the GDS if one of its
string literals, taken relative to the script's folder, is that file; its ports are its simulation_port(...) calls
with literal keyword arguments.

Compared per port number: source layer, direction, from/to layer (via port) and target layer (in-plane port). Not
compared: excitation (voltage) and Z0, which are changed in scripts on purpose.
"""
import ast
import glob
import json
import os

KEYS = ("source_layernum", "direction", "from_layername", "to_layername", "target_layername")


def _same_file(a, b):
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def _norm(key, value):
    if key == "direction" and isinstance(value, str):
        return value.upper()
    if key == "source_layernum" and value is not None:
        return int(value)
    return value or None


def port_signature(entry):
    """(source layer, direction, from, to, target) of one port: a .simcfg port entry or simulation_port keywords."""
    return tuple(_norm(k, entry.get(k)) for k in KEYS)


def _port_calls(path, gds_path):
    """[keyword arguments] of the simulation_port calls in a script that reads gds_path ("?" for a value that is not a
    literal), None if the script is not for that GDS (or cannot be parsed)."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError:
        return None
    if os.path.basename(gds_path) not in text:          # cheap test before parsing
        return None
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return None
    folder = os.path.dirname(os.path.abspath(path))
    reads_gds = any(isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value.lower().endswith(".gds")
                    and _same_file(os.path.join(folder, n.value), gds_path) for n in ast.walk(tree))
    if not reads_gds:
        return None
    calls = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", None)
        if name != "simulation_port":
            continue
        args = {}
        for keyword in node.keywords:
            try:
                args[keyword.arg] = ast.literal_eval(keyword.value)
            except ValueError:
                args[keyword.arg] = "?"               # not a literal: compared as unknown
        calls.append(args)
    return calls


def script_info(path, gds_path):
    """{port number: signature} of a script that reads gds_path, None if the script is not for that GDS (or cannot
    be parsed)."""
    calls = _port_calls(path, gds_path)
    return None if calls is None else {args["portnumber"]: port_signature(args) for args in calls
                                       if isinstance(args.get("portnumber"), int)}


def script_ports(path, gds_path):
    """The ports of a script that reads gds_path, as in a .simcfg, with Z0 and voltage. None if they are not all written
    out, as setupEM writes them (e.g. ports made in a loop), or there are none."""
    ports = []
    for args in _port_calls(path, gds_path) or []:
        numbers = [args.get(key) for key in ("portnumber", "source_layernum", "port_Z0", "voltage")]
        if "?" in args.values() or None in args or not isinstance(args.get("direction"), str) or \
                not all(isinstance(value, (int, float)) for value in numbers):
            return None
        ports.append({key: args.get(key) for key in ("portnumber", "port_Z0", "voltage") + KEYS})
    return ports or None


def differences(script_ports, export_ports):
    """Readable differences between {number: signature} of a script and of the export, [] if they match."""
    out = []
    missing = sorted(set(export_ports) - set(script_ports))
    extra = sorted(set(script_ports) - set(export_ports))
    if missing:
        out.append("not in the script: port " + ", ".join(map(str, missing)))
    if extra:
        out.append("no longer exported: port " + ", ".join(map(str, extra)))
    for number in sorted(set(script_ports) & set(export_ports)):
        old, new = script_ports[number], export_ports[number]
        if old != new:
            out.append(f"port {number}: was {describe(old)}, now {describe(new)}")
    return out


def describe(signature):
    """'via TopMetal2 -> Metal5 (Z) on layer 201' or 'in-plane X on Metal5, layer 203'."""
    layer, direction, frm, to, target = signature
    if direction and "Z" in str(direction):
        return f"via {frm} -> {to} ({direction}) on layer {layer}"
    return f"in-plane {direction} on {target}, layer {layer}"


def linked_scripts(simcfg_data, simcfg_path):
    """Normalized paths of the model scripts a .simcfg is linked to in setupEM: "written_with" (a file name in the
    same folder, the .simcfg Create Model wrote with the script) and "model_script" (relative to the .simcfg's folder,
    written by Create Model of a model opened from the export's .simcfg; the export keeps it). setupEM continues with
    such a script when it opens the .simcfg and takes the new ports into it; any other script it leaves alone."""
    folder = os.path.dirname(os.path.abspath(simcfg_path))
    out = set()
    for key in ("written_with", "model_script"):
        name = simcfg_data.get(key) if isinstance(simcfg_data, dict) else None
        if not isinstance(name, str) or not name.lower().endswith(".py"):
            continue
        if key == "written_with" and os.path.basename(name) != name:
            continue
        out.add(os.path.normcase(os.path.normpath(os.path.join(folder, name))))
    return out


def variant_scripts(gds_path, names):
    """{model script: settings file name} of settings files next to gds_path, see linked_scripts."""
    out = {}
    for name in names:
        path = os.path.join(os.path.dirname(os.path.abspath(gds_path)), name)
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            continue
        out.update(dict.fromkeys(linked_scripts(data, path), name))
    return out


def is_linked(script_path, linked):
    return os.path.normcase(os.path.normpath(os.path.abspath(script_path))) in linked


def stale_message(stale, linked, emstudio=False, variants=None, program="setupEM"):
    """(text, informative text, details) of the warning about stale scripts ([(path, [differences])] from
    stale_scripts), kept short; linked: linked_scripts of the export's .simcfg. What to do depends on the link:
    setupEM updates a linked script when it opens the .simcfg, but opens the .simcfg as a new model when no script is
    linked, so another script needs Edit *.py model in place. variants: {linked script: file name} of the other settings
    files that the export updated (variant_scripts): such a script is made again from its own settings file. program: the
    one that opens the export; in setupSim, the .simcfg is the model, and Create Model writes the script again."""
    names = [os.path.basename(path) for path, _ in stale]
    if len(stale) == 1:
        text = f"The model script {names[0]} has other ports than this export ({len(stale[0][1])} differ)."
    else:
        text = f"{len(stale)} model scripts have other ports than this export: {', '.join(names)}."
    yes = [os.path.basename(p) for p, _ in stale if is_linked(p, linked)]
    own = {os.path.basename(p): variants[os.path.normcase(os.path.normpath(os.path.abspath(p)))] for p, _ in stale
           if not is_linked(p, linked) and is_linked(p, variants or {})}
    no = [os.path.basename(p) for p, _ in stale if not is_linked(p, linked) and not is_linked(p, variants or {})]
    mixed = bool(yes) + bool(no) + bool(own) > 1
    lines = []
    if yes:
        lines.append((f"{', '.join(yes)}: " if mixed else "") + (
            f"Open in {program}, and press Create Model before you simulate: it writes the script again." if program == "setupSim"
            else f"Open in {program} takes the new ports into {'it' if len(yes) == 1 else 'them'}; press Create Model before "
                 "you simulate."))
    for script, config in own.items():
        lines.append(f"{script}: open {config}, which has the new ports, and press Create Model before you simulate.")
    if no:
        who = f"{', '.join(no)}: not" if mixed else ("It is not" if len(no) == 1 else "They are not")
        lines.append(f"{who} linked to this export, so {program} opens the "
                     ".simcfg as a new model. To keep " + ("it" if len(no) == 1 else "one") + f": in {program}, File > "
                     "Edit *.py model in place, then Update from it (bar below the menu), then Create Model.")
    details = [os.path.basename(path) + ":\n  " + "\n  ".join(diff) for path, diff in stale]
    details.append("Run as they are, these scripts simulate the new layout with their old ports." +
                   ("" if program == "setupSim" else
                    "\n\nIf setupEM asks \"Continue with the script\" or \"Start from the config\": both take the new "
                    "ports; the choice is only about the other settings (frequencies, mesh, ...).") +
                   ("\n\nEMStudio: File > Import setupEM Config with the .simcfg; <name>.py next to it takes the new "
                    "ports." if emstudio else ""))
    return text, "\n\n".join(lines), "\n\n".join(details)


def stale_scripts(gds_path, port_list, folders):
    """[(script path, [differences])] of the model scripts in folders that read gds_path and whose ports differ from
    port_list (the export's .simcfg port entries)."""
    export_ports = {int(p["portnumber"]): port_signature(p) for p in port_list}
    seen, out = set(), []
    for folder in folders:
        if not folder or not os.path.isdir(folder):
            continue
        for path in sorted(glob.glob(os.path.join(folder, "*.py"))):
            key = os.path.normcase(os.path.abspath(path))
            if key in seen:
                continue
            seen.add(key)
            ports = script_info(path, gds_path)
            if ports is None:
                continue
            diff = differences(ports, export_ports)
            if diff:
                out.append((path, diff))
    return out
