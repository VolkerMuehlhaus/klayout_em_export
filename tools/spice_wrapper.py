"""Circuit wrapper for an EM export with replaced devices: the EM model plus the PDK device models at the ports that
replaced them, as a subcircuit for ngspice, VACASK, Xyce or Spectre.

    python tools/spice_wrapper.py <export>_portmap.json <model>.sNp [-o <file>]
        [--simulator ngspice|vacask|xyce|spectre] [--em fit|snp] [--pdk <PDK folder, e.g. IHP-Open-PDK/ihp-sg13g2>]
        [--order N] [--no-thermal-noise] [--numbered-pins] [--no-xschem]

The EM model goes in either way:
  fit   a lumped-element equivalent circuit made by snp2le (universal mode: vector fitted, passive), written next to
        the output as <name>_le.cir (ngspice, Xyce) or <name>_le.inc (VACASK). Needs a Python with snp2le
       . ngspice and VACASK can only use this. It carries the EM structure's thermal noise (snp2le --thermal-noise;
        without it, if snp2le cannot add it, with a note). Xyce gets snp2le's Xyce format (newer than snp2le 0.1.20 on
        PyPI); with an older snp2le its ngspice format without noisy=0, whose noise results are not valid.
  snp   the .sNp file itself, read by the simulator: Xyce (YLIN element) and Spectre (nport element).
Default: fit for ngspice and VACASK, snp for Xyce and Spectre.

Use the gds2palace result with its DC point (<model>_dc.sNp, from a sweep started at 0 Hz: gds2palace then simulates
two low frequencies, normally 10 MHz and 20 MHz, and extrapolates 0 Hz from them); snp2le pins the equivalent
circuit to that point.

The subcircuit's pins are the ports that belong to no device (pads, bias inputs, ...), in the order of their port
numbers. A pin is named after its net's label in the layout (port map: net_name, e.g. Cas_in), else port<N>; see
pin_names(). --numbered-pins names them all port<N>. Each device terminal is wired
straight to its port's pin of the EM model. In the EM model a device's ports end on the device's own floating
REF_FOR_TRANSISTOR patch, while the EM model references every port to ground: wiring the device directly grounds that
patch. This adds the patch's capacitance (a few fF per transistor) and changes the result slightly (cascode test:
S21 0.06 dB at 10 GHz, 0.4 dB at 200 GHz), against a much simpler netlist.

The export sets each via port's direction so that every via port has its signal metal on the same end (port map:
direction, signal_layer); a port map without them is from an older export, whose ports may be reversed: export again.

DC paths: a port measures a voltage difference, so the EM model does not fix the absolute potential of a device
whose ports end on its floating REF patch. The port map names each port's net (traced through the layout's vias at
the export); ports on one net are tied together, and to ground on the ground net, by 1 mH inductors: a short at DC,
open at GHz; each with 1 mOhm in series, so that a testbench may join pins of one net. The wires' DC resistance is
not modelled. Without a 0 Hz point in the .sNp the EM model's DC is a guess
(it leaks tens of kOhm between nets): then every port also gets a 1 uF DC block, which keeps the EM model out of the
DC solution. The device's substrate/bulk pin, not part of the EM model, goes to ground (nmos, npn, resistors) or to
the source (pmos).

Model libraries (with --pdk, active lines, else commented): ngspice and Xyce from the PDK's libs.tech/ngspice or
libs.tech/xyce; VACASK includes the PDK's libraries by name, found through the PDK's .vacaskrc.toml (copy it next to
the testbench); Spectre gets commented include lines to adapt to your PDK.

The device models, their terminal order and the model libraries come from the technology named in the port map
(python/klayout_em_export/tech/<technology>_circuit.py; port maps without it are IHP SG13G2/SG13CMOS5L).
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
from klayout_em_export import tech as technologies               # noqa: E402  (plain Python, no pya)


EM_DEFAULT = {"ngspice": "fit", "vacask": "fit", "xyce": "snp", "spectre": "snp"}
EM_ALLOWED = {"ngspice": ("fit",), "vacask": ("fit",), "xyce": ("snp", "fit"), "spectre": ("snp",)}
EXTENSION = {"ngspice": ".cir", "vacask": ".inc", "xyce": ".cir", "spectre": ".scs"}
VACASK_PRIMITIVES = ("resistor", "capacitor", "inductor", "vsource", "vccs", "cccs", "vcvs", "ccvs")
VACASK_MODULES = ("resistor", "capacitor", "inductor")      # loaded from VACASK's modules, the others are built in


def has_dc_point(snp):
    """True if the Touchstone file's first frequency is 0 Hz."""
    for line in open(snp):
        line = line.split("!")[0].strip()
        if line and not line.startswith("#") and not line.startswith("["):
            return float(line.split()[0]) == 0.0
    return False


def touchstone_ports(snp):
    m = re.search(r"\.s(\d+)p$", snp.lower())
    return int(m.group(1)) if m else None


def _snp2le_help():
    return subprocess.run([sys.executable, "-m", "snp2le", "-b", "convert", "--help"], capture_output=True, text=True).stdout


