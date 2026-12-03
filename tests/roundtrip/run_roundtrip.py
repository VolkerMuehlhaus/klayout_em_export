"""Round trip: gds2palace's rfcmim example (more_examples/calibrated_boxwall_ports) through the KLayout plug-in and
setupEM, and the model files gds2palace writes compared with those of the hand-written example script.

    python tests/roundtrip/run_roundtrip.py

Run it with the Python that has setupEM and gds2palace (e.g. the palace venv): stages 2 and 3 run in that Python
(SETUPEM_PYTHON names another one). Needs KLayout (see tools/em_cli.py) and the gds2palace repo (GDS2PALACE, else
next to this repo; see tests/testpaths.py). Not part of run_all.py. About a minute. Output: OUT, else a new folder
under <temp>/klayout_em_export_tests/roundtrip. Exit code 0 if every check passed.

Stage 1, the plug-in (headless CLI, the same code as the panel): the example's GDS with its two ports removed; the
whole cell as EM region; the Metal1 plane marked as ground; ports proposed as port walls where the feed lines cross
the region's edge and created; numbered as in the example (renumber_port, Move Up in the panel); exported.
Checked: two in-plane ports, TopMetal1 at xmin and Metal5 at xmax, pointing in; port walls on xmin and xmax.

Stages 2 and 3 (setupem_stage.py): setupEM opens the export with the example's settings and creates the model, with
no dialog other than information; the model files equal gds2palace's golden record of the example
(tests/golden/rfcmim_boxwall.json there: config.json, mesh groups, port_information.json, tetrahedra within 25 %).
"""
import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from testpaths import GDS2PALACE, REPO, STACKUP  # noqa: E402
sys.path.insert(0, os.path.join(REPO, "tools"))
import em_cli  # noqa: E402

EXAMPLE_DIR = os.path.join(GDS2PALACE, "more_examples", "calibrated_boxwall_ports")
EXAMPLE_GDS = os.path.join(EXAMPLE_DIR, "rfcmim_boxwall.gds")
EXAMPLE_SCRIPT = os.path.join(EXAMPLE_DIR, "rfcmim_boxwall.py")
GOLDEN = os.path.join(GDS2PALACE, "tests", "golden", "rfcmim_boxwall.json")
GROUND_POINT = ["Metal1", -20.0, -5.0]          # on the Metal1 plane, away from the feed lines
EXPECTED_PORTS = [(1, 201, "TopMetal1", "X"), (2, 202, "Metal5", "-X")]     # as the example script has them

results = []


def check(stage, ok, text):
    results.append((stage, bool(ok), text))
    print(f"{'ok  ' if ok else 'FAIL'}  [{stage}] {text}", flush=True)
    return ok


def cli(**request):
    result = em_cli.run(dict(request, stackup=STACKUP))
    if not result.get("ok"):
        raise RuntimeError(f"{request['command']}: {result.get('error')}")
    return result


def stage1(out):
    a, b = os.path.join(out, "1_no_ports.gds"), os.path.join(out, "2_region.gds")
    c, d = os.path.join(out, "3_ports.gds"), os.path.join(out, "4_numbered.gds")
    cli(command="remove_port", gds=EXAMPLE_GDS, port=1, output=a)
    cli(command="remove_port", gds=a, port=2, output=a, overwrite=True)
    status = cli(command="status", gds=a)
    check(1, not status["ports"], "the example's ports removed")
    cli(command="set_region", gds=a, box=status["cell_bbox"], output=b)
    cli(command="mark_ground", gds=b, points=[GROUND_POINT], output=b, overwrite=True)
    made = cli(command="boundary_ports", gds=b, create=True, port_wall=True, output=c)
    check(1, len(made["created"]) == 2, f"two port wall ports proposed and created: {made['created']}")
    ports = {p["settings"]: p["port"] for p in cli(command="status", gds=c)["ports"]}
    left = next((n for s, n in ports.items() if "target=TopMetal1" in s), None)
    if left is not None and left != 1:
        cli(command="renumber_port", gds=c, port=left, to=1, output=d)     # Move Up in the panel
    else:
        d = c
    export = cli(command="export", gds=d, out=os.path.join(out, "rfcmim_em.gds"))
    check(1, export["port_walls"] == ["xmin", "xmax"], f"port walls: {export['port_walls']}")
    check(1, not export["checks"]["problems"], f"export checks: {export['checks']['problems'] or 'no problems'}")
    with open(export["simcfg"], encoding="utf-8") as f:
        simcfg = json.load(f)
    got = [(p["portnumber"], p["source_layernum"], p["target_layername"], p["direction"]) for p in simcfg["ports"]]
    check(1, got == EXPECTED_PORTS, f"ports in the .simcfg: {got}")
    check(1, simcfg["saved_values"].get("boundary", [])[:2] == ["PORTWALL", "PORTWALL"],
          f"boundary: {simcfg['saved_values'].get('boundary')}")
    return export["simcfg"]


