"""Stages 2 and 3 of the round trip (run_roundtrip.py): setupEM opens the plug-in's export and creates the model, and
gds2palace's model files are compared with the hand-written example's golden record. Runs in the Python with setupEM
and gds2palace (d:\\venv\\palace), Qt offscreen; prints one JSON result on the last line.

    python setupem_stage.py --simcfg rfcmim_em.simcfg --example .../rfcmim_boxwall.py --golden .../rfcmim_boxwall.json

Stage 2, setupEM as a user drives it:
- the user settings (frequencies, mesh, order, conductor model, margins, reference plane shift) are those of the
  hand-written example, read by setupEM's own import of its script, and saved into the export's .simcfg as Save Config
  would. The layout keys (GDS file, stackup, cell, purpose, boundary, ports) stay the export's.
- setupEM opens the .simcfg and Create Model runs (port wall check, script, model files). The only change from a
  click: the model script runs with no_gui=True (run_with_overrides.py, as setupEM does for unattended runs), else
  gds2palace shows the meshed model in a gmsh window and waits for it to be closed.
- Every dialog is recorded. Information dialogs are allowed (answered with OK); a question, warning, error or any
  other dialog fails the stage: it would stop a user's model creation. It is answered with its default to go on.

Stage 3, gds2palace: the model files (config.json, mesh groups, port_information.json, number of tetrahedra) against
gds2palace's tests/golden/rfcmim_boxwall.json, with gds2palace's own test helpers (tests/example_runner.py).
"""
import argparse
import json
import os
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QProcess  # noqa: E402
from PySide6.QtWidgets import (QApplication, QDialog, QFileDialog, QInputDialog, QMessageBox)  # noqa: E402

# keys the export owns (layout, ports, boundary) or that name this run's files: not taken from the example
LAYOUT_KEYS = {"GdsFile", "SubstrateFile", "cellname", "purpose", "boundary", "sim_path", "model_basename",
               "unit", "variable_overrides"}
MODEL_NAME = "rfcmim_boxwall"           # as the example, so that config.json names the same mesh and output


class DialogGuard:
    """Records every dialog; allows information dialogs, counts all others as blocking."""

    def __init__(self):
        self.allowed, self.blocking = [], []
        self._saved = []

    def _record(self, kind, title, text, allowed):
        entry = {"kind": kind, "title": str(title), "text": str(text)[:400]}
        (self.allowed if allowed else self.blocking).append(entry)

    def install(self):
        guard = self

        def static(kind, answer):
            def f(parent, title, text, *args, **kwargs):
                guard._record(kind, title, text, kind == "information")
                default = args[1] if len(args) > 1 else kwargs.get("defaultButton")
                return default if default not in (None, QMessageBox.NoButton) else answer
            return staticmethod(f)

        def box_exec(box, *args):
            info = box.icon() == QMessageBox.Information
            guard._record("information" if info else "message box", box.windowTitle(), box.text(), info)
            default = box.defaultButton()
            return int(box.standardButton(default)) if default is not None else int(QMessageBox.Ok)

        def dialog_exec(dialog, *args):
            guard._record("dialog", dialog.windowTitle(), type(dialog).__name__, False)
            return int(QDialog.Rejected)

        def file_dialog(*args, **kwargs):
            guard._record("file dialog", "", str(args[1:3]), False)
            return "", ""

        def input_dialog(*args, **kwargs):
            guard._record("input dialog", "", str(args[1:3]), False)
            return "", False

        patches = [(QMessageBox, "information", static("information", QMessageBox.Ok)),
                   (QMessageBox, "question", static("question", QMessageBox.Yes)),
                   (QMessageBox, "warning", static("warning", QMessageBox.Ok)),
                   (QMessageBox, "critical", static("critical", QMessageBox.Ok)),
                   (QMessageBox, "exec", box_exec), (QMessageBox, "exec_", box_exec),
                   (QDialog, "exec", dialog_exec), (QDialog, "exec_", dialog_exec)]
        patches += [(QFileDialog, name, staticmethod(file_dialog))
                    for name in ("getOpenFileName", "getSaveFileName", "getExistingDirectory", "getOpenFileNames")]
        patches += [(QInputDialog, name, staticmethod(input_dialog))
                    for name in ("getText", "getInt", "getDouble", "getItem")]
        for cls, name, value in patches:
            self._saved.append((cls, name, cls.__dict__.get(name)))
            setattr(cls, name, value)


def example_settings(module, example):
    """The example script's user settings, as setupEM's import of the script reads them."""
    window = module.MainWindow()
    try:
        window.load_configuration_from_file(example)
        values = dict(module.saved_values)
    finally:
        close(window)
    return {k: v for k, v in values.items() if k not in LAYOUT_KEYS and k != "simulation_ports"}


