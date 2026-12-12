# Batch test (KLayout -z -nc -rx -r): an assembly, two dies on an interposer. The bumps are two
# vias that stand on each other (copper pillar and solder cap, derived layers: the bump layer inside the die's
# underfill outline), and the layers of both dies are at the same heights. The ground net must go through the bumps
# and through the vias of both dies, and the pads under the bumps are no dummy fill. No PDK needed.
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import pya
from klayout_em_export.connectivity import check_ground, wiring
from klayout_em_export.dummyfill import find_fill
from klayout_em_export.ports import PROP_KEY, collect_ports
from klayout_em_export.stackup import Stackup

OUT = os.environ.get("OUT", ".")
os.makedirs(OUT, exist_ok=True)
failed = []


def check(ok, text):
    print(("ok    " if ok else "FAIL  ") + text)
    if not ok:
        failed.append(text)


def stackup(cap=(9, 12)):
    """The interposer's metals end at z = 5, the pillars at 9, the solder caps at 12. The dies are face down."""
    layers = ['<Layer Name="TM2" Type="conductor" Material="Cu" Layer="134" Zmin="4" Zmax="5" />',
              '<Layer Name="TV2" Type="via" Material="Cu" Layer="133" Zmin="2" Zmax="4" />',
              '<Layer Name="TM1" Type="conductor" Material="Cu" Layer="126" Zmin="1" Zmax="2" />']
    derived = []
    for die in (1, 2):
        n = 1000 * die
        layers += [f'<Layer Name="d{die}_Pillar" Type="via" Material="Cu" Layer="{n + 500}" Zmin="5" Zmax="9" />',
                   f'<Layer Name="d{die}_Cap" Type="via" Material="Cu" Layer="{n + 501}" Zmin="{cap[0]}" Zmax="{cap[1]}" />',
                   f'<Layer Name="d{die}_TM2" Type="conductor" Material="Cu" Layer="{n + 134}" Zmin="12" Zmax="13" />',
                   f'<Layer Name="d{die}_TV2" Type="via" Material="Cu" Layer="{n + 133}" Zmin="13" Zmax="15" />',
                   f'<Layer Name="d{die}_TM1" Type="conductor" Material="Cu" Layer="{n + 126}" Zmin="15" Zmax="16" />']
        for number in (500, 501):
            derived.append(f'<DerivedLayer Name="d{die}_{number}" Layer="{n + number}" Operation="AND">'
                           f'<Operand Layer="{number}" /><Operand Layer="{899 + die}" /></DerivedLayer>')
    path = os.path.join(OUT, "bumps_stackup.xml")
    with open(path, "w") as f:
        f.write('<?xml version="1.0" encoding="UTF-8"?><Stackup schemaVersion="3.2"><Materials>'
                '<Material Name="Cu" Type="Conductor" Conductivity="5.8e7" />'
                '<Material Name="Ox" Type="Dielectric" Permittivity="4" /></Materials><ELayers LengthUnit="um">'
                '<Dielectrics><Dielectric Name="Ox" Material="Ox" Zmin="0" Zmax="20" /></Dielectrics>'
                f'<Layers>{"".join(layers)}</Layers><DerivedLayers>{"".join(derived)}</DerivedLayers>'
                '</ELayers></Stackup>')
    return Stackup(path)


def um(x0, y0, x1, y1):
    return pya.DBox(x0, y0, x1, y1).to_itype(0.001)


def assembly(caps=True):
    """Die 1 at x = 0..200, die 2 at x = 300..500. Each has a ground pad (y = 0) and a signal pad (y = 100) with a
    bump, and a ground plane on its TM1 that a via joins to the ground pad. The interposer's TM2 joins the ground
    pads of both dies."""
    ly = pya.Layout()
    ly.dbu = 0.001
    top = ly.create_cell("TOP")

    def draw(layer, *box):
        top.shapes(ly.layer(layer, 0)).insert(um(*box))

    for die, x in ((1, 0), (2, 300)):
        n = 1000 * die
        draw(899 + die, x, -50, x + 200, 150)
        for y in (0, 100):
            draw(134, x + 80, y, x + 120, y + 40)
            draw(n + 134, x + 80, y, x + 120, y + 40)
            draw(500, x + 85, y + 5, x + 115, y + 35)
            if caps:
                draw(501, x + 85, y + 5, x + 115, y + 35)
        draw(n + 133, x + 99, 19, x + 101, 21)
        draw(n + 126, x + 60, -20, x + 140, 150)
    draw(134, 100, 10, 400, 20)
    return ly, top


st = stackup()
name = st.names()
metals, connections = wiring(st)
found = {("+".join(name[v] for v in via) if isinstance(via, tuple) else name[via]): (name[below], name[above])
         for via, below, above in connections}
check(found == {"TV2": ("TM1", "TM2"), "d1_TV2": ("d1_TM2", "d1_TM1"), "d2_TV2": ("d2_TM2", "d2_TM1"),
                "d1_Pillar+d1_Cap": ("TM2", "d1_TM2"), "d2_Pillar+d2_Cap": ("TM2", "d2_TM2")},
      f"vias of both dies, and their bumps: {found}")

ly, top = assembly()
plane = [(1126, um(65, 120, 66, 121).center())]           # a mark on the ground plane of die 1
ground = check_ground(ly, top, st, seeds=plane)
net = {name[k]: r.count() for k, r in ground.net.items()}
check(net == {"d1_TM1": 1, "d1_TM2": 1, "TM2": 1, "d2_TM2": 1, "d2_TM1": 1}, f"ground through the bumps, to die 2: {net}")
check(ground.other_polygons == 4 and ground.other_nets == 2, f"two signal nets: {ground.other_nets}")

# via ports between the planes and the signal pads of both dies: the ground is found, and none is shorted
for number, die, x in ((1, 1, 100), (2, 2, 400)):
    prop = ly.properties_id([[PROP_KEY, f"port:dir=Z;from=d{die}_TM2;to=d{die}_TM1;z0=50;v=1"]])
    top.shapes(ly.layer(200 + number, 0)).insert(um(x - 20, 140, x + 20, 140), prop)
found = check_ground(ly, top, st, ports=collect_ports(ly, top))
check(found.via_ports == [1, 2] and found.ports == [1, 2] and not found.shorted,
      f"both via ports reach ground: {found.summary()}")

without = check_ground(*assembly(caps=False), st, seeds=plane)
check({name[k] for k in without.net} == {"d1_TM1", "d1_TM2"}, f"no solder cap, no connection: {without.summary()}")
gap = stackup(cap=(9.5, 12))
check(not gap.via_stacks(), "a gap between pillar and cap: no connection")

# many pads with bumps, and the same without: only the second are dummy fill
ly, top = assembly()
for i in range(30):
    top.shapes(ly.layer(134, 0)).insert(um(2 + 6 * i, -40, 5 + 6 * i, -37))
    top.shapes(ly.layer(500, 0)).insert(um(3 + 6 * i, -39, 4 + 6 * i, -38))
    top.shapes(ly.layer(134, 0)).insert(um(2 + 6 * i, 160, 5 + 6 * i, 163))
fill = find_fill(ly, top, st)
box = fill[(134, 0)].bbox() if (134, 0) in fill else None
check(box is not None and box.bottom == 160000 and fill[(134, 0)].count() == 30, f"pads with a bump are no fill: {box}")

print(f"{len(failed)} failed")
sys.exit(1 if failed else 0)
