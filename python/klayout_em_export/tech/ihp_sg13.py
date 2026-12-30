"""IHP SG13G2 and SG13CMOS5L: the PDK devices that can be replaced by ports, and where their terminals are.

Both processes share the device library (SG13_dev), its pcells (SG13CMOS5L has no npn), the layer numbers used here
and the model libraries, so one technology covers both; KLayout's technology name tells them apart (sg13g2,
sg13cmos5l), which only matters for the stackup.

Supported: SG13_dev pcells with named pins, i.e. pin shapes (datatype 2 on a metal layer) and a TEXT label with the
terminal name inside each: npn13G2, npn13G2L, npn13G2V (C, B on Metal1; E on Metal2) and the rf MOSFETs (S, D, G,
TIE); nmos/pmos (unnamed or no pins: terminals from the geometry); the resistors rsil, rppd, rhigh (two unnamed
Metal1 pins); the MOS capacitors moscap_n (G, SUB), moscap_p (G, NW) and the HV varactor SVaricap (G1, W, G2), whose
pins are named only by a property (PIN_NAME_KEY, IHP-Open-PDK since October 2026), else told apart by the gate
poly under them. Static device cells are recognized by name: exported from Cadence (<pcell name>_CDNS_<number>), or
a pcell saved without its pcell context (<pcell name>$<number>, e.g. by a fill tool). They have no parameters: an
npn's come from its 'Ae=Nx*Ny*we*le' label, a resistor's value from its label (see ihp_sg13_circuit).
"""
import re

import pya

NAME = "ihp_sg13"
LABEL = "IHP SG13G2 / SG13CMOS5L"
KLAYOUT_TECHNOLOGIES = ("sg13g2", "sg13cmos5l")
DEVICE_PCELLS = {"npn13G2", "npn13G2L", "npn13G2V", "rfnmos", "rfpmos", "rfnmosHV", "rfpmosHV"}   # named pins
MOSFET_PCELLS = {"nmos", "pmos", "nmosHV", "pmosHV"}    # unnamed (nmos) or no (pmos) pins: terminals from geometry
RESISTOR_PCELLS = {"rsil", "rppd", "rhigh"}             # two unnamed Metal1 pins (PLUS, MINUS); replaced on request
# MOS capacitors and the HV varactor: their terminals (the model's order); no heat source in a thermal export
CAPACITOR_PCELLS = {"moscap_n": ("G", "SUB"), "moscap_p": ("G", "NW"), "SVaricap": ("G1", "W", "G2")}
# the property with a pin's terminal name, which IHP's pycell4klayout-api writes on a second copy of each pin shape
PIN_NAME_KEY = "PIN_INFO__TERM_NAME"
PCELL_PARAMETERS = ("model", "Nx", "Ny", "le", "we", "w", "l", "ng", "b")   # kept for the circuit wrapper
STATIC_SUFFIX = "_CDNS_"            # a device cell exported from Cadence: <pcell name>_CDNS_<number>, no pcell context
AE_LABEL = re.compile(r"Ae=(\d+)\*(\d+)\*([0-9.]+)\*([0-9.]+)")     # npn label: Ae=Nx*Ny*we*le (we, le in um)
POLY_LAYER = 5                      # SG13G2 GatPoly.drawing (datatype 0)
CONT_NAME = "Cont"
LIBRARY = "SG13_dev"
PIN_DATATYPE = 2                    # SG13G2 pin purpose, e.g. Metal1.pin = 8/2
TEXT_LAYER = (63, 0)                # SG13G2 TEXT.drawing: the pin names
NET_LABEL_DATATYPES = (25, 2)       # a net label is a text on a metal's text or pin purpose, e.g. TopMetal2.text = 134/25
DEVICE_LEVEL = {"Activ"}            # diffusion, below Metal1: not traced as wiring (see connectivity.py)
# the wiring metals (drawing, datatype 0): one drawn in the layout but not read by the stackup means a stackup for
# another technology or layer set, e.g. the last one used, taken for a new layout (pipeline.metals_not_in_stackup)
WIRING_METALS = (("Metal1", 8), ("Metal2", 10), ("Metal3", 30), ("Metal4", 50), ("Metal5", 67), ("TopMetal1", 126),
                 ("TopMetal2", 134))
