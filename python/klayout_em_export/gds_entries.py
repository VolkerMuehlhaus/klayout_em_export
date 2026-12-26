"""The entries of an export in its GDS, next to the port settings (ports.PROP_KEY): with them a program finds the
model in the GDS alone, without the .simcfg. Each one is a GDS property, a number and a short text:

  206  port shape         number:12                      port number in the model and in the .snp
  209  region box, 800/0  model:v=1;kind=em;purpose=0;walls=xmin,xmax;needs=walls
  210  region box, 800/0  stackup:SG13G2_FEM_200um.xml   the stackup's file name, without folder

The region box is the exported area. Entry 209 is the seal: only the export writes it, and it says that the ports in
this file are final and complete, numbered 1..N in the order of their layers. A port shape without a number is not in
the model. Without the seal (a design layout, an older export) the numbers don't count.
  v        version of these entries
  kind     em
  purpose  the GDS datatypes to read, e.g. 0 or 0,20
  walls    the sides with port walls (xmin, xmax, ymin, ymax), left out without any
  needs    what a program must know to build this model, separated by commas: walls. One that does not know a word
           says so instead of building another model. Everything else that it does not know, it ignores.
"""
import os

NUMBER_KEY = 206
MODEL_KEY = 209
STACKUP_KEY = 210
VERSION = 1
MAX_BYTES = 126         # some GDS tools cut a longer property value: such an entry is left out, never cut


def fits(text):
    return len(text.encode("utf-8")) <= MAX_BYTES


def number_entry(number):
    return [NUMBER_KEY, f"number:{number}"]


def model_entries(kind, purposes, walls, stackup_file):
    """(entries, notes) of the region box: [[key, text], ...], and texts about what could not be stored."""
    values = [("v", VERSION), ("kind", kind), ("purpose", ",".join(str(p) for p in purposes))]
    if walls:
        values += [("walls", ",".join(walls)), ("needs", "walls")]
    entries = [[MODEL_KEY, "model:" + ";".join(f"{key}={value}" for key, value in values)]]
    notes = []
    name = os.path.basename(stackup_file.replace("\\", "/"))
    text = f"stackup:{name}"
    if ";" in name or not fits(text):
        notes.append(f"the stackup's name is not in the GDS (too long, or with a semicolon): {name}")
    else:
        entries.append([STACKUP_KEY, text])
    return entries, notes
