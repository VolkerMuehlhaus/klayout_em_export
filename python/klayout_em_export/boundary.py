"""Ports where conductors cross the EM region box: the export cuts them there.

A crossing is a piece of a metal edge that lies on the box edge after clipping. Crossings of the ground net
(connectivity.check_ground) get no port, unless they are joined to the ground metal at the cut only away from the
cut (connectivity.connected_near: a balun winding grounded at its far end is a signal), and neither does a plane: a metal that covers the whole side of the box
(the crossing is as long as that side) is a plane, not a line, whether or not it is marked as ground. A signal crossing gets a via port along the cut, from the signal metal to
the ground metal found at the cut (the one closest in height if there are several): a zero-width box on the box
edge, in the source layout, with complete settings (from = lower metal, to = upper metal, direction Z, as the port
dialog's default). The export clips the metal exactly there, so the port sits on the cut.

As port walls (port_wall=True), a signal crossing gets an in-plane port instead: the same zero-width box, on the cut
metal (target), pointing into the region. It needs ground metal reaching the same side of the box, on any metal,
also the cut metal itself (a coplanar line: ground strips beside it); a via port needs it on another metal. Such a port needs gds2palace's port wall on that side (a PEC wall at the
layout edge; the port is then calibrated): the export writes it into the .simcfg (port_wall_sides). Without a port
wall, an in-plane port at the layout edge has no ground to connect to, so via ports stay the default.

Several cuts can belong to one piece of metal, e.g. a supply plane that the box cuts at two sides, or around a corner of
the box. They need one port, not one each. find_crossings puts such cuts in a CutGroup: cuts of one metal that meet at a
corner of the box, and cuts that metal joins close to both of them (connectivity.near_window, as for ground). Not "the same
net": a line through the region and the feeds of an inductor are one net too, and need a port at each end. So cuts at
opposite sides are never joined directly, only through a cut in between. A wide bend close to a corner looks like a
plane and is grouped as well: the designer chooses the cut, and can add a second port (create_ports with chosen).

This needs a region that is kept with the layout, so it works on the EM region box (layer 800/0) only.

With several boxes (regions.py), each box is a piece and is checked on its own; a crossing on a cut (an edge shared
with another piece) always gets an in-plane port wall port of this piece (OWNER_KEY = the piece's name), whatever the
port wall choice for the outer sides: the two ports of a cut, one per piece, are joined after the simulation, which
needs both reference planes on the cut. A via port there would not be calibrated.
"""
import pya

from .connectivity import connected_near, flood, near_window
from .export import EM_REGION, port_layer_numbers
from .locate import create_layers, free_port_layers, next_port_layer
from .ports import DEVICE_KEY, PROP_KEY, PortSettings, settings_of
from .regions import OWNER_KEY

BOUNDARY_KEY = 201                  # property on ports made here: "boundary" (to find them again)
INWARD = {"left": "X", "right": "-X", "bottom": "Y", "top": "-Y"}     # in-plane port direction into the region
WALL_OF = {"left": "xmin", "right": "xmax", "bottom": "ymin", "top": "ymax"}   # gds2palace's name of the side
OPPOSITE = {"left": "right", "right": "left", "bottom": "top", "top": "bottom"}


class CutGroup:
    """The cuts (Crossings) of one piece of metal: one port is enough for them."""
    def __init__(self, cuts):
        self.cuts = cuts

    @property
    def port(self):
        """The number of the port that one of the cuts has, else None."""
        return next((c.port for c in self.cuts if c.port is not None), None)

    def pick(self, port_wall=False):
        """The cut that gets the port if the designer chooses none: the longest one that can have it, else None."""
        return max((c for c in self.cuts if c.can_port(port_wall)), key=lambda c: c.edge.length(), default=None)