# where the PDK's pcells mark the heat a device dissipates (sg13g2_pycell_lib/ihp/thermal.py): rectangles over each
# MOS gate finger and npn emitter (HeatTrans) and over each resistor body stripe (HeatRes)
HEAT_LAYERS = ((51, 0), (52, 0))    # HeatTrans.drawing, HeatRes.drawing
# PDK versions before the heat shapes (e.g. March 2025) and static cells from such a PDK do not draw them: the same
# rectangles from the device's own layers, as the pcells derive them (npn*_code.py, rsil/rppd/rhigh_code.py)
EMWIND_LAYER = (33, 0)              # EmWind.drawing: npn emitter window; HeatTrans = each window grown by 0.05 µm
EMWIND_HEAT_GROW = 0.05             # µm
POLYRES_LAYER = (128, 0)            # PolyRes.drawing: resistor body; HeatRes = the same rectangles
MIM_LAYER = (36, 0)                 # MIM.drawing: the plate of a MIM capacitor, w x l
# pcells whose drawn size is compared with their parameters w and l (wrong_size): the layer that has this size as one
# rectangle (per stripe of a resistor), and the value of their parameter Calculate with which the PDK's callbacks leave
# w and l as they are. With another one, the callbacks calculate w or l from the stored C or R, also when a file is
# opened (PDK since April 2026, IHP-Open-PDK issue 1129): an old C there means a capacitor of another size
SIZED_PCELLS = {"cmim": (MIM_LAYER, "C"), "rfcmim": (MIM_LAYER, "C"), "rsil": (POLYRES_LAYER, "R"),
                "rppd": (POLYRES_LAYER, "R"), "rhigh": (POLYRES_LAYER, "R")}
SIZE_TOLERANCE = 0.011              # µm: the pcells round w and l to the 5 or 10 nm grid
ACTIV_LAYER = (1, 0)                # Activ.drawing: a MOS gate is GatPoly over Activ
HEAT_TARGET = "Activ"               # stackup layer whose z range holds the heat sources (thermal export)
# the heat target layers of gds2palace's IHP stackups (0.10.0): a transistor's heat in the top 40 nm of the silicon,
# a resistor's in its polysilicon body on the field oxide. A stackup without them: HEAT_TARGET for every device
HEAT_TARGET_TRANSISTOR = "HEAT_TRANSISTOR"
HEAT_TARGET_RESISTOR = "HEAT_RESISTOR"
# a resistor's polysilicon outside its heated body (the heads under the contacts) conducts heat from the body into
# its contacts but is not heated: the thermal export draws it on this stackup layer, as plain geometry (unheated_poly)
UNHEATED_TARGET = HEAT_TARGET_RESISTOR
# an npn13G2's emitter is connected to Metal1 directly over its emitter window, without Cont (IHP's LVS deck,
# bjt_connections.lvs: connect(emwind_drw, metal1_con); npn13G2L and npn13G2V connect their emitters through Cont,
# which their layouts draw). The thermal export draws the emitter windows as contacts, so the heat has that path
# into the wiring: on the first of these stackup layers that the stackup has. EMITTER_CONTACT is a copy of Cont that
# gds2palace's IHP stackups 0.13.2 to 0.13.x have; newer ones have Cont only
EMITTER_CONTACT_TARGETS = ("EMITTER_CONTACT", "Cont")
EMITTER_CONTACT_PCELLS = {"npn13G2"}
CONT_LAYER = (6, 0)                 # Cont.drawing
# datatypes the thermal export always keeps: the npn cells draw the silicon around each emitter on Activ.mask
# (1/20), not Activ; without it the heat sources sit in oxide
THERMAL_PURPOSES = (0, 20)
# coarse thermal models (gds2palace's device_heat_sources = 'coarse'): an npn's heat shapes are replaced by one larger
# rectangle on Activ, its footprint, and gds2palace adds the device's own spreading resistance. The footprint is the
# TRANS rectangle the PDK draws around every npn; without it (an older PDK, a static cell), the heat shapes' bounding
# box grown to at least FOOTPRINT_MINIMUM in x and y. gds2palace's device data (thermal_data/ihp_sg13.json) was
# fitted to TRANS footprints on Activ (study thermal_simulation_IHP, npn13G2_coarse_model).
TRANS_LAYER = (26, 0)               # TRANS.drawing
FOOTPRINT_PCELLS = {"npn13G2", "npn13G2L", "npn13G2V"}
FOOTPRINT_TARGET = HEAT_TARGET      # Activ, not HEAT_TRANSISTOR: a footprint reaches beyond the drawn Activ
FOOTPRINT_MINIMUM = 5.0             # µm, the fallback's smallest size (the study's fp5 footprint)
LVS_MOS_CLASSES = {"nmos": "sg13_lv_nmos", "pmos": "sg13_lv_pmos", "nmosHV": "sg13_hv_nmos", "pmosHV": "sg13_hv_pmos",
                   "rfnmos": "sg13_lv_nmos", "rfpmos": "sg13_lv_pmos", "rfnmosHV": "sg13_hv_nmos",
                   "rfpmosHV": "sg13_hv_pmos"}      # pcell -> device class of IHP's LVS deck (lvs.py)