def snp2le_formats():
    """The netlist dialects the installed snp2le writes (its convert --format choices), e.g. ['ngspice', 'vacask',
    'xyce', 'both', 'all']. The Xyce dialect is newer than snp2le 0.1.20 on PyPI, whose main branch has the same
    version number, so it is asked for, not inferred from the version."""
    m = re.search(r"--format \{([^}]*)\}", _snp2le_help())
    return m.group(1).split(",") if m else []


# Fit orders that Create Circuit tries, lowest first (snp2le --order: the highest order it may use). A fit is
# accepted when its rms error over all Sij is at most FIT_RMS and, with a 0 Hz point, snp2le had to move S at 0 Hz
# by at most FIT_DC_MOVE to pin the model's DC to it: a large move means a poor fit at low frequencies, which the
# rms over the whole band hides (a 6-port line with a resistor: order 6 had rms 1.3e-3 but moved 1.1e-2, and its
# series resistance at 1 GHz came out 1.7 ohm high; order 10: rms 1.5e-4, moved 3.4e-4, 0.07 ohm). And the circuit
# with it must not grow on its own in the time domain (fit_stability.py).
FIT_ORDERS = (6, 10, 16)
FIT_RMS = 5e-4
FIT_DC_MOVE = 2e-3
# Without an accepted fit, these orders are tried too: whether a circuit grows changes from order to order without a
# trend. A fit whose circuit does not grow is then taken over a closer one if its rms error is at most FIT_RMS_STABLE.
MORE_ORDERS = (8, 12, 20)
FIT_RMS_STABLE = 2e-3
# a fit that grows slower than this (1/s; a factor of 10 in 2.3 ns) is worth trying for harmonic balance: with a 60 GHz
# power amplifier, it converged with fits of 1.8e8 and 7e8, and failed with all that grow faster (3e10 and more)
USABLE_RATE = 1e9
# snp2le 0.2.2 and newer make a fit passive with a convex refit: the circuit with it can't grow, and it carries the thermal
# noise. By default only up to 100 states (ports x model order), because time and memory grow steeply; the limit can be
# raised (--convex-max-states). The notes advise that for fits up to PASSIVE_ADVICE_STATES only: with 13 ports, order 12
# (143 states) took 6 minutes and 11 GB.
PASSIVE_ADVICE_STATES = 150


def _run_snp2le(snp, out, fmt, thermal_noise, order, max_states=None):
    command = [sys.executable, "-m", "snp2le", "-b", "convert", snp, "--mode", "universal", "--format", fmt,
               "--order", str(order), "-o", out]
    if thermal_noise:
        command.append("--thermal-noise")
    if max_states is not None:
        command += ["--convex-max-states", str(max_states)]
    result = subprocess.run(command, capture_output=True, text=True)
    report = [l for l in (result.stdout + result.stderr).splitlines() if "[" in l or "note" in l]
    return result.returncode == 0 and os.path.isfile(out), report, result


def fit_quality(report):
    """(rms, dc_move) from snp2le's report: the rms error of the fit (its [ OK ] line) and how far S at 0 Hz was
    moved to pin the DC (0 without a 0 Hz point); None where the report has no number."""
    rms = move = None
    for line in report:
        m = re.search(r"\[ OK \].*\brms=([0-9.eE+-]+)", line)
        if m:
            rms = float(m.group(1))
        m = re.search(r"S at 0 Hz moved by ([0-9.eE+-]+)", line)
        if m:
            move = float(m.group(1))
    return rms, (move if move is not None else 0.0)


def _quality_text(quality):
    rms, move = quality
    return ("rms ?" if rms is None else f"rms {rms:.1e}") + f", 0 Hz moved by {move:.1e}"


def _fit_good(quality):
    rms, move = quality
    return rms is not None and rms <= FIT_RMS and move <= FIT_DC_MOVE


class Fit:
    """One snp2le run: its order, file, report and notes, and how the circuit with it behaves."""

    def __init__(self, order, path, report, notes):
        self.order, self.path, self.report, self.notes = order, path, report, notes
        self.quality = fit_quality(report)
        self.good = _fit_good(self.quality)
        self.rate = None            # growth rate (1/s) in the time domain, None: not checked
        self.grows = False
        skipped = re.search(r"convex passive refit skipped: (\d+) states", "\n".join(report))
        self.skipped_states = int(skipped.group(1)) if skipped else None    # too large for snp2le's passive refit

    def check(self, circuit):
        """Sets rate and grows; returns why that was not possible, else None."""
        try:
            import fit_stability
            self.rate = fit_stability.growth(self.path, circuit)
            self.grows = self.rate > fit_stability.GROWS
        except Exception as e:      # noqa: BLE001  (no numpy, an element of a newer snp2le, a singular matrix)
            return f"{type(e).__name__}: {e}"
        return None

    def text(self):
        out = f"order {self.order}: {_quality_text(self.quality)}"
        if self.grows:
            from fit_stability import time_text
            out += f", grows by a factor of 10 in {time_text(self.rate)}"
        elif self.rate is not None:
            out += ", stable"
        return out