class Crossing:
    def __init__(self, side, layer, name, edge):
        self.side = side            # left, right, bottom, top
        self.layer = layer          # layer key of the metal (stackup.layer_key)
        self.name = name            # stackup name of the metal
        self.edge = edge            # pya.Edge on the box edge (dbu)
        self.ground = False         # part of the ground net: no port
        self.grounded_line = False  # on the ground net, but joined to the ground at the cut only far away: a signal
        self.plane = False          # covers the whole side of the box: a plane, no port
        self.ground_layer = None    # (layer key, name) of the ground metal at the cut, for a signal crossing
        self.port_edge = None       # the part of edge that lies over that ground metal (a via port goes there), if shorter
        self.wall_ground = False    # ground metal reaches this side of the box (any metal): enough for a port wall
        self.port = None            # number of a port already on this crossing
        self.piece = None           # name of the piece checked (several EM region boxes), else None
        self.cut = None             # regions.Cut the crossing lies on (shared with another piece), else None
        self.group = CutGroup([self])   # the cuts of the same piece of metal, with this one

    @property
    def needs_port(self):
        """a via port: needs ground on another metal at the cut"""
        return self.needs(False)

    def needs(self, port_wall=False):
        """Whether a port is proposed here: it can have one, no other cut of the same metal has one, and it is the cut
        picked of them."""
        return self.group.port is None and self.can_port(port_wall) and self.group.pick(port_wall) is self

    def can_port(self, port_wall=False):
        """Whether a port can be made here: a signal crossing without a port, with ground for the kind of port
        (port_wall: ground reaching this side on any metal; else ground on another metal at the cut)."""
        if self.ground or self.plane or self.port is not None:
            return False
        if self.cut is not None:            # always a port wall port: joined at the cut after the simulation
            return self.wall_ground
        return self.wall_ground if port_wall else self.ground_layer is not None

    def status(self, port_wall=False):
        if self.ground:
            return "ground"
        if self.plane:
            return "plane across the whole side, no port"
        if self.port is not None:
            return f"port {self.port}"
        if self.group.port is not None:
            return f"same metal as port {self.group.port}"
        pick = self.group.pick(port_wall)
        if pick is not None and pick is not self:
            return f"same metal as the {pick.name} cut at the {pick.side} edge, one port is enough"
        if self.cut is not None:
            other = self.cut.other(self.piece)
            if not self.wall_ground:
                return f"signal at the cut to {other}, no ground metal reaching the cut"
            return f"signal -> port on {self.name} at the cut to {other} (port wall, joined)"
        if port_wall:
            if not self.wall_ground:
                return "signal, no ground metal reaching this side"
            return f"signal -> port on {self.name} at the port wall ({WALL_OF[self.side]})"
        if self.ground_layer is None:
            return "signal, no ground metal at the cut"
        if self.grounded_line:
            return f"signal (grounded only away from the cut) -> port to {self.ground_layer[1]}"
        return f"signal -> port to {self.ground_layer[1]}"


def _sides(box):
    return {"left": pya.Edge(box.left, box.bottom, box.left, box.top),
            "right": pya.Edge(box.right, box.bottom, box.right, box.top),
            "bottom": pya.Edge(box.left, box.bottom, box.right, box.bottom),
            "top": pya.Edge(box.left, box.top, box.right, box.top)}


def _line(edge):
    """The crossing as a Region a touching test can use (a zero-width line grown by 1 dbu)."""
    return pya.Region(edge.bbox().enlarged(1, 1))


def _over(edge, region):
    """The longest part of edge that region lies at, as an Edge; None if that is the whole edge or nothing. A via port
    must end on metal at both ends, and the ground metal at a cut can be narrower than the cut metal."""
    e = edge.bbox()
    along_x = e.height() == 0
    best = None
    for polygon in (region & _line(edge)).merged().each():
        b = polygon.bbox()
        low, high = (max(b.left, e.left), min(b.right, e.right)) if along_x else (max(b.bottom, e.bottom), min(b.top, e.top))
        if high > low and (best is None or high - low > best[1] - best[0]):
            best = (low, high)
    if best is None or best[1] - best[0] >= edge.length():
        return None
    low, high = best
    return pya.Edge(low, e.bottom, high, e.bottom) if along_x else pya.Edge(e.left, low, e.left, high)


def _lies_on(port_box, edge):
    """Whether a port line (zero-width Box) runs along edge, within 1 dbu. One that only ends at it, at a corner of the box,
    belongs to the cut of the other side."""
    e = edge.bbox()
    if e.width() == 0:
        return (port_box.width() == 0 and abs(port_box.left - e.left) <= 1
                and min(port_box.top, e.top) > max(port_box.bottom, e.bottom))
    return (port_box.height() == 0 and abs(port_box.bottom - e.bottom) <= 1
            and min(port_box.right, e.right) > max(port_box.left, e.left))