def stages23(simcfg):
    python = os.environ.get("SETUPEM_PYTHON") or sys.executable
    started = time.time()
    proc = subprocess.run([python, os.path.join(HERE, "setupem_stage.py"), "--simcfg", simcfg,
                           "--example", EXAMPLE_SCRIPT, "--golden", GOLDEN],
                          capture_output=True, text=True, timeout=1800,
                          env=dict(os.environ, QT_QPA_PLATFORM="offscreen"))
    lines = [line for line in proc.stdout.splitlines() if line.startswith("{")]
    if proc.returncode or not lines:
        check(2, False, f"setupem_stage.py failed (exit {proc.returncode}):\n{proc.stdout[-1500:]}\n{proc.stderr[-1500:]}")
        return
    r = json.loads(lines[-1])
    s2, s3 = r["stage2"], r["stage3"]
    check(2, r.get("guard_works"), "the dialog guard records questions and warnings, allows information")
    check(2, s2.get("layout_from_export"), "setupEM keeps the export's cell, purpose and boundary")
    check(2, not s2["dialogs_blocking"],
          "no blocking dialog" if not s2["dialogs_blocking"] else f"blocking dialogs: {s2['dialogs_blocking']}")
    if s2["dialogs_allowed"]:
        print(f"      information dialogs: {[d['title'] + ': ' + d['text'][:80] for d in s2['dialogs_allowed']]}")
    check(2, s2.get("finished") and s2.get("exit_code") == 0,
          f"Create Model finished (exit code {s2.get('exit_code')}, {s2.get('seconds')} s)")
    if not (s2.get("finished") and s2.get("exit_code") == 0):
        print(s2.get("log_tail", ""))
    check(2, s2.get("script_written") and all((s2.get("script_settings") or {}).values()),
          f"model script written with its settings: {s2.get('script_settings')}")
    check(3, s3.get("model_files"), f"model files in {s3.get('data_dir')}")
    if s3.get("model_files"):
        differences = s3.get("differences", [])
        check(3, not differences, "model files equal the hand-written example's golden record "
              f"(tetrahedra {s3.get('tetrahedra')}, golden {s3.get('tetrahedra_golden')})" if not differences else
              f"{len(differences)} differences to the golden record: {differences[:10]}")
    print(f"      stages 2+3: {time.time() - started:.0f} s")


def main():
    missing = [p for p in (EXAMPLE_GDS, EXAMPLE_SCRIPT, GOLDEN, STACKUP) if not os.path.isfile(p)]
    if missing:
        print(f"SKIP: missing {missing} (GDS2PALACE: the gds2palace_ihp_sg13g2 repo)")
        return 0
    base = os.environ.get("OUT") or os.path.join(tempfile.gettempdir(), "klayout_em_export_tests", "roundtrip")
    os.makedirs(base, exist_ok=True)
    out = tempfile.mkdtemp(prefix=time.strftime("%Y%m%d_%H%M%S_"), dir=base)   # a fresh folder: no earlier model
    print(f"output: {out}")
    try:
        simcfg = stage1(out)
    except RuntimeError as e:
        check(1, False, str(e))
        simcfg = None
    if simcfg and all(ok for _, ok, _ in results):
        stages23(simcfg)
    failed = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(failed)} ok, {len(failed)} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
