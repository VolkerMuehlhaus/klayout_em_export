"""Does a circuit with an snp2le equivalent circuit grow on its own in the time domain?

A vector fit follows the S-parameters in the simulated band. Above the band, its value is a constant that nothing in
the data fixes, and near 0 Hz there are few samples. Where the fit gives out more power than it takes in, a transient
or a harmonic balance analysis can grow without any input signal, although the AC result looks right. snp2le reports
the largest singular value (sigma_max), but that does not tell which circuits grow: with a 60 GHz power amplifier
(13 ports), a fit with sigma_max 2.08 stayed at its operating point for 40 ns, one with 1.09 grew within 0.2 ns.

So this looks at the circuit itself: the fit's netlist, the wiring that the wrapper adds, simple passive elements in
place of the devices, and a load at each pin. The circuit is linear then, and its natural modes exp(s t) are the
eigenvalues of its nodal equations: a mode with Re(s) > 0 grows. Checked against transients in Xyce for 16 fits of
that amplifier; see doc/ARCHITECTURE.md. It is no proof that the circuit with the real devices is stable.

Needs numpy (snp2le brings it), no simulator.
"""
import re

import numpy as np

SUFFIX = {"t": 1e12, "g": 1e9, "meg": 1e6, "k": 1e3, "m": 1e-3, "u": 1e-6, "n": 1e-9, "p": 1e-12, "f": 1e-15}
GROUND = ("0", "gnd")
SHIFT = 2 * np.pi * 12.345e9        # rad/s: the modes are computed as 1 / (s - SHIFT), which exists for a circuit
#                                     whose C matrix is singular (it always is: nodes without a capacitor)
FASTEST = 1e17                      # rad/s: larger ones are the modes at infinity, in rounding
# a mode counts as growing above this rate (1/s). Rounding moves the slowest decaying modes (the 1 mH wiring
# inductors, the 0 Hz pin at 160 Hz) by much less; a rate of 1e5 needs 23 us for a factor of 10
GROWS = 1e5
RESISTANCES = (200.0, 1e3, 5e3)     # ohm, for a device with two terminals, one per device case
TERMINAL = ((2.5, 2e-13), (5.0, 1e-13), (10.0, 5e-14))     # (ohm, F) in series between any two of three or more


class UnknownElement(ValueError):
    """The netlist holds something this check does not know."""


def value_of(text):
    """A SPICE number: 1e-3, 1m, 2.4k, 10meg."""
    m = re.fullmatch(r"([+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?)(meg|[tgkmunpf])?[a-z]*", text.strip().lower())
    if not m:
        raise UnknownElement(f"no number: {text}")
    return float(m.group(1)) * SUFFIX.get(m.group(2), 1.0)


def read_fit(path):
    """(pins, elements) of the subcircuit snp2le wrote: ngspice, Xyce or VACASK format. An element is
    (kind, name, nodes, value, controlling source): R, C, V, G (nodes: out+, out-, in+, in-), F."""
    pins, elements = None, []
    for line in open(path, encoding="utf-8", errors="replace"):
        words = line.replace("(", " ").replace(")", " ").split()
        if not words or words[0][0] in "*/;" or words[0].lower() in (".ends", "ends", ".end"):
            continue
        if words[0].lower() in (".subckt", "subckt"):
            pins = words[2:]
            continue
        kind, name = words[0][0].upper(), words[0].lower()
        named = dict(w.split("=", 1) for w in words[1:] if "=" in w)
        plain = [w for w in words[1:] if "=" not in w]
        count = {"R": 2, "C": 2, "V": 2, "G": 4, "F": 2}.get(kind)
        if count is None or pins is None:
            raise UnknownElement(f"element {words[0]}")
        nodes, rest = plain[:count], plain[count:]
        control = None
        if any(k in named for k in ("gain", "r", "c", "dc")):           # VACASK: name (nodes) type parameter=value
            value = next(named[k] for k in ("gain", "r", "c", "dc") if k in named)
            control = named.get("ctlinst", "").strip('"').lower()
        else:
            if kind == "F":
                control, rest = rest[0].lower(), rest[1:]
            if len(rest) != 1:
                raise UnknownElement(f"element {words[0]}")
            value = rest[0]
        elements.append((kind, name, nodes, value_of(value), control))
    if not pins or not elements:
        raise UnknownElement("no subcircuit")
    return pins, elements


