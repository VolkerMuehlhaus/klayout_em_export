# Batch test (KLayout -z -nc -rx -r, imports gui.py, so it needs pya): the programs that open an export.
# The command line per program, the choice remembered for EM and for thermal exports, and which stale model scripts are still reported when the
# export opens EMStudio (which updates <name>.py next to the .simcfg on import), and native_path for the output path
# shown in the export dialog. Reads and writes no settings file.
import os
import sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
from klayout_em_export.gui import (ALL_TOOLS, EMSTUDIO, THERMAL_TOOLS, TOOLS, _open_row, launch_command, native_path,
                                   open_with, quick_exit_text, updated_on_open, writable_output)

failed = []


def check(ok, text):
    print(("ok    " if ok else "FAIL  ") + text)
    if not ok:
        failed.append(text)


check(ALL_TOOLS == ("setupEM", "setupSim", "EMStudio"), f"programs {ALL_TOOLS}")
# EMStudio is hidden until it has the .simcfg import (EMSTUDIO = False)
check(TOOLS == (ALL_TOOLS if EMSTUDIO else ("setupEM", "setupSim")), f"offered: {TOOLS} (EMSTUDIO = {EMSTUDIO})")
check(THERMAL_TOOLS == ("setupThermal", "setupSim"), f"offered for a thermal export: {THERMAL_TOOLS}")
for program, name in (("setupEM", "x_em.simcfg"), ("setupSim", "x_em.simcfg"), ("setupThermal", "x_thermal.tsimcfg"),
                      ("setupSim", "x_thermal.tsimcfg")):
    check(launch_command(program, "/venv/bin/" + program, "/w/" + name) == ["/venv/bin/" + program, "-simcfg", "/w/" + name],
          f"{program} gets -simcfg {name}")
check(launch_command("EMStudio", "/opt/EMStudio/EMStudio", "/w/x_em.simcfg") == ["/opt/EMStudio/EMStudio",
                                                                                "/w/x_em.simcfg"],
      "EMStudio gets the file itself")

check(open_with({}) == "setupEM", "default: setupEM (as before EMStudio support)")
check(open_with({"open_with": "EMStudio"}) == ("EMStudio" if EMSTUDIO else "setupEM"),
      "remembered choice EMStudio: EMStudio, or setupEM while EMStudio is hidden")
check(open_with({"open_with": "something else"}) == "setupEM", "unknown value: setupEM")
check(open_with({}, thermal=True) == "setupThermal", "thermal export, default: setupThermal")
for em, thermal in (("setupSim", "setupThermal"), ("setupEM", "setupSim"), ("setupSim", "setupSim")):
    chosen = {"open_with": em, "open_with_thermal": thermal}
    check((open_with(chosen), open_with(chosen, thermal=True)) == (em, thermal), f"remembered: EM {em}, thermal {thermal}")
check(open_with({"open_with": "setupSim"}, thermal=True) == "setupThermal", "the EM choice says nothing about thermal")
check(open_with({"open_with_thermal": "setupEM"}, thermal=True) == "setupThermal", "setupEM opens no thermal export")
for tools in (TOOLS, THERMAL_TOOLS):
    box, programs = _open_row(tools, False, "setupSim")
    check([programs.itemText(i) for i in range(programs.count)] == list(tools) and
          tools[programs.currentIndex] == "setupSim" and not box.isChecked(), f"the dialog offers {tools}, the last one chosen")

folder = os.path.join(os.sep, "w")
simcfg = os.path.join(folder, "x_em.simcfg")
own_model = (os.path.join(folder, "x_em.py"), ["port 2: direction Z -> -Z"])
other = (os.path.join(folder, "older_model.py"), ["port 3 is gone"])
stale = [own_model, other]
check(updated_on_open(stale, simcfg, "EMStudio") == [other],
      "opened in EMStudio: <name>.py is updated on import, only the other script is reported")
check(updated_on_open(stale, simcfg, "setupEM") == stale, "opened in setupEM: both reported")
check(updated_on_open(stale, simcfg, None) == stale, "not opened: both reported")

# KLayout's Python joins with "/" also on Windows: D:\\...\\guide/cascode_em.gds
check(native_path("D:\\work\\guide/cascode_em.gds") == "D:\\work\\guide\\cascode_em.gds", "mixed Windows path")
check(native_path("D:/work/guide/cascode_em.gds") == "D:\\work\\guide\\cascode_em.gds", "Windows path with /")
check(native_path("\\\\server\\share/x_em.gds") == "\\\\server\\share\\x_em.gds", "UNC path")
check(native_path("/home/user/guide/cascode_em.gds") == "/home/user/guide/cascode_em.gds", "Linux path unchanged")
check(native_path("/home/user/odd\\name/x_em.gds") == "/home/user/odd\\name/x_em.gds",
      "Linux path with a backslash in a name unchanged")
check(native_path("") == "", "empty")

# a layout saved on another machine remembers that machine's output path: proposed only if it can be written here
here = native_path(os.path.join(os.path.abspath(os.path.dirname(__file__)), "x_em.gds"))
check(writable_output(here), "output in an existing folder")
check(not writable_output("x_em.gds") and not writable_output(""), "relative or empty output")
check(not writable_output(native_path(os.path.join(os.path.abspath(os.sep), "no_such_folder_em", "x_em.gds"))),
      "output in a folder that does not exist")
if os.name != "nt":
    check(not writable_output(native_path("D:\\work\\x_em.gds")),
          "Windows path on Linux (a relative file name with backslashes)")

# a program that ends at once with an error code is reported; one still running, or ended without error, is not
check(quick_exit_text("EMStudio", 1) == "EMStudio ended at once (exit code 1): this EMStudio cannot open the export",
      f"ended at once: {quick_exit_text('EMStudio', 1)}")
check(quick_exit_text("EMStudio", None) is None and quick_exit_text("setupEM", 0) is None,
      "still running, or ended without error: no message")

print("all ok" if not failed else f"FAILED: {'; '.join(failed)}")
sys.exit(1 if failed else 0)