def _port_lines(layout, cell, box, stackup=None):
    """[(port number, Box, owner, metals)] of the port shapes touching the box; owner: the piece a cut port belongs to
    (OWNER_KEY), else None; metals: the names of its layers, None if it has no settings yet."""
    out = []
    port_layers = port_layer_numbers(stackup)
    for li in layout.layer_indexes():
        info = layout.get_info(li)
        if info.layer not in port_layers or info.datatype != 0:
            continue
        it = cell.begin_shapes_rec_touching(li, box)
        while not it.at_end():
            if not it.shape().is_text():
                owner, settings = it.shape().property(OWNER_KEY), settings_of(it.shape())
                out.append((info.layer - 200, it.shape().bbox().transformed(it.trans()),
                            owner if isinstance(owner, str) else None,
                            None if settings is None else settings.layer_names()))
            it.next()
    return out


def _group_cuts(ground, crossings, dbu):
    """Put the signal crossings that belong to one piece of metal into one CutGroup (see the module's text). Crossings on
    a cut between two pieces stay alone: each line there needs its port in both pieces."""
    if not ground.net:
        return                      # no ground yet: every metal counts as signal, and no port can be made
    cuts = [c for c in crossings if not c.ground and c.cut is None]
    lines = [_line(c.edge) for c in cuts]
    windows = [near_window(c.edge.bbox(), dbu) for c in cuts]
    group = list(range(len(cuts)))              # index of the group each cut is in

    def join(i, j):
        old, new = group[i], group[j]
        group[:] = [new if g == old else g for g in group]

    # the cuts that metal could join near both: each lies in the other's window
    close = {i: [j for j in range(len(cuts)) if j != i and not cuts[i].plane and not cuts[j].plane
                 and cuts[j].side != OPPOSITE[cuts[i].side]
                 and windows[i].overlaps(lines[j].bbox()) and windows[j].overlaps(lines[i].bbox())]
             for i in range(len(cuts))}
    reached = {}
    for i, others in close.items():
        if not others:
            continue
        window = pya.Region(windows[i])
        metals = {l: r & window for l, r in ground.metals.items() if r.bbox().overlaps(windows[i])}
        vias = {l: r & window for l, r in ground.vias.items() if r.bbox().overlaps(windows[i])}

        def hit(net, j):
            return cuts[j].layer in net and not net[cuts[j].layer].interacting(lines[j]).is_empty()

        net = flood(metals, vias, ground.connections, {cuts[i].layer: lines[i]},
                    stop=lambda n: all(hit(n, j) for j in others))
        reached[i] = {j for j in others if hit(net, j)}
    for i in range(len(cuts)):
        for j in range(i + 1, len(cuts)):
            corner = cuts[i].layer == cuts[j].layer and not lines[i].interacting(lines[j]).is_empty()
            if corner or (j in reached.get(i, ()) and i in reached.get(j, ())):
                join(i, j)
    for number in set(group):
        members = [c for c, g in zip(cuts, group) if g == number]
        shared = CutGroup(members)
        for c in members:
            c.group = shared


