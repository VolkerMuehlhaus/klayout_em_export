# Batch test (KLayout -z -nc -rx -r): the environment of the programs that KLayout starts (setupEM, setupSim, the Python
# of Create Circuit). A KLayout with its own libraries, as Door has it, sets its folder in LD_LIBRARY_PATH and others:
# these entries are taken out, those of the user stay. And their start folder: not the one KLayout runs in.
import json
import os
import subprocess
import sys
import tempfile
import time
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
                SSL_CERT_FILE=f"{door}/cert.pem",
                PATH=f"{door}:/usr/bin", HOME="/home/user")
    check(env == {"LD_LIBRARY_PATH": "/opt/openEMS/lib:/opt/palace/lib", "RUBYLIB": "/home/user/ruby",
                  "TK_LIBRARY": "/usr/share/tk", "PATH": f"{door}:/usr/bin", "HOME": "/home/user"}, f"mixed: {env}")
    check(linux(LD_LIBRARY_PATH=f"{door}:{door}/lib") == {}, "only folders of KLayout: no variable, not an empty one")
    check(linux(LD_LIBRARY_PATH=f"{door}:") == {}, "an empty entry behind them goes too")
    same = {"LD_LIBRARY_PATH": "/home/user/door/klayout-home/lib:/home/user/door:", "TCL_LIBRARY": "/home/user/door"}
    check(linux(**same) == same, "a folder with a similar name and the parent folder stay, nothing else is changed")
    stock = {"LD_LIBRARY_PATH": "/usr/lib:/opt/openEMS/lib", "PATH": "/usr/bin:/bin", "SSL_CERT_FILE": "/etc/ssl/cert.pem"}
    check(program_env(stock, "/usr/bin", windows=False) == stock, "a KLayout in /usr/bin: nothing to take out")
    folder = tempfile.mkdtemp()
    os.mkdir(os.path.join(folder, "real"))
    os.symlink(os.path.join(folder, "real"), os.path.join(folder, "link"))
    check(program_env({"LD_LIBRARY_PATH": folder + "/link/lib"}, folder + "/real", windows=False) == {}, "through a link")
else:
    env = program_env({"PATH": "D:\\Door\\KLayout;C:\\Windows;d:/door/klayout/bin;D:\\Door\\KLayout2", "HOME": "x",
                       "QT_PLUGIN_PATH": "D:\\Door\\klayout\\plugins", "PYTHONHOME": "x",
                       "SSL_CERT_FILE": "D:\\Door\\KLayout\\cert.pem"}, "D:/Door/KLayout")
    check(env == {"PATH": "C:\\Windows;D:\\Door\\KLayout2", "HOME": "x"}, f"Windows: {env}")
    own = {"SSL_CERT_FILE": "D:\\certificates\\cert.pem"}
    check(program_env(own, "D:/Door/KLayout") == own, "the user's own certificate file stays")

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
    def __init__(self, command, env=None, cwd=None, **more):
        started.append((command, env, cwd))
        self.returncode, self.stdout, self.stderr = 0, "", ""

    def poll(self):
        return None


subprocess.run = subprocess.Popen = Process
before = os.getcwd()
folder = os.path.join(os.path.realpath(folder), "my export")        # with a space, and the current folder here
os.makedirs(os.path.join(folder, "bin"))
os.chdir(folder)
program = os.path.join("bin", "setupEM.bat" if os.name == "nt" else "setupEM")
with open(program, "w") as f:           # writes its folder, and whether it finds the file it is started with
    f.write('@cd > "%~dp0started.txt"\n@if exist "%~2" echo found>> "%~dp0started.txt"\n' if os.name == "nt" else
            '#!/bin/sh\nout="$(dirname "$0")/started"\n(pwd; [ -f "$2" ] && echo found) > "$out.tmp"\nmv "$out.tmp" "$out.txt"\n')
os.chmod(program, 0o755)
gui._load_settings = lambda: {"setupEM": program}
gui.open_simcfg("x_em.simcfg", "setupEM")
circuit.run_wrapper(program, "x_portmap.json", os.path.join("palace_model", "x.s2p"), "x.cir", "ngspice", "fit", "pdk")
circuit.run_wrapper("python3", "x_portmap.json", "x.s2p", "", "ngspice", "fit", "")
subprocess.run, subprocess.Popen = real
check(len(started) == 3 and all(env == program_env() for _, env, _ in started), "Open in and Create Circuit use it")


def full(*names):
    return gui.native_path(os.path.join(folder, *names))


(opened, _, opened_in), (wrapper, _, wrapper_in), (by_name, _, _) = started
check(opened == [full(program), "-simcfg", full("x_em.simcfg")] and opened_in == full(),
      f"Open in: starts in the folder of the export, a relative path still fits: {opened} in {opened_in}")
check(wrapper == [full(program), circuit.WRAPPER, full("x_portmap.json"), full("palace_model", "x.s2p"), "-o", full("x.cir"),
                  "--simulator", "ngspice", "--em", "fit", "--pdk", full("pdk")]
      and wrapper_in == os.path.dirname(circuit.WRAPPER), f"Create Circuit: starts in tools: {wrapper} in {wrapper_in}")
check(by_name[0] == "python3" and by_name[5] == "" and "--pdk" not in by_name, "a name on the PATH and empty fields stay")

# the same for real, from another current folder
open("x_em.simcfg", "w").close()
gui._load_settings = lambda: {"setupEM": full(program)}
os.chdir(os.path.dirname(folder))
gui.open_simcfg(os.path.join("my export", "x_em.simcfg"), "setupEM")
written, lines = full("bin", "started.txt"), []
end = time.time() + 20
while time.time() < end and len(lines) < 2:
    time.sleep(0.1)
    if os.path.isfile(written):
        with open(written) as f:
            lines = f.read().split("\n")[:-1]
check(len(lines) == 2 and os.path.samefile(lines[0].strip(), folder) and lines[1].strip() == "found",
      f"a started program runs in the folder of the export and finds the file: {lines}")
os.chdir(before)

print("all ok" if not failed else f"FAILED: {'; '.join(failed)}")
sys.exit(1 if failed else 0)