def _fit_at(snp, out, fmt, thermal_noise, order, max_states=None):
    """(ok, report, result, notes) of one snp2le run; without thermal noise if snp2le cannot add it."""
    notes = []
    ok, report, result = _run_snp2le(snp, out, fmt, thermal_noise, order, max_states)
    if not ok and thermal_noise:
        print("\n".join(report))
        print("snp2le could not add the thermal noise (see above), the EM model is made without it")
        why = next((l.split("NOT added:", 1)[1].strip() for l in report if "NOT added:" in l), "see snp2le's output")
        notes.append(f"the EM model carries no thermal noise, snp2le could not add it ({why}): noise analyses miss "
                     "the EM structure's own noise")
        ok, report, result = _run_snp2le(snp, out, fmt, False, order, max_states)
    elif not thermal_noise:
        notes.append("the EM model is noiseless (made without thermal noise): noise analyses miss the EM structure's "
                     "own noise")
    return ok, report, result, notes


def _choose(fits):
    """The fit to use: the lowest order that is close enough and does not grow; else the closest one that does not
    grow, if it is still usable (FIT_RMS_STABLE); else the lowest close one of FIT_ORDERS, else the highest of them."""
    fits = sorted(fits, key=lambda f: f.order)
    for fit in fits:
        if fit.good and not fit.grows:
            return fit
    steady = [f for f in fits if f.rate is not None and not f.grows and f.quality[0] is not None
              and f.quality[0] <= FIT_RMS_STABLE and f.quality[1] <= FIT_DC_MOVE]
    if steady:
        return min(steady, key=lambda f: f.quality[0])
    usual = [f for f in fits if f.order in FIT_ORDERS] or fits
    return next((f for f in usual if f.good), usual[-1])


def _other_fit_advice(fits, chosen, automatic):
    """What to do for transient and harmonic balance when the circuit with the chosen fit grows."""
    others = [f for f in fits if f is not chosen and f.rate is not None]
    steady = [f for f in others if not f.grows and f.quality[0] is not None]
    if steady:
        best = min(steady, key=lambda f: f.quality[0])
        text = (f". For those, choose fit order {best.order}: the circuit is stable with it, but its S-parameters are less "
                f"close ({_quality_text(best.quality)})")
    else:
        slowest = min(others, key=lambda f: f.rate, default=None)
        if slowest is not None and slowest.rate < min(USABLE_RATE, chosen.rate):
            from fit_stability import time_text
            text = (f". For those, choose fit order {slowest.order}: it grows slowest, by a factor of 10 in "
                    f"{time_text(slowest.rate)}, but its S-parameters are less close ({_quality_text(slowest.quality)})")
        elif automatic and chosen.rate >= USABLE_RATE:
            text = f". No fit order tried is better ({', '.join(str(f.order) for f in sorted(fits, key=lambda f: f.order))})"
        else:
            text = ""
    skipped = [f for f in fits if f.quality[0] is not None and 0 < (f.skipped_states or 0) <= PASSIVE_ADVICE_STATES]
    if skipped:
        fit = min(skipped, key=lambda f: f.quality[0])
        text += (f". A passive fit can't grow: for fit order {fit.order}, snp2le tries one if you raise the passive fit limit "
                 f"(--convex-max-states) to {fit.skipped_states} or more. This can take 5 minutes or more and 10 GB of memory")
    return text


def equivalent_circuit(snp, out, fmt, thermal_noise=True, circuit=None, order=None, max_states=None):
    """Run snp2le (universal mode) and return (subcircuit name, pin count, notes) of the equivalent circuit it wrote.
    thermal_noise: the model carries the EM structure's thermal noise, kT(I - S S^H) at its ports (snp2le
    --thermal-noise); without it the model is noiseless, since its fit resistors are written noiseless. snp2le adds
    the noise only to a strictly passive model and refuses otherwise: then the model is made without it, with a note.
    circuit (Circuit): the wiring around the model, to check whether the whole grows on its own (fit_stability).
    order: use this fit order; None: the best of FIT_ORDERS and, if none of them is good, MORE_ORDERS (_choose).
    max_states: snp2le's limit for the passive refit (--convex-max-states), None: snp2le's own."""
    unchecked = None
    with tempfile.TemporaryDirectory() as folder:
        def run(n):
            """The Fit at order n, or snp2le's output if it failed. In a folder of its own, under the final name:
            snp2le names the subcircuit after the file."""
            os.makedirs(os.path.join(folder, str(n)), exist_ok=True)
            path = os.path.join(folder, str(n), os.path.basename(out))
            ok, report, result, notes = _fit_at(snp, path, fmt, thermal_noise, n, max_states)
            if not ok:
                return f"{result.stdout}\n{result.stderr}"
            return Fit(n, path, [line.replace(path, out) for line in report], notes)

        fits, failure = [], ""
        for n in FIT_ORDERS if order is None else (order,):
            fit = run(n)
            if not isinstance(fit, Fit):
                failure = fit
                break
            fits.append(fit)
            if circuit is not None:
                unchecked = fit.check(circuit) or unchecked
            if fit.good and not fit.grows:
                break
        if not fits:
            sys.exit(f"snp2le failed:\n{failure}")
        if order is None and any(f.grows for f in fits) and not any(f.good and not f.grows for f in fits):
            # each is a snp2le process of its own; one at a time with a limit of its own: a refit can need several GB
            with ThreadPoolExecutor(len(MORE_ORDERS) if max_states is None else 1) as pool:
                for fit in pool.map(run, MORE_ORDERS):
                    if isinstance(fit, Fit):
                        unchecked = fit.check(circuit) or unchecked
                        fits.append(fit)
        chosen = _choose(fits)
        shutil.copyfile(chosen.path, out)
    notes = list(chosen.notes)
    print("\n".join(chosen.report))
    others = "; ".join(f.text() for f in sorted(fits, key=lambda f: f.order) if f is not chosen)
    print(f"fit {chosen.text()}" + (f" (also tried: {others})" if others else ""))
    if not chosen.good:
        notes.append(f"the EM model's fit is not as close as wanted at order {chosen.order} "
                     f"({_quality_text(chosen.quality)}): check the circuit against the .sNp")
    if chosen.grows:
        from fit_stability import time_text
        text = (f"UNSTABLE in the time domain: with this EM model (fit order {chosen.order}) the circuit can grow on "
                f"its own, by a factor of 10 in {time_text(chosen.rate)}, because the fit is not passive. AC and "
                "S-parameter results are not affected. Transient and harmonic balance can fail or give wrong results")
        text += _other_fit_advice(fits, chosen, order is None)
        notes.append(text)
        print("WARNING: " + text)
    if unchecked:
        notes.append(f"not checked whether the circuit is stable in the time domain ({unchecked})")
    for line in open(out):
        words = line.replace("(", " ( ").split()
        if words and words[0].lower() in (".subckt", "subckt"):
            pins = [w for w in words[2:] if w not in "()"]
            return words[1], len(pins), notes
    sys.exit(f"no subcircuit in {out}")