NO_DEVICES = "no PDK devices (SG13_dev pcells) in the cell"


def devices_in(layout):
    """Why the layout is of this technology, from its devices (anywhere in the layout), or None: a cell of the
    SG13_dev library (also when the library is not loaded) or a static device cell (see _static_name)."""
    for c in layout.each_cell():
        if c.qname().replace("<defunct>", "").startswith(LIBRARY + "."):
            return f"{LIBRARY} cells in the layout"
        name = _static_name(c.name)
        if name is not None and is_device(name):
            return f"static device cells ({c.name}) in the layout"
    return None


def context(layout, stackup):
    """What identify and terminals need, found once per search: the metal pin layers and the TEXT layer."""
    metal_layers = {l.layer for l in stackup.layers if l.is_metal}
    pin_layers = [li for li in layout.layer_indexes()
                  if layout.get_info(li).datatype == PIN_DATATYPE and layout.get_info(li).layer in metal_layers]
    return {"pin_layers": pin_layers, "text_li": layout.find_layer(*TEXT_LAYER)}


def identify(c, ctx):
    """(device name or None, parameters, problem or None) of cell c: a pcell of the PDK library (also when the
    library is not loaded) or a static device cell. problem: always None here (the interface allows a technology to
    name a library cell it cannot read)."""
    qname = c.qname().replace("<defunct>", "").split("(")[0]
    if qname.startswith(LIBRARY + "."):
        decl = c.pcell_declaration()
        # a library proxy whose library was not loaded when the layout was read (a cold proxy, shown as
        # <defunct>SG13_dev.npn13G2): KLayout keeps its geometry and its stored pcell parameters, so it is read like
        # a static device cell, with those parameters (devices.find_devices notes the missing library)
        name = decl.name() if decl is not None else qname[len(LIBRARY) + 1:]
        values = c.pcell_parameters_by_name()
        if decl is not None or values:
            return name, {k: values[k] for k in PCELL_PARAMETERS if k in values}, None
        if not is_device(name):
            return None, {}, None
    else:
        name = _static_name(c.name)
        if name is None:
            return None, {}, None
    # a static device cell (or a cold proxy without stored parameters): same pins as the pcell, parameters only in
    # its labels
    text_li = ctx["text_li"]
    labels = [] if text_li is None else [s.text.string for s in c.shapes(text_li).each() if s.is_text()]
    if name in RESISTOR_PCELLS:
        return name, ({"label": labels[0]} if labels else {}), None
    for label in labels:
        m = AE_LABEL.search(label)
        if m:
            return name, {"Nx": int(m.group(1)), "Ny": int(m.group(2)), "we": m.group(3) + "u",
                          "le": m.group(4) + "u"}, None
    if name in MOSFET_PCELLS:
        return name, _mos_size_from_gates(c), None
    return name, {}, None