def find_crossings(layout, cell, stackup, box, ground, piece=None, cuts=()):
    """Crossings of the traced metals with the edge of box (Box in dbu), classified with ground (GroundCheck of
    the same box). With several EM region boxes: piece = the name of the box checked, cuts = its regions.Cuts; a
    crossing on a cut is matched only with a port of this piece, other crossings with ports of no piece or this one."""
    z = {l.key: stackup.z_range(l) for l in stackup.layers}
    ports = _port_lines(layout, cell, box, stackup)
    out = []
    # sides of the box that ground metal reaches (any metal): enough ground for a port wall there
    grounded = {side for side, side_edge in _sides(box).items()
                if any(not r.interacting(_line(side_edge)).is_empty() for r in ground.net.values())}
    # a cut needs ground reaching the cut itself, not only its side of the box
    cut_grounded = {id(c) for c in cuts
                    if any(not r.interacting(_line(c.edge)).is_empty() for r in ground.net.values())}
    for layer, region in sorted(ground.metals.items()):
        edges = region.edges()
        for side, side_edge in _sides(box).items():
            on_side = edges & pya.Edges(side_edge)
            on_side.merge()
            for edge in on_side.each():
                # dup(): an object from Edges.each() points into the collection, which is gone after the loop
                crossing = Crossing(side, layer, ground.names[layer], edge.dup())
                crossing.piece = piece
                crossing.cut = next((c for c in cuts if c.contains(edge)), None)
                line = _line(edge)
                crossing.ground = layer in ground.net and not ground.net[layer].interacting(line).is_empty()
                crossing.wall_ground = (id(crossing.cut) in cut_grounded) if crossing.cut is not None else side in grounded
                crossing.plane = edge.length() >= side_edge.length() - 1
                owners = (piece,) if crossing.cut is not None else (None, piece)
                # a port on this metal: another line's port can lie over the same cut (a plane below that line)
                crossing.port = next((n for n, b, owner, names in ports
                                      if owner in owners and (names is None or crossing.name in names)
                                      and _lies_on(b, edge)), None)
                candidates = [l for l, r in ground.net.items() if l != layer and not r.interacting(line).is_empty()]
                if crossing.ground and candidates and not crossing.plane:
                    # on the ground net, but is it ground here? Only if joined to the ground metal at the cut near
                    # the cut; else it reaches ground through a line (a winding grounded at its far end): a signal
                    at_cut = {l: ground.net[l].interacting(line) for l in candidates}
                    crossing.ground = connected_near(ground.metals, ground.vias, ground.connections,
                                                     {layer: ground.metals[layer].interacting(line)}, at_cut,
                                                     near_window(edge.bbox(), layout.dbu))
                    crossing.grounded_line = not crossing.ground
                if not crossing.ground:
                    if candidates and z.get(layer):
                        mid = (z[layer][1] + z[layer][2]) / 2
                        best = min(candidates, key=lambda l: abs((z[l][1] + z[l][2]) / 2 - mid) if z.get(l) else 1e9)
                        crossing.ground_layer = (best, ground.names[best])
                        crossing.port_edge = _over(edge, ground.net[best])
                out.append(crossing)
    _group_cuts(ground, out, layout.dbu)
    return out


def moved_ports(layout, cell, box):
    """Numbers of the ports made here (BOUNDARY_KEY) that no longer lie on the edge of box: the box was moved."""
    sides = pya.Edges()
    for side in _sides(box).values():
        sides.insert(side)
    out = []
    for li in layout.layer_indexes():
        info = layout.get_info(li)
        if not 201 <= info.layer <= 299 or info.datatype != 0:
            continue
        it = cell.begin_shapes_rec(li)
        while not it.at_end():
            shape = it.shape()
            if shape.property(BOUNDARY_KEY) == "boundary":
                b = shape.bbox().transformed(it.trans())
                if (pya.Edges(pya.Edge(b.p1, b.p2)) - sides).count() > 0:
                    out.append(info.layer - 200)
            it.next()
    return sorted(set(out))


def edge_ports(layout, cell):
    """[(port layer, Shape)] of the ports made at the edge of the EM region or at a cut (BOUNDARY_KEY), in cell
    itself (create_ports draws them there). Ports drawn by hand are not tagged and never in the list."""
    out = []
    for li in layout.layer_indexes():
        info = layout.get_info(li)
        if not 201 <= info.layer <= 299:
            continue
        for shape in cell.shapes(li).each():
            if shape.property(BOUNDARY_KEY) == "boundary":
                out.append((info.layer, shape))
    return out


def remove_region(layout, cell, ports=True):
    """Remove the EM region: every shape on the EM region layer in cell (all pieces of a split region), and with ports
    the ports made at its edges and cuts (edge_ports): without the region they sit in the middle of a line, a port wall
    port is no longer on a wall and a cut port belongs to no piece. Returns (shapes removed, sorted port numbers
    removed). The caller opens the undo step."""
    li = layout.find_layer(*EM_REGION)
    removed = 0
    if li is not None:
        removed = cell.shapes(li).size()
        cell.shapes(li).clear()
    numbers = set()
    if ports:
        # delete after collecting: deleting while iterating a Shapes container skips shapes
        for layer, shape in edge_ports(layout, cell):
            numbers.add(layer - 200)
            shape.delete()
    return removed, sorted(numbers)


def port_wall_sides(ports, box):
    """gds2palace port walls for the export of box (Box in dbu): the sides of box with an in-plane port on them
    (a port shape with an edge on that side of the box). ports: {layer: Port}. Returns e.g. ['xmin', 'xmax']."""
    out = set()
    for port in ports.values():
        if port.settings is None or port.settings.is_via:
            continue
        for shape, trans, _ in port.items:
            b = shape.bbox().transformed(trans)
            # a port line lies on one side; at a corner of the box its end touches the other side, which is no port wall
            if b.height() > 0:
                out.update(name for name, on in (("xmin", b.left == box.left), ("xmax", b.right == box.right)) if on)
            if b.width() > 0:
                out.update(name for name, on in (("ymin", b.bottom == box.bottom), ("ymax", b.top == box.top)) if on)
    return [side for side in ("xmin", "xmax", "ymin", "ymax") if side in out]


