"""Where the batch tests find their inputs and write their outputs, on Windows and Linux.

Layouts are in tests/data (see its README). Two large layouts are not in the repo: the tests that read them skip
without them.

Environment:
  KLAYOUT_EM_EXPORT_TESTDATA  optional: a folder with Palace_testcases/klayout_export/, for those two layouts.
  GDS2PALACE                  the gds2palace_ihp_sg13g2 repo (stackups, examples). Unset: next to this repo.
  IHP_PDK_ROOT                the folder that contains ihp-sg13g2 (and ihp-sg13cmos5l for test_cmos5l.py). Unset:
                              klayout_em_export_pdk next to this repo (made by tests/setup_pdk.sh). Not inside the
                              repo: KLayout searches a salt package's whole folder for technologies, so a PDK checkout
                              in a repo linked into salt replaces the user's own sg13g2 technology (without its
                              macros: no SG13_dev library, no SG13 menu).
  OUT                         output folder. Unset: <temp>/klayout_em_export_tests/<test name>.

A test imports it after putting its own folder on sys.path (KLayout's -r does not):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from testpaths import STACKUP, layout_file, out_dir
"""
import hashlib
import os
import tempfile

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.normpath(os.path.join(TESTS_DIR, ".."))
DATA_DIR = os.path.join(TESTS_DIR, "data")
OTHER_LAYOUTS = os.environ.get("KLAYOUT_EM_EXPORT_TESTDATA")
PDK_ROOT = os.environ.get("IHP_PDK_ROOT") or os.path.normpath(os.path.join(REPO, "..", "klayout_em_export_pdk"))
GDS2PALACE = os.environ.get("GDS2PALACE") or os.path.normpath(os.path.join(REPO, "..", "gds2palace_ihp_sg13g2"))
STACKUP = os.path.join(GDS2PALACE, "XML_stackup", "latest", "IHP", "SG13G2_FEM_200um.xml")
EXAMPLE_BCE = os.path.join(GDS2PALACE, "more_examples", "core_transistor_3port_bce")


def layout_file(name):
    """A file in tests/data, else in the other layouts' folder. Not found: the tests/data path, whose read then fails
    with a missing file, or which the test checks itself (run_all.py reports a missing input as SKIP)."""
    path = os.path.join(DATA_DIR, name)
    if OTHER_LAYOUTS and not os.path.isfile(path):
        other = os.path.join(OTHER_LAYOUTS, "Palace_testcases", "klayout_export", name)
        if os.path.isfile(other):
            return other
    return path


# the two large layouts, as in IHP-GmbH/TO_July2025 (see tests/data/README.md): sha256
LARGE_LAYOUTS = {
    "FMD_QNC_60_ghz_mpa_filled.gds": "d05446b7d4fa54d933ea007ad8eaf2c03b11dbecaf4298e39c31931739221d3f",
    "FMD_QNC_Stacked_180GHz_PA.gds": "09bae3264564a571be109079b98404c50b4a15db1ef8c59cd4915732ac5dcfce",
}


def large_layouts():
    """([(name, path)], note) of the large layouts that are there. One that was changed, for example saved after Fill
    Density Holes, is left out: the results would not be those of the original. note: for the last line of a test."""
    found, skipped = [], []
    for name, sha256 in LARGE_LAYOUTS.items():
        path = layout_file(name)
        if not os.path.exists(path):
            print("skipped: no", path)
            skipped.append("not found")
            continue
        with open(path, "rb") as f:
            original = hashlib.sha256(f.read()).hexdigest() == sha256
        if original:
            found.append((name, path))
        else:
            print(f"skipped: {path} is not the original layout (changed or already processed)")
            skipped.append("not the original")
    reasons = " / ".join(sorted(set(skipped)))
    return found, f", {len(skipped)} large layout{'s' if len(skipped) > 1 else ''} skipped: {reasons}" if skipped else ""


def out_dir(name):
    """The output folder: OUT, else a folder for this test under the system temp folder."""
    path = os.environ.get("OUT") or os.path.join(tempfile.gettempdir(), "klayout_em_export_tests", name)
    os.makedirs(path, exist_ok=True)
    return path