def vacask_private_models(path):
    """Rename the primitive models of snp2le's VACASK model to em_<type> (declared by the wrapper, so they cannot
    clash with the testbench's own declarations), and its ground GND to 0 (ground inside VACASK subcircuits)."""
    text = open(path).read()
    text = re.sub(r"^(\s*\S+\s*\([^)]*\)\s*)(" + "|".join(VACASK_PRIMITIVES) + r")\b", r"\1em_\2", text, flags=re.M)
    text = re.sub(r"\bGND\b", "0", text)
    open(path, "w").write(text)
    used = sorted(set(re.findall(r"\bem_(" + "|".join(VACASK_PRIMITIVES) + r")\b", text)))
    return used


def xyce_compatible(path):
    """For an snp2le without its Xyce dialect: its ngspice model marks the fit resistors noisy=0, which Xyce does not
    know: remove it. Xyce then adds those resistors' thermal noise, which belongs to the fit, not to the structure:
    noise results through the EM model are not valid then. snp2le's Xyce dialect writes them as noiseless
    conductances instead."""
    text = open(path).read()
    open(path, "w").write(re.sub(r"\s+noisy=0\b", "", text, flags=re.I))


class Circuit:
    """The wrapper independent of the simulator: pins, the EM model's pin nodes and the elements around it."""

    def __init__(self, name):
        self.name = name
        self.pins = []              # subcircuit pins (external ports)
        self.em_nodes = []          # node at each pin of the EM model, in port order
        # ("comment", text) | ("device", name, model, [nodes], {params}) | (R|L|C, name, a, b, value)
        self.items = []
        self.kinds = set()          # PDK library kinds used (hbt, mos, ...)
        self.tech = None            # the technology's circuit module (tech/<technology>_circuit.py)
        self.notes = []
        self.header = []            # (port number, layout port) of the pins


RESERVED_NODES = re.compile(r"(0|gnd|(n|e|port)\d+)$", re.I)     # ground, and this wrapper's own node names


def pin_names(ports, numbered=False):
    """{port number: pin name} of the ports that are no device terminals. A pin takes the label of its net in the
    layout (port map: net_name, from an export with klayout_em_export 0.5.0 or newer), e.g. Cas_in, so that a
    testbench reads like the schematic. Characters a node name can't have become "_"; a name that starts with a
    digit gets "p_" in front. Two pins with the same name (two pads on one net, or the same label on two nets) get
    "_p<port number>" behind it. Without a label, with a name that is the ground node or one of this wrapper's
    own nodes, or with numbered=True: port<N>."""
    pins = sorted(n for n, r in ports.items() if "device" not in r)
    names = {}
    for n in pins:
        label = re.sub(r"\W", "_", str(ports[n].get("net_name") or "").strip())
        if numbered or not label.strip("_"):
            continue
        if label[0].isdigit():
            label = "p_" + label
        if not RESERVED_NODES.match(label):
            names[n] = label
    count = {}
    for label in names.values():
        count[label.lower()] = count.get(label.lower(), 0) + 1      # ngspice does not tell upper from lower case
    names = {n: (label if count[label.lower()] == 1 else f"{label}_p{n}") for n, label in names.items()}
    return {n: names.get(n, f"port{n}") for n in pins}


def missing_terminals(portmap, terminals, tech, pcell_of):
    """One text per device that lacks a port the technology's device model needs (tech.required_terminals): its port is
    outside the EM region, or not simulated because its settings are incomplete. terminals: {device id: {terminal:
    node}} of the simulated ports."""
    required_of = getattr(tech, "required_terminals", None)
    if required_of is None:
        return []
    out = []
    for device_id, term in sorted(terminals.items()):
        missing = [t for t in required_of(pcell_of(device_id)) if not any(name in term for name in t.split("/"))]
        if missing:
            idle = {r["terminal"]: r["layout_port"] for r in portmap["ports"]
                    if r.get("device") == device_id and not r["in_simcfg"]}
            why = [f"{t} (layout port {idle[t]} has no complete settings)" if t in idle else t for t in missing]
            there = ", ".join(sorted(term))
            out.append(f"{pcell_of(device_id)} {device_id}: no port for {', '.join(why)}, only for {there}")
    return out