def wrong_size(c):
    """(pcell name, (w, l) of its parameters, (w, l) as drawn, what to do), all in µm, of a PDK cell that is drawn in
    another size than its parameters say; None if the size is right or cannot be compared: no parameters (a static
    cell), or a resistor with two or more bends (the pcell shortens its stripes to make room for the contacts)."""
    qname = c.qname().replace("<defunct>", "").split("(")[0]
    if not qname.startswith(LIBRARY + "."):
        return None
    decl = c.pcell_declaration()
    name = decl.name() if decl is not None else qname[len(LIBRARY) + 1:]
    if name not in SIZED_PCELLS:
        return None
    layer, calculate = SIZED_PCELLS[name]
    values = c.pcell_parameters_by_name()
    w, l = _microns(values.get("w")), _microns(values.get("l"))
    li = c.layout().find_layer(*layer)
    if w is None or l is None or li is None:
        return None
    sizes = [(box.width(), box.height()) for box in (s.dbbox() for s in c.shapes(li).each())]
    if name in RESISTOR_PCELLS:
        try:
            if int(values.get("b", 0)) > 1:
                return None
        except (TypeError, ValueError):
            return None
        # with a bend: its stripes, not the piece that joins them (that one is wider than two stripes)
        sizes = [size for size in sizes if size[0] < 2 * w] or sizes
    if not sizes:
        return None
    # rfcmim draws w upwards, cmim to the right
    turned = [(b, a) for a, b in sizes] if name == "rfcmim" else sizes
    off = lambda size: max(abs(size[0] - w), abs(size[1] - l))
    drawn = min(turned, key=off)
    if off(drawn) <= SIZE_TOLERANCE:
        return None
    return name, (w, l), drawn, f"set its parameter Calculate to {calculate}"


def _microns(value):
    """A pcell length in µm: '14.08u', '960n', '1.408e-05' (m); a number is in µm already. None if it is no length."""
    if isinstance(value, (int, float)):
        return float(value)
    m = re.fullmatch(r"\s*([0-9.]+(?:[eE][-+]?\d+)?)\s*([mun]?)\s*", str(value))
    try:
        return round(float(m.group(1)) * {"": 1e6, "m": 1e3, "u": 1.0, "n": 1e-3}[m.group(2)], 6) if m else None
    except ValueError:
        return None


def _mos_size_from_gates(c):
    """w, l, ng of a static MOSFET cell without a label, as the pcell has them, from its drawn gates (GatPoly over
    Activ): ng = the number of gate fingers, l = their length along the channel (towards source and drain), w = the
    total width of all fingers (the pcell's w; the drawn value, e.g. 9.99 µm for a pcell w = 10u with ng = 3 on the
    5 nm grid). {} if a gate is not a rectangle with source and drain on two opposite sides, or the gates differ in
    length. Checked against the SG13_dev nmos, pmos, nmosHV, pmosHV pcells (tests/test_technology.py)."""
    layout = c.layout()
    poly_li, activ_li = layout.find_layer(POLY_LAYER, 0), layout.find_layer(*ACTIV_LAYER)
    if poly_li is None or activ_li is None:
        return {}
    poly = pya.Region(c.begin_shapes_rec(poly_li)).merged()
    activ = pya.Region(c.begin_shapes_rec(activ_li)).merged()
    sizes = []
    for gate in (poly & activ).merged().each():
        if not gate.is_box():
            return {}           # a bent or notched gate: no size to read off
        g = gate.bbox()
        # the channel length runs where source and drain are: Activ without poly on both sides of the gate (the
        # shorter side of the gate is not always L: a narrow long-channel device has W < L)
        outside = lambda x, y: activ.interacting(pya.Region(pya.Box(x - 1, y - 1, x + 1, y + 1))).count() > 0 and             poly.interacting(pya.Region(pya.Box(x - 1, y - 1, x + 1, y + 1))).count() == 0
        cx, cy = g.center().x, g.center().y
        along_x = outside(g.left - 2, cy) and outside(g.right + 2, cy)
        along_y = outside(cx, g.bottom - 2) and outside(cx, g.top + 2)
        if along_x == along_y:
            return {}           # source and drain not on two opposite sides
        sizes.append((g.width(), g.height()) if along_x else (g.height(), g.width()))
    if not sizes or len({length for length, _ in sizes}) != 1:
        return {}
    um = lambda v: f"{round(v * layout.dbu, 4):g}u"
    return {"w": um(sum(width for _, width in sizes)), "l": um(sizes[0][0]), "ng": len(sizes), "from_gates": True}


