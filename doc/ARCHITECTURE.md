# klayout_em_export architecture

How the plug-in is built and why. For agents and developers changing it. The user-facing description is the
[user's guide](userguide/klayout_em_export_userguide.md) and the [reference](REFERENCE.md); the working rules are in
[AGENTS.md](../AGENTS.md).

## 1. What it is

A KLayout plug-in made for the IHP SG13G2 PDK (SG13CMOS5L too; other processes through a technology module, see
[Technologies](#technologies)). It prepares part of a layout for an EM simulation with gds2palace and
AWS Palace, and afterwards puts the PDK devices back around the EM result for a circuit simulator.

```text
KLayout layout
   |  EM panel / EM menu / EM Port tool          (this plug-in, inside KLayout)
   v
<name>.gds + <name>.simcfg + <name>_portmap.json
   |  setupEM -> gds2palace -> Palace (other repos)
   v
<model>_dc.sNp
   |  Create Circuit -> tools/spice_wrapper.py   (this plug-in, outside KLayout: needs snp2le)
   v
<model>_<simulator>.cir / .inc / .scs: EM model + PDK devices, for ngspice and Xyce / VACASK / Spectre
```

The plug-in never runs gds2palace or Palace itself. Its contract with gds2palace is the exported GDS (layers and
port shapes) and setupEM's `.simcfg` format.

## 2. Runtime

- **KLayout package (salt grain).** `grain.xml` describes the package. KLayout adds `python/` to its module path
  and runs `pymacros/em_export_menu.lym` at startup (autorun). The macro calls `gui.install_menu()` only when there
  is a main window, so batch mode (`-z`) loads nothing.
- **Pure Python inside KLayout.** Everything under `python/klayout_em_export/` uses only `pya` and the standard
  library: no gdspy, numpy or shapely, because KLayout's own Python has none of them. Geometry is `pya.Region`,
  `pya.Box`, `pya.Edges`.
- **Outside KLayout.** `tools/spice_wrapper.py` needs snp2le (vector fitting), which does not live in KLayout's
  Python. Create Circuit runs it as a subprocess with a separate Python (`circuit.default_python`: the
  `snp2le_python` setting, else the Python next to setupEM). It also works from the command line on its own.
- **Tested with** KLayout 0.30.12 on Windows and Linux. The plug-in also runs in 0.29 (`api-version` in `grain.xml`), but the
  PDK cells of the IHP PDKs of November 2026 and later need 0.30 (`pin.py` of pycell4klayout-api).
- **Version:** in `grain.xml` (KLayout's package manager) and `__version__` in `python/klayout_em_export/__init__.py`,
  kept equal (`test_version.py`); the EM panel's title and the CLI's `status` show it. Raise both together.
- **PDK.** Device recognition uses the SG13G2 PDK library (`SG13_dev`) loaded in KLayout. Static device cells
  (exported from Cadence, `<device>_CDNS_<number>`, or saved without pcell context, `<device>$<number>`) are
  recognized by name; an npn's parameters come from its `Ae=Nx*Ny*we*le` label. A pcell read while the library was
  not loaded is a cold proxy (`<defunct>SG13_dev.npn13G2`): KLayout keeps its geometry and stored parameters
  (`pcell_parameters_by_name`), so `identify` reads it like a static cell with those parameters, and
  `Device.missing_library` names the library for the panel's warning and the CLI. Reason: a user whose KLayout
  started without the PDK saw the transistors silently missing from the thermal heat sources, while everything
  needed was in the layout. KLayout binds the proxies when the library is registered later
  (`tests/test_defunct.py` checks the same devices, parameters and heat areas both ways).

## 3. Module map

Core modules work on `pya.Layout` and `pya.Cell` without any GUI, so the batch tests can drive them. The GUI
modules only collect input and call the core.

| Module | Role |
| --- | --- |
| `stackup.py` | Reads a gds2palace stackup XML: the GDS layers the EM model reads (derived layers replaced by their source layers), metal names, z positions (`is_above`; applies `<Substrate Offset>`; `unresolved()` lists metals and vias whose height is a variable, which the panel warns about). A small parser of its own, because KLayout's Python cannot import gds2palace; `test_stackup_drift.py` guards it against gds2palace's reader. |
| `locate.py` | Finds metals at a point or port shape: `edge_at` (via port), `gap_at` (in-plane port), `metals_at`, `next_port_layer`. |
| `ports.py` | Port settings as a shape property (`PortSettings`), collecting ports, checks, export numbering, via port directions, the `.simcfg` port list, the port map. |
| `connectivity.py` | Traces metal through vias: the ground net (`check_ground`), shorted via ports, the net of each port (`port_nets`). Vias are traced as blocks (`via_blocks`); vias that stand on each other, like the parts of a bump in an assembly of dies, as one connection where all of them overlap (`Stackup.via_stacks`, `via_regions`). |
| `dummyfill.py` | EM > Clean Up Layout > Remove Dummy Fill: floating, repeated shapes on the stackup's conductor and sheet layers (any datatype), never on via layers; deleted where they are, tile cell placements one by one, empty or unplaced cells deleted. |
| `density.py` | EM > Clean Up Layout > Fill Density Holes and Merge Metal: density holes (cheesing) filled with gds_prepare_for_EM's hole rule, then each metal layer of the cell merged, with the metal of plain subcells placed twice or more or holding filled holes (`plain_cells`). |
| `boundary.py` | Where conductors cross the EM region box: proposed via ports on the cut, or port wall ports; one per piece of metal (`CutGroup`: cuts that meet at a corner of the box or are joined near both; not "the same net", which would take a port from a line through the region and from an inductor); at a cut between two pieces always one port wall port per piece. Remove Region (`remove_region`: the boxes, and the ports made at their edges, `edge_ports`). |
| `regions.py` | Several EM region boxes: the pieces of a split region. Names p1, p2, ... as a property on each box (`PIECE_KEY`), numbering, the cuts (shared edges), Split. |
| `pieces.py` | The split region workflow without the GUI: each piece's ports (`piece_ports`), the cut checks, Export All (`export_pieces`: the whole region, every piece in `<name>_pieces/`, `full.simcfg`, the pieces section of the `.simcfg`, a geometry fingerprint per piece), Import Pieces. setupEM runs the pieces and joins their results. |
| `devices.py` | Finds PDK devices (through the technology) and replaces them by a REF patch and via ports; the device shapes the export removes. |
| `tech/` | The PDK specifics, one module per technology (see [Technologies](#technologies)): `ihp_sg13.py` (which cells are devices, their terminals, the device level for the ground check, panel texts; needs pya), `ihp_sg13_circuit.py` (device models, terminal order and model libraries for the circuit wrapper; plain Python, imported by `tools/spice_wrapper.py`), `generic.py` / `generic_circuit.py` (no device support). `tech.for_layout` chooses the technology. |
| `selection.py` | The selected shapes, flattened, completed with connecting vias and touching port shapes. |
| `export.py` | Writes one flat cell with only the stackup's layers and the port layers, clipped and merged. |
| `simcfg.py` | Writes or updates setupEM's `.simcfg`, and the other settings files of the same exported layout (`update_variants`; for `.tsimcfg` files it is in `thermal.py`). |
| `port_changes.py` | The settings file holds the model: compares the port map, the `.simcfg` and the layout, so an export keeps what the designer changed in the `.simcfg`. See [The settings file holds the model](#incomplete-ports-and-re-export). |
| `thermal.py` | The thermal export for setupThermal / gds2palace's Elmer thermal mode: the devices stay as drawn, each gets one heat source (the technology's `heat_area`) on a marker layer of its own; writes the `.tsimcfg` and `_thermalmap.json`. See [Thermal export](#thermal-export). |
| `update.py` | Check for Updates: the latest GitHub release tag of the original repo against `__version__`, the CHANGES.md sections in between (at that tag), a development checkout (`.git` in the package folder: KLayout removes it on install) or a Salt Mine install. Standard library only (urllib, no pya); installs nothing. |
| `lvs.py` | The schematic instance names of the heat sources, from a KLayout LVS database (`.lvsdb`). |
| `modelcheck.py` | Reads the ports of model scripts, and finds scripts that read an exported GDS but have other ports. |
| `pipeline.py` | The workflow without the GUI, as data: `export_em` (the whole export), `export_checks` (what the export dialog reports), `layout_devices`, `region_ports`, the `NoUndo` view stand-in, the meta info keys. Reads no settings file: the caller passes stackup, ground marks and technology. Used by `gui.py`, the batch tests and `cli.py`. |
| `cli.py` | Headless JSON interface, run by KLayout in batch mode (`-zz`); one command per request (status, ports, region, ground, devices, export, export_thermal). Writes changed layouts to an explicit output file, never the settings file. |
| `tools/em_cli.py` | Plain-Python launcher for `cli.py`: finds KLayout, passes the request, prints the result. |
| `gui.py` | Menu, dialogs (export, port settings), persistence (layout meta info and settings file), setupEM / EMStudio launch (`open_simcfg`, `launch_command`). |
| `panel.py` | The docked EM panel: the workflow as a checklist. A tab bar switches the mode (remembered in the settings file): EM (Stackup, Region, Ground, Devices, Ports) or Thermal (Stackup, Region, Sources, Names, Boundary, with the heat source table). It refreshes after its own actions; a change by hand (Del, Undo) only changes the selection, so it keeps a fingerprint of the region boxes and port shapes (`_fingerprint`), refreshes when it changed after a selection change, and checks it before a table action (`_up_to_date`): the rows hold the crossings and port shapes of the last refresh. |
| `tool.py` | The EM Port tool (`pya.Plugin`): hover preview, click for a via port, Shift+click for an in-plane port. The EM Ground tool, the Split Region tool and the Draw Region tool (drag a rectangle: the EM region box). |
| `layernames.py` | An assembly's layer names: loads chiplet_xml_composer's `<name>.lyp` (told by a comment in the file) when `<name>.gds` is opened, in that tab only, never with several layouts in one tab. `stackup_file`: the `<name>.xml` saved with it. |
| `circuit.py` | Create Circuit dialog; runs `tools/spice_wrapper.py`. |
| `tools/spice_wrapper.py` | Port map + `.sNp` -> netlist with the PDK devices, per simulator. |
| `tools/fit_stability.py` | Whether the circuit with an snp2le fit grows on its own in the time domain (numpy). |
| `tools/make_icon.py` | Draws the EM Port tool icon. |

### Technologies

Everything that knows a PDK, apart from the stackup, is in `tech/`. The rest of the plug-in works with any
gds2palace stackup.

- **Choosing one** (`tech.for_layout`, `gui.layout_technology`): the `technology` entry of the settings file, if
  set; else the first technology whose devices are in the layout (`devices_in`: IHP: a cell of the `SG13_dev`
  library, also when the library is not loaded, or a static device cell `<device>_CDNS_<n>` / `<device>$<n>`); else the first whose
  KLayout technology name the layout has (`KLAYOUT_TECHNOLOGIES`); else `generic`. The Devices line's tooltip shows
  the technology and why. Devices decide before the KLayout technology name because a GDS is often opened without
  choosing a technology, and the stackup is not used because nothing in it names the process.
- **generic**: no devices; they stay in the EM model as drawn layout. Its ground check leaves out only the known
  technologies' device levels.
- **IHP SG13G2 and SG13CMOS5L share `ihp_sg13`**: the same library `SG13_dev`, the same pcells (no npn in
  SG13CMOS5L), the same layer numbers and model libraries. IHP-Open-PDK's `ihp-sg13cmos5l` (main, November 2026)
  registers its own `SG13_dev` for the KLayout technology `sg13cmos5l`, and its MOSFET, resistor and capacitor
  pcells are symlinks to SG13G2's code; its layer table is a subset of SG13G2's with the same numbers
  (`test_cmos5l.py` runs on it). They differ in the stackup only. A process with a library of its own (e.g. a future SG13Cu) is a technology of its own; it can
  import `ihp_sg13`'s terminal finders where its pcells draw the same pins.
- **Port map**: the export writes `technology`; `tools/spice_wrapper.py` loads `tech/<technology>_circuit.py`. A
  port map without it is from an older export and counts as `ihp_sg13`.

#### Adding a technology

1. `tech/<name>.py` with the interface of `ihp_sg13.py` / `generic.py`: `NAME`, `LABEL`, `KLAYOUT_TECHNOLOGIES`,
   `DEVICE_LEVEL` (stackup names of the diffusion and every other layer below the wiring that would join nets),
   `NO_DEVICES`, `devices_in(layout)`, `context`, `identify`, `is_device`, `is_resistor`, `terminals` (fill
   `device.terminals` as `{name: (GDS layer of the pin metal, [pin boxes])}`), `describe` (the panel's Value
   column: size or value), `resistor_note`, `wrong_size` (a PDK cell drawn in another size than its parameters say,
   or None); for the thermal export `HEAT_TARGET` (stackup layer of the heat
   sources, None: no heat sources), optionally `heat_targets(device)` (stackup layers for one device's heat
   source, best first; `HEAT_TARGET` when the stackup has none of them), `THERMAL_PURPOSES` (datatypes the thermal export always keeps, e.g. IHP's
   Activ.mask on 20), `heat_area` (a device's heat area and how it was found: `shapes`, `rule`,
   `bbox`), optionally `footprint_area(layout, device, heat)` and `FOOTPRINT_TARGET` (a device's footprint for
   coarse thermal models: a box and `shape` or `bbox`, or None for a device without one; without the function no
   device has a footprint), `lvs_classes` and `lvs_element` (matching LVS devices, see `lvs.py`). Every process fact (layers,
   pcell names, rules) stays in the technology module; `generic.py` shows the neutral versions.
2. `tech/<name>_circuit.py`, plain Python: `NAME`, `PDK_LABEL`, `PDK_HINT`, `PDK_BROWSE_TITLE`, `LIBRARIES`,
   `SPECTRE_NOTE`, `VACASK_HEADER`, `pcell_of`, `lib_path`, `instantiate` (the subcircuit or model per device with
   its terminal order), `required_terminals` (the terminals `instantiate` needs a port for; optional).
3. Add the name to `tech.TECHNOLOGIES`.
4. A gds2palace stackup for the process, with a `REF_FOR_TRANSISTOR` sheet (layer 300) if devices are to be
   replaced.
5. Tests: copy `test_devices.py` / `test_resistors.py` for its devices, and add its cases to
   `test_technology.py`.

## 4. What the plug-in stores in the layout

All of it survives a GDS round trip, so a saved layout keeps its EM setup.

| What | Where | Format |
| --- | --- | --- |
| Port shape | layers 201..299, datatype 0, without the stackup's own layers in that range (SUBGND 210 or 250, BACKSIDEGND 251) | via port: zero-width box along an edge; in-plane port: box across a gap. Port number = layer − 200. |
| Port settings | GDS property 200 on the port shape | `port:dir=-Z;from=Metal3;to=TopMetal2;z0=50;v=1` (via port) or `port:dir=X;target=Metal5;z0=50;v=1` (in-plane). Kept short: some GDS tools cut values after 126 characters. |
| Boundary port tag | GDS property 201 | `boundary`: made by Create Proposed Ports, found again when the box moves. |
| Set after an export | GDS property 206 on the port shape | `set:<16 digits>`: the port settings dialog stored settings for a port that was in the last export, see [The settings file holds the model](#incomplete-ports-and-re-export). Never in an export. |
| Device tag | GDS property 202 on the REF patch (`device:<id>`) and the ports (`device:<id>:<terminal>`) of a replaced device | The id is `<cell name>@<x>,<y>` (dbu), so it changes when the device moves: the old ports and patch are then orphaned, reported by `devices.orphaned_tags` in the Devices step and the export dialog. Undo Replace removes everything with this tag. |
| REF patch | layer 300 (REF_FOR_TRANSISTOR in the stackup) | one box per replaced device: its pins' bounding box + 0.2 µm. |
| EM region box | layer 800/0 | one box; Mark EM Region from Selection or the Draw Region tool replaces it. |
| Stackup, last output, ground marks | layout meta info `klayout_em_export.stackup`, `.output`, `.ground` (JSON `[[layer, x, y], ...]` in dbu) | persisted meta info. |

KLayout writes persisted meta info into a hidden `$$$CONTEXT_INFO$$$` cell of the GDS file (other tools may list it as
an empty top cell); the export's `_em.gds` has no meta info and no such cell. The user's guide (Reference) tells
designers how to remove the EM setup before passing a layout on.

GDS keeps only integer property keys, so all keys are integers. Persisted meta info does not mark the layout as
modified, so KLayout does not offer to save it. `gui.set_layout_value` therefore mirrors each value into
`~/.klayout_em_export.json`, keyed by the layout file, and `gui.layout_value` reads the layout first, then that
file. The same file keeps the global choices (last stackup, last port settings, setupEM program, Create Circuit
settings).

## 5. From layout to export

`pipeline.export_em` is the whole flow; the datatypes it keeps (`simcfg.em_export_purposes`) are those of the export's
previous `.simcfg` (setupEM's purpose setting) and of the user's own setup files for the layout (`own_setup_files`,
shared with the stackup lookup and the thermal export) together, else 0. `gui.export_region` adds the dialog
(region, output file, stackup), the
settings file and opening setupEM / EMStudio, and `cli.py` the request handling. The steps:

1. **Region** (`gui.region_source`): the selection, else the EM region box, else the whole cell. With a selection,
   the default is "selected shapes only": `selection.Selection.completed()` adds the vias that land on two selected
   metals, the port shapes touching selected metal, and the REF patch of each replaced device whose ports are in
   the selection, because they are easy to miss when selecting.
2. **Ports** (`ports.collect_ports` or `ports_of`) inside the region.
3. **Numbering** (`ports.export_numbering`): complete ports 1..N in layout order, then incomplete ones, on the
   available port layers in order.
4. **Device shapes** (`devices.device_shapes`): the shapes of replaced devices below their pins, removed from the
   export.
5. **Nets and directions** (`connectivity.check_ground`, `port_nets`, `ports.export_directions`): each port's net
   and signal layer; each via port gets `Z` or `-Z` so its signal metal is on the same end as for all others.
6. **Write the GDS** (`export.export_flat`): flat, only stackup layers and port layers, metal merged per layer and
   cut at the box, dropped layers reported. Port shapes are copied uncut and unmerged (zero-width lines would not
   survive merging) with their properties; only the settings in property 200 become those of the `.simcfg`
   (`ports.export_properties`): the direction of step 5, and the values that the designer changed there. The design
   layout keeps its own.
7. **Write `<name>.simcfg`** (`simcfg.write_simcfg`) with the complete ports only, and with what the designer changed in
   it ([The settings file holds the model](#incomplete-ports-and-re-export)), and **`<name>_portmap.json`** (`ports.port_map`).
8. Optionally open the `.simcfg` in setupEM or setupSim (`<program> -simcfg <file>`), as chosen in the export dialog
   (`gui.TOOLS`, `gui.THERMAL_TOOLS` for the thermal export). The choice is remembered as `open_with` and
   `open_with_thermal`; the panel's buttons follow it, and the EM menu has one entry per program. For setupSim,
   the settings file is the model and Create Model writes the script again.
   **EMStudio is hidden** (`gui.EMSTUDIO = False`, 2026-11-10): its `.simcfg` import (IHP-GmbH/EMStudio PR #53) is
   not merged. The launch code stays: with `EMSTUDIO = True`
   the EM export dialog and the EM menu offer it too (`EMStudio <file>`); a remembered EMStudio gives setupEM while it
   is hidden. That import makes a Palace or OpenEMS model (it asks which), or, when
   `<name>.py` exists next to it, updates only that model's ports, layout file, stackup, cell and purpose. It knows
   no `PORTWALL` boundary (it makes PEC of it) and ignores the `pieces` section, so before EMStudio comes back the
   plug-in should warn about port walls and the docs say that split regions are for setupEM only. The `.simcfg`
   stays the one contract; the plug-in writes no EMStudio-specific file. openEMS models are written by hand. The export
   does not know the solver: device replacement and the stackup are Palace choices, and an OpenEMS model needs
   an export without replaced devices and with a gds2openEMS stackup. Nothing enforces that (the user's decision,
   2026-10-31: no layer-name checks).

### Output files

- **`<name>.gds`**: one cell, the stackup's GDS layers (derived layers by their sources), the renumbered port
  layers.
- **`<name>.simcfg`**: setupEM's format (`application: setupEM`, `saved_values` with `GdsFile`, `SubstrateFile`,
  `cellname`, `purpose`, `unit`; `ports` as setupEM stores them). A new file has only these; setupEM fills the
  rest from its preferences. An existing setupEM file is updated: files, cell and purpose are replaced, the ports follow
  the layout except for what the designer changed, everything else (frequencies, mesh, ...) is kept. `layout_ports`
  (`port_changes.ports_id`) says which ports the last export wrote.
- **`<name>_portmap.json`**: per exported port: `port` (number in the `.simcfg` and `.snp`), `layer`,
  `layout_port`, `layout_layer`, `in_simcfg`, `settings`, `exported` (the port of the layout as the `.simcfg` would have it,
  null without complete settings), and when known `direction`, `device`, `terminal`, `net`,
  `ground_net`, `signal_layer`, `net_name` (the net's label in the layout, `connectivity.net_labels` and
  `port_net_names`; Create Circuit's pin names). Plus `time` of the export, and `devices`: pcell and parameters of each replaced device. This file is the
  only link between the `.snp` and the devices for Create Circuit.

## 6. From EM result to circuit

`circuit.create_circuit` shows the dialog and calls `circuit.run_wrapper`, which runs

```text
<python with snp2le> tools/spice_wrapper.py <portmap> <model>_dc.sNp -o <out> --simulator <sim> --em fit|snp [--pdk <ihp-sg13g2>]
```

`spice_wrapper.build` makes a simulator-neutral `Circuit` from the port map: subcircuit pins = ports of no device,
one device instance per replaced device (parameters from the port map; a static Cadence resistor becomes an ideal
resistor of its label value), 1 mH ties per net, 1 µF DC blocks when the `.sNp` has no 0 Hz point. The writers
(`write_spice` for ngspice and Xyce, `write_vacask`, `write_spectre`) turn it into a netlist.

| Simulator | EM model | Why |
| --- | --- | --- |
| ngspice | snp2le equivalent circuit (default, only choice) | ngspice has no N-port Touchstone element (XSPICE `xfer` is a transfer function for AC). |
| VACASK | snp2le equivalent circuit in VACASK format | no Touchstone import yet. PDK primitives are loaded from `.osdi` modules; the PDK libraries are found through `.vacaskrc.toml`. |
| Xyce | `.sNp` via `YLIN` (default) or snp2le | `YLIN` works in harmonic balance only; in AC and DC Xyce 7.10 treats it as open. snp2le: its Xyce format (noiseless fit resistors as VCCS conductances) when `convert --help` offers it, else the ngspice format with `noisy=0` stripped (noise not valid). |
| Spectre | `.sNp` via `nport` | untested (no license). |

`main` calls `build` before the fits, so that a device without all its ports stops it at once. `equivalent_circuit`
then runs snp2le per order (each in a temporary folder of its own), checks each fit with `fit_stability.growth`, and
`_choose` picks one ([Fit order chosen by stability too](#fit-order-chosen-by-stability-too)).

`tests/simulators/` runs the cascode in ngspice, VACASK and Xyce in the IIC-OSIC-TOOLS image.

### Thermal export

`thermal.export_thermal` writes a model for setupThermal / gds2palace's Elmer thermal mode from the same region:

- **Devices as drawn, one heat source each.** A device's metal, contacts and vias conduct heat, so nothing is
  replaced: no ports, no REF patches (`REF_FOR_TRANSISTOR` and the port layers are left out of the GDS).
- **Heat area from the PDK.** IHP's pcells draw it themselves (`sg13g2_pycell_lib/ihp/thermal.py`): `HeatTrans`
  51/0 over each MOS gate finger and npn emitter (+0.05 µm), `HeatRes` 52/0 over each resistor body stripe;
  `tech/ihp_sg13.heat_area` takes the device's shapes on these layers. PDK versions before the heat shapes (March
  2025 and older) and static cells from them have none: then the same rectangles come from the device's own layers,
  as the pcells derive them (`rule`): each npn emitter window (`EmWind` 33/0) grown by 0.05 µm, each resistor body
  (`PolyRes` 128/0), each nmos/pmos gate finger (the `GatPoly` line across `Activ`, with its end caps). The rf
  MOSFETs draw no heat shapes in any PDK version, so there is no rule for them. Only a device with neither gets
  its bounding box, reported in the dialog, the panel and the
  result: a larger area, a lower peak temperature.
- **One power per device.** gds2palace takes one power per marker layer and spreads it over the volume of all its
  polygons (Elmer `-distribute`), so a device's fingers share it by area. A circuit simulation gives one power per
  device, not per finger.
- **In the z range of a stackup layer per device kind** (`thermal.heat_target`). IHP: `HEAT_TRANSISTOR` (the top
  40 nm of Activ) for transistors and `HEAT_RESISTOR` (a 0.16 µm polysilicon body on the field oxide) for
  resistors, the heat target layers of gds2palace's IHP stackups from 0.10.0. A heat source takes only the z range
  and the material of its target. In EM models nothing is drawn on these layers. The thermal export draws one thing
  on `HEAT_RESISTOR` (the technology's `UNHEATED_TARGET`): each resistor's poly outside its heated body
  (`unheated_poly`: GatPoly minus PolyRes minus Cont), unheated, so the body reaches its contacts through poly and
  not only through oxide. The contact footprints are cut out because the stackup's Cont starts at the Activ level
  and passes through the poly's height; gds2palace 0.13.0 accepts the contact touching the poly at its walls in a
  thermal model. Each npn13G2's emitter windows are drawn on `Cont`, next to the layout's own contacts (the
  technology's `EMITTER_CONTACT_TARGETS`, `emitter_contacts`): IHP's LVS deck connects the emitter window directly
  to Metal1, without Cont, so without them the heat reaches the emitter's Metal1 only through 0.64 µm of oxide.
  The npn13G2 (Nx = 8) then came out 8 % above the PDK's rth; with them, as tungsten like Cont, within 1 % (check of
  2026-12-01; the real material is not public, polysilicon would give +7 %). Only the thermal export draws them,
  so EM models are unchanged. The stackups of gds2palace 0.13.2 and 0.13.3 had a copy of Cont for them,
  `EMITTER_CONTACT` (GDS 322): `EMITTER_CONTACT_TARGETS` names it first, so with such a stackup they still go
  there. The thermal map names the layer per device (`emitter_contact_layer`); gds2palace warns when a model's
  stackup doesn't have it. A stackup
  without them: `HEAT_TARGET` (IHP: `Activ`, a slab on top of EPI) for every device, as before. The export stops
  if the stackup lacks `HEAT_TARGET` or it has no thickness.
- **Marker layers from 201 upward**, skipping every layer the stackup uses (also derived and boundary layers),
  past 299 if there are many devices: the region outline first, then one per heat source.
- **The user's own markers stay** (`thermal.user_markers`): the layers that the layout's own setupThermal file
  uses (the newest `.tsimcfg` next to the layout whose GdsFile is it, any layer number), and shapes without EM port
  settings on 201..299. Stackup layers and EM port shapes (GDS property 200) are never markers. They are written on
  their layers, the export's own marker layers skip them, and their rows go into the exported `.tsimcfg`: from its
  previous version, else from the layout's file (rows only, not its settings, whose model folder would be the
  user's). The dialog and the Thermal tab count them; `left_out_layers` counts the layers outside the stackup.
- **No boundary chosen for the user.** No default fits every assembly (backside on a heat sink, flip-chip through
  bumps, ...): they are chosen in setupThermal. The region outline on the first marker layer is geometry a boundary
  can use; without a boundary in the `.tsimcfg` yet, the export adds a placeholder on it (constant temperature,
  `target_layername` empty). setupThermal lists it and refuses to build the model until a target is chosen, so the
  outline cannot be missed and no assembly is assumed.
- **Export again keeps** setupThermal's settings, the boundaries, and for every device still in the region its
  power and schematic instance name (matched by device id through the previous `_thermalmap.json`). The id has the cell's
  name, and KLayout names the variants of a pcell anew when it opens a file (`nmos$1` becomes `nmos` when the first
  variant is gone): `devices.take_ids` gives such a device its earlier id back, here by position and pcell, for replaced
  devices by position, pcell and parameters.

- **Instance names from LVS** (`lvs.py`, optional `.lvsdb`): the layout netlist has each device with its position,
  the cross-reference its schematic device. A layout device belongs to the heat source whose device box contains
  its position and whose LVS class fits (`technology.lvs_classes`: the pcell name, for a MOSFET the deck's base
  model); a substrate tap or capacitor inside a transistor's box does not count. Subcircuits are walked with their
  transformations, so deep and flat LVS runs both work. KLayout's SPICE reader drops element letters and LVS is
  upper case (`Xcore.Q1` is `CORE.1`): the name is rebuilt with X per subcircuit and `technology.lvs_element` for
  the device. LVS may be run on a cell that contains the exported one once (not several times: the names would not
  be unique). Heat sources without an LVS device, or with several of different names, are reported, never guessed.

`<name>_thermalmap.json`: per heat source its marker layer, device id (as in the port map), pcell and parameters,
bounding box, heat area (µm²), polygon count, `heat_area_from` (`shapes`, `rule` or `bbox`), `from_pdk` (not
`bbox`), `cut_by_region`, `instance` (the schematic name, for the
powers from a circuit simulation) and `lvs_name` (as in the LVS database), plus the `lvsdb` path. Powers live in
the `.tsimcfg` only; gds2palace's `util_thermal_map` and setupThermal's **Load powers...** set them by name.
For devices with a footprint (coarse thermal models, below) also `footprint`: `rect_um`, `target_layer`, `from`
(`shape` or `bbox`), and `cut_by_region: true` only when the region cut it. `source` (`export_source`): the
layout file, cell, the file's size, time of change and SHA-256, the region and the plug-in version, so that
chiplet_xml_composer can tell a stale export (by the hash: a copy or a git checkout changes the time only). `MAP_FORMAT` stays 1: these keys are optional. But one reader refuses
keys it does not know: gds2palace's `util_thermal_map.place_export`, which moves a die's export into an assembly
(chiplet_xml_composer) and needs to know for each key what a move does to it (`KEY_KINDS`: marker layer, layer
name, coordinates, device name, plain). A new key therefore needs its line there first;
`tests/test_thermal_map_keys.py` checks every key the export writes against that table. gds2palace's
`doc/file_formats/thermal_model_files.md` describes the map for its readers, and
`tests/data/thermalmap_footprints.json` is the same file in both repositories (gds2palace's
`tests/test_sibling_copies.py`).

- **Footprints for coarse thermal models, in the map only.** A thermal model of a whole chip can't resolve each
  transistor's heat bars at a 2 µm mesh. gds2palace's coarse mode (`device_heat_sources = 'coarse'`) replaces an
  npn's heat shapes by its footprint, a larger rectangle on `Activ`, and adds the device's own spreading
  resistance from its device data. The footprint is the `TRANS` rectangle the PDK draws around every npn
  (`tech/ihp_sg13.footprint_area`): that is what gds2palace's device data was fitted to (study
  `thermal_simulation_IHP`, `npn13G2_coarse_model`). Without `TRANS` (an older PDK, a static cell), the heat area's
  bounding box grown to at least 5 µm (`FOOTPRINT_MINIMUM`, the study's fallback). Resistors and MOSFETs have no
  coarse model and get none. The footprint goes into the map, not into the GDS: the GDS holds what is physically
  there and what a person places, the map what follows from a rule, and gds2palace builds the shape. So one export
  serves detailed and coarse models, the GDS and the `.tsimcfg` don't change, and no new marker layers appear.
  The export lists (`footprint_summary`, in the result and in the tooltips) the footprints from the fallback, those
  cut by the region and those that overlap or touch: gds2palace keeps the first ones detailed and refuses the
  last, since neither case was validated.

## 7. Design decisions

Each with its reason, so a change does not undo it by accident.

### Reference plane at the pcell's pins

The PDK model covers the device up to its pins; the EM model covers everything from there. So a replaced
device's ports sit on its pins, and the export removes the device's own shapes below them: everything below
Metal1, and under a pin on a higher metal also the wiring down to Metal1 (the npn emitter is a Metal2 strip on one
Metal1 island per finger, joined by Via1). The device's other metal and the user's shapes stay.

### One REF patch per device, sized to its pins

Each replaced device gets its own `REF_FOR_TRANSISTOR` patch under its pins (bounding box + 0.2 µm), not under
the cell's bounding box. The cell box includes implant and buried layers, and the boxes of devices placed side by
side (a cascode) overlap, which would join their patches into one shared reference. The Devices check warns when
two patches touch.

### One port per terminal

A terminal is one port over the whole pin, also for several emitter fingers. MOSFET source and drain on several
fingers are one port with one line per finger (a multielement port: parallel elements of one Palace lumped port).
That needs gds2palace 0.9.3 or newer; older versions use only one line.

### Devices wired directly, DC fixed by 1 mH ties

In the EM model each device's ports end on its floating REF patch, while Palace references every port to ground.
The wrapper wires each device terminal straight to its EM pin. This grounds the patch and adds its capacitance
(about 7 fF per npn13G2 Nx=8; cascode: S21 −0.06 dB at 10 GHz, −0.4 dB at 200 GHz), for a much simpler netlist.

A port measures a voltage difference, so the EM model does not fix a device's absolute DC potential. The ports of
each net (traced through the vias at the export) are tied together, and to ground on the ground net, by 1 mH:
a short at DC, open at GHz. Each tie has 1 mΩ in series: a testbench that joins two pins of one net (a GSG probe on
two gap ports) would otherwise put an ideal inductor across one node, and the operating point is singular. The
wires' DC resistance is not modelled.

Rejected or kept only as documented variants: ideal transformers for floating references (hard to read), REF
patches tied to ground in the EM model (dropped), patches on the EPI (`doc/test_cascode_epi_tie`: no ties needed,
but depends on substrate ties in the region and adds wire resistance). Reports: `doc/test_cascode_wrapper`,
`doc/test_cascode_epi_tie`.

### Fit order chosen by stability too

A vector fit is stable by itself (its poles are) but not always passive, and a circuit of a non-passive model and passive
parts can grow. snp2le enforces passivity by changing the residues; it can't change the constant term D, the value at
infinite frequency. With many ports, D often has a singular value above 1. Checked with a 60 GHz power amplifier (13 ports,
0 to 200 GHz, December 2026), 16 fits (orders 6 to 20, with and without the estimated port inductance), each in a Xyce
transient of 1 ns without an input signal:

- All 16 have D above 1 (1.09 to 13.4). 14 grew, two didn't: orders 8 and 10 of the `_dc` result (D 2.08 and 2.06). So
  sigma_max does not tell which circuit grows, and a higher order does not help.
- `fit_stability` sorts all 16 correctly: growth rates of 3e10 1/s and more for the 14, 1.8e8 and 7e8 1/s for the two. In
  a transient of 40 ns, order 10 grew too, with 5.4e8 1/s. Harmonic balance converged with these two only.
- The devices are simple passive elements in this check. A small-signal model of the npn gave the same sorting.
- The estimated port inductance made it worse. gds2palace subtracts it from each port without port walls. Up to version
  0.18.0 it used a formula for narrow strips. For the widest port (0.54 um long, 123 um wide) that is 5.0 pH; the exact
  partial inductance of the strip is 0.003 pH, and the model has about 1 pH in series there. The rest is a negative
  inductance: lossless, so sigma_max in the band stays below 1, but no passive circuit has it. With D limited to 0.98, the
  residues fitted again and passivity enforced (order 10), the `_dc` result and the one with the exact inductance gave a
  passive and stable model; the one with gds2palace's inductance did not.
- Later versions of gds2palace use the exact formula. `_dc` stays the preset without port walls: a model keeps the script
  of the gds2palace that wrote it, so a `_deembedded` file can still have the old values, and nothing in the file tells
  which. The exact value is an estimate too (it knows no return path), and the fits with it were as unstable as those of
  `_dc`.

### A passive fit only when asked for

snp2le 0.2.2 has a convex refit that keeps the poles and solves for the residues and D together, so the model is passive. For
the amplifier above (`_dc` result), the plug-in's stability check and snp2le report:

| Order | Limit | rms | sigma_max | Circuit | Time, memory |
| --- | --- | --- | --- | --- | --- |
| 6 | 100 (default) | 1.0e-2 | 1.000 | stable | 48 s, 1.7 GB |
| 8 to 20 | 100 (default) | 3.1e-3 to 4.5e-5 | above 1 | grows | - |
| 8 (104 states) | 140 | 3.7e-3 | 1.000 | not checked | 5 min, 4.0 GB |
| 10 (117 states) | 140 | 2.7e-3 | 1.000 | stable, with thermal noise | 3 min, 5.7 GB |
| 12 (143 states) | 143 | 9.0e-4 | 1.000 | stable, with thermal noise | 6 min, 10.8 GB |

Harmonic balance converged with the passive orders 10 and 12 at all input powers (-40 to 2 dBm). Gain at low power: 8.49 dB
with order 10 and 8.70 dB with order 12; the S-parameters give 8.8 dB (ngspice, order 16).

- The limit stays at snp2le's default, because time and memory grow steeply with the states and KLayout waits for the
  result. The note in the result names the order and the limit instead, up to 150 states (`PASSIVE_ADVICE_STATES`).
- The note names one order, the closest fit within 150 states. With the raised limit, the automatic choice would work too, but
  it makes the fits of all orders first.
- The limit is passed on only when it was changed, so that an older snp2le still works. When it was changed and snp2le
  doesn't know it, the wrapper stops before the fits and says how to update.

### The circuit goes next to the port map

Create Circuit proposes the port map's folder, not the one of the EM result (until 0.10.0). The result folder
(`palace_model/<model>_data/output/<model>`) belongs to the run: before a new run, setupEM offers to delete it, with
"Delete" as the default. Circuit, symbol and testbench are part of the design, and the symbol has the circuit's full path.
In a design environment with one folder per cell, for example Door, the port map's folder is the cell's folder.

### The Palace sweep starts at 0 Hz

With `fstart = 0`, gds2palace simulates two low frequencies, normally 10 MHz and 20 MHz (higher for a mesh finer
than 0.5 µm, gds2palace 0.10.7 and newer), and writes `<model>_dc.sNp` with a 0 Hz point extrapolated from them;
snp2le pins its fit to that point. A 0 Hz point extrapolated from GHz points instead leaks
kΩ to MΩ between nets, which once looked like a problem of snp2le. Without a 0 Hz point the wrapper adds DC blocks.

### Port numbers without gaps, port layers around the stackup

After Palace, `combine_extend_snp` takes the highest port number as the port count and fills missing ports with
|S| = 1. So the export numbers ports 1..N without gaps, and the port map links them back. Port layers skip the
stackup's own layers in 201..299, because SUBGND (210 or 250) and BACKSIDEGND (251) live there.

### Via port polarity: relative, set at the export

gds2palace hands `Z` to Palace as one orientation and `-Z` reverses it; only the relative orientation is verified,
not which end is "+". The export chooses `Z` or `-Z` per via port so that every via port has its signal metal on
the same end, which is what the wrapper assumes. The port map records `direction` and `signal_layer`; a port map
without them is from an older export.

### Ground from the via ports, only wiring traced

The ground net is found without user input: of the nets at both ends of the via ports, the one most ports reach
(on a tie, the larger). Ports of replaced devices do not vote: their only traced end is the device terminal (the
other end is the REF sheet, which is not traced), so they say nothing about ground. With device ports only, no
ground is chosen and the panel asks for a pad port or a marked ground. The user can mark ground instead. Only wiring is traced: stackup conductors above the device
level, through the vias between vertically adjacent metals. Activ and every via touching it are left out, because
tracing through diffusion merges source and drain and so all nets. A device is an open circuit for this check.

The device level is a list of layer names per technology (`DEVICE_LEVEL`), and the check leaves out the names of
all known technologies (`tech.device_level_names`), so it needs no layout. A rule by z position does not work: the
lowest conductor is the diffusion in a stackup with front end, but Metal1 in a stackup without it, and nothing in
the stackup tells the two apart.

Derived conductors and vias are traced too (`Stackup.is_traced_derived`): a designer may compute Metal1 from
the drawn layers, e.g. 8/0 NOT 8/24 to cut slits, and then the ground is drawn on 8/0. `layers.region` computes a
derived layer from its operands as gds2palace does, inside the checked box (grown by the Oversize). Derived sheets
are left out: the SG13G2 resistors sit at the Activ level, where they would hang on Cont and are no wiring.
The clean-up tools (`dummyfill`, `density`) change drawn shapes, so they work on the layers that hold a derived
conductor's metal (`Stackup.derived_metal_sources`: 8/0, not the slits on 8/24, which they protect). Whether a
shape floats is also judged on the computed derived metal (`dummyfill._connected_derived`), and the holes of an OR
metal on the combined metal (`density._joint_holes`): with 8/0 OR 9/0 neither operand alone shows the connection or
the hole.

The traced layers are keyed by `stackup.layer_key`: the GDS layer number, or for a layer with a Datatype (stackup
format 3.2) a number that holds layer and datatype, as gds2palace's layer id. Keyed by the plain number, a metal on
68/20 and its via on 68/44 would be one layer, and a lookup on datatype 0 would find nothing of either. With IHP
stackups every key is the layer number, so nothing changes there. `stackup.find_layer(layout, key)` reads a key's
shapes, `Stackup.key_of(layer, datatype)` maps a selected shape back to its stackup layer.

### Vias traced as blocks

Tracing tests vias against the growing net, and a large layout has tens of thousands of vias per layer (77k on Via3
and Via4 in a 60 GHz PA): the ground check took 35 s after one port. `via_blocks` replaces the vias of each layer by
the areas where the metal below and above overlap that hold at least one via. A via connects only the two metal
polygons that hold it, and each overlap area lies in one polygon of each, so the blocks connect exactly what the vias
connect (checked from every metal polygon of four layouts), with one polygon per via array: 1.8 s instead. Only
for the checks: the export writes every via, and gds2palace corrects via arrays itself.

### Dummy fill told by what it is

Fill tools differ: IHP's put tiles on a fill datatype (22) as cells placed tens of thousands of times, others draw on
the drawing datatype or flat. So fill is not found by datatype or cell name, but by its nature: it floats (touches
no via of the stackup's via layers above or below its metal, no label, no port, no device or PDK cell) and repeats
(each drawn shape's size is found 20 times or more among the floating shapes; judged per drawn shape, because
abutting tiles merge into large blocks, and a floating structure with one shape of its own size stays). Floating is
judged per datatype, merged with the drawn metal (datatype 0) only: markers on other datatypes are no metal, and
IHP's fill tiles abut its no-fill marker (23), which made all of a 180 GHz PA's Activ fill look connected when all
datatypes were merged. Drawn metal itself is EM model geometry and judged more carefully: a drawn polygon touching a
shape of another datatype stays (in that PA, 22 floating repeated drawn groups next to no-fill markers stay). Via layers
are never searched: a via array is repeated and isolated on its own layer too, which is what a purely geometric rule
such as gds_prepare_for_EM's gds_removefill (with its IHP via list and 1 um minimum size) has to work around. A tile
cell placed thousands of times usually has a few placements touching a via or a label: such a cell keeps those
placements and loses the others (arrays are split into single placements). Layers that are not stackup metals
(GatPoly) are left alone: the stackup does not say what connects to them.

### Holes filled and metal merged in the layout, on request

Cheesed metal (density rule openings) and metal drawn in many pieces are solid to the EM fields but add edges to
mesh and polygons to trace. The layout is converted once, in place, by a menu item (one undo step), not by an export
option: the user sees the result, and the checks and the export need nothing more. The hole rule is
gds_prepare_for_EM's (`gds_simplify_for_em.ground_plane_holes`), ported to KLayout regions, but without its
ground-plane test: any shape on a non-via stackup layer with a hole size found 20 times or more. The merge keeps the
hierarchy where it matters: devices (recognition needs their cells), PDK pcells (KLayout regenerates them), subcells
placed once without filled holes, and subcells also placed outside the cell stay; vias stay single for gds2palace's
via array correction. The result is checked to be exactly the original metal plus the fill (`test_density.py`).
Running gds_prepare_for_EM first is no alternative: it flattens the layout and drops layers the plug-in needs
(devices, ports). The converted layout breaks the density rules: it must never go to tape-out.

### Backup of the original layout

Saving a layout after the plug-in worked on it writes its data (meta info, port shapes with settings, REF patches,
the EM region box, filled and merged metal) into the designer's file. KLayout offers no hook before saving that the
plug-in could rely on, so the backup is made at the plug-in's first change instead: `gui.backup_original` runs in
`set_layout_value` and before every undo transaction (gui, panel, EM Port tool, device and boundary port wrappers).
If the layout holds none of the plug-in's data (`gui.has_em_data`: its meta info, properties 200-202 on the port
layers and the REF layer 300, or the EM region box) the file on disk is still the original and is copied to
`<file>.bak`, never over an existing one (the oldest original stays), once per file and session. Plain port shapes
without settings do not count: gds2palace layouts have those too.

### Resistors replaced by default

The PDK computes R = Rsh·l/(w + Δw) + 2·rz/w. The gds2palace sheet has the drawn size and the nominal Rsh: no width
offset, and of the end resistance only what the Cont vias carry. Palace on the PDK cells as drawn: rhigh and rppd
9 % to 13 % low, rsil within 2 % (`tests/resistor_palace`). So **include resistors** is ticked by default, and an
unreplaced resistor makes the Devices line a warning. Resistors of several segments are not replaced.

### Selections and the panel

A selection means "these shapes", so the export defaults to the selected shapes. That is also why clicking a port
in the panel's table only highlights it with a marker: selecting the port shape would make it the export region.

### A split region: pieces joined at calibrated cuts

A large region can be split into pieces (several boxes on 800/0), each exported and simulated as its own model;
setupEM joins the results (`join_pieces.py`). The join is exact for the line modes because a line crossing a cut
gets a port wall port in both pieces, both calibrated with the reference plane on the cut (gds2palace port walls):
the two results meet at the same plane and connect directly. Via ports at a cut are refused: they are not
calibrated. What the join leaves out is coupling across the cut other than through those lines; `pieces.py` warns
about metal close to both sides of a cut. A feasibility test (a 480 µm coplanar line with a wide and a narrow section,
cut in the middle) joined to the full model within 0.01 in |S| up to 50 GHz, against 0.1 without the calibration.

The pieces' names are a property on the boxes, not their order: moving a box or adding one renames nothing, so the
model folders stay, and setupEM reuses a piece whose fingerprint (the exported geometry, piece-local, sorted:
independent of the GDS file's timestamps and shape order), ports and settings did not change. A cut port carries its
piece's name (`OWNER_KEY`), because both ports of a cut lie on the same line and touch both boxes.

### Incomplete ports and re-export

Ports without complete settings are exported as shapes but left out of the `.simcfg`, because setupEM cannot load
them. Re-exporting keeps setupEM's own settings in an existing `.simcfg`: the ports come from the layout, everything
else from setupEM.

**The settings file holds the model.** The layout says where the ports are, the `.simcfg` what is simulated. An export
adds the ports that are new in the layout and removes those that are gone, and never overwrites what the designer set in
the `.simcfg`, as for the frequencies and the mesh. It asks nothing. `port_changes.py` compares three versions of each
value of a port (direction, layers, Z0, excitation): what the last export wrote (`exported` in the port map; up to 0.9.1
read from `settings` and `direction`), the model, and what the layout gives now. The model's value stays, unless the layout
got another one since the last export: then the layout has the newer change. A port removed in the model stays removed
until it is changed in the layout.

- *Set back in KLayout.* The comparison can't see that a port was set in KLayout to what the last export already had. So the
  port settings dialog and Use in the Model Again leave a mark on the shape (`ports.SET_KEY`, property 206). It is made
  from the time of the export and the port in the model (`Model.mark`), so it counts for the next export only, and no
  longer if the port was changed in the model after that.
- *What the designer sees.* The panel's port table and the port settings dialog show the values of the model
  (`gui.shown_ports`), so KLayout and setupEM never show two different ports. The panel looks every 1.5 s whether the file
  was saved elsewhere.
- *Which file.* Up to 0.28.0, setupEM saves only the model script once there is one. So the linked script counts if it was
  saved later than the last export and the `.simcfg`. An older script has the ports of an earlier export, which are no
  changes.
- *The exported GDS* gets the same values, so a program that reads the ports from it builds the same model. It is the result
  of an export, nothing is read back from it but the positions of the ports, to find a port again after Renumber Ports.
- *Not kept:* port numbers (Create Circuit goes by the port map), and ports without a shape in the layout. The status line
  names them.
- *A split region:* each piece keeps the changes in its own file. The ports at a cut are always those of the layout,
  because such a port belongs to two models that must fit together, and a removed port comes back, because the joined
  result needs all of them. `full.simcfg` follows the whole region.

**Variants.** A designer keeps several settings files for one exported layout: a finer mesh, another simulator, other
powers. The export numbers ports and heat source layers anew, so after a layout change only `<name>.simcfg` would fit
the GDS, and the variants would simulate the new layout with old ports, without an error. So the export updates them as
well, each with the port changes in it. Of the other settings it changes a value only where the variant had the one of the
previous export, which is read from `<name>.simcfg` (EM) or the thermal map (thermal) before they are written: what the
designer changed in a variant is what makes it a variant. The key `layout_ports` tells whether a file was updated at the
last export; without it, the time of the file does. Only then a difference is a change of the designer. A file that an
export has left, e.g. because it was in another folder then, is updated if it has exactly the ports of the last or of this
export, and otherwise named in the status line when the ports change. The variant's own `GdsFile` path and the keys of
other programs stay.

The model script (`.py`) that setupEM writes is not updated by a re-export, and it reads the GDS by file name. Run
after a re-export, it would use the new layout with its old ports, which may have been renumbered; Create Circuit
would then wire the devices to the wrong ports, without any error. So the export reads the scripts next to the GDS
and in setupEM's `sim_path` with `ast` (`modelcheck.py`, never run). There is no message box about them: setupEM and
setupSim take the new ports when they open the settings file. Only a script without a settings file, e.g. one written by
hand, is named in the status line if its ports differ. The safety copies `<name>_backup_<date>_<time>.py` are never
looked at.
A hand-edited script keeps its code with Edit *.py model in place; Update from it in the bar takes the new ports.

With EMStudio (hidden, see the export steps): when the export opens EMStudio, the EMStudio model `<name>.py` next
to the `.simcfg` is left out of that warning (`gui.updated_on_open`): EMStudio's import replaces its ports with the
exported ones right away.

## 8. Tests

Each test is a KLayout batch script (`klayout_app.exe -z -nc -rx -r tests/<test>.py`), with inputs and outputs
from environment variables. `python tests/run_all.py [words]` runs them all (or those whose name contains a word)
with an empty KLayout home, the repo's `python/` on the path and an output folder each, and prints one table:
a FAIL/ERROR line, a traceback or an error exit fails a test, a missing input file only skips it, and
`test_circuit` runs only with PORTMAP, SNP and PYTHON (an EM result). About 3 minutes. The layouts are in `tests/data`; two large ones are not in the repo, and what
needs them skips (`tests/testpaths.py`: `KLAYOUT_EM_EXPORT_TESTDATA`, `GDS2PALACE`, `IHP_PDK_ROOT`, `OUT`). The device
tests need the PDK: `tests/setup_pdk.sh` makes a sparse checkout of SG13G2 and SG13CMOS5L in `klayout_em_export_pdk`
next to the repo (one commit for both, since SG13CMOS5L's pcells are SG13G2's code), `tests/pdk_env.py` loads one of
them per KLayout run. Not inside the repo: KLayout searches a salt package's whole folder for technologies, and in a
KLayout with this repo linked into salt the checkout's sg13g2.lyt, without the PDK's macros, replaced the user's own
sg13g2 technology (no SG13_dev library, no SG13 menu).

| Area | Tests |
| --- | --- |
| Export, selection, simcfg | `test_export.py`, `test_selection.py`, `test_simcfg.py`, `test_modelcheck.py` (the last two also plain Python), `test_variants.py` (other settings files of the exported layout), `test_port_changes.py` (ports changed in the `.simcfg` or in the layout or in both, the port settings dialog, port maps of 0.9.1, renumbered and moved ports, split regions) |
| Thermal export | `test_thermal.py`: the cascode, one heat source per device equal to the PDK's heat shapes, marker layers past 299 around the stackup's, no ports or REF patches, export again keeps powers, boundaries and instance names; names from IHP's LVS deck, flat and with a subcircuit (PDK and `klayout_em_export_tests/testcases/lvs_cascode` needed) |
| Version | `test_version.py` (plain Python): `grain.xml` and `__version__` agree (the EM panel's title shows it), the user's guide names it; `test_update.py` (plain Python, no network: a fake fetch): Check for Updates with a newer, the same and an older release, the change log shown, a failed request |
| Stackup parser | `test_stackup_drift.py` (plain Python): z positions against gds2palace's `util_stackup_reader.py` for every stackup in the sibling repos `gds2palace_ihp_sg13g2` and `EMStudio` |
| Net labels | `test_net_labels.py` (names in the port map), `test_add_label.py` (the headless `add_label`) |
| Ports | `test_ports.py`, `test_locate.py`, `test_numbering.py`, `test_portlayers.py`, `test_boundary.py`, `test_cut_groups.py` (one port per piece of metal, choosing the cut, Move Port Here), `test_export_directions.py` (the exported GDS and the `.simcfg` have the same port settings: whole cell, box, selection, split region) |
| Ground and nets | `test_ground.py`, `test_unconnected.py`, `test_density.py` (Fill Density Holes and Merge Metal: the rule, what is merged and what stays, exact geometry on the FMD layouts if present), `test_dummyfill.py` (Remove Dummy Fill: what is fill and what stays, vias and devices unchanged on the FMD layouts) |
| Devices | `test_devices.py`, `test_mosfets.py`, `test_resistors.py`, `test_replaced_devices.py` (selection patches, ground voting, moved devices), `test_renamed_cells.py` (a device whose cell got another name), `test_region_devices.py` (replaced devices outside the region), `test_cut_device.py` (a device that the region cuts), `test_drawn_size.py` (PDK cells drawn in a wrong size) (PDK needed) |
| Thermal panel | `test_panel_thermal.py`: the Thermal tab on the cascode: EM steps hidden, the heat sources with the export's layers, names from the LVS database or else the last export, a missing LVS database, the placeholder boundary and a chosen one, the EM region box (PDK and `lvs_cascode` needed) |
| GUI pieces in batch | `test_panel.py`, `test_remove_region.py` (Remove Region with and without the edge ports, a split region; the region box deleted by hand: the panel refreshes instead of drawing ports on the old edge), `test_reopen.py` (stand-in view, own settings file), `test_open_with.py` (setupEM / EMStudio command line, which stale scripts are reported), `test_backup.py` (backup of the original layout: when, and when not), `test_panel_model.py` (the port table shows the ports of the settings file, and follows it), `test_panel_idle.py` (no checks for a layout without EM setup, Run Checks, a closed panel) |
| Started programs, output names | `test_program_env.py` (setupEM, setupSim and Create Circuit's Python don't get the library folders of a KLayout like Door's, nor its certificate file on Windows, and don't start in its folder; the path cases on Linux only), `test_default_output.py` (names proposed for `<cell>.layout.room`, never the export of another layout), `test_last_export.py` (an export made with the headless interface, found by its port map) |
| Technologies | `test_technology.py` (choice and generic fallback, SG13CMOS5L stackup, wrapper per port map technology) (PDK needed); `test_cmos5l.py`: SG13CMOS5L with its own PDK library, the MOSFET layout of `test_mosfets.py` plus resistors and the MOS capacitors and varactor (terminals with and without the pins' name properties), replacement, EM and thermal export, the capacitors' circuit lines |
| Create Circuit | `test_circuit_defaults.py` (the preset result, the fit order field), `test_fit_choice.py` (which fit is taken, with a stand-in for snp2le; the stability check on circuits with a known growth rate), `test_pin_names.py` (pins, missing terminals, xschem files), `test_circuit.py` (needs a Python with snp2le), `tests/simulators/` (Docker, Linux) |
| Physics checks | `tests/resistor_palace/` (Palace), `doc/test_cascode_wrapper`, `doc/test_cascode_epi_tie` |
| Example exports | `run_cascode_export.py`, `run_cascode_epitie_export.py`, `run_mpa_core_export.py` (through `pipeline.export_em`, as the GUI) |
| Round trip | `roundtrip/run_roundtrip.py` (plain Python with setupEM and gds2palace, not in `run_all.py`): gds2palace's rfcmim port wall example without its ports, through the CLI (region, ground, port wall ports, renumber, export), setupEM offscreen (`roundtrip/setupem_stage.py`: the example's settings, Create Model, every dialog recorded, only information allowed), and the model files against gds2palace's `tests/golden/rfcmim_boxwall.json` with its own `tests/example_runner.py` |
| Headless interface | `test_cli.py`: every command of `cli.py`; the cascode exported through the CLI equals `export_em` called directly (PDK needed) |

The GUI itself (EM Port tool, dialogs) is checked with the user's guide capture
(`doc/userguide/capture/capture.py`, run in KLayout with a window), which drives the real plug-in through the
guide's steps.

## 9. Documentation build

- User's guide: `doc/userguide/klayout_em_export_userguide.md`, screenshots by `doc/userguide/capture/`
  (`capture.py` in KLayout, `capture_setupem.py` in the palace venv, `figures.py`, `set_dpi.py`), PDF by
  `doc/pdf_build` (pandoc → Typst) with `--chapter-pagebreak`.
- `doc/pdf_build` is a copy of the one in gds2palace and gds2openEMS. This copy has two additions the others lack:
  the `--chapter-pagebreak` option and sticky chapter headings. Sync by hand.