def build(portmap, em_pins, dc_blocks, name, numbered_pins=False):
    """Circuit from the port map. em_pins: the EM model's pin count (= simulated ports). numbered_pins: the pins
    are port<N>, also where the port map has the net's label."""
    ports = {r["port"]: r for r in portmap["ports"] if r["in_simcfg"]}
    if len(ports) != em_pins:
        sys.exit(f"the port map has {len(ports)} simulated ports, the EM model {em_pins} pins")
    c = Circuit(name)
    try:
        c.tech = tech = technologies.load_circuit(portmap.get("technology") or technologies.PORTMAP_DEFAULT)
    except ValueError as e:
        sys.exit(f"port map: {e}")
    pins = pin_names(ports, numbered_pins)
    node = {n: (f"n{n}" if "device" in r else pins[n]) for n, r in ports.items()}
    c.pins = [node[n] for n in sorted(ports) if "device" not in ports[n]]
    c.header = [(node[n], n, ports[n]["layout_port"]) for n in sorted(ports) if "device" not in ports[n]]
    if any(r["settings"] and "signal_layer" not in r for r in ports.values()):
        c.notes.append("the port map has no signal layers (older export): via ports may be reversed, export again")
    terminals = {}                              # device id -> {terminal: node}
    for n, r in ports.items():
        if "device" in r:
            terminals.setdefault(r["device"], {})[r["terminal"]] = node[n]

    def pcell_of(device_id):
        return portmap.get("devices", {}).get(device_id, {}).get("pcell") or tech.pcell_of(device_id)

    incomplete = missing_terminals(portmap, terminals, tech, pcell_of)
    if incomplete:
        sys.exit("the circuit can't be made, these devices do not have all their ports in the EM model:\n"
                 + "\n".join(f"  {text}" for text in incomplete)
                 + "\nEnlarge the EM region so that it holds all ports of each device, or leave the device out of it, "
                   "then export and simulate again.")
    for k, (device_id, term) in enumerate(sorted(terminals.items()), start=1):
        info = portmap.get("devices", {}).get(device_id, {})
        pcell = pcell_of(device_id)
        ports_of = ", ".join(f"{r['terminal']} port {n}" for n, r in sorted(ports.items())
                             if r.get("device") == device_id)
        c.items.append(("comment", f"{pcell} {device_id} ({ports_of})"))
        items, notes, kind = tech.instantiate(k, device_id, pcell, info.get("params", {}), term)
        c.items += items
        c.notes += notes
        if kind is not None:
            c.kinds.add(kind)

    # DC paths of the wiring: 1 mH between the ports of one net, to ground on the ground net. Each with 1 mOhm in
    # series: a testbench that joins two pins of one net (a GSG probe on two gap ports) would otherwise put an ideal
    # inductor across one node, which makes the operating point singular.
    nets = {}
    for n, r in ports.items():
        if r.get("net") is not None:
            nets.setdefault((r["net"], r.get("ground_net", False)), []).append(node[n])
    c.items.append(("comment", "DC paths of the wiring (open at RF)"))
    for (net, ground), members in sorted(nets.items()):
        chain = (["0"] if ground else []) + members
        for i, (a, b) in enumerate(zip(chain, chain[1:])):
            middle = f"dc{net}_{i}"
            c.items += [("L", f"Ldc{net}_{i}", a, middle, "1m"), ("R", f"Rdc{net}_{i}", middle, b, "1m")]
    if not nets:
        c.notes.append("the port map has no nets: no DC paths, the devices get no defined bias (export again)")

    if dc_blocks:
        c.notes.append("no 0 Hz point in the .sNp: the EM model is connected through 1 uF DC blocks")
        c.em_nodes = [f"e{n}" for n in sorted(ports)]
        c.items += [("C", f"Cdc{n}", node[n], f"e{n}", "1u") for n in sorted(ports)]
    else:
        c.em_nodes = [node[n] for n in sorted(ports)]
    return c


def spice_path(path):
    """A file name for an ngspice or Xyce line: in quotes if it has a space, else the line ends for them at the space."""
    return f'"{path}"' if " " in path else path


