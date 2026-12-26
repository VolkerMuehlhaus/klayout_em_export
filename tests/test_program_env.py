# Batch test (KLayout -z -nc -rx -r): the environment of the programs that KLayout starts (setupEM, setupSim, the Python
# of Create Circuit). A KLayout with its own libraries, as Door has it, sets its folder in LD_LIBRARY_PATH and others:
# these entries are taken out, those of the user stay.
import json
import os
import subprocess
import sys
import tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import pya
from klayout_em_export import circuit, gui
from klayout_em_export.gui import program_env

failed = []


def check(ok, text):
    print(("ok    " if ok else "FAIL  ") + text)
    if not ok:
        failed.append(text)


def linux(**env):
    return program_env(env, "/home/user/door/klayout", windows=False)


if os.name != "nt":         # realpath gives other paths on Windows
    door = "/home/user/door/klayout"
    env = linux(LD_LIBRARY_PATH=f"{door}/db_plugins:/opt/openEMS/lib:{door}:/opt/palace/lib:{door}/lay_plugins/",
                QT_PLUGIN_PATH=f"{door}/plugins", RUBYLIB=f"{door}/ruby:/home/user/ruby", TCL_LIBRARY=f"{door}/tcl8.6",
                TK_LIBRARY="/usr/share/tk", KLAYOUT_PYTHONHOME=door, PYTHONHOME="/x", PYTHONPATH="/y",
                PATH=f"{door}:/usr/bin", HOME="/home/user")
    check(env == {"LD_LIBRARY_PATH": "/opt/openEMS/lib:/opt/palace/lib", "RUBYLIB": "/home/user/ruby",
                  "TK_LIBRARY": "/usr/share/tk", "PATH": f"{door}:/usr/bin", "HOME": "/home/user"}, f"mixed: {env}")
    check(linux(LD_LIBRARY_PATH=f"{door}:{door}/lib") == {}, "only folders of KLayout: no variable, not an empty one")
    check(linux(LD_LIBRARY_PATH=f"{door}:") == {}, "an empty entry behind them goes too")
    same = {"LD_LIBRARY_PATH": "/home/user/door/klayout-home/lib:/home/user/door:", "TCL_LIBRARY": "/home/user/door"}
    check(linux(**same) == same, "a folder with a similar name and the parent folder stay, nothing else is changed")
    stock = {"LD_LIBRARY_PATH": "/usr/lib:/opt/openEMS/lib", "PATH": "/usr/bin:/bin"}
    check(program_env(stock, "/usr/bin", windows=False) == stock, "a KLayout in /usr/bin: nothing to take out")
    folder = tempfile.mkdtemp()
    os.mkdir(os.path.join(folder, "real"))
    os.symlink(os.path.join(folder, "real"), os.path.join(folder, "link"))
    check(program_env({"LD_LIBRARY_PATH": folder + "/link/lib"}, folder + "/real", windows=False) == {}, "through a link")
else:
    env = program_env({"PATH": "D:\\Door\\KLayout;C:\\Windows;d:/door/klayout/bin;D:\\Door\\KLayout2", "HOME": "x",
                       "QT_PLUGIN_PATH": "D:\\Door\\klayout\\plugins", "PYTHONHOME": "x"}, "D:/Door/KLayout")
    check(env == {"PATH": "C:\\Windows;D:\\Door\\KLayout2", "HOME": "x"}, f"Windows: {env}")

# a program that is really started, with the folder of the KLayout that runs this test
klayout = pya.Application.instance().inst_path()
name = "PATH" if os.name == "nt" else "LD_LIBRARY_PATH"
before = os.environ.get(name)
folder = tempfile.mkdtemp()
other = os.path.join(folder, "openEMS")
os.environ[name] = os.pathsep.join([klayout, other] + ([before] if before else []))
os.environ["QT_PLUGIN_PATH"] = os.path.join(klayout, "plugins")
check(program_env().get(name, "").split(os.pathsep)[0] == other and "QT_PLUGIN_PATH" not in program_env(),
      f"the KLayout of this test ({klayout}) is taken out")
started = []
real = subprocess.run, subprocess.Popen


class Process:
    def __init__(self, command, env=None, **more):
        started.append(env)
        self.returncode, self.stdout, self.stderr = 0, "", ""

    def poll(self):
        return None


subprocess.run = subprocess.Popen = Process
program = os.path.join(folder, "setupEM")
open(program, "w").close()
gui._load_settings = lambda: {"setupEM": program}
gui.open_simcfg(os.path.join(folder, "x_em.simcfg"), "setupEM")
circuit.run_wrapper(program, "x_portmap.json", "x.s2p", "x.cir", "ngspice", "rlgc", None)
subprocess.run, subprocess.Popen = real
check(len(started) == 2 and all(env == program_env() for env in started), "Open in and Create Circuit use it")

print("all ok" if not failed else f"FAILED: {'; '.join(failed)}")
sys.exit(1 if failed else 0)
