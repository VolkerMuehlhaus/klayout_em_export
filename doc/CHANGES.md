# What's new

## Highlights

- One port for a supply plane that the region cuts several times; you choose the cut (not released yet)
- Create Circuit checks that the circuit is stable in the time domain, and warns if not (not released yet)
- A warning when the PDK has redrawn a capacitor or resistor in a wrong size (not released yet)
- Your port changes in setupEM and setupSim stay when you export again (0.10.0)
- Open an export in setupSim, the program of gds2sim (0.10.0)
- Notes for AI agents that help you use the plug-in (0.9.1)
- Assemblies of dies: device ports and heat sources from each die's own export (0.9.0)
- Assemblies of dies: nets through the bumps, layer names and stackup loaded with the layout (0.8.0)
- npn emitter windows on Cont: no extra stackup layer for the thermal export (0.7.0)
- Thermal export without the resistors (0.7.0)
- Remove Region; Check for Updates (0.6.0)
- npn emitter contact in the thermal export: npn13G2 thermal resistance within about 1 % of IHP's model (0.6.0)
- Stackups with a datatype per layer, and metals computed from other layers (0.5.0)
- Create Circuit writes an xschem symbol and testbench; pins named after your nets (0.5.0)
- MOS capacitors and the varactor replaced by ports (0.5.0)
- Faster with large layouts; EM off when the panel is closed (0.4.0)
- Split a large region into pieces; port walls (0.3.0)
- Thermal export (0.3.0)

## Not released yet

### New

**One port for a supply plane that the region cuts several times.**  
Create Proposed Ports made a port at every cut, also at the two sides of one corner. Now cuts of one piece of metal get one
proposal. You choose the cut: double-click it in the Ports table, or click it with the EM Port tool, which now also finds
the cuts at the edge of the region. **Move Port Here** (right-click) moves the port to another cut later. A line through the
region or an inductor still gets a port at each end. `boundary_ports` of the headless interface has `same_metal` and `cuts`.

**KLayout finds an export that was made by command.**  
After an export with the headless interface (`tools/em_cli.py`), Create Circuit didn't fill in the port map, and **Open in
setupEM** was off. Now the plug-in finds the export next to the layout by its port map. The same holds for thermal exports.

**Net labels by command.**  
`add_label` of the headless interface sets a net label, which names the pins of the circuit.

**Create Circuit checks that the circuit is stable in the time domain.**  
The equivalent circuit of the EM model can be accurate in AC and still grow without any input signal in a transient or
harmonic balance simulation. Create Circuit now checks this for each fit order and takes one that is close and stable. If
there is none, it says so in the result and in the header of the circuit file, and names the order to try for harmonic
balance. With the new **Fit order** field you choose an order yourself (`--order` on the command line).

**Passive fit limit: a stable circuit also for an EM model with many ports.**  
snp2le 0.2.2 can refit the equivalent circuit so that it is passive. It is then stable, and it carries the thermal noise of
the EM structure. By default, snp2le does this only up to 100 states (ports x fit order). With the new **Passive fit
limit** field you raise that (`--convex-max-states` on the command line); if it can help, the result says which fit order and
limit to use. Example: 13 ports at order 12 took 6 minutes and 11 GB of memory. With an older snp2le, update it first
(`pip install --upgrade snp2le`).

**A warning when the EM region cuts a replaced device.**  
If only some of a device's ports are in the region, Create Circuit can't put the device back. The EM panel, the export
dialog and the headless commands now name the device and the missing terminal before you simulate.

**A warning when a capacitor or resistor is drawn in a wrong size.**  
The IHP PDK can redraw a MIM capacitor (`cmim`) or a resistor (`rppd`, `rhigh`) in a wrong size when KLayout opens a layout,
without a message. In a 60 GHz amplifier, supply capacitors of 14 and 18 µm became 7 µm. The EM panel, the export dialog
and the headless commands now compare the drawn size with the cell's parameters and say how to correct it.

### Changed