def _static_name(cell_name):
    """The device name of a static device cell: <name>_CDNS_<number> (Cadence), or <name>$<number> / <name> (a pcell
    saved without its pcell context); else None."""
    if STATIC_SUFFIX in cell_name:
        return cell_name.split(STATIC_SUFFIX)[0]
    name = re.sub(r"\$\d+$", "", cell_name)
    return name if is_device(name) else None


def is_device(name):
    return name in DEVICE_PCELLS or name in MOSFET_PCELLS or name in RESISTOR_PCELLS or name in CAPACITOR_PCELLS


def is_heat_source(device):
    """Whether the thermal export gives the device a heat source: not the MOS capacitors and the varactor."""
    return device.pcell not in CAPACITOR_PCELLS


def is_resistor(name):
    return name in RESISTOR_PCELLS


def terminals(layout, top, c, trans, device, ctx, m1_li, m1, stackup):
    """Fill device.terminals (and device.problems, device.gate_trace) for the device cell c at trans in top."""
    if not device.params and device.pcell in CAPACITOR_PCELLS:
        # a static cell: its label names the device only, so Create Circuit would put in the model with default size
        device.problems.append("no parameters: a static MOS capacitor or varactor cell (no pcell context) has no "
                               "size for its PDK model")
    elif not device.params and device.pcell not in RESISTOR_PCELLS:
        # a static cell without a parameter label: Create Circuit would put in the model with default size
        device.problems.append("no parameters: a static device cell (no pcell context) without a parameter label "
                               "(npn: 'Ae=Nx*Ny*we*le'; a MOSFET's size comes from its gates, all of one length)")
    if device.pcell in MOSFET_PCELLS:
        _mosfet_terminals(layout, top, c, trans, device, m1_li, m1, stackup)
    elif device.pcell in RESISTOR_PCELLS:
        _resistor_terminals(layout, c, trans, device, ctx["pin_layers"], m1)
    elif device.pcell in CAPACITOR_PCELLS:
        _capacitor_terminals(layout, c, trans, device, ctx["pin_layers"], ctx["text_li"])
    else:
        _named_terminals(layout, c, trans, device, ctx["pin_layers"], ctx["text_li"])


def _size(value):
    """A pcell length for the panel: '0.9u' -> '0.9 µm'; numbers (pcell values in µm) as they are."""
    text = f"{value:g}" if isinstance(value, float) else str(value)
    return text[:-1] + " µm" if text.endswith("u") else text


def _device_shapes(layout, c, layer):
    li = layout.find_layer(*layer)
    return pya.Region() if li is None else pya.Region(c.begin_shapes_rec(li))


def _heat_rule(layout, c, device):
    """The PDK's heat rectangles derived from the device cell's own layers (in the cell), or an empty Region:
    npn: each emitter window grown by 0.05 µm; resistor: its body on PolyRes; nmos/pmos(HV): each gate finger, the
    GatPoly line across Activ with its end caps. Only for the pcells that draw heat shapes in newer PDKs: the rf
    MOSFETs draw none in any version, so there is no PDK rule to follow (they get their bounding box)."""
    if device.pcell.startswith("npn"):
        grow = int(round(EMWIND_HEAT_GROW / layout.dbu))
        return _device_shapes(layout, c, EMWIND_LAYER).sized(grow, grow, 2)
    if device.pcell in RESISTOR_PCELLS:
        return _device_shapes(layout, c, POLYRES_LAYER)
    if device.pcell in MOSFET_PCELLS:
        return _device_shapes(layout, c, (POLY_LAYER, 0)).interacting(_device_shapes(layout, c, ACTIV_LAYER))
    return pya.Region()


def heat_area(layout, device):
    """(Region in the searched cell, how) of the heat a device dissipates. how: 'shapes' (the PDK's heat shapes on
    HEAT_LAYERS), 'rule' (no heat shapes, e.g. a PDK version before them: the same rectangles from the device's own
    layers, _heat_rule) or 'bbox' (neither: the device's bounding box, a larger area and a lower peak temperature)."""
    c = layout.cell(device.cell_index)
    area = pya.Region()
    for layer in HEAT_LAYERS:
        area += _device_shapes(layout, c, layer)
    how = "shapes"
    if area.is_empty():
        area, how = _heat_rule(layout, c, device), "rule"
    if area.is_empty():
        return pya.Region(device.bbox), "bbox"
    return area.transformed(device.trans).merged(), how


