# Notes for AI agents

For an AI assistant that helps a designer use klayout_em_export: to set up an EM or thermal model from a layout,
and to take it on to the solver and back to the circuit. It names the tools that work with the plug-in and the
files that go between them. For agents that develop the plug-in itself: see [AGENTS.md](../AGENTS.md).

## What the plug-in is for

klayout_em_export turns a part of a KLayout layout into an EM model. It does four things that the other tools
don't:

- Ports where the designer draws: via ports on a metal edge, in-plane ports across a gap, ports where the region
  cuts a line, port walls.
- PDK transistors and resistors replaced by ports at their pins, so that the circuit simulator keeps the device
  models and the EM model covers the metal around them (Palace only).
- The way back: Create Circuit puts the PDK devices back around the EM result, as a netlist for ngspice, VACASK or
  Xyce.
- Checks before the run: ground, ports that short, devices whose terminals float.

Choose the plug-in when the layout comes from KLayout and has devices, or when a region is to be cut out of a larger
layout. For a passive structure in its own GDS file (an inductor, a line, a balun) with ports already drawn or easy
to place, the [gds2palace MCP server](https://github.com/VolkerMuehlhaus/gds2palace_mcp) alone is enough: its
`propose_ports` and `add_ports` place ports without KLayout.

## The tools around it

| Step | Tool | What goes in, what comes out |
| --- | --- | --- |
| Ports, region, devices, export | klayout_em_export: the EM panel in KLayout, or `tools/em_cli.py` (headless) | layout `.gds` → EM layout `<name>.gds`, `<name>.simcfg`, `<name>_portmap.json` |
| Model and Palace run, set up by the designer | setupEM (GUI) | `.simcfg` → model script, Palace run, `.sNp` |
| Model and Palace run, set up by the agent | setupEM's script writer (`setupEM.script_writer`, no window), then the [gds2palace MCP server](https://github.com/VolkerMuehlhaus/gds2palace_mcp) | `.simcfg` → model script; MCP: check, mesh, Palace run, `.sNp` |
| openEMS model | gds2openEMS model script, written by hand | EM layout + `.simcfg` ports → `.sNp` |
| Back to the circuit, with devices | Create Circuit (EM menu), or `tools/spice_wrapper.py` with [snp2le](https://github.com/iic-jku/snp2le) | port map + `<model>_dc.sNp` → `.cir`, xschem symbol and testbench |
| Equivalent circuit of a passive | gds2palace MCP `fit_equivalent_circuit` | `.sNp` → `.cir` |
| Thermal model | setupThermal (GUI), or setupEM's script writer, with Elmer | `<name>.tsimcfg` + `<name>_thermalmap.json` + powers → device temperatures |

An overview of all tools: [Which tool for what](https://github.com/VolkerMuehlhaus/gds2palace_ihp_sg13g2/blob/main/doc/toolchain_overview.md).

## Ask the designer first

These are design decisions. Ask, don't guess:

- The cell, and the region to simulate. A region that cuts lines needs ports where it cuts them.
- Where the ports are, and what each one is referenced to (a via port goes from the signal metal down to its
  ground metal).
- Whether transistors and resistors are replaced by ports. This is for Palace only, and it is needed for Create
  Circuit.
- The solver: Palace or openEMS. Each has its own stackup files (gds2palace stackups for Palace, gds2openEMS
  stackups for openEMS). The wrong one gives meshing errors or wrong results.
- The stackup file. The gds2palace MCP's `list_stackups` gives the paths of the stackups installed with gds2palace.
- For the model later: the frequency range, and accuracy against run time.

## Two ways to work

**The designer works in KLayout, you advise.** Explain the EM panel's steps from the
[user's guide](userguide/klayout_em_export_userguide.md), and take over at the exported files.

**You drive the plug-in headless.** `tools/em_cli.py` runs every panel step without a window. It needs only a
Python (no packages) and KLayout. A layout written this way opens in KLayout with the ports, region, ground marks
and stackup in place, as if the designer had done the steps by hand. The designer can check it there.

### Setup

- `em_cli.py` is in the plug-in's folder: `~/.klayout/salt/klayout_em_export/tools/em_cli.py` on Linux,
  `%USERPROFILE%\KLayout\salt\klayout_em_export\tools\em_cli.py` on Windows.
- KLayout: the `KLAYOUT` environment variable, else `klayout` or `klayout_app` on the `PATH`.
- The IHP PDK: pass `pdk=<IHP-Open-PDK>/ihp-sg13g2`, or set `KLAYOUT_EM_EXPORT_PDK`. Without it, PDK devices are
  read as saved in the layout and each says `missing_library`. Ask the designer where the PDK is.

### Calls

```bash
python em_cli.py <command> key=value key=value ...
```

- The result is JSON on stdout, `{"ok": true, ...}` or `{"ok": false, "error": "..."}`. Read the error: it says what
  is missing.
- Coordinates and boxes are in µm.
- Give `cell` when the file has several top cells (the error lists them).
- Give `stackup` as long as the layout has none: every command that writes a layout stores the stackup in it, and
  later calls on that layout read it from there. Giving it again does no harm (the sequence below does).
- Commands that change the layout write to `output`. Write a new file, not the designer's layout: the input is
  replaced only with `overwrite=true`. Chain the steps through your own files.

All commands and their arguments: [Headless use](REFERENCE.md#headless-use-scripts-ai-agents).

### A typical sequence

```bash
A="cell=Core stackup=SG13G2_FEM_300um.xml pdk=$IHP_PDK/ihp-sg13g2"
python em_cli.py status gds=chip.gds $A
python em_cli.py set_region gds=chip.gds $A box=[0,0,120,80] output=em_1.gds
python em_cli.py boundary_ports gds=em_1.gds $A                       # list the cut lines (same_metal: one port for these)
python em_cli.py boundary_ports gds=em_1.gds $A create=true output=em_2.gds
python em_cli.py add_via_port gds=em_2.gds $A x=12.5 y=-40 output=em_3.gds
python em_cli.py devices action=replace gds=em_3.gds $A output=em_4.gds
python em_cli.py status gds=em_4.gds $A                               # check before the export
python em_cli.py export gds=em_4.gds $A out=core_em.gds
```

- `status` first: it gives the cell's extent (`cell_bbox`), the stackup's metals, the drawn metals the stackup lacks
  (`metals_not_in_stackup`), the ground, the ports with their problems and the devices.
- Show the designer the proposed ports from `boundary_ports` before you create them.
- `add_via_port` takes the metal edge nearest to `x`, `y`. `metal` limits the search to one metal; `to` sets the
  other end. Check the returned `metals_at_port` against what the designer asked for.
- Ground: the plug-in finds it from the via ports. If the summary in `status` shows the wrong net, mark it with
  `mark_ground` (`at` points, or `points` with a metal).
- Pin names: without a net label in the layout, Create Circuit calls a pin `port<N>`. Set the designer's names before the
  export with `add_label` (`text`, `x`, `y`, `metal`), and check the returned `ports`. Give `pdk` as for the other
  commands: it decides the label's datatype.
- Export next to the layout that you give the designer, from that file: KLayout then finds the export by its port map.
- `status` again before the export. Fix what `export_checks.problems` and the ports' `problems` say. A port without
  complete settings is exported as a shape but left out of the `.simcfg`.
- `devices` replaces only the devices that reach into the EM region (`whole=true`: the whole cell). Resistors are
  replaced too unless `resistors=false`.
- To show the designer the result: the gds2palace MCP's `preview_layout` draws the EM layout with its ports
  labelled.

Not in the headless interface: Remove Dummy Fill and Fill Density Holes and Merge Metal (EM menu > Clean Up
Layout). If the layout is a tape-out layout with fill, ask the designer to run them in KLayout before the ports are
placed. Such a layout, once saved, must not go to tape-out.

## The exported files

`export` writes three files next to `out`:

- `<name>.gds`: the region, only the stackup's layers, ports on layers 201 and up, replaced devices as ports to
  `REF_FOR_TRANSISTOR`.
- `<name>.simcfg`: the GDS file, stackup, cell, datatypes and ports, for setupEM
  ([format](https://github.com/VolkerMuehlhaus/gds2palace_ihp_sg13g2/blob/main/doc/file_formats/simcfg.md)).
- `<name>_portmap.json`: which exported port is which port in the layout, and which device terminal
  ([format](https://github.com/VolkerMuehlhaus/gds2palace_ihp_sg13g2/blob/main/doc/file_formats/portmap.md)).

The export numbers the ports 1..N without gaps. These are the numbers in the `.simcfg` and in the `.snp`, not
necessarily the designer's numbers in the layout: the port map has both. Use the port map when you tell the
designer which S-parameter is which port.

An export again updates the `.simcfg`: new ports of the layout are added, deleted ones removed, the other settings stay.
Ports that the designer changed in setupEM stay changed: `port_changes.kept` in the result lists them, tell the designer.
With `changed_ports=layout` they become those of the layout, only if the designer wants that. `port_changes.lost` lists what
could not be kept. Other `.simcfg` files in the folder that read the same layout get the new ports too, each with its own
changes: `variants` in the result lists them (`updated`). The ones under `left` have older ports: tell the designer.
Draw and change ports in the layout, not in the `.simcfg`.

## On to Palace

**The designer uses setupEM.** `setupEM -simcfg <name>.simcfg` opens the model. A split region (several pieces) always
goes this way: setupEM simulates the pieces and joins their results.

**You write the model script with the gds2palace MCP.** Read its guide first (resource `gds2palace://agents-guide`)
and follow its workflow. Don't map the `.simcfg` to a script by hand: setupEM's script writer does it, without Qt,
just like setupEM's Create Model does. The export doesn't hold everything a script needs, so add the rest to
`saved_values`:

```python
import json
from setupEM.script_writer import em_script_text, ports_from_struct

with open("core_em.simcfg") as f:
    simcfg = json.load(f)
values = {**simcfg["saved_values"],
          "fstart": 0, "fstop": 110, "fstep": 1,   # in GHz: the designer's frequency range
          "refined_cellsize": 1,                   # from suggest_mesh_size
          "margin": 50, "order": 2, "no_gui": True}
with open("core_model.py", "w") as f:
    f.write(em_script_text(values, ports_from_struct(simcfg["ports"]), elmer_mode=False))
```

- Frequencies are in GHz in `saved_values`; the script gets Hz.
- Other settings (`conductor_model`, ...) go into `values` under their gds2palace name.
- Then follow the MCP workflow: `check_model_script`, `check_repeated_patterns`, `generate_model`. `check_ports` takes
  the `.simcfg`'s port list as it is (`ports_list`), with the EM layout, the stackup and the cell.
- `elmer_mode=True` writes an Elmer FEM model script instead of a Palace one.
- `setupEM` 0.26.0 or newer must be installed in the Python that runs this (`pip install --upgrade setupEM`). With an
  older one the script stops with a `KeyError` for `preprocess_gds`, `variable_overrides` or `merge_polygon_size`.

For Create Circuit, start the sweep at 0 Hz (`settings['fstart'] = 0`): gds2palace then writes `<model>_dc.sNp`
with a 0 Hz point, which the circuit needs for its DC operating point.

When the ports change, export again and write the script again: a script with the old ports gives S-parameters
that don't match the new port map.

## On to openEMS

There is no setupEM and no MCP server for openEMS. Write a gds2openEMS model script from the EM layout and the
`.simcfg`'s ports, with an openEMS stackup. Don't replace devices for openEMS.

## Back to the circuit

With replaced devices, use the plug-in's wrapper, not a plain fit: it connects the PDK device models to the right
ports from the port map.

```bash
python tools/spice_wrapper.py core_em_portmap.json core_em_dc.s14p -o core.cir --simulator ngspice --pdk <IHP-Open-PDK>/ihp-sg13g2
```

- `spice_wrapper.py` is in the same `tools` folder as `em_cli.py`. It needs snp2le in the Python that runs it
  (`pip install snp2le`). Simulators: `ngspice`, `vacask`, `xyce`, `spectre`
  (Spectre not tested).
- Give it the `_dc` result; `_dc_deembedded` only if the model has port walls. Without port walls, `_deembedded` means an
  inductance estimated from the port size, far too large for wide ports in models of gds2palace 0.18.0 and older. For a
  split region, the joined result.
- Read its output. `WARNING: UNSTABLE in the time domain` means: good for DC, AC and S-parameters, not for transient or
  harmonic balance. Tell the user. For harmonic balance, run it again with the `--order` that the warning names. If it
  names a limit for `--convex-max-states`, this order and limit give a passive fit, which is stable (snp2le 0.2.2 or newer).
  It can take 5 minutes or more and 10 GB of memory: ask the user first.
- `export_checks` of `status` and `export` names a replaced device that the region cuts. Don't simulate such an export:
  the circuit can't be made from it.
- `export_checks` (for a split region: `warnings`) also names PDK cells drawn in another size than their parameters say,
  for example a MIM capacitor. The EM model gets the drawn size: tell the user, and don't simulate before it is
  corrected ([FAQ](FAQ.md#your-layout-file)).
- It writes `core.cir` (the subcircuit with the devices) and `core_le.cir` (the EM model as an equivalent circuit),
  and for ngspice and Xyce an xschem symbol and a starter testbench. The fit takes about a minute. Details:
  [Circuit wrapper](REFERENCE.md#circuit-wrapper-ngspice-vacask-xyce-spectre).
- Without `-o`, the files go next to the port map. Don't put them into the Palace result folder: setupEM can delete it
  before a new run.

For a passive without devices, the gds2palace MCP's `fit_equivalent_circuit` gives a physical model (inductor pi,
MIM capacitor, line, ...) or a vector fit, and `passive_values` gives L, C, Q and the self-resonance.

## Thermal

```bash
python em_cli.py export_thermal gds=chip.gds $A out=core_th.gds lvsdb=core.lvsdb
```

It writes `core_th.gds`, `core_th.tsimcfg` and `core_th_thermalmap.json` (one heat source per transistor and
resistor; `resistors=false` leaves the resistors out). With `lvsdb`, an LVS database of KLayout's LVS against the
schematic, each heat source gets its schematic instance name. The thermal export is experimental: resistor
temperatures are not validated yet. Say so when you report them.

**The designer uses setupThermal.** `setupThermal -simcfg core_th.tsimcfg` opens the model; its Load powers... reads
the device powers from a file of the circuit simulation.

**You write the model script with setupEM's script writer**, as for EM. Two things are missing from the export:

- The powers: all heat sources have 0 W. Get them from a circuit simulation (one line per device: name and power in
  W). This command writes them into the `.tsimcfg` and reports devices without a power and names that match nothing:
  ```bash
  python -m gds2palace.util_thermal_map core_th_thermalmap.json powers.csv core_th.tsimcfg
  ```
- The heat sink: the `constanttemp` entry has the outline layer and 300 K, but no `target_layername`. Ask the
  designer which stackup layer it is (in the SG13G2 stackups the backside, `BACKSIDEGND`).

```python
import json
from setupEM.script_writer import thermal_script_text, thermal_objects_from_struct

with open("core_th.tsimcfg") as f:
    tsimcfg = json.load(f)
for row in tsimcfg["thermal"]:
    if row["type"] == "constanttemp":
        row["target_layername"] = "BACKSIDEGND"        # the designer's heat sink
values = {**tsimcfg["saved_values"],
          "refined_cellsize": 1, "margin": 50, "no_gui": True}   # the designer's mesh
with open("core_th_model.py", "w") as f:
    f.write(thermal_script_text(values, thermal_objects_from_struct(tsimcfg["thermal"])))
```

`python core_th_model.py` builds the Elmer model in `elmer_model/core_th_model_data`. Then run `ElmerSolver` in that
folder. The MCP's `generate_model` is for Palace models only.

## Don't

- Don't write over the designer's layout. Use `output` with a new file, and let the designer take it over.
- Don't change ports in the `.simcfg` or in an exported layout: the layout defines them.
- Don't use a gds2palace stackup for openEMS, or the other way round.
- Don't replace devices for an openEMS model.
- Don't report figures from this repository's studies as general accuracy of the tools.

## More

- [User's guide](userguide/klayout_em_export_userguide.md): the panel step by step, for explaining it to the designer.
- [Reference](REFERENCE.md): every rule; the headless interface; the circuit wrapper.
- [FAQ](FAQ.md): ground, ports, port walls, split regions, Create Circuit.
- [Examples](../examples/README.md): the cascode with its EM result (to try Create Circuit without a Palace run), and
  a split region.
- [File formats](https://github.com/VolkerMuehlhaus/gds2palace_ihp_sg13g2/blob/main/doc/file_formats/README.md) of
  `.simcfg`, `.tsimcfg`, port map and thermal map.
