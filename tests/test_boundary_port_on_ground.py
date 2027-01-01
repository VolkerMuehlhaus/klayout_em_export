# Batch test (KLayout -z -nc -rx -r): a via port at a cut of the EM region is drawn only where the ground metal lies at
# the cut. The ground metal can be narrower than the cut metal (a supply plane over a ground strip): a port along the
# whole cut would end beside the ground metal, and a solver that needs metal at both ends of a port refuses it.
# An in-plane port (port wall) stays on the whole cut: it lies on the cut metal only. Metal3 is the ground.
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from testpaths import STACKUP

import pya
from klayout_em_export.boundary import create_ports, find_crossings
from klayout_em_export.connectivity import check_ground
from klayout_em_export.pipeline import NoUndo
from klayout_em_export.ports import collect_ports, settings_of
from klayout_em_export.stackup import Stackup

M3, TM2 = 30, 134
st = Stackup(STACKUP)
failed = 0


def check(text, ok, found=""):
    global failed
    failed += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {text}" + (f": {found}" if found != "" and not ok else ""))


def um(v):
    return round(v * 1000)


def ports_of(ground_strips, signal, port_wall=False):
    """The boundary ports [(box in um, settings)] of a TopMetal2 line that the left side of the region cuts, over Metal3
    ground strips [(y1, y2)] that are joined inside the region."""
    layout = pya.Layout()
    layout.dbu = 0.001
    cell = layout.create_cell("top")
    shapes = [(M3, 150, 0, 190, 200)] + [(M3, -20, y1, 160, y2) for y1, y2 in ground_strips] + [(TM2, -20, signal[0], 100, signal[1])]
    for layer, *box in shapes:
        cell.shapes(layout.layer(layer, 0)).insert(pya.Box(*[um(v) for v in box]))
    box = pya.Box(um(0), um(0), um(200), um(200))
    ground = check_ground(layout, cell, st, box, [(M3, pya.Point(um(170), um(100)))],
                          collect_ports(layout, cell, box, stackup=st))
    crossings = [c for c in find_crossings(layout, cell, st, box, ground) if not c.ground]
    numbers = create_ports(NoUndo(), cell, st, crossings, port_wall=port_wall)
    found = []
    for number in numbers:
        for shape in cell.shapes(layout.layer(200 + number, 0)).each():
            found.append((str(shape.bbox().to_dtype(0.001)), settings_of(shape).encode()))
    return found


found = ports_of([(90, 110)], (80, 124))
check("ground narrower than the line: the port is as long as the ground", len(found) == 1 and found[0][0] == "(0,90;0,110)", found)
check("it is a via port between the two metals", len(found) == 1 and "from=Metal3;to=TopMetal2" in found[0][1], found)

found = ports_of([(60, 140)], (80, 124))
check("ground wider than the line: the port is as long as the line", len(found) == 1 and found[0][0] == "(0,80;0,124)", found)

found = ports_of([(90, 124)], (80, 124))
check("ground to one end of the line", len(found) == 1 and found[0][0] == "(0,90;0,124)", found)

found = ports_of([(82, 90), (100, 120)], (80, 124))
check("two ground strips under the line: the port is on the longer one", len(found) == 1 and found[0][0] == "(0,100;0,120)", found)

found = ports_of([(90, 110)], (80, 124), port_wall=True)
check("in-plane port (port wall): on the whole cut of the line", len(found) == 1 and found[0][0] == "(0,80;0,124)", found)
check("it lies on the line", len(found) == 1 and "target=TopMetal2" in found[0][1], found)

print("FAIL" if failed else "all ok")