def _settings(crossing, stackup, port_wall, z0=50.0, voltage=1.0):
    """PortSettings of a port on crossing: in-plane into the region (port_wall, or a cut between two pieces), else a via
    port to the ground metal at the cut."""
    if port_wall or crossing.cut is not None:
        return PortSettings(INWARD[crossing.side], target=crossing.name, z0=z0, voltage=voltage)
    z = {l.name: stackup.z_range(l) for l in stackup.layers}
    a, b = crossing.name, crossing.ground_layer[1]
    lower, upper = (a, b) if z[a] and z[b] and z[a][1] < z[b][1] else (b, a)
    return PortSettings("Z", lower, upper, z0=z0, voltage=voltage)


def _draw_port(cell, layer, crossing, settings):
    # all properties at insertion: set_property can move the shape, a second call on the old reference crashes
    # KLayout 0.29.4
    layout = cell.layout()
    props = [[PROP_KEY, settings.encode()], [BOUNDARY_KEY, "boundary"]]
    if crossing.cut is not None:
        props.append([OWNER_KEY, crossing.piece])
    # a via port only where the ground metal is: it must end on metal at both ends
    edge = crossing.port_edge if settings.is_via and crossing.port_edge is not None else crossing.edge
    cell.shapes(layout.layer(layer, 0)).insert(edge.bbox(), layout.properties_id(props))


def create_ports(view, cell, stackup, crossings, z0=50.0, port_wall=False, chosen=False):
    """Ports on the given crossings, in cell: via ports to the ground metal at the cut, or with port_wall, in-plane
    ports on the cut metal pointing into the region (for a gds2palace port wall). On those that need one: one port per
    piece of metal; with chosen, on every given crossing that can have one (the designer chose these cuts).
    Returns the new port numbers."""
    layout = cell.layout()
    # before the first port is made: it ends the need of the other cuts of its group
    todo = [c for c in crossings if (c.can_port(port_wall) if chosen else c.needs(port_wall))]
    numbers = []
    create_layers(layout, [(l, 0) for l in free_port_layers(layout, cell, len(todo), stackup=stackup)])
    view.transaction("Boundary ports")
    try:
        for crossing in todo:
            layer = next_port_layer(layout, cell, stackup=stackup)
            if layer is None:
                break
            _draw_port(cell, layer, crossing, _settings(crossing, stackup, port_wall, z0))
            crossing.port = layer - 200
            numbers.append(layer - 200)
        view.add_missing_layers()  # inside the step: after it, KLayout 0.29.4 clears the undo list
    finally:
        view.commit()
    return numbers


def movable_port(layout, cell, crossing):
    """(port number, Shape) of the port that Move Port Here can bring to crossing from another cut of the same metal, else
    None. Only a port that is a single shape in cell itself, with settings, and that a port of its kind can replace here."""
    number = crossing.group.port
    if number is None or crossing.port is not None:
        return None
    if len({c.port for c in crossing.group.cuts if c.port is not None}) > 1:
        return None                 # several ports on this metal: which one is not clear
    li = layout.find_layer(200 + number, 0)
    if li is None:
        return None
    count, it = 0, cell.begin_shapes_rec(li)
    while not it.at_end():
        count += 1
        it.next()
    shapes = [s for s in cell.shapes(li).each()]
    if count != 1 or len(shapes) != 1:
        return None
    settings = settings_of(shapes[0])
    if settings is None or shapes[0].property(DEVICE_KEY) is not None or not crossing.can_port(not settings.is_via):
        return None
    return number, shapes[0]


def move_port(view, cell, stackup, crossing):
    """Move the port of another cut of the same metal to crossing: same number, kind, Z0 and excitation, with the direction
    and layers of the new place. Returns its number, or None if it can't be moved (movable_port)."""
    found = movable_port(cell.layout(), cell, crossing)
    if found is None:
        return None
    number, shape = found
    old = settings_of(shape)
    view.transaction("Move port")
    try:
        shape.delete()
        _draw_port(cell, 200 + number, crossing, _settings(crossing, stackup, not old.is_via, old.z0, old.voltage))
    finally:
        view.commit()
    return number
