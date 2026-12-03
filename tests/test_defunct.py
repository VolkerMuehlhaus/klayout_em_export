# Batch test (KLayout -z -nc -rx -r): PDK devices in a layout read while the PDK's SG13_dev library is not loaded.
# KLayout keeps such pcells as cold proxies (<defunct>SG13_dev.npn13G2): their geometry and stored parameters, no
# pcell declaration. The plug-in reads them as saved and says that the library is missing (EM Devices step, Thermal
# Sources step, CLI). Then the PDK is loaded, KLayout binds the proxies to the library, and the same devices, sizes
# and heat areas must come out, now without the note. Cascode 1_St_Core_v1_forEM.gds: two npn13G2 pcells, three
# static resistor cells (rhigh/rsil_CDNS_..., never library cells). The settings file is not touched.
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from testpaths import STACKUP, TESTS_DIR, layout_file

import pya
sys.path.insert(0, TESTS_DIR)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))   # not via salt here
from pdk_env import load_pdk
from klayout_em_export import gui, tech
from klayout_em_export.devices import find_devices
from klayout_em_export.gui import META_STACKUP
from klayout_em_export.panel import EMPanel
from klayout_em_export.stackup import Stackup
from klayout_em_export.thermal import heat_sources

failed = []


def check(ok, text):
    print("ok   " if ok else "FAIL ", text)
    if not ok:
        failed.append(text)


def ascii(text):   # the Windows console of KLayout's Python cannot print the check marks and arrows
    for symbol, word in (("✓", "OK"), ("⚠", "WARN"), ("✗", "ERR"), ("→", "->"), ("µ", "u")):
        text = text.replace(symbol, word)
    return text


def mark(step):
    return ascii(step.mark.text.split(">")[1][0])


settings = {}
gui._load_settings = lambda: dict(settings)
gui._save_settings = lambda s: settings.update(s)
gui.backup_original = lambda layout: None

check(pya.Library.library_by_name("SG13_dev") is None, "no SG13_dev library before load_pdk")
view = pya.LayoutView(True)
idx = view.load_layout(layout_file("1_St_Core_v1_forEM.gds"), "sg13g2", True)   # the test PDK registers SG13_dev for sg13g2
cv = view.cellview(idx)
ly = cv.layout()
cell = next(c for c in ly.top_cells() if c.name.startswith("Cascode"))
cv.cell = cell
ly.add_meta_info(pya.LayoutMetaInfo(META_STACKUP, STACKUP, "", True))
EMPanel._view = lambda self: (view, view.active_cellview())
stackup = Stackup(STACKUP)
defunct = sorted(c.qname() for c in ly.each_cell() if c.qname().startswith("<defunct>"))
print("  cold proxies:", defunct)
check(any(q.startswith("<defunct>SG13_dev.npn13G2") for q in defunct), "the npn13G2 pcells are cold proxies")

technology, reason = tech.for_layout(ly)
check(technology.NAME == "ihp_sg13", f"technology from the cold proxies: {technology.NAME} ({reason})")


def summary(devices):
    return sorted((d.pcell, d.id, d.missing_library, tuple(sorted((k, str(v)) for k, v in d.params.items())))
                  for d in devices)


def heat(sources):
    return sorted((s.device.id, s.how, round(s.area.area() * ly.dbu ** 2, 6)) for s in sources)


# ---- without the library ----
devices, unknown = find_devices(ly, cell, stackup, technology)
before = summary(devices)
for row in before:
    print("  ", row[0], row[2], dict(row[3]))
check(sorted(d.pcell for d in devices) == ["npn13G2", "npn13G2", "rhigh", "rhigh", "rsil"] and not unknown,
      f"all five devices found, none unknown: {sorted(d.pcell for d in devices)}, unknown {unknown}")
npns = [d for d in devices if d.pcell == "npn13G2"]
check(all(d.missing_library == "SG13_dev" for d in npns) and
      not any(d.missing_library for d in devices if d.pcell != "npn13G2"),
      "the npn13G2 note their missing library SG13_dev, the static resistor cells do not")
check(all(str(d.params.get("Nx")) == "8" and d.params.get("we") and d.params.get("le") and d.params.get("model")
          for d in npns), "the npn13G2 keep their stored pcell parameters (Nx, we, le, model)")
check(all(not d.problems for d in npns) and all(len(d.terminals) >= 3 for d in npns),
      "the npn13G2 have their named pins (B, C, E), no problems")
sources_before = heat(heat_sources(ly, cell, stackup, technology))
print("  heat:", sources_before)
check(len(sources_before) == 5, "five heat sources")

panel = EMPanel()
panel.mode_bar.setCurrentIndex(0)
panel.refresh()
devices_text = ascii(panel.devices_step.summary.text)
print("  Devices :", mark(panel.devices_step), devices_text)
check(mark(panel.devices_step) == "WARN" and "2 read without the PDK library (SG13_dev not loaded)" in devices_text,
      "EM Devices step: warns that 2 devices were read without the PDK library")
check("PDK library SG13_dev not loaded: 2 x npn13G2" in panel.devices_detail.text, "EM Devices detail: what and why")
panel.mode_bar.setCurrentIndex(1)
sources_text = ascii(panel.sources_step.summary.text)
print("  Sources :", mark(panel.sources_step), sources_text)
check(mark(panel.sources_step) == "WARN" and sources_text.startswith("5 heat source(s)") and
      "2 read without the PDK library (SG13_dev not loaded)" in sources_text,
      "Thermal Sources step: five sources, warns about the missing library")

# ---- the library loaded: KLayout binds the cold proxies ----
try:
    load_pdk()
except FileNotFoundError as e:
    print(f"SKIP the comparison with the PDK library: {e}")
else:
    check(not any(c.qname().startswith("<defunct>") for c in ly.each_cell()), "no cold proxies after load_pdk")
    devices = find_devices(ly, cell, stackup, technology)[0]
    after = summary(devices)
    check(not any(d.missing_library for d in devices), "no missing library noted")
    check([(p, i, k) for p, i, _, k in before] == [(p, i, k) for p, i, _, k in after],
          "the same devices with the same parameters as from the cold proxies")
    sources_after = heat(heat_sources(ly, cell, stackup, technology))
    print("  heat:", sources_after)
    check([(i, a) for i, _, a in sources_before] == [(i, a) for i, _, a in sources_after],
          "the same heat areas as from the cold proxies")
    panel.refresh()
    check("PDK library" not in panel.sources_step.summary.text, "Thermal Sources step: no library note")
    panel.mode_bar.setCurrentIndex(0)
    check("PDK library" not in panel.devices_step.summary.text and "PDK library" not in panel.devices_detail.text,
          "EM Devices step: no library note")

print("all passed" if not failed else f"{len(failed)} FAILED")