def close(window):
    window._script_dirty = False
    window._config_baseline = None
    window.close()


def wait_for(process, app, timeout):
    """Run the event loop until the QProcess has finished (its finished handler included)."""
    end = time.time() + timeout
    while time.time() < end:
        app.processEvents()
        if process.state() == QProcess.NotRunning:
            for _ in range(20):
                app.processEvents()
            return True
        time.sleep(0.05)
    return False


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--simcfg", required=True)
    parser.add_argument("--example", required=True)
    parser.add_argument("--golden", required=True)
    parser.add_argument("--timeout", type=float, default=900)
    args = parser.parse_args()
    result = {"stage2": {}, "stage3": {}}
    app = QApplication.instance() or QApplication([])
    guard = DialogGuard()
    guard.install()
    # the guard itself: a question and a warning box are blocking, an information box is not
    QMessageBox.question(None, "guard", "a question")
    QMessageBox.information(None, "guard", "information")
    box = QMessageBox(QMessageBox.Warning, "guard", "a warning box")
    box.exec()
    result["guard_works"] = ([d["kind"] for d in guard.blocking] == ["question", "message box"]
                             and [d["kind"] for d in guard.allowed] == ["information"])
    guard.allowed.clear(), guard.blocking.clear()

    module = __import__("setupEM.setupEM", fromlist=["MainWindow"])
    module.get_preference = lambda app_name, key, default=None: default     # the user's preferences stay out
    folder = os.path.dirname(os.path.abspath(args.simcfg))

    # the user's settings, saved into the export's .simcfg (Save Config)
    settings = example_settings(module, args.example)
    module.saved_values.clear()
    with open(args.simcfg, encoding="utf-8") as f:
        data = json.load(f)
    export_values = dict(data["saved_values"])
    data["saved_values"].update(settings)
    data["saved_values"].update(sim_path=folder.replace("\\", "/"), model_basename=MODEL_NAME)
    with open(args.simcfg, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4)
    guard.allowed.clear(), guard.blocking.clear()       # dialogs of the import above are not part of the test

    window = module.MainWindow()
    s2 = result["stage2"]
    try:
        window.load_configuration_from_file(args.simcfg)
        values = module.saved_values
        s2["layout_from_export"] = all(values.get(k) == export_values[k]
                                       for k in ("cellname", "boundary", "purpose"))
        s2["ports"] = [{k: p.get(k) for k in ("portnumber", "source_layernum", "target_layername", "direction")}
                       for p in data["ports"]]
        tab = window.create_model_tab
        original = tab.model_launch_args
        runner = os.path.join(os.path.dirname(module.__file__), "run_with_overrides.py")

        def launch_args(path):
            got = original(path)
            if os.path.basename(str(got[0])) != "run_with_overrides.py":
                got = [runner] + got
            return got + ["--set", "no_gui=True"]
        tab.model_launch_args = launch_args
        started = time.time()
        tab.create_mesh()
        s2["process_started"] = tab.process.state() != QProcess.NotRunning or tab.process.exitCode() == 0
        s2["finished"] = wait_for(tab.process, app, args.timeout)
        s2["seconds"] = round(time.time() - started, 1)
        s2["exit_code"] = tab.process.exitCode()
        log = tab.log_area.toPlainText()
        s2["log_tail"] = log[-1500:]
        script = os.path.join(folder, MODEL_NAME + ".py")
        s2["script_written"] = os.path.isfile(script)
        if s2["script_written"]:
            text = open(script, encoding="utf-8").read()
            s2["script_settings"] = {key: f"settings['{key}']" in text for key in
                                     ("boundary", "reference_plane_shift", "conductor_model", "refined_cellsize")}
    finally:
        close(window)
    s2["dialogs_allowed"] = guard.allowed
    s2["dialogs_blocking"] = guard.blocking

    # stage 3: the model files against gds2palace's golden record of the hand-written example
    s3 = result["stage3"]
    data_dir = os.path.join(folder, "palace_model", MODEL_NAME + "_data")
    s3["data_dir"] = data_dir
    s3["model_files"] = os.path.isfile(os.path.join(data_dir, "config.json"))
    if s3["model_files"]:
        sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(args.golden))))   # gds2palace's tests/
        import example_runner as er
        with open(args.golden, encoding="utf-8") as f:
            expected = json.load(f)
        record = er.model_record(data_dir, MODEL_NAME)
        s3["tetrahedra"] = record.get("tetrahedra")
        s3["tetrahedra_golden"] = expected.get("tetrahedra")
        s3["differences"] = er.record_differences(expected, json.loads(json.dumps(record)))
    print(json.dumps(result, default=str))
    app.quit()
    sys.stdout.flush()
    os._exit(0)             # no Qt teardown of the closed window's leftovers


if __name__ == "__main__":
    main()