def fastest_growth(elements):
    """The largest Re(s) (1/s) of the natural modes of a linear circuit (elements as in read_fit, and L)."""
    index = {}

    def node(name):
        return -1 if name.lower() in GROUND else index.setdefault(name.lower(), len(index))

    placed = [(kind, name, [node(n) for n in nodes], value, control) for kind, name, nodes, value, control in elements]
    branch = {name: len(index) + i for i, name in enumerate(e[1] for e in elements if e[0] in "VL")}
    size = len(index) + len(branch) + 1                 # the last row and column are ground, removed below
    g, c = np.zeros((size, size)), np.zeros((size, size))
    for kind, name, nodes, value, control in placed:
        a, b = nodes[:2]
        if kind in "RC":
            matrix, y = (g, 1.0 / value) if kind == "R" else (c, value)
            matrix[a, a] += y
            matrix[b, b] += y
            matrix[a, b] -= y
            matrix[b, a] -= y
        elif kind == "G":
            p, q = nodes[2:]
            g[a, p] += value
            g[a, q] -= value
            g[b, p] -= value
            g[b, q] += value
        elif kind == "F":
            g[a, branch[control]] += value
            g[b, branch[control]] -= value
        else:                                           # V (0 V, a current probe) and L: the branch current is unknown
            k = branch[name]
            g[a, k] += 1
            g[b, k] -= 1
            g[k, a] += 1
            g[k, b] -= 1
            if kind == "L":
                c[k, k] -= value
    g, c = g[:-1, :-1], c[:-1, :-1]
    mu = np.linalg.eigvals(-np.linalg.solve(g + SHIFT * c, c))
    s = SHIFT + 1.0 / mu[np.abs(mu) > 1.0 / FASTEST]
    return float(s.real.max()) if len(s) else 0.0


def stand_ins(items, case):
    """The wrapper's elements (spice_wrapper.Circuit.items) as linear ones: its R, L and C as they are, and for each
    device passive elements between its terminals (case: 0 low, 1 middle, 2 high impedance)."""
    out = []
    for item in items:
        if item[0] in ("R", "L", "C"):
            out.append((item[0], item[1].lower(), [item[2], item[3]], value_of(item[4]), None))
        elif item[0] == "device":
            _, name, _, nodes, _ = item
            nodes = [n for n in dict.fromkeys(nodes) if n.lower() not in GROUND]
            if len(nodes) == 2:
                out.append(("R", f"r_{name}", nodes, RESISTANCES[case], None))
                continue
            ohm, farad = TERMINAL[case]
            for i, a in enumerate(nodes):
                for b in nodes[i + 1:]:
                    out += [("R", f"r_{name}_{a}_{b}", [a, f"{name}_{a}_{b}"], ohm, None),
                            ("C", f"c_{name}_{a}_{b}", [f"{name}_{a}_{b}", b], farad, None)]
    return out


def supply_pins(circuit):
    """The pins with a DC path to another port (the wrapper's inductors): supplies and bias inputs, but also an output
    with a DC path to its transistor."""
    joined = {}
    for item in circuit.items:
        if item[0] in ("R", "L"):
            joined.setdefault(item[2], set()).add(item[3])
            joined.setdefault(item[3], set()).add(item[2])
    return [p for p in circuit.pins if p in joined]


def growth(fit_file, circuit):
    """The largest growth rate (1/s) of the circuit with this fit, over the device cases and two loads: 50 ohm at every
    pin, and the pins with a DC path held by an ideal source. At most 0 (or rounding, see GROWS): nothing grows."""
    pins, elements = read_fit(fit_file)
    if len(pins) != len(circuit.em_nodes):
        raise UnknownElement(f"{len(pins)} pins, the circuit has {len(circuit.em_nodes)}")
    outside = dict(zip((p.lower() for p in pins), circuit.em_nodes))
    fit = [(kind, name, [n if n.lower() in GROUND else outside.get(n.lower(), "em." + n) for n in nodes], value, control)
           for kind, name, nodes, value, control in elements]
    held = set(supply_pins(circuit))
    rates = []
    for case in range(len(RESISTANCES)):
        around = stand_ins(circuit.items, case)
        for loads in ({p: 50.0 for p in circuit.pins}, {p: 1e-3 if p in held else 50.0 for p in circuit.pins}):
            rates.append(fastest_growth(fit + around + [("R", f"load_{p}", [p, "0"], ohm, None)
                                                        for p, ohm in loads.items()]))
    return max(rates)


def time_text(rate):
    """How long a mode with this rate takes to grow by a factor of 10: '0.2 ps', '5 ns'."""
    seconds = np.log(10.0) / rate
    for unit, scale in (("us", 1e-6), ("ns", 1e-9), ("ps", 1e-12)):
        if seconds >= scale:
            return f"{seconds / scale:.2g} {unit}"
    return "less than 1 ps"