def write_spice(c, simulator, em, em_file, em_name, pdk):
    """ngspice or Xyce netlist."""
    out = [f"* {c.name}: EM model with PDK devices for {simulator}, "
           "generated by klayout_em_export tools/spice_wrapper.py",
           "* pins: " + ", ".join(f"{node} = export port {n} (layout port {lp})" for node, n, lp in c.header)]
    if em == "fit":
        out += ["* the EM model's equivalent circuit (snp2le):", f".include {os.path.basename(em_file)}"]
    else:
        out += ["* the EM model: its S-parameters, read by Xyce's YLIN element",
                f".model {c.name}_em LIN TSTONEFILE={spice_path(em_file)}"]
    out.append(f"* PDK model libraries ({simulator}):")
    for kind in sorted(c.kinds):
        lib, section = c.tech.LIBRARIES[kind]
        out.append(("" if pdk else "* ") + f".lib {spice_path(c.tech.lib_path(pdk, simulator, lib))} {section}")
    out += [f"* notes: {n}" for n in c.notes]
    out += ["", f".subckt {c.name} {' '.join(c.pins)}"]
    if em == "fit":
        out.append(f"XEM {' '.join(c.em_nodes)} {em_name}")
    else:
        out.append(f"YLIN YEM {' '.join(f'{n} 0' for n in c.em_nodes)} {c.name}_em")
    for item in c.items:
        if item[0] == "comment":
            out.append(f"* {item[1]}")
        elif item[0] == "device":
            _, inst, model, nodes, params = item
            out.append(f"{inst} {' '.join(nodes)} {model} " + " ".join(f"{k}={v}" for k, v in params.items()))
        else:
            out.append(f"{item[1]} {item[2]} {item[3]} {item[4]}")
    out += [f".ends {c.name}", ""]
    return "\n".join(out)


def write_spectre(c, em_file):
    """Spectre netlist: the .sNp through an nport element; the PDK includes are left to the user."""
    out = ["simulator lang=spectre",
           f"// {c.name}: EM model with PDK devices for Spectre, generated by klayout_em_export tools/spice_wrapper.py",
           "// pins: " + ", ".join(f"{node} = export port {n} (layout port {lp})" for node, n, lp in c.header),
           f"// {c.tech.SPECTRE_NOTE}"]
    for kind in sorted(c.kinds):
        lib, section = c.tech.LIBRARIES[kind]
        out.append(f'// include "<your PDK>/{lib}" section={section}')
    out += [f"// notes: {n}" for n in c.notes]
    out += ["", f"subckt {c.name} ({' '.join(c.pins)})",
            f"  EM ({' '.join(f'{n} 0' for n in c.em_nodes)}) nport file=\"{em_file}\""]
    names = {"R": ("resistor", "r"), "L": ("inductor", "l"), "C": ("capacitor", "c")}
    for item in c.items:
        if item[0] == "comment":
            out.append(f"  // {item[1]}")
        elif item[0] == "device":
            _, inst, model, nodes, params = item
            out.append(f"  {inst} ({' '.join(nodes)}) {model} " + " ".join(f"{k}={v}" for k, v in params.items()))
        else:
            master, param = names[item[0]]
            out.append(f"  {item[1]} ({item[2]} {item[3]}) {master} {param}={item[4]}")
    out += [f"ends {c.name}", ""]
    return "\n".join(out)


def write_vacask(c, em_file, em_name, primitives):
    """VACASK netlist: snp2le's VACASK model, the PDK's VACASK libraries (by name, through .vacaskrc.toml)."""
    out = [f"// {c.name}: EM model with PDK devices for VACASK, generated by klayout_em_export tools/spice_wrapper.py",
           "// pins: " + ", ".join(f"{node} = export port {n} (layout port {lp})" for node, n, lp in c.header),
           *[f"// {line}" if not line.startswith("include") else line for line in c.tech.VACASK_HEADER]]
    for kind in sorted(c.kinds):
        lib, section = c.tech.LIBRARIES[kind]
        out.append(f'include "{lib}" section={section}')
    out.append("// primitives of the EM model and of this wrapper, under names of their own")
    used = set(primitives) | {"resistor", "inductor", "capacitor"}
    out += [f'load "{p}.osdi"' for p in sorted(used & set(VACASK_MODULES))]   # VACASK's module path
    out += [f"model em_{p} {p}" for p in sorted(used)]
    out += [f"// notes: {n}" for n in c.notes]
    out += [f'include "{os.path.basename(em_file)}"', "", f"subckt {c.name}({' '.join(c.pins)})",
            f"  em ({' '.join(c.em_nodes)}) {em_name}"]
    names = {"R": ("em_resistor", "r"), "L": ("em_inductor", "l"), "C": ("em_capacitor", "c")}
    for item in c.items:
        if item[0] == "comment":
            out.append(f"  // {item[1]}")
        elif item[0] == "device":
            _, inst, model, nodes, params = item
            # the PDK's VACASK subcircuits name their parameters in lower case (nx, ny), and have no 'b'
            values = " ".join(f"{k.lower()}={v}" for k, v in params.items() if k != "b")
            out.append(f"  {inst.lower()} ({' '.join(nodes)}) {model} {values}")
        else:
            master, param = names[item[0]]
            out.append(f"  {item[1].lower()} ({item[2]} {item[3]}) {master} {param}={item[4]}")
    out += ["ends", ""]
    return "\n".join(out)


XSCHEM_HEADER = "v {xschem version=3.4.5 file_version=1.2}\nG {}\n"


def xschem_sides(pins):
    """(left pins, right pins) of the symbol: pins with "out" in their name go to the right; without any such
    pin, the second half does."""
    right = [p for p in pins if "out" in p.lower()]
    if not right or len(right) == len(pins):
        half = (len(pins) + 1) // 2
        return pins[:half], pins[half:]
    return [p for p in pins if p not in right], right