- Create Circuit proposes the `_dc` result and no longer `_dc_deembedded`, unless you use port walls. Without port walls,
  the `_deembedded` files only have an estimated inductance subtracted at each port. With gds2palace 0.18.0 and older, it is
  far too large for ports much wider than long, and then no stable equivalent circuit exists.
- Create Circuit proposes the folder of the port map (the export's folder) for the circuit, the xschem symbol and the
  testbench. Until now, it was the folder of the Palace result. When you start a new run, setupEM offers to delete that
  folder, and your schematics lost the symbol. Files that you made before stay where they are: a schematic with the old
  symbol keeps using the old circuit until you place the new symbol. `tools/spice_wrapper.py` without `-o` does the same.

### Fixed

- A proposed via port at a cut ran along the whole cut line, also where the ground metal there is narrower. It is now
  as long as the ground metal: a solver that needs metal at both ends of a port refused such a model.
- A cut metal counted as having a port when the port of another line lay over it, on other metals. It got no proposal.
- With **as port walls**, a port that ended at a corner of the region made the neighbouring side a port wall too.
- The user's guide and the FAQ said to place a port with the EM Port tool at a cut without ground metal. That can't work:
  mark the ground, move the region's edge or use port walls.
- Create Circuit stopped with `KeyError: 'MINUS'` after the fit when a port of a device was missing. Now it stops before
  the fit and names the device and its missing terminals.
- The xschem symbol didn't find its circuit file when xschem was started in another folder, for example from Door. The
  symbol now has the full path. If you move the files, create the circuit again.
- The starter testbench had the same problem with its symbol: opened from Door, the netlist had no circuit. It now has the
  symbol's full path too.
- In Door, the starter testbench for Xyce stopped with "Unrecognized line", because the line with the PDK's model library
  only works with the PDK's own xschem settings. The testbench has this line only if you give Create Circuit no PDK
  folder; else the circuit file loads the library. Create Circuit keeps a testbench that is there already: to get the new
  one, delete or rename the old one first.
- Folders and files with a space in the name work now. The symbol and the starter testbench didn't find their files, and
  the simulator didn't find the PDK's model library or, with Xyce, the S-parameter file. Create the circuit again to get
  the new files, and delete or rename an old testbench first.

## 0.10.0 (27 December 2026)

### New

**Open an export in setupSim.**  
**Open in** in the export dialog now offers setupEM or setupSim, the program of
[gds2sim](https://github.com/VolkerMuehlhaus/gds2sim), and for a thermal export setupThermal or setupSim. The next export
proposes your last choice, separately for EM and thermal. If the plug-in doesn't find setupSim, it asks once where it is.

**Your port changes in setupEM and setupSim stay when you export again.**  
Until now, a new export replaced the ports in the `.simcfg` with those of the layout, and a port that you had turned,
removed or given another impedance in setupEM was back without a word. Now the settings file holds your model, for the
ports as for the frequencies and the mesh:

- New ports in the layout are added, deleted ones are removed.
- What you changed in setupEM or setupSim stays, unless you change it in KLayout after that.
- The port table and the port settings in KLayout show the same values as setupEM. A port that you removed there is grey;
  right-click > **Use in the Model Again** brings it back.

Save your changes there before you export. It also works for models that you exported with an older version.

**A new export also updates your other models of the same layout.**  
You can keep several settings files for one exported layout, for example `coil_em.simcfg` and `coil_fine.simcfg` with a
finer mesh. Until now, a new export wrote the new ports only into `coil_em.simcfg`. Now the other files in the folder get
them too, with the stackup, cell and port walls. Their own settings stay: frequencies, mesh, simulator, port changes, and
a stackup that you chose for that file. The thermal export does the same: the heat sources follow their devices, and each
file keeps its own powers and fixed temperatures.

After an update, press Create Model again: the model script still has the old ports.

### Changed

- KLayout 0.30 or newer: the PDK cells of the current IHP PDK don't work in KLayout 0.29.
- Layouts of [Door](https://github.com/IHP-GmbH/Door): for `cascode.layout.room`, the export dialog now proposes
  `cascode_em.gds` and `cascode_thermal.gds`, as for `cascode.gds`. Until now it was `cascode.layout_em.gds`. That longer
  name is still proposed if the short one is the export of another layout. The output of your last export stays.
- No message box about old model scripts any more after an export. setupEM and setupSim take the new ports when they open
  the export, so press Create Model there. Only a script that you wrote yourself is named, in the status line.
- gds2palace 0.17.0 ships its stackups for IHP's default chip height of 300 µm, and two of them have new names:
  `SG13CMOS5L_300um.xml` (was `SG13CMOS5L_200um.xml`) and `IntM4TM2_FEM_300um.xml` (was `IntM4TM2_FEM_250um.xml`). If
  your layout uses one of the old files, choose the new one with **EM > Stackup...**. For SG13G2, the 200 µm files stay
  next to the new 300 µm ones.
- The example layout `examples/cascode/cascode.gds` has a reference patch of its own under each transistor, as Replace
  All makes them now. Before, the two patches overlapped, so an export of the example as it was gave another result than
  the one that comes with it. The export dialog now names such patches, as the panel does; the headless export too,
  also for a split region.
- setupEM 0.27.0 comes with the 300 µm stackups only. If your layout uses a stackup from setupEM's `data` folder and the
  panel doesn't find it any more, choose it again: the earlier files are in the subfolder `data/previous`.

### Fixes

**Port directions in the exported GDS.**  
The export chooses the direction of each via port, `Z` or `-Z`. Only the `.simcfg` had this direction, the exported GDS
kept the drawn one. The two were different for a port drawn as `Z` whose ground is above the signal metal. Now both
files have the same direction. setupEM reads the `.simcfg`, so its models were right. If you use a program that reads
the ports from the GDS file, export again. The ports in your own layout stay as you drew them.

**Programs opened from the KLayout of Door.**  
Door starts a KLayout that has its own libraries. setupEM, setupSim and the Python of Create Circuit could load these
libraries in place of their own when you opened them from there. Now they don't get the folders of KLayout any more. Your
own library folders, for example for openEMS or Palace, stay.

**Replaced transistors that were reported as moved or deleted.**  
If a layout has several versions of a transistor and you delete one of them, KLayout may give the cells of the others new
names when you open the layout again. The panel then showed such a transistor as not replaced and its ports as left over,
and a new thermal export set its power to 0 W. Now it stays replaced, and the power stays.

The panel and the export dialog also said this of each replaced device outside the EM region. The export itself was
right. Now they only name devices that you really moved or deleted.

**Start folder of the programs opened from KLayout.**  
setupEM and setupSim now start in the folder of your export. Until now it was the folder KLayout runs in, which can be its
program folder. On Windows, you can't rename or delete the folder of the export while setupEM or setupSim is open.

## 0.9.1 (14 December 2026)

### New

**Notes for AI agents.**  
[FOR_AI_AGENTS.md](FOR_AI_AGENTS.md) is for an AI assistant that helps you use the plug-in: the headless interface
step by step, what to ask you first, and which tools take the export on to Palace (setupEM, or setupEM's script
writer and the gds2palace MCP server), back to the circuit and to the thermal model. The script writer route needs
setupEM 0.26.0 or newer.

### Changed

**User's guide: clearer structure.**  
25 chapters in five parts: getting started, the EM flow step by step, thermal, special topics, reference. The
contents is a numbered list, and references to other chapters are links by name. Troubleshooting is sorted by
area. The PDF again has the figure sizes and chapter page breaks that the 0.9.0 PDF lost.

### Fixes

- Headless interface: `set_region`, `split_region`, `remove_port` and the other commands that don't read the
  stackup now store the one given in the layout they write. The next command on that layout failed with "no
  stackup".

## 0.9.0 (13 December 2026)

### New

**Dies in an assembly: heat sources from each die's own export.**  
The thermal map now records the layout it was exported from. chiplet_xml_composer uses it when it merges the
thermal exports of an assembly's dies, see [Dies in an assembly](userguide/klayout_em_export_userguide.md#dies-in-an-assembly).
In an assembly layout, the Sources row says where the dies' heat sources come from.

**Dies in an assembly: devices replaced in each die's own layout.**  
Replace All now also stores each device's type and parameters on its ports, and the EM export's port map records
the layout it was exported from. chiplet_xml_composer places a die's EM export with its device ports in the
assembly; there the Devices row counts them as replaced, and Create Circuit puts the PDK models back. See
[Devices of dies in an assembly](userguide/klayout_em_export_userguide.md#devices-of-dies-in-an-assembly).

### Fixes

**Create Circuit after exporting an exported model again.**  
The port map of such an export named no devices, so Create Circuit had to guess them from the cell names. It now
takes them from the ports.

**Create Circuit: a closer fit of the EM result where it needs one.**  
The equivalent circuit was always made at snp2le's order 6. For an EM result with many ports that can be too small:
in a 6-port line with a resistor, the series resistance at 1 GHz came out 1.7 Ω high. Create Circuit now raises
the order (10, then 16) until the fit is close, and says which order it used.

**Create Circuit: a testbench may join pins of one net.**  
A GSG probe joins its two gap ports. Such a testbench made the operating point singular in ngspice, because the
circuit's 1 mH tie between the two pins was then across a single node. Each tie now has 1 mΩ in series. The
S-parameters are unchanged.

### Changed

**A die's own layout with an assembly's stackup.**  
The Stackup row names the cause when the stackup has the layout's metals on other numbers (the combined stackup of an
assembly), and the Devices and Sources rows warn as long as it does.

## 0.8.0 (11 December 2026)

### New

**Layer names in assemblies of dies.**  
Opening a layout made with chiplet_xml_composer also loads its layer names and colors, if its `.lyp` file is in the same
folder. Only that tab changes: the PDK's technology and devices and your other layouts stay as they are.

**Stackup of assemblies of dies.**  
A layout made with chiplet_xml_composer brings its stackup: you need not choose it.

### Fixes

**Ground and nets in assemblies of dies.**  
With the stackup of dies on an interposer, the ground check stopped at the bumps: the ground of a die and that of the
interposer counted as separate. With two dies of the same technology, it did not even find the vias inside the dies.
Now the nets go through the bumps and through every die.

## 0.7.0 (10 December 2026)

### Changed

**npn emitter windows on Cont.**  
The thermal export now draws an npn13G2's emitter windows on `Cont`, next to the layout's own contacts. Before, they
went to a separate stackup layer, `EMITTER_CONTACT`, which was a copy of `Cont`; newer gds2palace stackups no longer
have it. The thermal model is the same, and the emitter windows are now drawn with every SG13G2 stackup. With a
stackup that still has `EMITTER_CONTACT` they go there, as before. Update the plug-in before you use a stackup
without that layer: version 0.6.1 leaves the emitter windows out then.

### New

**Thermal export without the resistors.**  
A chip can have many resistors that dissipate almost nothing. Each of them still makes the thermal model larger and
slower to build. With **Resistors as heat sources** switched off (Thermal tab of the panel, or the EM > Thermal
menu), they are left out; the
transistor temperatures stay the same. [Thermal export](REFERENCE.md)

**Warning for a stackup that lacks your metals.**  
A new layout gets the stackup you used last. When that stackup is for another technology and lacks metals your
layout draws, the Stackup row now names them; before, only the ports on those metals showed problems, and the
metals were left out of the model. IHP layouts only. [The stackup](userguide/klayout_em_export_userguide.md#the-stackup)

## 0.6.1 (3 December 2026)

Needs gds2palace 0.13.0 or newer, as 0.6.0.

### Fixes

**Exported EM model with its stackup missing.**  
On an exported EM model, Replace All and Undo Replace are off, because Undo Replace would delete the device ports.
When the model's stackup file was missing (moved, renamed), the panel no longer recognized the exported model and
both buttons were on. Now an exported model is recognized without its stackup too, and Replace All is off without a
stackup. [What can go wrong](userguide/klayout_em_export_userguide.md)

## 0.6.0 (3 December 2026)

Needs gds2palace 0.13.0 or newer, as 0.5.0. The npn emitter contact needs a stackup newer than gds2palace 0.13.1;
with an older stackup the thermal export works as before, without it.

### New

**npn emitter contact in the thermal export.**  
An npn13G2's emitter is connected to Metal1 directly over its emitter window, without a contact. The thermal export
now draws the emitter windows on `EMITTER_CONTACT`, so the heat also flows through that connection into the wiring.
An npn13G2 with 8 emitters then comes within about 1 % of the thermal resistance of IHP's transistor model (8 % above
without it). Needs a gds2palace stackup newer than 0.13.1. [Reference](REFERENCE.md)

**Remove Region.**  
A button in the Region details (and EM > Region > Remove Region) removes the EM region box, all pieces of a split
region. It also deletes the ports made at the box's edges and cuts (it asks; Yes is the default), since without the
box they no longer sit on an edge. Ports drawn by hand stay. [Reference](REFERENCE.md)

**Headless: renumber ports, cell size.**  
The command line interface can now renumber a port (`renumber_port`, as Move Up / Move Down in the panel), and
`status` gives the cell's bounding box. [Reference](REFERENCE.md#headless-use-scripts-ai-agents)

**Check for Updates.**  
EM > Check for Updates... (or the button at the bottom of the panel) tells you whether a newer release is out, what
changed, and how to update. It installs nothing. [Reference](REFERENCE.md)

### Fixes

**The panel after deleting the region box by hand.**  
After the EM region box was deleted with Del (or Undo), the panel still showed the old proposed ports, and Create
Proposed Ports drew them on the edges of the deleted box. The panel now checks again after such a change, and before
any table action. Deleting the region's entry in the Layers list leaves the box in the layout, and the export still
uses it: the Region line now warns that it is not shown. [Reference](REFERENCE.md)

**Up-to-date advice for model scripts with old ports.**  
After a re-export, the warning about model scripts with other ports told you to choose "Continue with the script"
in setupEM, a question setupEM no longer asks in most cases. It now says what to do for the script you have: a
script linked to the export (made by Create Model from it) takes the new ports when you open the export in setupEM;
any other script via File > Edit *.py model in place. [Reference](REFERENCE.md)

**PDK devices without the PDK library.**  
When KLayout starts without the IHP PDK (no SG13 menu), it lists the PDK cells as `<defunct>SG13_dev...`. The
transistors were then missing without a word: no heat sources in the thermal export, "not supported" in the EM
Devices line. Now they are read as saved in the layout, and the Devices and Sources lines warn that the PDK library is
not loaded. [What can go wrong](userguide/klayout_em_export_userguide.md#transistors-and-resistors)

## 0.5.0 (29 November 2026)

Needs gds2palace 0.13.0 or newer.

### New

**Datatype per stackup layer.**  
A stackup can name the datatype of a layer, e.g. a metal on 68/20 and its via on 68/44. The export, checks, ports,
ground marks and clean-up tools read each layer from its datatype. IHP stackups work as before.
[Reference](REFERENCE.md)

**Metals computed from other layers.**  
A stackup can compute a metal, e.g. Metal1 as 8/0 NOT 8/24 to cut slits. The checks now trace such a metal: a click
on the 8/0 frame marks Metal1 as ground, and the slits separate the pieces. Remove Dummy Fill and Merge Metal work on
8/0 and never touch the slits. [Ground checks](userguide/klayout_em_export_userguide.md#checks-ground-and-short-circuits),
[dummy fill](userguide/klayout_em_export_userguide.md#dummy-metal-fill)

**xschem symbol and testbench.**  
For ngspice and Xyce, Create Circuit also writes an xschem symbol and a starter testbench with the PDK models.
`examples/cascode/xschem` has a finished one. [Using it in xschem](userguide/klayout_em_export_userguide.md#using-it-in-xschem)

**Pins named after your nets.**  
Circuit pins take the names of the text labels on the metals (`Cas_in`, `Cas_out`), else `port<N>` as before. The
pin order is unchanged. Export again to get the names.

**MOS capacitors and the varactor replaced by ports.**  
moscap_n, moscap_p and SVaricap are replaced like transistors; Create Circuit adds their PDK models.
[Transistors and resistors](userguide/klayout_em_export_userguide.md#transistors-and-resistors), [limits](userguide/klayout_em_export_userguide.md#limits)

**SG13CMOS5L with IHP's own PDK.**  
Tested with IHP-Open-PDK's `ihp-sg13cmos5l` and its `SG13_dev` library.

### Changed behaviour

- Thermal: the polysilicon heads of resistors now carry heat to the contacts (on `HEAT_RESISTOR`). Lower thermal
  resistance, e.g. about 40 % for a 0.5 × 0.5 µm rhigh. [Heat sources](userguide/klayout_em_export_userguide.md#heat-sources)

### Fixes

- Thermal export with a stackup without the devices' heat source layer (e.g. an interposer) was refused even
  without devices.
- rf MOSFETs from IHP's current PDK were refused ("pin ... has no name").

## 0.4.0 (16 November 2026)

Needs setupEM 0.18.4 or newer for Ctrl+S after Open in setupEM.

### New

**Faster with large layouts.**  
Closing the EM panel switches EM off, and a layout opened for other work is not checked until you start an EM
setup. The checks themselves are faster, e.g. 3.5 s instead of 12.9 s on a 10 MB PA layout with fill.

**Create Circuit: the EM model carries its thermal noise.**  
A noise figure through the circuit now includes the loss of the EM structure. Needs an snp2le that can add it;
otherwise the netlist header says so. [Create Circuit](userguide/klayout_em_export_userguide.md#back-to-the-circuit-create-circuit)

**Create Circuit for Xyce: valid noise results.**  
Uses snp2le's Xyce format, so the fit's resistors are noiseless in Xyce as in ngspice. With an older snp2le the
netlist header says that noise results are not valid.

### Fixes

- An exported EM model opened in KLayout advised Undo Replace, which would have deleted its device ports.
- Relative paths in a `.simcfg` or `.tsimcfg` were read relative to KLayout's start folder, not to the file.

## 0.3.2 (13 November 2026)

### Changed behaviour

- A short circuit at a via port and ground at a region cut are judged near the port (within 10 µm). A winding
  grounded at its far end is now a signal at the cut and gets a proposed port.

### Fixes

- A port wall without in-plane ports stayed in the export, and gds2palace stopped ("port wall ... has no port").

## 0.3.1 (11 November 2026)

Split regions with port walls need gds2palace 0.10.1 and setupEM 0.18.1 or newer.

### Fixes

- Stackups with `Type="Conductor"` (another case, e.g. PCB stackups) found no metals and the panel failed.

## 0.3.0 (10 November 2026)

First version in KLayout's package manager (Tools > Manage Packages). Needs gds2palace 0.10.0 and setupEM 0.18.

### New

**Split a large region into pieces.**  
Several region boxes that share edges are simulated as separate models and joined in setupEM; after a change, only
the changed pieces run again. [Splitting the region](userguide/klayout_em_export_userguide.md#splitting-the-region-into-pieces)

**Port walls.**  
Create Proposed Ports with "as port walls" puts calibrated in-plane ports where lines cross the region edge.
[Port walls](userguide/klayout_em_export_userguide.md#port-walls-calibrated-ports-at-the-cut)

**Thermal export (experimental).**  
Transistors and resistors as heat sources for setupThermal, with instance names from LVS.
[Thermal simulation](userguide/klayout_em_export_userguide.md#thermal-simulation)

**Draw Region and Ground tools.**  
Drag a rectangle as the region box (Shift+drag adds a piece); click a metal to mark it as ground.

**Devices and ports tables.**  
Replace or put back only the selected devices; renumber ports from the right-click menu. Only devices inside the
region box are listed.

**Examples and FAQ.**  
`examples/` has the cascode of the user's guide and a split region with port walls.

### Changed behaviour

- The EM menu is ordered by workflow step; the EM tool icons show only while the EM panel is open.
- Create Circuit presets the PDK folder, the EM result and the Python with snp2le.

### Removed

- Opening an export in EMStudio; the Linux edition of the user's guide.
