# klayout_em_export reference

Everything the plug-in does, in workflow order, with the exact rules. To learn the flow, start with the
[user's guide](userguide/klayout_em_export_userguide.md).

## Usage: EM panel and EM menu

The **EM panel** is docked at the right of the main window (opens at startup; menu **EM > EM Panel** brings it
back). It is a checklist in workflow order: each step is one line with a status mark (OK, warning, error) and a
summary; the arrow shows its details and buttons.

- **Stackup** of the current layout (details: Change...). A warning here means a metal or via whose height is given
  by a variable in the stackup file: the plug-in cannot place it, so it is left out of the nets, the ground and the
  port directions.
- **Region**: what the export uses right now, following the selection: the bounding box of the selection, else
  the EM region box (layer 800/0), else the whole cell. A selection of port shapes only does not count (details:
  Mark Region from Selection, Draw Region, Split Region, Remove Region).
- **Ground**: the ground net, traced through the vias, and the bumps between a die and an interposer, in the EM
  region box (or the whole cell). It is checked on every refresh (a very large region: Run Checks in the details). A layout without EM setup (no region box, no
  shapes on the port layers in its cell, no ground marks) whose stackup is only the last one used is not checked:
  Ground and Devices say "not checked: no EM setup in this layout yet" until the stackup is chosen, a region or port
  is drawn, or Run Checks is pressed. A closed panel (EM switched off, also at the next KLayout start) checks
  nothing; EM > EM Panel opens it again.
  - The ground is found from the via ports: of the nets at both ends of the via ports, the one most ports reach (on
    a tie, the larger one). Which end is from and which is to does not matter.
  - Details: **Mark Selected** marks the selected metal shapes as ground instead (stored in the layout); **Mark at
    Click** starts the **EM Ground** tool (toolbar, EM menu): a click marks every traced metal drawn under it,
    through the hierarchy, Shift+click unmarks the shapes under it; **Use
    Ports** forgets the marks, **Show in Layout** outlines the ground net.
  - Only wiring is traced: the stackup's conductors above the device level, connected by the vias between
    vertically adjacent metals (from the stackup's z positions). Activ, Cont, resistors and the PEC sheets are left
    out, so a transistor or resistor is an open circuit here. Ground that is joined only outside the region shows
    up as separate pieces.
- **Devices**: PDK transistors (npn13G2, npn13G2L, npn13G2V, nmos, pmos and their HV and rf variants), resistors
  (rsil, rppd, rhigh), MOS capacitors (moscap_n, moscap_p) and the HV varactor (SVaricap) found in the cell, and
  whether they are replaced by ports. Recognized as SG13_dev pcells, or
  as static device cells: exported from Cadence (`<device>_CDNS_<number>`) or saved without pcell context
  (`<device>$<number>`, e.g. after a fill tool). These have the same pins but no parameters: a resistor's value
  comes from its label, an npn's size from its `Ae=Nx*Ny*we*le` label, a MOSFET's w, l and ng from its drawn gates
  (GatPoly over Activ; Value says "from the drawn gates"); any other static device without a parameter label is
  not replaced ("no parameters"). A pin drawn twice (identical shapes) counts once. The reference plane is at the pcell's pins: the device model
  (circuit simulator) covers the device up to its pins, the EM model everything from there on.
  - With an EM region box: only the devices reaching into it (all pieces of a split region) are listed and
    replaced; without one, those of the whole cell. The CLI's `devices` command does the same (`whole: true` for
    the whole cell).
  - Right-click in the device table: **Replace N Selected** / **Undo Replace of N Selected**, for the selected
    devices only (a selected resistor whatever include resistors says). An unreplaced device is simulated as its
    drawn metal and is not in Create Circuit's wrapper.
  - **Replace All** adds, in the layout and tagged (GDS property 202): one `REF_FOR_TRANSISTOR` patch per device,
    under its pins (their bounding box + 0.2 um; separate for devices side by side; the Devices step and the export
    checks warn if two patches touch), and one via port per terminal from the pin's metal down to that patch, along
    the full pin: one port for the whole terminal (e.g. all emitter fingers). **Undo Replace** removes them again.
  - The export removes the replaced devices' own shapes below their pins: below Metal1 everywhere (Activ, Cont,
    poly, implants), and under a pin on a higher metal also the wiring down to Metal1 (the npn emitter pin is a
    Metal2 strip on one Metal1 island per finger, joined by Via1: islands and Via1 go, the emitter port runs from
    Metal2). The device's other metal stays; your own shapes are not touched.
  - nmos/pmos: their pins are unnamed (nmos) or missing (pmos), so source and drain are the device's Metal1 strips
    along the gate fingers, alternating S, D, S, ... from the left in the cell's own coordinates. A terminal on
    several fingers is one port with one line per finger: the elements of one port, in parallel. The gate pin is
    poly, below Metal1: the gate port goes on your Metal1 gate contact, found by tracing the poly from the gate
    through Cont, and the export removes that traced poly and those contacts (their resistance belongs to the
    device side).
  - Ports with several lines (multielement ports) need gds2palace 0.9.3 or newer: it
    makes them one Palace lumped port with parallel elements. Older gds2palace versions use only one of the lines.
  - Resistors: **Replace All** replaces them too while **include resistors** is ticked (the default). A replaced
    resistor gets two via ports, PLUS and MINUS, from its Metal1 heads down to its own REF patch; the export removes
    its body, contacts and implants. PLUS is the head with the lower coordinate along the resistor in the cell's own
    coordinates (the pins have no names). A resistor of several segments is not replaced. Unreplaced resistors stay
    layout: the stackup models them as sheet resistors of the drawn size, and their R comes out too low, see below.
    Capacitors (cmim) and inductors are never replaced.
  - Why resistors should be replaced: the PDK computes R = Rsh·l/(w + Δw) + 2·rz/w (pcell formula and SPICE models
    agree). Δw changes the width only (rsil +0.01 µm, rppd +0.006 µm, rhigh −0.04 µm), and rz is a contact end
    resistance (rsil 4.5 Ω·µm, rppd 35 Ω·µm, rhigh 80 Ω·µm per end) that no drawn sheet carries. The gds2palace sheet
    has the drawn l × w and the nominal Rsh: the width offset is missing, and of the end resistance only what the
    Cont vias contribute is there. Both are fixed amounts, so physically small resistors are affected most (narrow:
    width offset, short: end resistance). Palace at 10 MHz, PDK cells as drawn (`tests/resistor_palace/`): rhigh
    0.655 × 1.245 µm −13 %, rppd 1 × 1.665 µm −12 %, rhigh 0.5 × 4.29 µm −10 %, rhigh 2 × 1.325 µm −9 %, rsil
    0.5 × 2.33 µm −2 %, rsil 2 × 13.06 µm −0.2 % (for rsil, the Cont vias happen to cover most of the end
    resistance). An unreplaced resistor makes the **Devices** line a warning.
  - The port map names the device and terminal of these ports, for connecting the `.snp` to the device models.
  - A terminal whose net (traced through the vias from its pin) holds only the device's own metal is reported as
    not connected to any wiring, in the Devices step and in the export dialog: it floats in the EM model, e.g. when
    the wiring to the device was cut.
  - A replaced device with only some of its ports in the EM region (or the selection) is reported in the Devices step, in
    the export dialog and in `export_checks` of the headless `status` and `export`: Create Circuit can't put it back.
  - A PDK cell drawn in another size than its parameters `w` and `l` say is reported in the Devices step, in the export
    dialog and in `export_checks` of the headless `status` and `export` (for a split region in `warnings`): `cmim`,
    `rfcmim`, `rsil`, `rppd`, `rhigh`. The PDK's callbacks can redraw such a cell when a file is opened
    ([IHP-Open-PDK issue 1129](https://github.com/IHP-GmbH/IHP-Open-PDK/issues/1129)); with the parameter `Calculate`
    set to `C` (resistors: `R`), they leave `w` and `l` alone. Not checked: static cells (no parameters) and resistors
    with two or more bends, whose stripes the PDK shortens on purpose. The headless commands with `pdk` don't run these
    callbacks: the cells have their stored size there.
  - Recognition uses the IHP PDK library (SG13G2 or SG13CMOS5L) loaded in KLayout. Without it, KLayout keeps the
    PDK cells as they were saved and lists them as `<defunct>SG13_dev.npn13G2`: the plug-in reads them like static
    device cells, with their saved geometry and stored pcell parameters (the label `Ae=...` if none are stored).
    The Devices line and the Thermal Sources line then warn "N read without the PDK library (SG13_dev not
    loaded)"; the CLI gives `missing_library` per device. A layout without IHP devices or KLayout technology gets
    the generic technology: no device support (tooltip of the Devices line).
- **Ports**: one table with the ports of the cell and the ports proposed where the EM region box cuts conductors.
  - Columns: number and layer in the layout, the port, its number in the export (and the `.snp`; "outside" if it
    is not in the region), and its status: ok, its problems (incomplete, layers not drawn at the port, short
    circuit: both ends on one net), "proposed", "same metal as ..." or "cut without ground".
  - After an export, the table shows the ports as they are in the settings file (`.simcfg`), so also what you changed in
    setupEM or setupSim: save it there, and the table follows. The tooltip says what is different in the layout. A port
    that you removed there is grey, "removed in the model"; right-click > **Use in the Model Again** brings it back with
    the next export.
  - Click a row to highlight it in the layout (a marker, not a selection: a selected port would become the
    export region); double-click to edit a port, or to create the port at this cut; right-click for Settings, Delete or
    Create, and for one port **Move Up** / **Move Down** (a swap with the neighbouring number) or **Set Number...**
    (to that number, the ports in between shift by one place; the stackup's own layers in 201..299 are skipped).
    The shapes move to the new layer with their settings and device or cut tags, in every cell.
  - **EM Port tool** starts the tool. **Create Proposed Ports** adds a via port on each signal conductor the EM
    region box cuts: a zero-width line on the box edge, from the signal metal to the ground metal at the cut (the
    closest in height), from = lower, to = upper, direction Z, Z0 50 Ohm. Where the ground metal is narrower than
    the cut conductor, the port is as long as the ground metal (its longest piece under the conductor). The export cuts the metal there, so the
    port sits exactly on the cut. These ports are tagged (GDS property 201 = "boundary"); if the box is moved,
    they are reported as no longer on the edge. Proposals need the EM region box, since the ports are drawn in
    the layout. A metal that covers a whole side of the box (the cut is as long as the side) is a plane, not a port
    candidate, marked as ground or not. A cut metal on the ground net counts as ground only if it is joined to the
    ground metal at the cut near the cut (within 10 µm or the cut's length); joined only further away (a winding
    grounded at its other end) it is a signal and gets a proposal. The same rule decides a via port's short circuit. With **as port walls** ticked, the proposed ports are in-plane ports on the cut metal instead,
    pointing into the region (direction X, -X, Y or -Y), for a gds2palace port wall on that side. They need
    ground metal reaching that side of the box on any metal, also the cut metal itself (a coplanar line); a via
    port needs ground on another metal at the cut.
  - **One port per piece of metal.** The box often cuts one piece of metal several times: a supply plane at two sides, or
    metal around a corner of the box. Cuts of one metal that meet at a corner, and cuts that metal joins close to both of
    them (within 10 µm or the length of the cut), get one proposal, at the longest cut that does not cover a whole side.
    The other cuts are listed below it, "same metal as the cut above". A line through the region or an inductor still
    gets a port at each end: cuts at opposite sides are never joined directly.
    - To choose the cut, double-click it. The other cuts then say "same metal as port N" and are not proposed any more;
      **Create Proposed Ports** makes the ports for the rest.
    - Right-click a cut whose metal has a port already: **Move Port N Here** moves the port (same number, Z0 and
      excitation; direction and layers fit the new place), **Create Port Here** adds a second one. A wide bend close
      to a corner looks like a plane to the plug-in: it needs this second port. Move is grey if the port has several
      shapes, lies in another cell or belongs to a device.
    - Cuts between the pieces of a split region are not joined: each line needs its port there.
  - **EM Port tool at a cut**: a click on a signal cut at the edge of the region is a double-click on its row. The metal
    goes on outside the region, so there is no metal edge to find; the tool takes the cuts from the open panel. Of several
    visible metals cut at the same place it takes one that can get a port, the topmost first.
  - Ports drawn with KLayout's own tools appear on **Refresh**.
- **Export for EM...** and **Open in setupEM** (the last export of this layout, without exporting again; the button
  names the program that you chose at the last export). The plug-in remembers the last export of each layout. If it
  remembers none, or its files are gone, it takes the newest export in the layout's folder that was made from this
  layout, by the `source` in its port map (thermal exports: thermal map). So an export made with the headless interface
  is found too: here, in Create Circuit, in the Ports table and in the export dialog. One in another folder is not.

The same steps are in the **EM** menu in the menu bar, in workflow order (the tools are in the toolbar too; a
tool's how-to is its tooltip and, while it is active, the status bar):

- **EM Panel** (the EM tools are in the toolbar while the panel is open; closed, their icons go and the menu keeps
  them)
- **Stackup...**; **Clean Up Layout** > Remove Dummy Fill, Fill Density Holes and Merge Metal
- **Region** > Draw Region Tool, Region from Selection, Split Region Tool, Remove Region, Import Pieces from an
  Export...
- **Ground** > Ground Tool, Mark Selected as Ground, Use Ports (Forget the Marks)
- **Ports** > Port Tool, Port Settings..., Port Overview
- **Export for EM...**; **Open Last Export in setupEM** or **in setupSim**; **Create Circuit from EM Result...**
- **Thermal** > Export for Thermal..., Open Last Export in setupThermal or in setupSim
- **Check for Updates...** (also a button at the bottom of the panel): compares the installed version with the
  latest release (the GitHub release tag of VolkerMuehlhaus/klayout_em_export) and says how to update: Tools >
  Manage Packages, tab Update Packages, or for a development checkout (a `.git` folder in the package folder) git,
  never the package manager. The changes since your version are under Show Details. It installs nothing and sends
  only the plug-in's name and version. The Salt Mine may list a new release a little later than GitHub.

In detail:

1. **Stackup...**: the stackup XML for this layout (gds2palace for Palace, gds2openEMS for openEMS). It is chosen once and used by every step. It
   is stored in the layout (meta info, saved with it) and as the default for other layouts. The port dialog and the
   export dialog show it and can change it too. Until you choose one for a layout, the plug-in takes the stackup that
   chiplet_xml_composer saved with it (an assembly of dies), else that of your own setupThermal / setupEM file for it (a `.tsimcfg` / `.simcfg` next to it with this GDS file), else the
   last one you chose; then the Stackup row says "last used, not chosen for this layout". For an IHP layout, the
   Stackup row warns when the layout draws wiring metals (Metal1 to TopMetal2) that the stackup does not have, e.g.
   an SG13G2 layout with a stackup of another technology: their shapes would be left out of the model.
   - **Clean Up Layout > Remove Dummy Fill** (once, if the layout has fill): removes the dummy metal fill of the
     current cell, one undo step. Process independent, told by what it is, not by datatype or cell names: a shape
     on a conductor or sheet layer of the stackup (any datatype) that floats (merged with the drawn metal of its
     layer, its Datatype in the stackup or else datatype 0, it touches no via of the stackup, no label, no port and
     no device or PDK cell; other datatypes such as no-fill markers are no metal and are left out) and whose size
     repeats at least 20 times among the floating shapes. Drawn metal is judged more carefully: a drawn shape
     touching a shape of another datatype stays. Vias and via arrays are never removed: via layers are not searched,
     and a datatype that the stackup names for another layer (a via on 68/44 next to the metal on 68/20) is not
     either. A fill tile cell
     loses the placements that are fill; a cell left empty or unplaced is deleted. On a 60 GHz PA: 68,312 fill
     shapes in about 14 s, on a 180 GHz PA 617,659 (all of its fill, Activ included) in about 60 s.
   - **Clean Up Layout > Fill Density Holes and Merge Metal** (once, before ports): fewer edges to mesh and fewer
     polygons for the checks, in the current cell, one undo step (Edit > Undo). Per metal layer of the stackup
     (conductors and sheets, not vias): the repeated small openings that density rules put into wide metal
     (cheesing; a hole size found at least 20 times, in any shape) are filled, other holes stay; then the cell's
     own shapes are merged with the fill, together with the metal of plain subcells placed at least twice (via
     stacks, MIM capacitors: their pads merge into the lines) or holding filled holes (a cheesed plane in a cell of
     its own). Devices, PDK pcells, cells placed once otherwise, cells also placed elsewhere, vias, texts and shapes
     with properties stay as they are. On a 60 GHz PA: 2899 -> 387 metal polygons. Once saved, the change stays:
     such a layout must not go to tape-out (the fill breaks the density rules).
2. **Ports > Port Tool** (toolbar "EM Port"): click a metal edge to create a via port, a zero-width line
   along that edge; Shift+click into the gap between two shapes of one metal to create an in-plane port, a box that
   bridges the gap. The edge or gap under the cursor is highlighted first. Only metals visible in the layer panel
   are picked (a hidden group hides its layers); when the only edge or gap under the cursor is on a hidden layer,
   the status bar says so. The port dialog still offers every metal drawn at the port. The shape goes on the next
   free port layer (port number = layer - 200), then the port dialog opens; Cancel removes the shape again.
3. **Ports > Port Settings...**: the same dialog for selected port shapes (layers 201..299, datatype 0; from the tool or
   drawn with KLayout's own tools): direction, from/to layer (via port, Z/-Z) or target layer (in-plane port), Z0
   and excitation.
   - Shows which stackup metals are drawn at the port and offers only those, unless "offer all stackup metals" is
     ticked. A via port made with the EM Port tool starts with from = the clicked metal, to = the next metal below
     it at the port (a via port must not pass through a metal); without one below, the next metal above.
   - The settings are stored on the shape as GDS property 200, e.g. `port:dir=-Z;from=Metal3;to=TopMetal2;z0=50;v=1`,
     so they are saved with the layout.
   - For a port that is in the last export, the dialog shows the values of the settings file (`.simcfg`). What you set here
     is in the model with the next export.
4. **Ports > Port Overview**: all ports of the current cell with their settings and problems.
5. **Region > Region from Selection**: draws the bounding box of the selected shapes on layer **800/0**, replacing an
   earlier box. Saved with the layout, it gives the same region on the next export. Selected instances count with
   all their shapes.
   - **Region > Draw Region Tool** (toolbar "EM Region", button Draw Region in the Region details): drag a rectangle in the
     layout, it becomes the EM region box, on the grid; the size shows in the status bar while you drag. Shift+drag
     adds one more box, a piece of a split region. A plain drag over a split region asks before it replaces the
     pieces. Easier than a selection when the region should not follow shapes, or when a click only selects a
     whole instance.
   - Both put the box into the cell shown. After Descend into an instance, that is the instance's cell, and the
     export then takes that cell too; the status bar says so.
   - **Region > Remove Region** (button in the Region details): removes the EM region box, all pieces of a split
     region, in one undo step. The ports made at its edges and cuts (tagged "boundary", see Ports) would no longer
     lie on an edge: a via port would sit in the middle of a line, a port wall port on no wall. So it asks, and
     **Yes** (the default) deletes them too; **No** keeps them. Ports drawn by hand are never deleted. With the box
     already deleted by hand, it offers to delete the ports left at its old edges.
   - Deleting the box by hand (Del), Undo, or moving a port shape: the panel checks again after the change. Before
     a table action (Create, Settings, Delete, renumber) it checks that the region and the ports are still those of
     its last check; if not, it updates the table first and does nothing, so nothing is drawn on the edge of a box
     that is gone. Edit > Layer > Delete Layer on 800/0 deletes the box with its layer; the panel notices that too.
   - Deleting or hiding the 800/0 entry in the Layers list does not delete the box: the export still uses it. The
     Region line then warns "NOT SHOWN". Remove Region deletes the box; Add Other Layer Entries (right-click in the
     Layers list) shows it again.
6. **Export for EM...**: one dialog with everything about the export, then one click.
   - With a selection: "Selected shapes only (+ connecting vias and ports)", the default, exports just the selected
     shapes, uncut. It adds what is easy to miss when selecting: the vias that land on two selected metals, and the
     port shapes that touch selected metal; the dialog lists what was added. "Everything inside the selection's
     bounding box" exports all stackup layers inside that box, cut at the box. Selected instances count with all
     their shapes.
   - Without a selection: everything inside the box on layer 800/0, else the whole cell.
   - Stackup (Change...), output GDS (Browse...; default `<layout>_em.gds`, then the last output of this layout). For
     `<cell>.layout.room` of [Door](https://github.com/IHP-GmbH/Door), the default is `<cell>_em.gds`, or
     `<cell>.layout_em.gds` if the short name is the export of another layout.
   - Datatypes: the GDS datatypes exported, those of setupEM's `.simcfg` for this export and of your own
     setupEM / setupThermal files for the layout together, else 0 (e.g. 0, 4, 35 for copper pillars on 41/35).
   - The ports with their problems. Ports without complete settings are exported as shapes but left out of the
     `.simcfg`, because setupEM cannot load them. Only the stackup's layers are exported; the others are dropped.
   - "Open in": setupEM or setupSim (the program of [gds2sim](https://github.com/VolkerMuehlhaus/gds2sim)). The next
     EM export proposes the same program; thermal exports remember their own. The plug-in finds the program on the
     `PATH`, otherwise it asks once where it is. The `.simcfg` is written next to the GDS. If the program ends at once with
     an error code, the plug-in says so after 2 s. For openEMS there is no program to open: write the gds2openEMS model script
     yourself from the exported GDS and the `.simcfg`'s `ports`. Use an openEMS stackup (gds2openEMS, never a
     gds2palace one), and don't replace devices: device replacement (ports to `REF_FOR_TRANSISTOR`) is for Palace
     only. The plug-in does not check this.
   - Ports are numbered without gaps in the export: the complete ports 1..N in layout order, then the incomplete
     ones. The `.simcfg` and so the `.snp` use these numbers, the exported GDS the port layers 201.. in that order
     (without the stackup's own layers in that range, e.g. SUBGND on 210 or 250); `<name>_portmap.json` maps them
     back to the layout's port numbers (the dialog shows the map when numbers change). Reason: after Palace,
     `combine_extend_snp` takes the highest port number as the port count and fills missing ports with |S| = 1.
   - Exporting again updates an existing `.simcfg`: the GDS file, stackup, cell and ports are set, everything
     else (frequencies, mesh, ... saved with setupEM's Save Config) is kept. New ports in the layout are added, deleted ones
     removed.
   - Ports that you changed in setupEM or setupSim stay as they are there: direction, layers, Z0, excitation, a removed port,
     or one that you completed there. The status line says how many. Save your changes there before you export.
     - If you change the same value of the port in the layout after that, the newer value of the layout is taken. Other
       values of the port stay. A removed port comes back when you change its settings in the layout.
     - Port numbers always follow the layout. A port is recognised by its shapes, also after Renumber Ports; if it was
       moved, by its port layer.
     - The exported GDS has the same ports as the `.simcfg`. Your own layout is not changed.
     - A split region: each piece keeps the changes in its own settings file. The ports at a cut are always those of the
       layout, and a removed port comes back, because the joined result needs all ports.
     - setupEM up to 0.28.0 saves port changes only in the model script. The plug-in takes them from there if the script
       was saved after the last export and after the `.simcfg`, and if its ports are written out, as setupEM writes them.
   - Other `.simcfg` files next to the export that read the same layout (e.g. a variant with a finer mesh, or for
     openEMS) are updated too. They get the new ports of the layout, and each keeps the port changes that you made in it.
     They also get the stackup, the cell, the datatypes and the port walls, each only if it was that of the previous export;
     port walls only for Palace and Elmer models. Everything else is kept. Not touched: the files of a split region's
     pieces, a copy of a split region's file, and a file that was not there or not updated at the last export and has
     other ports. The status line lists the updated files, and those with older ports. Headless: `variants` in the result
     (`updated`, `left`).
   - Port walls: every side of the region with an in-plane port on it (made with **as port walls**, or drawn by hand)
     gets `PORTWALL` in the `.simcfg`'s `boundary`; the other sides keep their value (`ABC` in a new file). A side
     with `PORTWALL` but no in-plane port any more loses it: it gets the boundary, `margin` and `air_around` of the
     other sides (setupEM sets 0 on a port wall), and its `port_wall_extension` / `reference_plane_shift` entries
     are removed.
   - After the export, press Create Model in setupEM or setupSim: the model script still has the ports of the export
     before. setupEM continues with the script or asks "Continue with the script" or "Start from the config": both take the
     new ports, the choice is only about the other settings. setupSim writes the script again.
   - A script that no settings file belongs to, e.g. one written by hand, keeps its old ports. The status line names it
     ("old ports: my_line.py") if it reads this GDS and its ports differ (number, layer, direction, from/to/target; not
     excitation or Z0). To update it: File > Edit *.py model in place, then Update from it in the bar below the menu.
7. **Create Circuit from EM Result...**: after the Palace run, the EM result with the PDK devices put
   back, for ngspice, VACASK, Xyce or Spectre; see [Circuit wrapper](#circuit-wrapper-ngspice-vacask-xyce-spectre).

**Backup of the original layout:** before the plug-in first changes a layout that holds none of its data (no meta
info of the plug-in, no port settings, device or boundary tags, no EM region box), it copies the layout file as it is
on disk to `<file>.bak`, e.g. `core.gds.bak` - never over an existing `.bak`, so the oldest original stays. Saving the
layout afterwards writes the EM setup into it; the `.bak` is the file to pass on. KLayout can also keep backups of
every save (File > Setup > Application > General, number of backup files).

Remembered in `~/.klayout_em_export.json`: the last stackup, the last port settings (a port without settings of
its own takes their direction, Z0 and excitation, not their layers), where setupEM is,
whether to open the export (`open_setupem`, `open_with`; `open_setupthermal` for the thermal export), the Create Circuit choices (Python with snp2le, PDK folder, simulator); and per layout file its stackup, last export and ground marks. These are also stored in the layout
itself (saved with it), but storing them does not mark the layout as modified, so the settings file keeps them
when the layout is closed without saving. If `setupEM` is not on the `PATH` that KLayout sees, the plug-in asks once for the program (e.g.
`<venv>\Scripts\setupEM.exe`, `<venv>/bin/setupEM`).

## Thermal export (setupThermal)

Experimental: it needs gds2palace 0.13.0 and setupEM 0.18.4 or newer, and a stackup with the heat target layers
`HEAT_TRANSISTOR` and `HEAT_RESISTOR` (without them every heat source sits in Activ and the devices come out too
cool). Resistor temperatures are not validated yet.

**EM > Thermal > Export for Thermal...** exports the same region as a model for setupThermal / gds2palace's
Elmer thermal mode. In the EM panel, switch to the **Thermal** tab at the top: it shows the heat sources of the
region with their layers and schematic names, the LVS database, and the boundaries of the last thermal export, with
**Export for Thermal...** and **Open in setupThermal** (or setupSim, as last chosen) below (the EM steps, which a thermal model does not need, are
hidden; device replacement is not needed for it). The export writes:

- the layout with the devices as drawn (their metal, contacts and vias conduct heat); EM ports and REF patches
  are left out;
- one heat source per transistor and resistor: its heat area as drawn by the PDK (IHP: the `HeatTrans` and
  `HeatRes` shapes of the device), on a marker layer of its own from 201 upward (skipping the stackup's layers), in
  the z range of `Activ`. PDK versions before these shapes (March 2025 and older) draw none: then the export
  derives the same rectangles from the device's layers, as the PDK does (npn emitter windows grown by 0.05 µm,
  resistor bodies, MOS gates). Only a device with neither gets its bounding box, which the dialog and the panel
  list;
- each resistor's polysilicon outside its heated body (the heads under the contacts, without the contacts'
  footprints) on `HEAT_RESISTOR`, as plain unheated shapes: it joins the body to its contacts. Only with a stackup
  that has `HEAT_RESISTOR`; needs gds2palace 0.13.0 or newer (an older one rejects the contacts passing through
  it). The thermal map lists its area per device (`unheated_poly_um2`);
- each npn13G2's emitter windows (EmWind) on `Cont`, next to the drawn contacts: the emitter's direct connection
  to Metal1 (IHP's LVS deck; the layout has no Cont there). With a stackup that still has `EMITTER_CONTACT`
  (gds2palace 0.13.2 and 0.13.3), on that layer instead. npn13G2L and npn13G2V connect their emitters through Cont,
  which their layouts draw. The thermal map lists the area and the layer per device (`emitter_contact_um2`,
  `emitter_contact_layer`);
- Activ.mask (1/20) with Activ: IHP's npn cells draw the silicon around each emitter there. The technology module
  names the datatypes the thermal export always keeps (`THERMAL_PURPOSES`, IHP: 0 and 20), together with those of
  the setupThermal files;
- `<name>.tsimcfg` for setupThermal (all powers 0 W until set) and `<name>_thermalmap.json`, which says which
  device each heat source layer belongs to, and which layout it was exported from (`source`: the file, its cell,
  size, time and SHA-256, the region; chiplet_xml_composer checks it before it merges the exports of an assembly's dies). For each npn it also gives a footprint (`footprint`), the rectangle
  that replaces the device's heat shapes in a coarse thermal model of a large region (gds2palace's
  `device_heat_sources = 'coarse'`): the `TRANS` rectangle the PDK draws around the transistor, on `Activ`, or,
  without `TRANS`, the heat area's bounding box grown to at least 5 µm. The GDS and the `.tsimcfg` are the same
  with and without it. The export lists footprints from that fallback, footprints cut by the region and footprints
  that overlap or touch (the tooltip of the heat sources and the `footprints` of the headless result).

**Instance names from LVS.** The powers of the devices come from your circuit simulation, per schematic instance.
Choose the LVS database (`.lvsdb`, Thermal tab: Names, or the
export dialog) of KLayout's LVS of this layout against your schematic (IHP's deck
writes it), and each heat source gets the name of its schematic instance in the thermal map: `Q1`, `Xcore.Q1` for
a device in a subcircuit. setupThermal's **Load powers...** then sets the powers from a file of your simulation, one
line per instance (`Xcore.Q1, 2.5m`). LVS may have been run on the exported cell or on a cell that contains it
once. A heat source without a matching LVS device keeps no name, and the export lists it.

**Your own heat sources and boundaries.** Markers you drew yourself for setupThermal stay on their layers: the
layers your setupThermal file for this layout uses (a `.tsimcfg` next to it with this GDS file), and shapes without
EM port settings on 201..299. Their rows (power, temperature, target layer) go into the exported `.tsimcfg`, and the
export's own layers skip their numbers. EM ports and thermal markers can share one layout when their layer numbers
differ: EM ports on 201..299, thermal markers e.g. on 401..499, which no stackup in these repositories uses.

Boundaries (constant temperatures) are chosen in setupThermal. The region outline is on the first marker layer
(201); the first export puts a placeholder boundary there, a constant temperature (300 K) without a target layer.
setupThermal lists it as "region outline: choose the target layer" and does not build the model until you choose
the stackup layer where the temperature is fixed (e.g. the substrate backside). An export again keeps setupThermal's settings, the boundaries, and the power and instance name of
every device still in the region. Other `.tsimcfg` files next to the export that read the same layout are updated too, if their
heat sources are those of the previous export: the sources move to their devices' new layers, with the powers and
fixed temperatures of each file; a new device gets 0 W. A file with other heat sources is not changed, and a message names it. Headless: the CLI command `export_thermal` (`lvsdb` for the names, `resistors`: false to leave the resistors out).

**Resistors as heat sources** (the check box under the panel's Sources step, or **EM > Thermal > Resistors as Heat
Sources**; on by default, remembered per layout). The Sources table and the export follow it. Switch it off for a chip
with many resistors of little power: they then get no heat source and their polysilicon is not drawn; their metal and
contacts stay. The model is smaller and built faster, with the same transistor temperatures. The resistors are then
not in setupThermal's tables, also not with their temperature. Leave it on when a resistor carries real power.

## Circuit wrapper (ngspice, VACASK, Xyce, Spectre)

After the Palace run, **EM > Create Circuit from EM Result...** turns the result into a circuit with the
PDK devices put back. Choose the port map (the last export's is preselected), the EM result (`<model>_dc.sNp`), the
simulator, optionally the IHP PDK folder (`ihp-sg13g2`, the one with `libs.tech`; found from KLayout's installed PDK technology, `PDK_ROOT`/`PDK` or `IHP_PDK_ROOT` when not chosen before), and the Python with snp2le (by default the one setupEM runs in: the interpreter of its entry script, the venv a wrapper script activates, or the Python next to setupEM.exe; the hint says when snp2le is not installed there). The EM result is preset from the port map: the export's model in setupEM's folder, best first `_dc`, `_dc_deembedded`, the raw result, `_deembedded`; with port walls (gds2palace wrote `<model>_deembedding.json`) the calibrated ones first: `_dc_deembedded`, `_dc`, `_deembedded`, the raw result (a split region: the joined result). **Fit order**: automatic, or a fixed snp2le order (`--order`). **Passive fit limit**: the largest model, in states (ports x fit order), for snp2le's passive refit (`--convex-max-states`; 100, as in snp2le). **Output**: named after the EM result, proposed in the folder of the port map (`-o`). The
dialog runs `tools/spice_wrapper.py`, which also works on its own:

```bash
python tools/spice_wrapper.py <export>_portmap.json <model>_dc.sNp -o <name>.cir --simulator ngspice --pdk <IHP-Open-PDK>/ihp-sg13g2
```

| Simulator | EM model | Device models | Tested (cascode, `tests/simulators`) |
| --- | --- | --- | --- |
| ngspice | snp2le equivalent circuit | PDK `libs.tech/ngspice` | yes |
| VACASK | snp2le equivalent circuit (VACASK format) | PDK `libs.tech/vacask`, found through its `.vacaskrc.toml` | yes, same as ngspice |
| Xyce | snp2le equivalent circuit (snp2le's Xyce format; an older snp2le: its ngspice format without `noisy=0`, noise not valid) | PDK `libs.tech/xyce` | yes; S21 0.5 dB higher at 100 GHz, from Xyce's npn13G2 model |
| Xyce | the .sNp file (`YLIN`) | PDK `libs.tech/xyce` | harmonic balance only: in AC and DC, Xyce 7.10 treats `YLIN` as open |
| Spectre | the .sNp file (`nport`) | your PDK's includes (commented placeholders) | no |

ngspice cannot use the .sNp file itself (its Touchstone support is a transfer-function element for AC, not an
N-port), and VACASK cannot yet (Touchstone import is planned).

- Start the Palace sweep at 0 Hz in gds2palace: it then simulates two low frequencies, normally 10 MHz and 20 MHz
  (gds2palace 0.10.7 and newer move them up for a mesh finer than 0.5 µm), and writes `<model>_dc.sNp` with a 0 Hz
  point extrapolated from them. Give the wrapper that file.
- The EM model becomes a lumped-element equivalent circuit (snp2le universal mode: vector fitted, passive, pinned
  to the 0 Hz point), with the EM structure's thermal noise (snp2le `--thermal-noise`, kT(I - S S^H) at its ports;
  the wrapper's `--no-thermal-noise` leaves it out). If snp2le cannot add it (the fit not strictly passive), the
  model is made without it and the netlist header notes that.
- Fit order: 6, 10, 16, the lowest with an rms error of at most 5e-4 and at most 2e-3 of movement at 0 Hz whose circuit
  does not grow in the time domain. If there is none, 8, 12 and 20 are tried too; then a stable fit with an rms error of up
  to 2e-3 is taken, else the closest one of 6, 10, 16 with the note `UNSTABLE in the time domain` in the output and in the
  netlist header. The note names the closest order that is stable, else the one that grows slowest if that is slower than
  1e9 1/s.
- Passive fit limit (`--convex-max-states`, snp2le 0.2.2 or newer): up to this many states (ports x model order), snp2le
  refits the residues and the constant term together so that the model is passive. Its default is 100; the dialog passes on
  another value only. If a fit of up to 150 states was too large, the note `UNSTABLE` names its order and the limit it
  needs. With a limit of your own, the wrapper runs the fits of order 8, 12 and 20 one after the other instead of at the
  same time, and the dialog waits up to 60 minutes instead of 15.
- The stability check (`tools/fit_stability.py`): the natural modes of the linear circuit of fit, wiring and stand-ins for
  the devices (two terminals: 200 ohm, 1 and 5 kohm; more: 2.5, 5, 10 ohm in series with 200, 100, 50 fF between each two),
  with 50 ohm at every pin, and with the pins that have a DC path held by an ideal source. Unstable: a mode grows faster
  than 1e5 1/s. If it can't be made, the header says so.
- A device needs a port for every terminal of its model (`required_terminals`). If one is missing, the wrapper stops before
  the fit and names it.
- Xyce: snp2le's Xyce format (`--format xyce`, snp2le 0.2.0 or newer, found through `snp2le convert
  --help`). An older snp2le gives its ngspice format with `noisy=0` removed: then the fit's resistors add noise that
  is not the structure's, and the header notes that noise results are not valid.
- Derived metals: a derived conductor or via of the stackup (`<DerivedLayers>`, e.g. Metal1 = 8/0 NOT 8/24) is
  traced like a drawn one, computed from its operands with gds2palace's operations (OR, AND, NOT, XOR folded over
  the operands, SIZE, then Oversize; KLayout's sizing corners). Ground marks: a selected or clicked shape on an
  operand (8/0) marks the derived metal, at a point of the derived metal inside the shape (a shape inside a slit
  marks nothing). The EM Port tool searches a derived metal when one of its operands is visible. Device
  recognition reads a derived Metal1 from its first operand. Not computed: a derived layer whose Oversize is
  given by a variable. Derived sheets (resistors) and dielectrics are no wiring. Remove Dummy Fill and Fill
  Density Holes and Merge Metal work on the drawn layers of a derived conductor (`Stackup.metal_sources`): every
  operand of OR, the first of NOT, AND and SIZE (8/0), none of XOR. The other operands (the slits on 8/24) and the
  datatypes any derived layer reads are never fill and are not filled or merged; a shape touching a via of
  the derived metal is no fill. Operands of derived vias are never searched for fill. A shape on a drawn layer
  that overlaps a connected polygon of the derived metal (one touched by its via, a label on a source layer, a port
  or a device) is no fill, even if it floats on its own layer (Metal1 = 8/0 OR 9/0: an 8/0 island joined to a via
  by 9/0). For OR, the density holes are also looked for in the combined metal and filled on the first operand;
  not for NOT, AND, XOR, where a hole of the result comes from the operands that cut.
- Datatype per stackup layer (`Datatype` on `<Layer>` and `<Operand>`, `BoundaryDatatype` on `<Dielectric>`,
  stackup format 3.2): the export keeps such a layer on exactly that datatype, whatever the export's datatypes
  are; a layer without one follows the export's datatypes. The checks and tools read such a layer from its
  datatype too, and a layer without one from datatype 0: ground, nets, short circuits, ports at the region edge,
  net labels (on the layer number, any datatype the technology allows), the EM Port tool (a visible layer counts
  by its datatype), ground marks (a selected shape counts if the stackup reads its layer/datatype), Export
  Selection, Remove Dummy Fill and Fill Density Holes and Merge Metal. Two stackup layers on one GDS layer number
  stay apart: the plug-in keys each layer by number and datatype (`stackup.layer_key`, as gds2palace's layer id,
  e.g. 10006800020 for 68/20), also in the ground marks it stores. Device recognition is the technology's (IHP:
  datatype 0 and the pin datatype 2). An expression as `Datatype` is refused.
- Pin names: a pin has the label of its net in the layout, else `port<N>` (N: the port number of the export).
  The export reads the labels: the texts of the exported cell itself (not of its subcells, whose texts are the pin
  names of devices and pads) on the layer number of a traced metal, with the technology's label datatypes (IHP: 25
  and 2, a metal's text and pin layers, e.g. TopMetal2.text 134/25; generic: any datatype). A label names the net
  whose metal it sits on, inside the exported region; with several labels on one net, each port takes the nearest.
  The port map has it as `net_name`. In the circuit, characters that a node name can't have become `_`, a leading
  digit gets `p_` in front, two pins with the same name get `_p<N>` behind it, and a label that is the ground node
  (`gnd`) or one of the wrapper's own node names (`n<N>`, `e<N>`, `port<N>`) is not used. `--numbered-pins` names
  all pins `port<N>`. The pins are in the order of their port numbers, with or without names.
- xschem (ngspice and Xyce; `--no-xschem` leaves them out): `<name>.sym`, a symbol with the subcircuit's pins in
  their order, pins with "out" in the name on the right. Its `spice_sym_def` puts an `.include` of `<name>.cir`
  into the netlist: the full path if the file is there, else as xschem finds the symbol through its library path. `<name>_tb.sch` is a starter testbench (symbol, a label
  per pin, an operating point). It finds the symbol in the same way: by the full path, else by its name. Only without a
  PDK folder it has the `.lib` lines of the device kinds used, with `$::SG13G2_MODELS` from the PDK's `xschemrc`; else
  the circuit file loads them. It is not overwritten when it exists. Folder names can have spaces, but not two in a
  row (xschem makes one of them). Checked with xschem 3.4 and ngspice-47 in the IIC-OSIC-TOOLS image 2026.11.
- Subcircuit `<name>`: its pins are the ports that belong to no device (pads, bias inputs); each replaced device is
  an instance of its PDK model (npn13G2 with Nx, le, we; MOSFETs with w, l, ng; resistors with w, l), its substrate or
  bulk pin to ground (pmos: to its source). A resistor from a static Cadence cell has no parameters: an ideal resistor
  of its label value, noted in the header.
- Each device terminal is wired straight to its port's pin. This grounds the device's REF patch, which floats in the
  EM model, and adds the patch's capacitance (about 7 fF per npn13G2 Nx=8). Cascode test: S21 0.06 dB lower at
  10 GHz, 0.4 dB at 200 GHz, than with the patches floating.
- DC: a port measures a voltage difference, so the EM model does not fix a device's absolute potential. The ports of
  each net (from the port map, traced through the layout's vias at the export) are tied together, and to ground on
  the ground net, by 1 mH, each with 1 mΩ in series (so that a testbench may join pins of one net). The wires' DC
  resistance is not modelled. Without a 0 Hz point in the .sNp, the equivalent
  circuit's DC is a guess of the fit, and every port gets a 1 uF DC block as well.
- The export sets each via port's direction (`Z` or `-Z`) so that every via port has its signal metal on the same
  end, in the exported GDS and in the `.simcfg`; the port map records it with each port's net and signal layer.
  Export again if the port map lacks them. The design layout keeps the drawn direction.
- Test report: [doc/test_cascode_wrapper](test_cascode_wrapper/README.md).

## Headless use (scripts, AI agents)

The workflow also runs without the KLayout window, through a JSON command-line interface:
`python/klayout_em_export/cli.py`, run by KLayout in batch mode. `tools/em_cli.py` starts it from any Python
(no KLayout package needed) and prints the result as JSON:

```bash
python tools/em_cli.py status gds=core.gds cell=Core stackup=SG13G2_FEM_300um.xml pdk=~/IHP-Open-PDK/ihp-sg13g2
python tools/em_cli.py add_via_port gds=core.gds cell=Core stackup=... x=12.5 y=-40 output=core_ports.gds
python tools/em_cli.py devices action=replace gds=core_ports.gds cell=Core output=core_ports.gds overwrite=true
python tools/em_cli.py export gds=core_ports.gds cell=Core out=core_em.gds
```

Arguments are `key=value` (values in JSON where they parse: numbers, `true`, lists), or a whole request as a JSON
file or on stdin: `{"command": "status", "gds": "core.gds", ...}`. Coordinates are in µm. The result is
`{"ok": true, ...}` or `{"ok": false, "error": "..."}`; the exit code is 0 or 1.

| Command | Does |
| --- | --- |
| `status` | The plug-in version (`version`), the cell's bounding box (`cell_bbox`), and what the EM panel shows: stackup and metals, the drawn metals the stackup lacks (`metals_not_in_stackup`), technology, region, ground, ports with their problems, devices, and the export checks (problems, ports left out, renumbering). |
| `add_via_port` | A via port on the metal edge nearest to `x`, `y` (within `tol`, default 0.5 µm), from that metal down to the next metal at the port, as the EM Port tool does. `metal` limits the search, `to`, `z0`, `excited` override. |
| `add_inplane_port` | An in-plane port across the narrowest gap around `x`, `y` (within `reach`, default 20 µm). |
| `set_port`, `remove_port` | Change (`direction`, `from`, `to`, `target`, `z0`, `excited`) or remove port `port`. |
| `renumber_port` | Give port `port` the number `to`, as Move Up / Move Down / Set Number... in the panel: the ports in between shift by one place, a neighbouring number is a swap. Returns the moves (`moved`). |
| `set_region` | The EM region box: `box` [x1, y1, x2, y2], or `null` to remove it (Remove Region: also deletes the ports made at its edges and cuts, returned as `removed_ports`, unless `keep_edge_ports: true`); or `boxes` [[x1, y1, x2, y2], ...]: a split region, the boxes named p1, p2, ... in that order. |
| `split_region` | Split the EM region box at `at` [x, y] as the Split Region tool: a vertical cut at x, with `horizontal: true` at y. The left (lower) half keeps its name. |
| `import_pieces` | Import Pieces: the EM region boxes with their names, the ground marks and the stackup of an earlier export's .simcfg (`from`); returns the warnings of what no longer fits. |
| `boundary_ports` | Metals crossing the region's edge; with `create: true`, ports on those that need one (Create Proposed Ports), one per piece of metal: each crossing lists the others of its metal in `same_metal`; `cuts` [numbers] with `create` makes the ports at these crossings instead (`cut` in the list without `create`); with `port_wall: true`, in-plane ports for a port wall. A split region: every piece, and one port wall port per piece at each cut (`cut_to` names the other piece). |
| `mark_ground` | Ground marks: `points` [[metal, x, y], ...]; `clear: true` removes the earlier ones. |
| `add_label` | A net label `text` at `x`, `y` on the metal of the net: Create Circuit names the net's pins after it (see Pin names above). `metal` is needed if several metals are drawn there. The text goes on the metal's layer number, with the technology's label datatype (IHP: 134/25 for TopMetal2; generic: the metal's own). Returns the `ports` that get this name in an export of `box`, else the EM region, else the whole cell; an empty list: the label names no port. A place without metal is refused. |
| `devices` | `action`: `list`, `replace` (`resistors`, default true) or `unreplace`. |
| `export` | The EM layout `out` (.gds) with its .simcfg and port map, from `box`, else the EM region, else the whole cell (`whole: true` ignores the region). Same result as the export dialog. A split region (several boxes, no `box`): Export All, the whole region and every piece in `<out>_pieces/`; returns the pieces section (`set`) and the warnings (metal close to both sides of a cut, touching REF patches). `changed_ports`: ports changed in the `.simcfg` after the last export stay changed (`keep`, default) or become those of the layout (`layout`); `port_changes` in the result lists what was `kept` and `lost`. |
| `export_thermal` | The thermal export (see [Thermal export](#thermal-export-setupthermal)) to `out` (.gds), with the `.tsimcfg` and the thermal map, from `box`, else the EM region, else the whole cell. `lvsdb` for the schematic instance names, `resistors`: false to leave the resistors out as heat sources. |

Every command takes `gds`, `cell` (needed when the file has several top cells), `stackup` (default: the layout's
own), `technology` (default: from the layout) and `pdk`. The layout gets a KLayout technology (`sg13g2`, or
`klayout_technology`) only with `pdk` or `klayout_technology`, never from what the local KLayout has installed, so a
request gives the same result on every machine. Commands that change the layout write it to `output`;
the input is replaced only with `overwrite: true`. The written layout keeps the stackup and the ground marks as meta
info, so the plug-in in KLayout opens it as if the steps were done by hand. The settings file
(`~/.klayout_em_export.json`) is not used.

- **KLayout:** the `KLAYOUT` environment variable, else `klayout` / `klayout_app` on the PATH, else the usual
  Windows install folders. It runs with `-zz -nc -rx`: no window, no configuration, no autorun macros.
- **IHP PDK devices:** the device cells of the IHP PDK library (npn13G2, MOSFETs, ...) are read from the PDK with
  `pdk` (the `ihp-sg13g2` folder of IHP-Open-PDK, or set `KLAYOUT_EM_EXPORT_PDK`). Without it they are read as
  saved in the layout, and each device says `missing_library: "SG13_dev"` (see Devices above). The library needs KLayout's own
  Python with Qt, which is why the interface runs in KLayout and not in the `klayout` pip package.
- **Create Circuit:** `tools/spice_wrapper.py` is already a command-line program (see above).