def xschem_symbol(c, netlist_file):
    """xschem symbol of the subcircuit: a box with the pins, in the subcircuit's pin order. spice_sym_def makes
    xschem put an .include of the circuit file into the netlist, so placing the symbol in a
    schematic is all it takes. The file's full path if it is there, else the name in the symbol's folder (the files were
    moved, or a container has them elsewhere). The folder alone is not enough: xschem looks into the include before
    @symname is known, and abs_sym_path then gives the folder xschem was started in.
    Braces around the names for Tcl and quotes around the result for the simulator: a folder can have spaces. xschem's
    file format needs a backslash before a brace, and two before a quote in an attribute."""
    left, right = xschem_sides(c.pins)
    rows = max(len(left), len(right), 1)
    longest = max([len(p) for p in left] or [0]) + max([len(p) for p in right] or [0])
    half = max(80, 10 * (-(-(longest * 7 + 60) // 20)))           # half width of the box, on the 10 grid
    top = -10 * rows - 10
    include = os.path.abspath(netlist_file).replace("\\", "/")
    out = [XSCHEM_HEADER + "K {type=subcircuit",
           'format="@name @pinlist @symname"',
           'template="name=x1"',
           f'spice_sym_def="tcleval(.include \\\\"[lindex [concat [glob -nocomplain \\{{{include}\\}}] '
           f'[list [file join [file dirname [abs_sym_path \\{{@symname\\\\.sym\\}}]] '
           f'\\{{{os.path.basename(include)}\\}}]]] 0]\\\\")"',
           "}", "V {}", "S {}", "E {}",
           f"L 4 {-half} {top} {half} {top} {{}}", f"L 4 {-half} {-top} {half} {-top} {{}}",
           f"L 4 {-half} {top} {-half} {-top} {{}}", f"L 4 {half} {top} {half} {-top} {{}}"]
    position = {}
    for side, names in ((-1, left), (1, right)):
        for i, pin in enumerate(names):
            position[pin] = (side * (half + 20), top + 20 + 20 * i, side)
    for pin in c.pins:                                              # the pin order of the subcircuit
        x, y, side = position[pin]
        out += [f"L 4 {x} {y} {side * half} {y} {{}}",
                f"B 5 {x - 2.5} {y - 2.5} {x + 2.5} {y + 2.5} {{name={pin} dir=inout}}",
                f"T {{{pin}}} {side * (half - 5)} {y - 4} 0 {1 if side > 0 else 0} 0.2 0.2 {{}}"]
    out += [f"T {{@symname}} {-half} {top - 30} 0 0 0.25 0.25 {{}}",
            f"T {{@name}} {-half} {-top + 5} 0 0 0.2 0.2 {{}}", ""]
    return "\n".join(out), position


def xschem_testbench(c, symbol_file, position, simulator, pdk=""):
    """A starter testbench for xschem: the symbol with a named label at each pin and an operating point analysis. The
    designer adds sources and loads. The symbol by its full path if it is there, else by its name, as in xschem_symbol:
    Door starts xschem in a folder of its own. The PDK's model libraries only without a PDK folder: with it, the circuit
    file loads them, and $::SG13G2_MODELS is only known with the PDK's xschemrc (else the line becomes a "?", an error
    in Xyce). Braces around the path: a folder can have spaces."""
    full = os.path.abspath(symbol_file).replace("\\", "/")
    symbol = f"tcleval([lindex [concat [glob -nocomplain \\{{{full}\\}}] {os.path.basename(full)}] 0])"
    models = "\n".join(f".lib $::SG13G2_MODELS{'_XYCE' if simulator == 'xyce' else ''}/{c.tech.LIBRARIES[kind][0]} "
                       f"{c.tech.LIBRARIES[kind][1]}" for kind in sorted(c.kinds))
    out = [XSCHEM_HEADER + "K {}", "V {}", "S {}", "E {}",
           "T {The EM model with the PDK devices, from klayout_em_export (Create Circuit)} "
           "-300 -260 0 0 0.4 0.4 {}",
           "T {Add your sources and loads at the pins, and your analysis to the commands below.} "
           "-300 -220 0 0 0.3 0.3 {}",
           f"C {{{symbol}}} 0 0 0 0 {{name=x1}}"]
    for i, pin in enumerate(c.pins, start=1):
        x, y, side = position[pin]
        out.append(f"C {{devices/lab_pin.sym}} {x} {y} 0 {1 if side > 0 else 0} "
                   f"{{name=p{i} sig_type=std_logic lab={pin}}}")
    if not pdk:
        out += ["C {devices/code_shown.sym} -300 160 0 0 {name=MODEL only_toplevel=true",
                'format="tcleval( @value )"', 'value="', models, '"}']
    out += ["C {devices/code_shown.sym} 200 160 0 0 {name=" + ("XYCE" if simulator == "xyce" else "NGSPICE")
            + " only_toplevel=true", 'value="',
            ".op" if simulator == "xyce" else ".control\nop\nprint " + " ".join(f"v({pin})" for pin in c.pins) + "\n.endc",
            '"}', ""]
    return "\n".join(out)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("portmap")
    parser.add_argument("snp", help="the EM result, preferably <model>_dc.sNp (with its 0 Hz point)")
    parser.add_argument("-o", "--output", help="wrapper file (default: <snp name>_<simulator>.<ext> next to the port map)")
    parser.add_argument("--simulator", choices=sorted(EM_DEFAULT), default="ngspice")
    parser.add_argument("--em", choices=("fit", "snp"), help="EM model: snp2le equivalent circuit or the .sNp file")
    parser.add_argument("--pdk", help="PDK folder (IHP: the ihp-sg13g2 or ihp-sg13cmos5l folder of IHP-Open-PDK): "
                                       "active .lib lines (ngspice, Xyce)")
    parser.add_argument("--order", type=int, help="--em fit: use this fit order (default: the best of several)")
    parser.add_argument("--convex-max-states", type=int, metavar="N",
                        help="--em fit: largest model, in states (ports x fit order), that snp2le makes passive with its "
                             "convex refit (snp2le 0.2.2 or newer; its default is 100). Time and memory grow steeply: "
                             "13 ports at order 12 took 6 minutes and 11 GB")
    parser.add_argument("--no-thermal-noise", dest="thermal_noise", action="store_false",
                        help="--em fit: a noiseless EM model (default: with the EM structure's thermal noise)")
    parser.add_argument("--numbered-pins", action="store_true",
                        help="name the pins port<N>, also where the port map has the net's label from the layout")
    parser.add_argument("--no-xschem", dest="xschem", action="store_false",
                        help="ngspice, Xyce: don't write the xschem symbol and the starter testbench")
    args = parser.parse_args()
    sim = args.simulator
    em = args.em or EM_DEFAULT[sim]
    if em not in EM_ALLOWED[sim]:
        sys.exit(f"{sim} cannot use the EM model as '{em}' (possible: {', '.join(EM_ALLOWED[sim])})")
    # by default next to the port map, not in the result folder, which setupEM can delete before a new run
    if em == "fit" and args.convex_max_states is not None:
        if args.convex_max_states < 0:
            parser.error("--convex-max-states must be 0 or more")
        if "--convex-max-states" not in _snp2le_help():
            sys.exit("The passive fit limit needs snp2le 0.2.2 or newer. Update it: "
                     f"{sys.executable} -m pip install --upgrade snp2le")
    out = args.output or os.path.join(os.path.dirname(os.path.abspath(args.portmap)),
                                      os.path.splitext(os.path.basename(args.snp))[0] + f"_{sim}" + EXTENSION[sim])
    name = re.sub(r"\W", "_", os.path.splitext(os.path.basename(out))[0])
    portmap = json.load(open(args.portmap))
    dc_blocks = not has_dc_point(args.snp)
    folder = os.path.dirname(os.path.abspath(out))
    em_notes = []
    # the wiring first: it finds a device without all its ports in a second, the fits can take minutes
    portmap_ports = sum(1 for r in portmap["ports"] if r["in_simcfg"])
    c = build(portmap, touchstone_ports(args.snp) or portmap_ports, dc_blocks, name, args.numbered_pins)
    if em == "fit":
        fmt = "vacask" if sim == "vacask" else "ngspice"
        thermal_noise = args.thermal_noise
        if sim == "xyce":
            if "xyce" in snp2le_formats():
                fmt = "xyce"
            else:
                # the stripped noisy=0 makes the fit resistors noisy: noise is not valid, with or without the generator
                thermal_noise = False
                em_notes.append("snp2le has no Xyce dialect yet (newer than snp2le 0.1.20 on PyPI): the EM model is "
                                "its ngspice model without noisy=0, whose fit resistors add noise that is not the "
                                "structure's: noise results through it are not valid. Install a newer snp2le")
                print(em_notes[-1])
        em_file = os.path.join(folder, name + ("_le.inc" if sim == "vacask" else "_le.cir"))
        em_name, em_pins, notes = equivalent_circuit(args.snp, em_file, fmt, thermal_noise, c, args.order,
                                                       args.convex_max_states)
        if em_pins != len(c.em_nodes):
            sys.exit(f"the port map has {len(c.em_nodes)} simulated ports, the EM model {em_pins} pins")
        if fmt == "ngspice" and sim == "xyce":
            xyce_compatible(em_file)
            notes = [n for n in notes if "noiseless" not in n]      # not true for this one, see the note above
        em_notes += notes
    else:
        em_file, em_name = os.path.abspath(args.snp).replace("\\", "/"), None
    c.notes += em_notes
    if sim == "vacask":
        text = write_vacask(c, em_file, em_name, vacask_private_models(em_file))
    elif sim == "spectre":
        text = write_spectre(c, em_file)
    else:
        text = write_spice(c, sim, em, em_file, em_name, args.pdk)
    open(out, "w").write(text)
    print("wrote", out, "and", em_file if em == "fit" else f"(uses {em_file})")
    if sim in ("ngspice", "xyce") and args.xschem:
        # for xschem: a symbol named like the subcircuit, and a starter testbench (kept if it is there already:
        # it is the designer's file from then on)
        symbol_file = os.path.join(folder, name + ".sym")
        symbol, position = xschem_symbol(c, out)
        open(symbol_file, "w").write(symbol)
        testbench = os.path.join(folder, name + "_tb.sch")
        kept = os.path.exists(testbench)
        if not kept:
            open(testbench, "w").write(xschem_testbench(c, symbol_file, position, sim, args.pdk))
        print("xschem: wrote the symbol", symbol_file, "and",
              f"kept your testbench {testbench}" if kept else f"the starter testbench {testbench}")


if __name__ == "__main__":
    main()