def unheated_poly(layout, device):
    """Region (in the searched cell) of a resistor's polysilicon outside its heated body: the heads under the
    contacts, GatPoly minus PolyRes, without the contacts' footprints - the stackup's Cont starts at the Activ level
    and passes through the poly's height, so a contact gets a hole in the poly and touches it at its walls. It conducts
    heat from the body into the contacts and Metal1; without it the body reaches them only through oxide. Empty for
    other devices (a transistor's contacts land on Activ, which the stackup has)."""
    if device.pcell not in RESISTOR_PCELLS:
        return pya.Region()
    c = layout.cell(device.cell_index)
    poly = _device_shapes(layout, c, (POLY_LAYER, 0)) - _device_shapes(layout, c, POLYRES_LAYER)
    poly -= _device_shapes(layout, c, CONT_LAYER)
    return poly.transformed(device.trans).merged()


def emitter_contacts(layout, device):
    """Region (in the searched cell) of the device's emitter windows where they connect to Metal1 directly
    (EMITTER_CONTACT_PCELLS); empty for other devices."""
    if device.pcell not in EMITTER_CONTACT_PCELLS:
        return pya.Region()
    return _device_shapes(layout, layout.cell(device.cell_index), EMWIND_LAYER).transformed(device.trans).merged()


def footprint_area(layout, device, heat):
    """(Box in the searched cell, how) of the device's footprint for a coarse thermal model, or None for a device
    without one (FOOTPRINT_PCELLS). how: 'shape' (its TRANS rectangle) or 'bbox' (no TRANS drawn: the bounding box of
    heat, its heat area in the searched cell, grown to at least FOOTPRINT_MINIMUM in x and y, about its centre)."""
    if device.pcell not in FOOTPRINT_PCELLS:
        return None
    trans = _device_shapes(layout, layout.cell(device.cell_index), TRANS_LAYER)
    if not trans.is_empty():
        return trans.bbox().transformed(device.trans), "shape"
    if heat.is_empty():
        return None
    box = heat.bbox()
    minimum = int(round(FOOTPRINT_MINIMUM / layout.dbu))
    grow_x = max(0, minimum - box.width())
    grow_y = max(0, minimum - box.height())
    return pya.Box(box.left - grow_x // 2, box.bottom - grow_y // 2, box.right + grow_x - grow_x // 2,
                   box.top + grow_y - grow_y // 2), "bbox"


def heat_targets(device):
    """The stackup layers for this device's heat source, best first; thermal.heat_target takes the first one the
    stackup has, else HEAT_TARGET."""
    return (HEAT_TARGET_RESISTOR if device.pcell in RESISTOR_PCELLS else HEAT_TARGET_TRANSISTOR,)


def lvs_classes(device):
    """The device classes IHP's KLayout LVS deck extracts for this device (lower case): the pcell name, for a MOSFET
    the base model (the deck maps rfnmos & co. to it)."""
    return {device.pcell.lower(), LVS_MOS_CLASSES.get(device.pcell, device.pcell).lower()}


def lvs_element(device):
    """The SPICE element letter of the device in a schematic netlist that the LVS deck reads."""
    return "M" if device.pcell in LVS_MOS_CLASSES else "R" if device.pcell in RESISTOR_PCELLS else "Q"


def describe(device):
    """The panel's Value column: the device's size, or for a static resistor cell its labelled resistance."""
    p = device.params
    if "label" in p:
        from .ihp_sg13_circuit import label_value
        value = label_value(p["label"])
        return f"{value}Ω" if value else p["label"]
    parts = [f"{k}={p[k]}" for k in ("Nx", "Ny") if k in p and not (k == "Ny" and str(p[k]) == "1")]
    parts += [f"{k} {_size(p[k])}" for k in ("le", "we", "w", "l") if k in p]
    parts += [f"{k}={p[k]}" for k in ("ng", "b") if k in p and str(p[k]) not in ("0", "1")]
    return ", ".join(parts) + (" (from the drawn gates)" if p.get("from_gates") else "")


def resistor_note(device):
    """Panel text for a resistor that is not replaced: how far off its sheet in the EM model is."""
    low = "a few %" if device.pcell == "rsil" else "about 10 %"     # Palace, tests/resistor_palace
    return (f"sheet resistor of the drawn size in the EM model, R {low} too low (no PDK width offset and contact "
            "end resistance)")


def _pins(layout, c, pin_layers, text_li):
    """The device's pins on the metal pin layers, in the cell's own coordinates: [(layer, box, name or None)]. The
    name is the TEXT label nearest to the box center inside it (other texts, e.g. the device name, may fall into a
    pin box too), else the pin's name property (PIN_NAME_KEY). A pin drawn more than once (the same box: IHP's
    pcells draw each pin once plain and once with the name property; a cell copied onto itself) is one pin.
    A pin that has only the name property, with no plain pin shape at its place, is left out when the cell has plain
    pins: IHP-Open-PDK since October 2026, with pycell4klayout-api before its fix of 2026-11-19 ('Move pin boxes
    with the rest of the cell'), leaves these copies where the pcell drew them before moving its geometry (the rf
    MOSFETs), off the device's metal."""
    labels = []
    if text_li is not None:
        labels = [(s.text.string, pya.Point(s.text.x, s.text.y)) for s in c.shapes(text_li).each() if s.is_text()]
    found = {}          # (layer, box corners): [box, plain shape seen, property name]
    for li in pin_layers:
        layer = layout.get_info(li).layer
        for s in c.shapes(li).each():
            if s.is_text():
                continue
            box = s.bbox()
            entry = found.setdefault((layer, box.left, box.bottom, box.right, box.top), [box, False, None])
            name = s.property(PIN_NAME_KEY) if s.prop_id else None
            if name:
                entry[2] = str(name)
            else:
                entry[1] = True
    any_plain = any(plain for _, plain, _ in found.values())
    pins = []
    for (layer, *_), (box, plain, property_name) in found.items():
        if any_plain and not plain:
            continue
        names = [n for n, p in sorted(labels, key=lambda item: item[1].distance(box.center())) if box.contains(p)]
        pins.append((layer, box, names[0] if names else property_name))
    return pins


def _named_terminals(layout, c, trans, device, pin_layers, text_li):
    """Named pins: a pin shape on a metal pin layer with its name (_pins)."""
    for layer, box, name in _pins(layout, c, pin_layers, text_li):
        box = box.transformed(trans)
        if not name:
            device.problems.append(f"pin on layer {layer} at {box.to_dtype(layout.dbu)} has no name")
            continue
        device.terminals[name] = (layer, [box])
    if len(device.terminals) < 2:
        device.problems.append("fewer than two named pins")


def _capacitor_terminals(layout, c, trans, device, pin_layers, text_li):
    """moscap_n (G, SUB), moscap_p (G, NW), SVaricap (G1, W, G2): one Metal1 pin per terminal, named by the pin's name
    property. Without names (IHP-Open-PDK before October 2026): the pins over the gate poly are the
    gates, the other one is the well or substrate tie; SVaricap's G1 is the gate pin with the lower coordinate across
    the gates in the cell's own coordinates (the pcell draws G1 below the gate, G2 above it)."""
    expected = CAPACITOR_PCELLS[device.pcell]
    pins = _pins(layout, c, pin_layers, text_li)
    named = {name: (layer, box) for layer, box, name in pins if name in expected}
    if len(named) != len(expected):
        poly = _device_shapes(layout, c, (POLY_LAYER, 0))
        gates = [(layer, box) for layer, box, _ in pins if not poly.interacting(pya.Region(box)).is_empty()]
        others = [(layer, box) for layer, box, _ in pins if poly.interacting(pya.Region(box)).is_empty()]
        if len(pins) != len(expected) or len(gates) != len(expected) - 1 or len(others) != 1:
            device.problems.append(f"{len(pins)} pins, {len(gates)} of them on the gate poly: expected "
                                   f"{len(expected)} pins ({', '.join(expected)})")
            return
        if len(gates) == 2:
            (a_layer, a), (b_layer, b) = gates
            along_y = abs(a.center().y - b.center().y) >= abs(a.center().x - b.center().x)
            gates.sort(key=lambda pin: pin[1].center().y if along_y else pin[1].center().x)
            named = {"G1": gates[0], "G2": gates[1], "W": others[0]}
        else:
            named = {expected[0]: gates[0], expected[1]: others[0]}
    for name in expected:
        layer, box = named[name]
        device.terminals[name] = (layer, [box.transformed(trans)])


def _resistor_terminals(layout, c, trans, device, pin_layers, m1):
    """rsil, rppd, rhigh: two Metal1 pins without names, one per contact head. PLUS is the one with the lower
    coordinate along the resistor in the cell's own coordinates (the pcell draws PLUS at the bottom contact area).
    A resistor of several segments has more pins and is not replaced."""
    pins = [box for layer, box, _ in _pins(layout, c, [li for li in pin_layers if layout.get_info(li).layer == m1], None)]
    if len(pins) != 2:
        device.problems.append(f"{len(pins)} Metal1 pins, expected 2 (a resistor of several segments?)")
        return
    a, b = pins
    along_y = abs(a.center().y - b.center().y) >= abs(a.center().x - b.center().x)
    plus, minus = sorted(pins, key=lambda box: box.center().y if along_y else box.center().x)
    device.terminals["PLUS"] = (m1, [plus.transformed(trans)])
    device.terminals["MINUS"] = (m1, [minus.transformed(trans)])


def _mosfet_terminals(layout, top, c, trans, device, m1_li, m1, stackup):
    """nmos/pmos (feasibility tests T3-T5): source and drain are the device's Metal1 strips along the gate fingers,
    alternating S, D, S, ... from the left in the cell's own coordinates (the nmos pins mark only the first finger,
    the pmos has none). The gate pin is poly: the gate port goes on your Metal1 gate contact(s), found by tracing the
    poly from the first gate finger through Cont; that poly and those contacts are removed at the export (their
    resistance belongs to the device side). One port per terminal; several fingers = several elements."""
    strips = [] if m1_li is None else sorted(
        (p.bbox() for p in pya.Region(c.begin_shapes_rec(m1_li)).merged().each() if p.bbox().height() > p.bbox().width()),
        key=lambda b: b.left)
    if len(strips) < 2:
        device.problems.append("fewer than two Metal1 source/drain strips")
        return
    device.terminals["S"] = (m1, [b.transformed(trans) for b in strips[0::2]])
    device.terminals["D"] = (m1, [b.transformed(trans) for b in strips[1::2]])

    cont = next((l.layer for l in stackup.layers if l.name == CONT_NAME), None)
    poly_li = layout.find_layer(POLY_LAYER, 0)
    cont_li = None if cont is None else layout.find_layer(cont, 0)
    poly = [] if poly_li is None else sorted(
        (p.dup() for p in pya.Region(c.begin_shapes_rec(poly_li)).merged().each()), key=lambda p: p.bbox().left)
    if not poly or cont_li is None:
        device.problems.append("no gate poly or no Cont layer")
        return
    start = trans * poly[0].decompose_trapezoids()[0].bbox().center()     # inside the first gate finger
    connectivity = pya.NetTracerConnectivity()
    connectivity.connection(f"{POLY_LAYER}/0", f"{cont}/0")              # stops at Cont: not along your Metal1 wiring
    tracer = pya.NetTracer()
    tracer.trace(connectivity, layout, top, start, poly_li)
    traced = {POLY_LAYER: pya.Region(), cont: pya.Region()}
    for element in tracer.each_element():
        info = layout.get_info(element.layer())
        if info.layer in traced and not element.shape().is_text():
            traced[info.layer].insert(element.shape().polygon.transformed(element.trans()))
    contacts = traced[cont].merged()
    if contacts.is_empty():
        device.problems.append("gate poly has no contact")
        return
    pads = pya.Region(top.begin_shapes_rec_touching(m1_li, contacts.bbox())).merged().interacting(contacts)
    if pads.is_empty():
        device.problems.append("no Metal1 on the gate contacts")
        return
    device.terminals["G"] = (m1, [p.bbox() for p in pads.each()])
    device.gate_trace = {layer: region.merged() for layer, region in traced.items()}
