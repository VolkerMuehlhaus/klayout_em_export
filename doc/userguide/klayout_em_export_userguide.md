# EM Simulation from KLayout: User's Guide for the klayout_em_export Plug-in

Volker Mühlhaus, volker@muehlhaus.com
---
Document version: 2027-01-02, plug-in version 0.11.0

## Contents

**Getting started**

1. [What the plug-in does](#what-the-plug-in-does)
    - [The workflow](#the-workflow)
    - [What the plug-in does for you](#what-the-plug-in-does-for-you)
    - [The example in this guide](#the-example-in-this-guide)
2. [Installation](#installation)
3. [A first run in 15 minutes](#a-first-run-in-15-minutes)
4. [The EM panel and the EM menu](#the-em-panel-and-the-em-menu)

**The EM flow, step by step**

5. [The stackup](#the-stackup)
6. [Ports](#ports)
    - [What is a port?](#what-is-a-port)
    - [Placing a port with the EM Port tool](#placing-a-port-with-the-em-port-tool)
    - [The port dialog](#the-port-dialog)
    - [Port numbers](#port-numbers)
    - [Checking your ports](#checking-your-ports)
7. [Checks: ground and short circuits](#checks-ground-and-short-circuits)
8. [Choosing the region to simulate](#choosing-the-region-to-simulate)
    - [Setting the region](#setting-the-region)
    - [Ports where the region cuts a wire](#ports-where-the-region-cuts-a-wire)
9. [Transistors and resistors](#transistors-and-resistors)
    - [What happens](#what-happens)
    - [Replacing the devices](#replacing-the-devices)
    - [Only some devices](#only-some-devices)
10. [Export for EM](#export-for-em)
11. [setupEM and the Palace run](#setupem-and-the-palace-run)
    - [Frequencies: start at 0](#frequencies-start-at-0)
    - [Mesh and model](#mesh-and-model)
12. [Back to the circuit: Create Circuit](#back-to-the-circuit-create-circuit)
    - [Creating the circuit](#creating-the-circuit)
    - [What is in the circuit](#what-is-in-the-circuit)
    - [Using it in your testbench](#using-it-in-your-testbench)
    - [Using it in xschem](#using-it-in-xschem)
    - [Fit order and stability](#fit-order-and-stability)
    - [Noise and Xyce](#noise-and-xyce)
13. [The cascode example: results](#the-cascode-example-results)

**Thermal**

14. [Thermal simulation](#thermal-simulation)
    - [The thermal flow](#the-thermal-flow)
    - [The Thermal tab](#the-thermal-tab)
15. [Heat sources](#heat-sources)
    - [Where the heat is made](#where-the-heat-is-made)
    - [Transistors](#transistors)
    - [Resistors](#resistors)
    - [Without the resistors](#without-the-resistors)
    - [Your own heat sources and boundaries](#your-own-heat-sources-and-boundaries)
16. [Export for Thermal](#export-for-thermal)
    - [Instance names from LVS](#instance-names-from-lvs)
    - [The export](#the-export)
    - [Boundaries](#boundaries)
17. [setupThermal and back to the circuit](#setupthermal-and-back-to-the-circuit)
    - [In setupThermal](#in-setupthermal)
    - [Temperatures back to the circuit](#temperatures-back-to-the-circuit)

**Special topics**

18. [Cleaning up a tape-out layout](#cleaning-up-a-tape-out-layout)
    - [Dummy metal fill](#dummy-metal-fill)
    - [Cheesed metal and many small shapes](#cheesed-metal-and-many-small-shapes)
19. [Port walls: calibrated ports at the cut](#port-walls-calibrated-ports-at-the-cut)
    - [Making port walls](#making-port-walls)
    - [Where port walls work](#where-port-walls-work)
20. [Splitting the region into pieces](#splitting-the-region-into-pieces)
    - [How it works](#how-it-works)
    - [Splitting step by step](#splitting-step-by-step)
    - [Where to cut](#where-to-cut)
    - [Reopened later, or a new revision](#reopened-later-or-a-new-revision)
21. [Why resistors should be replaced](#why-resistors-should-be-replaced)
    - [The PDK's two corrections](#the-pdks-two-corrections)
    - [How large the error is](#how-large-the-error-is)
22. [Dies in an assembly](#dies-in-an-assembly)
    - [Devices of dies in an assembly](#devices-of-dies-in-an-assembly)
    - [Heat sources of dies in an assembly](#heat-sources-of-dies-in-an-assembly)
23. [openEMS instead of Palace](#openems-instead-of-palace)

**Reference**

24. [Troubleshooting](#troubleshooting)
    - [Stackup and checks](#stackup-and-checks)
    - [Ports and region](#ports-and-region)
    - [Devices](#devices)
    - [Export and Create Circuit](#export-and-create-circuit)
    - [Thermal](#thermal)
25. [Reference](#reference)
    - [Layers used by the plug-in](#layers-used-by-the-plug-in)
    - [Stored in the layout](#stored-in-the-layout)
    - [Before you pass the layout on](#before-you-pass-the-layout-on)
    - [Files](#files)
    - [Limits](#limits)

## What the plug-in does

> **In this chapter:** what the plug-in is for, and how it fits between your layout and your circuit simulator.
>
> **Why it matters:** at mm-wave frequencies the wiring around a transistor is part of the circuit. Its inductance,
> capacitance and coupling change gain, matching and stability. The plug-in lets you put exactly that wiring into an
> EM simulation, and then put the transistors back in a circuit simulator.

### The workflow

An EM simulator such as Palace computes the electromagnetic behaviour of metal and dielectric. It cannot simulate a
transistor. A circuit simulator such as ngspice simulates the transistor with its PDK model, but knows nothing about
the wiring you drew. For a mm-wave amplifier you need both. The plug-in connects the two:

![The workflow](images/01_flow.png)

1. **In KLayout** you open your layout and mark what to simulate. The plug-in replaces each transistor by ports at
   its pins, places ports at the pads, and exports a clean layout for the EM simulation.
2. **Palace**, set up in setupEM, simulates that layout. The result is an S-parameter file: the interconnect, seen
   from all ports.
3. **Create Circuit** builds a circuit from it: the EM result, with the PDK transistor models connected again at
   their ports.
4. **Your circuit simulator** (ngspice, VACASK, Xyce or Spectre) then simulates bias, gain and everything else, with
   the real wiring included.

This guide follows this Palace flow. Two other flows start from the same layout:

- **Thermal:** the temperature of each device, with setupThermal. See [Thermal simulation](#thermal-simulation).
- **openEMS** instead of Palace, with a gds2openEMS model script. See [openEMS instead of Palace](#openems-instead-of-palace).

### What the plug-in does for you

Much of the work that makes an EM model tedious, and easy to get wrong, is done for you:

- **A port in one click.** Click a metal edge, and a via port is placed exactly along it. Shift+click into a gap,
  and an in-plane port bridges it. The port dialog offers only the metals that are really drawn there.
- **Ground found and checked.** The plug-in traces your metal through the vias, finds the ground net and shows it.
  It warns you before the simulation if a port is shorted, does not reach ground, or if there is no ground at all.
- **Ports where the region cuts your wiring.** Simulate only part of the layout, and the plug-in proposes a port on
  every signal wire that leaves the region. Ground wires get no port.
- **Transistors and resistors replaced by ports.** The plug-in recognises the SG13G2 devices, finds their terminals
  and places one port per terminal. The export removes the device's own metal below the pins, so nothing is counted
  twice: once in the EM model and once in the PDK model.
- **Connection checks for devices.** You are warned if a device terminal is not wired to anything in the region, or
  if the reference patches of two devices touch.
- **A clean export.** One flat cell, cut at the region, with only the layers the stackup needs, ports numbered
  1, 2, 3, ... without gaps, and a report of everything left out.
- **Back to the circuit in one step.** The export records which port belongs to which pin of which device. Create
  Circuit uses that to connect the PDK models again.
- **Settings kept with the layout.** The stackup, the port settings and your ground marks are saved in the GDS file.
  The EM panel shows with green, orange and red marks what is done and what is still missing.

### The example in this guide

This guide follows one example from start to end: a cascode core with two npn13G2 transistors, a bias divider of
three resistors, and two RF pads. The layout is `examples/cascode/cascode.gds` in the plug-in's folder. The
[examples](../../examples/README.md) also have its EM result, and a split region with port walls.

![The example: a cascode core](images/03_circuit.png)

In the layout, the two transistors sit stacked in the middle, Q2 above Q1. The RF lines Cas_in and Cas_out leave at
the bottom and top, the bias resistors are at the left edge, and a large ground plane surrounds everything.

![The cascode layout (SG13G2), about 51 µm × 32 µm](images/03_layout.png)

## Installation

> **In this chapter:** the software you need, and how to check that everything is in place.
>
> **Why it matters:** the plug-in works together with other tools: the IHP PDK in KLayout recognises your
> transistors, gds2palace and setupEM build the EM model, and snp2le turns the result into a circuit.

**You need:**

| What | What for | How to get it |
| --- | --- | --- |
| KLayout 0.30 or newer | the layout editor the plug-in runs in | [klayout.de](https://www.klayout.de) |
| IHP SG13G2 PDK for KLayout | recognises your transistors and resistors (PDK cells) | [IHP-Open-PDK](https://github.com/IHP-GmbH/IHP-Open-PDK), KLayout setup as described there |
| the plug-in | this guide | KLayout's package manager (below) |
| a Python environment with setupEM | setupEM 0.18.4 or newer, gds2palace 0.13.0 or newer, snp2le 0.2.0 or newer | `pip install --upgrade setupEM gds2palace snp2le` |
| Palace | the EM simulator, on Linux | see the gds2palace documentation |
| a circuit simulator | ngspice, VACASK, Xyce or Spectre | ngspice, VACASK and Xyce come with the IHP PDK models, e.g. in the IIC-OSIC-TOOLS image |

**Installing the plug-in:** the plug-in is a KLayout package.

1. **Tools > Manage Packages**, tab **Install New Packages**.
2. Select **klayout_em_export** (the search field above the list helps), mark it for installation and press
   **Apply**.
3. Restart KLayout.

**Updates** come the same way, in the tab **Update Packages**. **EM > Check for Updates...** (or the button at the
bottom of the EM panel) tells you whether a newer release is out and what changed.

**The examples** of this guide come with the package: the `examples` folder in the package folder,
`%USERPROFILE%\KLayout\salt\klayout_em_export` on Windows, `~/.klayout/salt/klayout_em_export` on Linux.

**Without internet access**, copy the `klayout_em_export` folder into the `salt` folder yourself (create it if it is
not there) and restart KLayout. For development, link a git clone there instead (see the README). Then don't install
or update the plug-in from the package manager on that machine: it replaces the folder and can delete the clone
through the link.

**Check:** the menu bar now has an **EM** menu, the toolbar an **EM Port** button, and the **EM Export** panel
opens on the right.

![KLayout with the plug-in: EM menu, EM Port button and the EM panel](images/02_main_window_start.png)

**What can go wrong:**

- **No EM menu:** KLayout did not find the plug-in. In Tools > Manage Packages, tab **Current Packages**,
  klayout_em_export must be listed. A folder copied by hand must be directly in `salt` and contain `grain.xml`.
- **No SG13 menu:** KLayout did not load the IHP PDK. The plug-in still works, but the Devices line later says
  "read without the PDK library" (see [Transistors and resistors](#transistors-and-resistors)).

## A first run in 15 minutes

> **In this chapter:** the whole flow in short, without explanations, so you see it work once.
>
> **Why it matters:** with the big picture in mind, the following chapters are easier to place. Each step links to
> the chapter that explains it.

1. Open your layout in KLayout. Choose the stackup with **EM > Stackup...**, e.g. `SG13G2_FEM_300um.xml` from
   gds2palace ([The stackup](#the-stackup)).
2. Place a port at each pad with the **EM Port** tool: click the edge of the pad metal ([Ports](#ports)).
3. Check the **Ground** line in the EM panel: it should show the ground metals with a green check
   ([Checks](#checks-ground-and-short-circuits)).
4. In the panel's **Devices** line, open the details and press **Replace All**
   ([Transistors and resistors](#transistors-and-resistors)).
5. Press **Export for EM...** and **Export** ([Export for EM](#export-for-em)). setupEM opens with your model.
6. In setupEM, set the frequencies, starting at **0 GHz**, create the model and run Palace
   ([setupEM and the Palace run](#setupem-and-the-palace-run)).
7. Back in KLayout: **EM > Create Circuit from EM Result...**, choose the result `_dc.sNp` and your simulator
   ([Create Circuit](#back-to-the-circuit-create-circuit)).
8. Include the circuit file in your testbench and simulate.

## The EM panel and the EM menu

> **In this chapter:** where to find the plug-in's functions.
>
> **Why it matters:** most of the work happens in the EM panel. It works like a checklist: a green check on each
> line means that step is ready.

**The EM panel** (EM > EM Panel, if you closed it) shows the state of your layout, one line per step:

- **Stackup**: the stackup file in use.
- **Region**: what will be exported: the whole cell, your selection, or the EM region box.
- **Ground**: the ground net and the checks on it.
- **Devices**: the transistors and resistors found, and how many are replaced by ports.
- **Ports**: all ports, as a table.

Each line has an arrow on the right. It opens the details, with the buttons for that step. Below the port table are
the **EM Port tool**, **Create Proposed Ports** and **Refresh**, and at the bottom **Export for EM...** and **Open in
setupEM**. The switch at the top, **EM | Thermal**, changes the panel to the thermal export
([Thermal simulation](#thermal-simulation)).

The marks mean:

| Mark | Meaning |
| --- | --- |
| ✓ (green) | ready |
| ⚠ (orange) | works, but check the details |
| ✗ (red) | missing: the export will not work, or not as intended |

**The EM menu** has all functions, top to bottom in the order you use them:

![The EM menu](images/04_em_menu.png)

**The EM tools** (EM Port, EM Ground, Split Region, EM Region) are in the toolbar while the EM panel is open. The EM
Port tool is the one you use most: with it, a click on a metal edge creates a port ([Ports](#ports)).

**Closing the panel switches EM off.** With the panel closed, the plug-in checks nothing, and the toolbar is yours
again: opening and editing even a large layout is as fast as without the plug-in. KLayout remembers this: the next
time it starts, the panel stays closed until **EM > EM Panel** opens it. The EM menu works in both cases.

**A layout opened for other work is not checked.** If a layout has no EM setup yet (no region box, no ports in its
cell, no ground marks) and its stackup is only the one you used last for another layout, the panel shows "not
checked" instead of tracing the ground and searching for devices. The checks start when you choose the stackup for
this layout, mark a region, draw a port, or press **Run Checks**.

## The stackup

> **In this chapter:** choosing the stackup file.
>
> **Why it matters:** the stackup tells the EM simulator the height, thickness and material of every metal and
> dielectric layer. Every later step uses it: which metals can carry a port, how vias connect metals, which layers
> are exported.

At the start, the panel shows a red mark at **Stackup**:

![No stackup chosen yet](images/05_panel_no_stackup.png)

1. Open the details of the **Stackup** line (arrow on the right), or use **EM > Stackup...**.
2. Press **Change...** and choose the stackup XML, e.g. `SG13G2_FEM_300um.xml` from gds2palace
   (`XML_stackup/latest/IHP/`). The number in the name is the chip height: 300 µm is IHP's default, and there is also a
   200 µm file for chips ordered at 200 µm. The pictures in this guide show the 200 µm file.

![Stackup chosen](images/05_panel_stackup.png)

The stackup is stored with your layout, and used as the default for the next layout you open.

**What can go wrong:**

- **A stackup for the wrong simulator.** Use a stackup made for your simulator: from gds2palace for Palace, from
  gds2openEMS for openEMS. They look similar but contain different modelling assumptions.
- **A stackup for another technology.** A new layout gets the stackup you used last. When your layout draws metals
  that the stackup does not have, the Stackup line warns and names them, e.g. "Metal1, Metal2, Metal3 drawn in the
  layout but not in this stackup". Choose the right stackup: otherwise these metals are left out of the model, and
  ports on them have problems.

**A layout ready for tape-out**, full of dummy fill and cheesing holes, is best cleaned up now, before you place
ports: see [Cleaning up a tape-out layout](#cleaning-up-a-tape-out-layout).

## Ports

> **In this chapter:** what an EM port is, and how to place one.
>
> **Why it matters:** the S-parameters are only as good as the ports. A port defines where the EM simulation feeds
> signal into the layout and measures it, and between which two conductors. A port in the wrong place or with the
> wrong reference gives you a wrong reference plane, or a short circuit.

### What is a port?

A port is a small source between two conductors: the signal conductor and its reference (ground). The plug-in uses
two kinds:

- **Via port:** a vertical port between two metal layers, e.g. from the pad on TopMetal2 down to the ground plane on
  Metal5. You draw it as a line (zero width) along a metal edge. This is the usual port at a pad.
- **In-plane port:** a horizontal port across a gap between two shapes of the same metal, e.g. in a coplanar line.
  You draw it as a box that bridges the gap.

Each port is a shape on its own layer: port 1 on layer 201, port 2 on layer 202, and so on. Its settings (direction,
layers, impedance) are stored on the shape, so they are saved with your layout.

### Placing a port with the EM Port tool

1. Press **EM Port** in the toolbar.
2. Move the mouse over the edge of the metal where the port should be. The edge under the cursor is highlighted.
3. Click. The port shape is placed, and the port dialog opens.
4. Check the settings and press **OK** (**Cancel** removes the port again).

For an in-plane port, hold **Shift** and click into the gap between two shapes of one metal. The plug-in finds the
gap, draws the port across it and sets its direction and metal.

**Hidden layers are ignored.** The tool picks only metals you can see. Hide a layer in the layer panel, and you can
reach a metal edge below a larger shape. If the only edge under the cursor is on a hidden layer, the status bar
tells you. Hiding a layer does not limit the port itself: the port dialog still offers every metal drawn there,
e.g. the ground plane you hid to see the pad.

In the cascode, the two RF pads get a via port each, at the outer edge of the pad (port 1 at the Cas_out pad):

![Port 1 at the edge of the Cas_out pad (cyan line)](images/07_pad_port_top.png)

### The port dialog

![The port dialog](images/07_port_dialog.png)

- **Drawn at the port**: the metals found at the port's location. Only these are offered, unless you tick **offer
  all stackup metals**.
- **Direction**: `Z` for a via port, `X` or `Y` for an in-plane port. You do not need `-Z`: the export chooses the
  sign of each via port itself ([Export for EM](#export-for-em)).
- **From layer / To layer** (via port): the signal metal and the reference metal. For the pad: from TopMetal2 (pad)
  to Metal5 (ground plane). A new via port starts from the metal you clicked, down to the next metal below it at
  the port: a via port stops at the first metal it touches. If nothing is below, it goes to the next metal above.
- **Target layer** (in-plane port): the metal with the gap.
- **Z0**: the port impedance, usually 50 Ohm.
- **excited**: whether the simulation feeds signal into this port. Leave it ticked.

**To change a port later**, select its shape and use **EM > Ports > Port Settings...**, or double-click its line in
the panel's port table. A port shape you drew yourself, without settings yet, starts like a new port: from the top
metal at the port down to the next metal below. If only one metal is at the port, the dialog offers all stackup
metals.

### Port numbers

The port numbers are the order of the ports in the result. A port is the shapes on layer 200 + its number, so a port
you added later gets the next free number. To put it in its place, right-click its line in the port table:

- **Move Up** / **Move Down** swaps it with its neighbour.
- **Set Number...** moves it to a number and shifts the ports in between by one place. Example: a port added last as
  7 that should be 3: Set Number 3, and the old 3..6 become 4..7.

Device ports and the ports at a split region's cut move along with their tags. A model script made in setupEM before
keeps the old order: export again, and setupEM's model check says what changed.

### Checking your ports

The panel's table lists all ports with their status:

![Two ports placed](images/07_panel_two_ports.png)

**EM > Ports > Port Overview** shows the same as text, checked against the stackup:

![Port overview](images/07_port_overview.png)

**What can go wrong:**

- A port whose settings are incomplete is exported as a shape, but left out of the simulation. The panel marks it.
- A port that bridges the wrong two conductors measures something else than you intended. The next chapter checks
  the most common mistake, a port shorted by the layout.

## Checks: ground and short circuits

> **In this chapter:** the ground net the plug-in finds, and what its checks tell you.
>
> **Why it matters:** a via port measures between a signal metal and ground. If the "ground" end is not connected
> to your ground, or both ends sit on the same net, the port measures a short circuit and the S-parameters are
> worthless. The plug-in traces the metal connections through the vias, so you see this before you simulate.

**How the ground is found:** of the nets your via ports reach, the one most ports reach is ground.

1. Open the details of the **Ground** line.
2. Read the result: the ground metals, how many via ports reach ground, and how many other nets there are.
3. Press **Show in Layout** to see the ground net outlined in green.

![The ground check](images/08_panel_ground.png)

![The ground net, outlined in green](images/08_ground_in_layout.png)

**Marking ground yourself**, when the automatic choice is wrong, or before there are via ports:

- **Mark Selected**: select one or more metal shapes of your ground first, then press it.
- **Mark at Click** (the **EM Ground** tool, also in the toolbar and the EM menu): click a metal in the layout to
  mark it as ground. Every metal drawn under the click is marked, through the hierarchy, so a pad frame stacked on
  several metals in a subcell takes one click, with nothing to select. Shift+click removes the marks of the shapes
  under the click. The status bar names the metals under the pointer.
- You can click outside the EM region box: the chip's ground plane counts in every part where it enters the box,
  also where these parts connect only outside it.
- If your stackup computes a metal from drawn layers (a derived layer, e.g. Metal1 as 8/0 NOT 8/24 to cut slits),
  mark the shapes you drew: a shape on 8/0 marks Metal1. The plug-in computes Metal1 as gds2palace does, so the
  slits separate the pieces.
- **Use Ports**: forget the marks and use the automatic choice again.

**Run Checks:** for large regions, and for a layout without EM setup, the checks do not run on every change. Press
**Run Checks** in the details to run them.

**What can go wrong:**

- **"short circuit: both ends of via port(s) ... are on the same net":** that port connects two ends that are
  already connected by the layout, close to the port (within 10 µm, or the port's length if that is longer). Check
  its from/to layers. A connection only further away is not a short: a winding grounded at its other end is an
  inductance at RF, and a port across it is fine.
- **"no ground: mark a ground shape or add via ports":** place the pad ports first, or mark ground.

## Choosing the region to simulate

> **In this chapter:** limiting the EM simulation to the part of the layout you need, and ports at wires you cut.
>
> **Why it matters:** the EM simulation time grows quickly with the size of the region. Simulate the core with its
> wiring, not the whole chip. Where the region cuts through a wire, that wire needs a port, or its end simply floats
> in the simulation.

### Setting the region

There are three ways:

- **Nothing selected, no box:** the whole cell.
- **A selection:** the export offers the selected shapes only, or everything inside their bounding box
  ([Export for EM](#export-for-em)).
- **The EM region box:** a box on layer 800/0, saved with your layout. Two ways to make it:
    - Select the shapes that define the region and press **EM > Region > Region from Selection** (or the button in
      the Region details).
    - Or draw it: pick the **EM Region** tool in the toolbar (or **Draw Region** in the Region details) and drag a
      rectangle in the layout. Drawing is the easy way when a click only selects a whole instance, e.g. an inductor
      from the PDK.

**To go back to the whole cell**, press **Remove Region** in the Region details (or **EM > Region > Remove Region**).
Use it rather than deleting the box by hand: it also offers to delete the ports that were made at the box's edge
(Yes is the default), since without the box they no longer sit on an edge. Undo brings both back.

### Ports where the region cuts a wire

In the cascode, the region box is slightly smaller than the cell on the left. It cuts the Cas_Bias wire, the input
of the bias divider. The plug-in sees the cut and proposes a port there:

![The region cuts the Cas_Bias wire: 1 port proposed](images/09_panel_proposed.png)

1. Look at the **Ports** line: "1 proposed at the cut".
2. Press **Create Proposed Ports** (below the table). The plug-in places a via port at the cut, from the cut metal
   to the nearest ground metal.

![The new port 15 at the cut](images/09_boundary_port.png)

The new port (P15 in the picture) lies on the region's edge, from the Cas_Bias wire on Metal2 to the ground plane on
Metal5. The orange boxes are the transistors' and resistors' REF patches
([Transistors and resistors](#transistors-and-resistors)).

![The whole region with all 15 ports](images/09_region_whole.png)

**Which cut metal gets a port:**

- **A signal wire** gets a proposed port.
- **A plane** gets none: a metal that covers a whole side of the box, the cut being as long as the side, is never
  proposed as a port, whether or not it is marked as ground.
- **Ground metal** gets none, if it is joined to the ground at the cut through vias close to the cut.
- **A wire on the ground net that reaches ground only far from the cut** is still a signal at the cut, e.g. a balun
  winding grounded at its other end. It gets a proposed port ("signal (grounded only away from the cut)").
- **Metal that is cut several times close together**, e.g. a supply plane or metal around a corner of the box, gets one
  proposed port, at the longest cut. The other cuts are listed below it: "same metal as the cut above".

**To choose the cut yourself,** double-click it in the table, or click it in the layout with the **EM Port** tool. Do this
before **Create Proposed Ports**, which then makes the ports for the rest. To change your mind later, right-click the
other cut and choose **Move Port Here**. A wide bend close to a corner of the box looks like a plane to the plug-in:
right-click the second cut and choose **Create Port Here**.

Mark your ground first ([Checks](#checks-ground-and-short-circuits)): if the Ground line says "not found", every cut
metal counts as signal and the list is long.

**What can go wrong:** "signal cut, but no ground metal at the cut": there is no ground metal above or below the cut to
use as reference. If there is metal that should be the ground, mark it. Otherwise choose a region box that does not cut
there, or use [port walls](#port-walls-calibrated-ports-at-the-cut).

**Two more ways to cut a region,** each in its own chapter:

- [Port walls](#port-walls-calibrated-ports-at-the-cut): calibrated ports at the cut, instead of via ports.
- [Splitting the region into pieces](#splitting-the-region-into-pieces): a large region simulated in pieces and
  joined.

## Transistors and resistors

> **In this chapter:** replacing the transistors and resistors by ports.
>
> **Why it matters:** the EM simulation cannot simulate a transistor, and the PDK model already contains the
> device's own parasitics up to its pins. So the EM simulation should see the wiring up to the pins, and leave the
> device itself to the circuit simulator. Each transistor is replaced by one port per terminal; in the circuit,
> the PDK model is connected there again ([Create Circuit](#back-to-the-circuit-create-circuit)).

### What happens

![The REF patch: each transistor's ports end on one small sheet under the device](images/10_ref_patch.png)

For each transistor, the plug-in:

- places a small sheet under the device, the **REF patch** (layer 300, REF_FOR_TRANSISTOR), just larger than the
  device's pins;
- places one via port per terminal, from the pin metal down to that sheet: base, collector and emitter for an npn,
  drain, gate, source (and bulk tie) for a MOSFET. Each port covers all fingers of the device; for a MOSFET the
  plug-in follows the gate to your contacts;
- at the export, removes the device's own shapes below the pins (and for the npn the small Metal1 islands under the
  emitter strip), because the PDK model covers them.

Each device has its own REF patch: the devices' ports must not be connected to each other through the patch.

**Other devices** are replaced the same way:

- **Resistors** (rsil, rppd, rhigh): two ports each. The PDK resistor model takes their place in the circuit. Replace
  them too: left in the EM model, they come out too low, see
  [Why resistors should be replaced](#why-resistors-should-be-replaced).
- **MOS capacitors and the HV varactor:** moscap_n (G, SUB) and moscap_p (G, NW) with two ports, SVaricap (G1, W, G2)
  with three. Their capacitance sits in the thin gate oxide, which the EM model does not have, so only the PDK model
  can give it. In the circuit, the varactor's substrate node goes to ground. They get no heat source in a thermal
  export.

### Replacing the devices

1. Open the details of the **Devices** line. A table lists the transistors and resistors found: type, size or
   value, ports and status. Click a row to highlight the device in the layout, double-click to zoom to it. **#**
   is the device's number in Create Circuit's subcircuit (X1, X2, ..., or R3 for a resistor taken from its
   label); the port table names it too, e.g. `[B of #1 npn13G2]`.

   ![Devices found, none replaced yet](images/10_panel_devices_before.png)

2. Leave **include resistors** ticked (the default). Untick it only if you want the resistors in the EM model, and
   accept that their values come out too low.
3. Press **Replace All**.

   ![Two transistors and three resistors replaced](images/10_panel_devices_after.png)

The ports appear in the table. In the layout, each transistor now has its REF patch (orange) and three ports (cyan):

![Q1 before](images/10_q1_before.png)

![Q1 after: REF patch and ports P3 (base), P4 (collector), P5 (emitter)](images/10_q1_after.png)

**Undo Replace** removes all patches and ports made by Replace All.

With an EM region box, the Devices line counts and Replace All replaces only the devices that reach into the box
(all pieces of a split region). The rest of a large design stays as it is, and its devices don't use up the port
layers 201..299.

### Only some devices

Select rows in the device table and right-click: **Replace N Selected** or **Undo Replace of N Selected**. A selected
resistor is replaced even with include resistors unticked.

Leave a device as drawn when it is not on the EM signal path, e.g. a bias transistor far from the RF lines. Such a
device is simulated as its drawn metal only, and Create Circuit does not put it back: keep it in your schematic
outside the EM block.

**What can go wrong:**

- **"no PDK devices (SG13_dev pcells) in the cell":** the region has no IHP device that the plug-in knows.
- **"N read without the PDK library (SG13_dev not loaded)":** KLayout did not load the IHP PDK at startup. There is
  no SG13 menu, and the Cells list shows the devices as `<defunct>SG13_dev...`. The plug-in reads them as they were
  saved in the layout, so replacing and exporting still work. Start KLayout with the PDK to work with the PDK's
  current cells.
- **"pair(s) of REF patches touch":** two devices sit so close that their patches overlap and would share one
  reference. The panel names them.
- **"terminal(s) not connected":** a device terminal has no wiring in the region. Its port would measure an open
  end.

For the dies of an assembly, the devices are replaced in each die's own layout: see
[Dies in an assembly](#dies-in-an-assembly).

## Export for EM

> **In this chapter:** writing the layout and the settings for the EM simulation.
>
> **Why it matters:** the export writes a clean, flat layout with only the layers the EM simulation needs, plus the
> ports and a settings file for setupEM. It also writes a port map, which Create Circuit needs later.

When the panel shows green checks (or orange ones you have checked), press **Export for EM...**:

![The export dialog](images/11_export_dialog.png)

- **Region** and **Stackup**: as in the panel.
- **Output**: where to write the layout. The settings file for setupEM (`.simcfg`) and the port map are written next
  to it, with the same name.
- **Ports**: how many, and whether they are complete. A warning sign marks ports that need attention; the grey
  lines below say which and why.
- **Open in**: starts **setupEM** or **setupSim** with the result. setupSim is the program of
  [gds2sim](https://github.com/VolkerMuehlhaus/gds2sim). Your choice is remembered for the next EM export; thermal exports
  remember their own. If the plug-in doesn't find the program, it asks once where it is.

Press **Export**. You get three files, e.g. for `cascode_em.gds`:

| File | Content |
| --- | --- |
| `cascode_em.gds` | the flat layout: stackup layers and ports only, devices removed below their pins |
| `cascode_em.simcfg` | setupEM's settings: layout, cell, stackup, ports |
| `cascode_em_portmap.json` | which port is what: pad, or which terminal of which device, and each port's net |

![Ready: all checks green, exported](images/11_main_window_ready.png)

**Good to know:**

- **Port numbers:** the export numbers the ports 1, 2, 3, ... without gaps. The port map links them back to the
  layout's ports. The panel's table shows both numbers.
- **Port direction:** the export sets each via port's direction (`Z` or `-Z`) so that all via ports have their
  signal metal on the same end. That is why port 15 (Metal2 below its ground on Metal5) comes out as `-Z` in setupEM.
- **Exporting again** keeps everything you set in setupEM (frequencies, mesh, ...) and only updates layout, stackup
  and ports.
- **Ports changed in setupEM:** you can turn or remove a port in setupEM, or change its impedance. Save it there: the
  panel's port table shows the change, and the next export keeps it. If you change the same port in KLayout after that, the
  newer value counts. A port that you removed in setupEM is grey in the table: right-click it, **Use in the Model Again**.
- **Several models of one layout:** save a copy of the settings under another name in the same folder, e.g.
  `cascode_fine.simcfg` with a finer mesh. Exporting again gives the new ports to all of them, and each keeps its own
  changes.
- **Open in setupEM** in the panel opens the last export again, without exporting. The button names the program that you
  chose at the last export. The EM menu has an entry for each program.

**What can go wrong:** you export again after a layout change, but run the old model script (`.py`) from setupEM.
The script reads the new layout under the same file name, with its old port list. Port numbers can shift when a
port is added or removed, so the old script's port 3 may now be another port, and the S-parameters no longer
belong to the port map.

So open the export in setupEM or setupSim and press Create Model. It writes the script with the new ports and keeps your
other settings (frequencies, mesh, ...). If setupEM asks whether to **Continue with the script**, choose that to keep code
that you added to the script. A script that you wrote yourself is not updated: the status line of KLayout names it after the
export.

## setupEM and the Palace run

> **In this chapter:** the EM simulation settings, and the one setting that matters most for the circuit.
>
> **Why it matters:** for a circuit with bias, the EM result needs a good value at 0 Hz: the DC connections of your
> wiring. gds2palace provides that only if the frequency sweep starts at 0.

setupEM opens with your exported model. The **Input Files** tab shows the layout, cell and stackup from the export:

![setupEM: input files](images/12_setupem_input_files.png)

The **Ports** tab shows the exported ports:

![setupEM: ports](images/12_setupem_ports.png)

### Frequencies: start at 0

![setupEM: frequencies, from 0 to 200 GHz in 1 GHz steps](images/12_setupem_frequencies.png)

1. Set **fstart** to **0**.
2. Set **fstop** to the highest frequency you need (200 GHz for the cascode), and **fstep** (1 GHz).

With fstart = 0, gds2palace simulates two low frequencies in addition, normally 10 MHz and 20 MHz, and writes a
second result file, `<model>_dc.sNp`, with a 0 Hz point extrapolated from them. That is the file for Create Circuit.

For a mesh finer than 0.5 µm, gds2palace 0.10.7 and newer use higher frequencies, because Palace can't solve
reliably at 10 MHz on such a fine mesh: the first one is 5 MHz·µm divided by the smallest cell size (25 and 50 MHz
for 0.2 µm).

**What can go wrong:** a sweep that starts at 1 GHz or higher gives a 0 Hz point that is extrapolated too far. Its
DC paths are not accurate enough for a bias network with kOhm resistors. Create Circuit then protects the bias with
DC blocks, but the cleaner way is to start at 0.

### Mesh and model

Mesh and boundaries are explained in the setupEM and gds2palace documentation. For a first run, the defaults work.

![setupEM: mesh and boundaries](images/12_setupem_mesh_and_boundaries.png)

On the **Create Model** tab, create the Palace model, then run Palace (on Linux, e.g. with the `run_palace` script
of gds2palace). After the run, `combine_snp` writes the S-parameter files, for the cascode `<model>.s15p` and
`<model>_dc.s15p`.

![setupEM: create model](images/12_setupem_create_model.png)

## Back to the circuit: Create Circuit

> **In this chapter:** turning the EM result into a circuit with your transistors, for your circuit simulator.
>
> **Why it matters:** this is where the EM work pays off: you simulate the amplifier with its real wiring, with the
> PDK transistor models and their bias.

### Creating the circuit

**EM > Create Circuit from EM Result...**:

![The Create Circuit dialog](images/13_circuit_dialog.png)

1. **Port map**: the export's `_portmap.json` (the last export of this layout is filled in).
2. **EM result**: the Palace result, preferably with the 0 Hz point. Preset from the export: `_dc.sNp`, or with port
   walls the calibrated `_dc_deembedded.sNp`; the hint says which. Without port walls, don't use the `_deembedded`
   files here: they have an inductance subtracted that is only estimated from the size of each port. With gds2palace
   0.18.0 and older, it is far too large for ports much wider than long, and then no stable equivalent circuit exists.
3. **Simulator**: see the table below. **Fit order**: leave it on automatic
   ([Fit order and stability](#fit-order-and-stability)). **Passive fit limit**: change it only if the result says so
   ([Fit order and stability](#fit-order-and-stability)).
4. **IHP PDK** (optional): the `ihp-sg13g2` or `ihp-sg13cmos5l` folder inside IHP-Open-PDK, the one that contains
   `libs.tech`. Then the model library lines in the circuit file point to it. The dialog fills it in: your last
   choice, else the PDK that KLayout has installed (the hint says where it was found), else `PDK_ROOT`/`PDK`. Browse
   accepts any level: the IHP-Open-PDK folder or a folder inside the PDK leads to the right one.
5. **Output**: the circuit file. The dialog proposes the folder of the port map and a name made from the EM result. Don't
   use the folder of the EM result: setupEM can delete it before a new run.
6. **Python**: a Python with snp2le, preset to the one setupEM runs in; the hint says when snp2le is not installed
   there.
7. Press **Create**.

![Choose the simulator](images/13_simulator_choice.png)

| Choice | The EM result goes in as | Use it for |
| --- | --- | --- |
| ngspice, EM model by snp2le | an equivalent circuit (fitted by snp2le) | DC, AC, transient, noise |
| VACASK, EM model by snp2le | an equivalent circuit (VACASK format) | as ngspice, plus harmonic balance |
| Xyce, EM model by snp2le | an equivalent circuit (snp2le's Xyce format) | DC, AC, transient, noise, harmonic balance |
| Xyce, the .sNp file | the S-parameter file itself (YLIN element) | harmonic balance only: Xyce treats it as open in AC and DC |
| Spectre, the .sNp file | the S-parameter file itself (nport element) | all analyses; add your PDK's model includes |

The result shows what was written:

![Done: the circuit and its equivalent circuit](images/13_circuit_done.png)

For the snp2le choices you get two files: the circuit (`..._ngspice.cir`) and the EM model's equivalent circuit
(`..._le.cir`), which the circuit includes.

**What can go wrong:**

- **"no 0 Hz point in the .sNp: the EM model is connected through 1 uF DC blocks":** your result has no DC point
  ([Frequencies: start at 0](#frequencies-start-at-0)). The circuit still works: the DC blocks keep the EM model out
  of the bias.
- **"the port map has no signal layers (older export)":** export again with the current plug-in.
- **snp2le not found:** choose the Python of the environment where snp2le is installed.
- **"these devices do not have all their ports in the EM model":** the EM region cut the device, or one of its ports has
  no complete settings. Enlarge the region so that it holds the whole device, then export and simulate again.
- **"UNSTABLE in the time domain":** see [Fit order and stability](#fit-order-and-stability).

### What is in the circuit

The circuit is one subcircuit. Its pins are the ports that belong to no device: the pads and the bias input.

**Pin names:** each pin has the name of its net in your layout, here `Cas_out`, `Cas_in` and `Cas_Bias`. The
plug-in reads the text labels that you placed on the metal (SG13G2: a metal's text or pin layer, e.g.
TopMetal2.text) when it exports. A pin whose net has no label is called `port<N>`, with N the port number of the
export. The first lines of the circuit file list each pin with its port number.

**Inside:**

- **the EM model**, with one pin per port;
- **the PDK transistor models**, each terminal connected directly to its port's pin (npn13G2 with Nx, le, we from
  your layout);
- **the resistors**: PDK models, or ideal resistors of the label value for static resistor cells;
- **1 mH inductors** between the ports of each net, and to ground for the ground net (each with 1 mΩ in series, so
  that your testbench may join two pins of one net).

![Around the transistors: device pins on the EM pins, and the 1 mH ties](images/13_device_wiring.png)

**Why the 1 mH inductors?** A port measures a voltage between a device pin and its REF patch. The patch has no DC
connection to anything, so the EM result alone does not tell the circuit simulator at which DC potential a
transistor sits. The inductors tie each terminal to the rest of its net: at DC they are shorts and carry the bias, at
RF (GHz) they are open and leave the signal to the EM model. The port map tells which ports are on the same net.

The full circuit with the testbench, the layout's wiring drawn as dashed lines inside the EM model:

![The cascode as simulated](images/13_full_circuit.png)

### Using it in your testbench

ngspice example (`--pdk` given, so the model library lines are active):

```spice
.include cascode_em_dc_ngspice.cir
* the circuit: .subckt cascode_em_dc_ngspice Cas_out Cas_in Cas_Bias
Vcc  vcc 0 2.5
Lc   vcc Cas_out 1u        ; bias tee at the output
Cout Cas_out out 10p
Rl   out 0 50
Vb   vb 0 0.9
Lb   vb Cas_in 1u          ; bias tee at the input
Vin  src 0 dc 0 ac 1
Rs   src in 50
Cin  in Cas_in 10p
Vbias Cas_Bias 0 1.9
X1 Cas_out Cas_in Cas_Bias cascode_em_dc_ngspice
```

The pins are connected by their position, in the order of their port numbers, so a testbench written for an
earlier export, with `port1 port2 port15`, works unchanged.

- **VACASK:** include the `.inc` file. VACASK finds the PDK's models through the PDK's `.vacaskrc.toml`: copy it next
  to your testbench.
- **Spectre:** the PDK include lines are written as comments: replace them with the includes of your SG13G2 PDK
  installation.

### Using it in xschem

For ngspice and Xyce, Create Circuit also writes two files for [xschem](https://xschem.sourceforge.io), next to the
circuit:

- `<name>.sym`: a symbol of the circuit, with one pin per net name. It carries the include of the circuit file, so
  you only place the symbol: there is nothing to add to the netlist by hand. The include has the full path of the
  circuit file: if you move the files, create the circuit again.
- `<name>_tb.sch`: a starter testbench with the symbol, a label at each pin and an operating point analysis. If you gave
  Create Circuit no PDK folder, it also has the PDK's model library; else the circuit file loads it. Open it, add your
  sources and loads, and extend the commands. It is written once: when you create the circuit again, your testbench is
  kept and only the symbol and the circuit are replaced.

![The starter testbench in xschem, made without a PDK folder: the circuit as a symbol with its pin names, the model library and the commands](images/13_xschem_starter.png)

Open the testbench in xschem with the PDK's settings, as for any IHP SG13G2 schematic (in the IIC-OSIC-TOOLS image:
`xschem <name>_tb.sch`), or from a design environment such as Door. If you moved the files, or if xschem runs in a
container that has them elsewhere, start xschem in their folder. **Netlist** and **Simulate** in the top right corner
run ngspice.

The cascode with bias tees and two 50 Ohm ports, as a finished example (`examples/cascode/xschem/tb_cascode.sch`):
ngspice's S-parameter analysis (`sp`) gives S11, S21 and S22 directly, and "load the results" shows them in the
graphs.

![The cascode testbench in xschem with its results: S21, S11 and S22 from 1 to 200 GHz](images/13_xschem_testbench.png)

ngspice prints the supply current and the gain:

```
-i(vcc) -i(vbias) = 1.146351e-02
s21_10g             =  2.16948e+01
s21_100g            =  7.91200e+00
```

The model library lines come from the testbench here (`.lib $::SG13G2_MODELS/...`). If you gave Create Circuit the
PDK folder, the circuit file has them too: remove them in one of the two places.

### Fit order and stability

Create Circuit starts with a small equivalent circuit (snp2le order 6) and makes it larger (order 10,
then 16) when the fit is not close enough: when its error over all S-parameters is too large, or when the fit had to
be moved much to meet the 0 Hz point, a sign of a poor fit at low frequencies. The result says which order it used.
More ports usually need a higher order; a larger circuit simulates a little slower.

**Stability:** an equivalent circuit follows the S-parameters up to the highest simulated frequency. Above it, nothing
in the data says how it should behave, and it can give out more power than it takes in. AC and S-parameter results
don't show this, but a transient or harmonic balance simulation can grow without any input signal. Create Circuit
checks each fit for this, with simple passive elements in place of your devices, and prefers a stable one. If no order
is both close and stable, the result and the header of the circuit file say **UNSTABLE in the time domain**:

- For DC, AC and S-parameters, use the circuit as it is.
- **If the warning names a passive fit limit**, this is the best way. Enter this limit in **Passive fit limit** and the
  order that is named with it in **Fit order**, then create the circuit again, under another name. Such an equivalent
  circuit never gives out more power than it takes in: the circuit is stable, and it carries the thermal noise of the EM
  structure. It takes time and memory, 6 minutes and 11 GB for 13 ports at order 12, and KLayout waits for it. Needs snp2le
  0.2.2 or newer.
- Otherwise, for harmonic balance, choose the order that the warning names in the **Fit order** field and create the
  circuit again, under another name. It is less close, so compare its S-parameters with the first one. Example: a 60 GHz power
  amplifier with 13 ports. The automatic choice, order 16, was accurate but failed in harmonic balance; orders 8 and 10
  worked, with 0.3 to 0.5 dB less gain than the S-parameters give.
- A long transient simulation is not safe with an unstable circuit: without an input signal, the outputs must stay at their
  operating point.
- If you chose a `_deembedded` file without port walls, use the one without `_deembedded`.

The check does not replace a stability analysis of your amplifier with its real transistors.

### Noise and Xyce

**Noise:** the equivalent circuit carries the thermal noise of the EM structure, the noise its losses really produce
(snp2le's thermal noise option). Without it, a noise figure misses the loss of the EM structure: in the cascode
example, 1.74 dB instead of 1.81 dB at 10 GHz in ngspice. snp2le adds this noise only when the fitted model is
strictly passive. When it cannot, the circuit is written without it, and a note in its header and in the result says
so.

**Xyce needs snp2le 0.2.0 or newer.** Xyce has no noiseless resistor, which the equivalent circuit needs. snp2le's
Xyce format, from snp2le 0.2.0 on, writes those resistors as noiseless conductances instead. With an older snp2le the
circuit still works for DC, AC, transient and harmonic balance, but its noise results are wrong (the note in its
header says so): update it with `pip install --upgrade snp2le`.

## The cascode example: results

> **In this chapter:** what the flow gives for the example, and how much each modelling choice matters.
>
> **Why it matters:** it shows what to expect, and which numbers to check in your own design.

The exported cascode, with all 15 ports:

![The exported cascode with its ports](images/14_layout_ports.png)

**The EM model as a circuit:** snp2le's equivalent circuit reproduces the Palace result within 0.003 in S, for all
225 S-parameters from 1 to 200 GHz:

![The equivalent circuit against the EM result](images/14_fit.png)

**The amplifier:** with Vcc = 2.5 V, Vb = 0.9 V and Cas_Bias = 1.9 V, the cascode draws Icc = 11.3 mA, and S21 is
21.6 dB at 10 GHz, 7.9 dB at 100 GHz and −1.0 dB at 200 GHz. The core is unmatched: it has no matching networks.

![Gain and match of the cascode](images/14_amplifier.png)

**The simulators agree:** VACASK gives the same result as ngspice. Xyce gives the same operating point, and S21 0.5 dB
higher at 100 GHz, which comes from Xyce's version of the transistor model, not from the EM model.

**The cost of the simple wiring:** connecting the transistors directly to the EM model ties their REF patches to
ground, which adds a few fF. In the cascode that lowers S21 by 0.06 dB at 10 GHz and 0.4 dB at 200 GHz.

## Thermal simulation

> **In this chapter:** the thermal flow at a glance, and the panel's Thermal tab.
>
> **Why it matters:** a transistor that dissipates power heats itself and its neighbours. Its temperature changes
> its current, its gain and its lifetime. The self-heating in a compact model knows only the device itself: not the
> neighbours, not the wiring that carries heat away, not the substrate and package below. A thermal simulation of
> the layout includes all of that.

This flow is experimental. It needs gds2palace 0.13.0 or newer and setupEM 0.18.4 or newer, as the EM flow.

### The thermal flow

The thermal flow starts from the same layout and region as the EM flow. It needs no ports, and the devices stay as
they are:

1. **In KLayout**, the EM panel's **Thermal** tab lists one heat source per transistor and resistor
   ([Heat sources](#heat-sources)). **Export for Thermal...** writes the model for setupThermal
   ([Export for Thermal](#export-for-thermal)).
2. **Your circuit simulation** gives the power of each device.
3. **In setupThermal**, **Load powers...** sets these powers on the heat sources. You choose where the temperature
   is fixed, and Elmer computes the temperatures.
4. **The temperature of each device** comes back as a table with its schematic instance name, for your circuit
   simulation ([setupThermal and back to the circuit](#setupthermal-and-back-to-the-circuit)).

### The Thermal tab

Switch the EM panel to **Thermal** at the top:

![The EM panel in Thermal mode, with the heat sources of the cascode](images/15_panel_thermal.png)

- **Stackup** and **Region**: as for EM ([The stackup](#the-stackup),
  [Choosing the region](#choosing-the-region-to-simulate)). The stackup needs thermal data: the gds2palace stackups
  for EM and thermal, e.g. `SG13G2_FEM_300um.xml`, have it.
- **Sources**: the heat sources, one per device in the region, with its marker layer, device, schematic name, heat
  area and where the heat area comes from.
- **Names**: the schematic instance names, from your LVS run ([Instance names from LVS](#instance-names-from-lvs)).
  Optional.
- **Boundary**: the fixed temperatures of the last thermal export. You choose them in setupThermal.

The EM steps (ground, devices, ports) are hidden. A thermal model needs none of them.

## Heat sources

> **In this chapter:** where the export puts the heat of each device, and what it keeps around it.
>
> **Why it matters:** the temperature is highest where the heat is made and falls steeply around it. A heat source
> of the wrong size or height gives the wrong temperature.

### Where the heat is made

A transistor generates its heat in a small volume: at the emitter of an npn, under the gate of a MOSFET. A resistor
heats along its body. So the heat source must have the size of that volume, not the size of the whole device. A
larger area spreads the heat and gives too low a temperature.

The IHP PDK draws these areas itself, on **HeatTrans (51/0)** and **HeatRes (52/0)**: one rectangle per emitter
or gate finger, and the body of each resistor. The export takes them. PDK cells without them (older PDK versions,
or static cells) get the same rectangles from the device's own layers, as the PDK does it: each npn emitter window
(EmWind, 33/0) grown by 0.05 µm, each MOS gate finger, each resistor body. The **Heat area** column says which one
was used. Only a device with neither gets its bounding box, with a warning.

Each heat source:

- goes on a marker layer of its own, from 201 upward. Layers that the stackup or your own markers use are skipped;
- sits in a heat target layer of the stackup: **HEAT_TRANSISTOR** (the top 40 nm of the silicon) for a transistor,
  **HEAT_RESISTOR** (the resistor's polysilicon body, on the field oxide) for a resistor. A stackup without these
  layers (gds2palace before 0.10.0) puts every heat source in the height of **Activ**, and the devices come out
  too cool;
- gets one power, which Elmer spreads over the device's fingers by their area.

The metal, contacts and vias of the devices stay in the model, since they carry heat away. So does the silicon
around each npn emitter, which the PDK draws on Activ.mask (1/20), not on Activ: the export keeps datatype 20
too, and setupThermal reads it as Activ. Without it, the heat sources would sit in oxide, and the temperature
rise would come out about twice too high.

**To see the heat areas in KLayout:** they are small and lie under all the metal. Show all hierarchy levels (`*`),
hide all layers, and switch on HeatTrans and HeatRes (or EmWind, for an npn without HeatTrans). In the exported
layout they are on the marker layers.

### Transistors

In an npn13G2 the emitter is connected to Metal1 directly over its emitter window, without a contact. The export
draws the emitter windows as contacts, on **Cont**, so the heat also flows up through that connection into the
wiring. Without them an npn13G2 comes out about 8 % too warm.

### Resistors

Resistor temperatures are not validated yet.

- **The heat source** is the resistor's polysilicon body, on the oxide that insulates it from the substrate. Most of
  the temperature rise is across that oxide, whose thermal conductivity is the least certain input.
- **The heads:** the polysilicon heads under the contacts are not heated, but they carry heat from the body into the
  contacts and Metal1. The export draws them on **HEAT_RESISTOR** as plain shapes, without the contacts' footprints
  (gds2palace 0.13.0 and newer; an older gds2palace stops with "Cont touches another conductor layer"). For a
  0.5 × 0.5 µm rhigh the heads lower the thermal resistance by about 40 %, for 4 × 4 µm by about 8 %.
- **The mesh:** a narrow resistor needs a fine mesh at its heat source, about 0.06 µm; 0.125 µm is enough from about
  2 µm width.

### Without the resistors

A chip can have many resistors that dissipate almost nothing. Each of them still makes the model larger and slower
to build. Switch off **resistors as heat sources** under the **Sources** step (or **EM > Thermal > Resistors as Heat
Sources**): the resistors then get no heat source and their polysilicon is not drawn. Their metal and contacts
stay, and the transistor temperatures stay the same. The Sources table shows what the export will contain. The
setting is remembered per layout.

The resistors are then not in setupThermal's tables. Leave the switch on when a resistor carries real power. Check
this in your circuit simulation: a bias or load resistor can dissipate as much as a transistor.

### Your own heat sources and boundaries

You can also draw your own markers, e.g. a pad area with a fixed temperature, or the heat source of a block without
PDK devices. The export keeps them on their layers. It recognises them in two ways:

- the layers your own setupThermal file for this layout uses (a `.tsimcfg` next to the layout, with this GDS file);
- shapes on 201 ... 299 that are not EM ports.

Their settings (power, temperature, target layer) go into the exported `.tsimcfg`.

**EM ports and thermal markers in one layout:** give them different layer numbers. EM ports are on 201 ... 299. Put
thermal markers e.g. on 401 ... 499, which no stackup of gds2palace uses.

## Export for Thermal

> **In this chapter:** the schematic names of the devices, the thermal export, and where the heat leaves the model.
>
> **Why it matters:** the powers come from your circuit simulation, by schematic instance name. And the heat must
> leave the model somewhere: without a boundary, there is no temperature.

### Instance names from LVS

The powers come from your circuit simulation, per schematic instance: `Q1`, or `Xcore.Q1` for a device in a
subcircuit. To find each device's instance, the plug-in reads the database of a KLayout LVS run of this layout
against your schematic. IHP's LVS deck writes it (`.lvsdb`).

Choose the file in the **Names** step (or in the export dialog). Each heat source then gets its instance name. LVS
may have been run on the exported cell, or on a cell that contains it once. A heat source without a matching LVS
device gets no name, and the Names step lists it.

Without LVS, the export still works. The heat sources then have only their layout names, e.g.
`npn13G2@-7230,590`, and the powers file must use those.

### The export

Press **Export for Thermal...**:

![The thermal export dialog](images/15_export_thermal.png)

- **Heat sources**: how many, and which of them have no heat area of their own. It also says when the resistors are
  left out.
- **Boundaries**: your own boundaries in the layout, if any.
- **Left out**: layers with shapes in the region that are not in the stackup.
- **Instance names**: the LVS database.

You get three files, e.g. for `cascode_thermal.gds`:

| File | Content |
| --- | --- |
| `cascode_thermal.gds` | the flat layout: stackup layers with the devices as drawn, the heat sources and the region outline on marker layers |
| `cascode_thermal.tsimcfg` | setupThermal's settings: layout, cell, stackup, one heat source per device (0 W) and a placeholder boundary |
| `cascode_thermal_thermalmap.json` | which device and instance each heat source layer belongs to |

**Exporting again** keeps everything you set in setupThermal: mesh, boundaries, and the power and name of every
device still in the region.

### Boundaries

Heat must leave the model somewhere. Usually that is the backside of the chip, on a heat sink or a carrier. Which
face is right depends on the assembly, so the export does not choose it. It writes the region outline on the first
marker layer, with a placeholder: a fixed temperature of 300 K without a target layer.

setupThermal lists it as **region outline: choose the target layer**, and does not build the model until you do. The
target layer is the height of the fixed temperature: e.g. **BACKSIDEGND** for the substrate backside, if your
stackup has it. Set the temperature too, e.g. the heat sink's.

The side faces of the model are adiabatic: no heat leaves there. Choose the region with enough substrate around the
devices, so that this does not matter.

## setupThermal and back to the circuit

> **In this chapter:** the thermal run in setupThermal, and the device temperatures back in your circuit.
>
> **Why it matters:** the temperature of each device is what your circuit simulation needs. It is only as good as
> the powers you load and the mesh at the heat sources.

### In setupThermal

**Open in setupThermal** in the panel opens the export. You can also choose **setupSim** in the export dialog: it opens
thermal exports too. Then:

1. **Powers:** in the **Thermal Sources + Boundaries** tab, **Load powers...** reads a file from your circuit
   simulation, one line per device: instance name and power in W, separated by a comma, semicolon, tab or spaces.

   ```text
   instance, power
   Xcore.Q1, 12.5m
   Xcore.Q2, 12.5m
   R1, 0.2m
   ```

   SPICE suffixes are fine (`12.5m`, `12.5mW`, `12.5e-3`), and so is a header line. setupThermal reports heat
   sources without a power and names that match none. Nothing is set to 0 W silently.
2. **Boundary:** choose the target layer of the region outline ([Boundaries](#boundaries)).
3. **Mesh:** the mesh at the heat sources must be fine. An npn's emitter is 0.17 µm wide, and a mesh that is too
   coarse there, or grows too fast, gives too low a temperature. Set a fine value only where it is needed, with
   **Advanced...** next to **Mesh size at heat sources**: e.g. 0.125 µm for the npn sources and the default for the
   resistors. The setupEM guide explains the mesh settings (Mesh tab, setupThermal).
4. **Solver:** for a large mesh, choose the iterative solver. The direct solver needs much more memory: on a laptop
   it failed at about a million elements.
5. **Create Model** and run.

![setupThermal after Load powers..., with the boundary on BACKSIDEGND (example powers)](images/15_setupthermal_sources.png)

### Temperatures back to the circuit

After the run, setupThermal lists the temperature of each heat source in the log, and writes the same table to
`<model>_temperatures.csv` next to the model script. The command line does the same without the GUI:
`python -m setupEM.thermal_results <model>.tsimcfg`.

| Column | Meaning |
| --- | --- |
| `instance` | the schematic instance name (from LVS) |
| `device`, `pcell`, `layer` | the layout device and its heat source layer |
| `power_W` | the power set for it |
| `T_mean_K` | the average temperature over the heat source: the device temperature |
| `T_max_K` | the hottest point of the heat source; depends more on the mesh |
| `dT_mean_K`, `dT_max_K` | the rise above the lowest fixed temperature of the model |

In your circuit simulator, set each instance's temperature rise to its `dT_mean_K` (e.g. `dtemp` in ngspice,
`trise` in Spectre).

**Good to know:**

- The temperatures include the heat of all devices. For the self-heating of one device alone, set only its power.
- If the device model computes self-heating too (IHP's npn13G2 model has a thermal resistance, `rth`), the
  device's own heating counts twice. Then switch the model's self-heating off, or give it only the rise caused by
  the other devices (a thermal run without this device's power).
- A device's power depends on its temperature. If the temperatures change the powers noticeably, simulate the
  circuit again with the new temperatures, load the new powers, and run the thermal model once more.

## Cleaning up a tape-out layout

> **In this chapter:** removing dummy fill, and filling the cheesing holes, before you set up the EM model.
>
> **Why it matters:** a layout ready for tape-out has tens of thousands of shapes that mean nothing to the EM
> fields, but clutter the view, slow down the checks and make the mesh much larger. Clean up once, at the start,
> before you place ports.

Both functions are in **EM > Clean Up Layout**. Both work on the current cell, in one undo step (**Edit > Undo**).

### Dummy metal fill

**EM > Clean Up Layout > Remove Dummy Fill** removes the dummy metal fill: the small tiles that clutter the view and
are hard to hide.

**What counts as fill:** a shape on a metal of the stackup, on any datatype, that floats and repeats.

- It **floats** when nothing connects to it: no via of the stackup, no label, no port, and it is not part of a
  device.
- It **repeats** when its size is found at least 20 times among the floating shapes.
- Markers on other datatypes, such as a no-fill area, do not count: they are no metal.

This works for any fill tool, whether the fill is drawn on its own datatype or on the drawing datatype, flat or as a
cell placed many times.

**What stays:**

- all vias and via arrays (via layers are not searched at all);
- every shape that a via, a label or a port touches;
- a single floating shape (a shield, a test structure);
- devices, and the layers that are not metals of the stackup (e.g. GatPoly fill stays);
- drawn metal (datatype 0, or the datatype the stackup names for the layer) that touches a shape of any other
  datatype, a marker for example. Drawn metal is part of your EM model, so it is treated more carefully.

**Good to know:**

- A fill tile cell loses the placements that are fill. If none is left, the cell is deleted.
- Fill on the drawing datatype is floating metal in the EM model: removing it removes its coupling capacitance. Fill
  on its own datatype is not exported anyway; removing it only cleans up the view.
- If your stackup computes a metal from drawn layers (Metal1 as 8/0 NOT 8/24), fill is searched on the layer you
  draw that metal on (8/0). The slits (8/24) are never fill. If the metal is drawn on several layers (Metal1 as
  8/0 OR 9/0), a shape counts as floating only if the combined metal floats there.
- Large layouts take a while: about 60 s for 600,000 fill shapes.

### Cheesed metal and many small shapes

Density rules put many small openings into wide metal ("cheesing"), and a layout is often drawn from many
overlapping pieces: via stacks with their own metal pads, tiles, lines. To the EM fields this is solid metal, but
every opening and every piece adds edges that the mesh must follow, and the plug-in's checks get slower. Convert the
layout once, before you place ports: **EM > Clean Up Layout > Fill Density Holes and Merge Metal**.

- **Holes:** on every metal of the stackup (not the vias), an opening size found at least 20 times is cheesing and
  is filled, in any shape. Openings of other sizes belong to your circuit and stay.
- **Merge:** then the metal of the current cell is merged into as few polygons as possible. The metal of subcells
  placed at least twice (via stacks, MIM capacitors) is merged in too, and so is the metal of a subcell that holds
  filled holes (a cheesed plane in a cell of its own).
- **Derived metals:** for a metal the stackup computes from drawn layers (Metal1 as 8/0 NOT 8/24), the layer you
  draw it on (8/0) is filled and merged; the slits (8/24) are left as they are. A metal drawn on several layers
  (8/0 OR 9/0) has its openings found in the combined metal and filled on the first layer (8/0).
- **What stays:** devices, PDK cells, other subcells, cells that are also placed somewhere else, all vias (the export
  writes every via, and gds2palace corrects the via arrays itself), texts and the plug-in's own marked shapes.
- **The result:** a message lists per metal the holes filled and the polygons before and after. On the 60 GHz PA of
  the examples: 2899 metal polygons before, 387 after.

**Never tape out a converted layout:** the filled holes break the density rules. **Edit > Undo** takes the
conversion back, but once you save and close the layout, the change stays. Convert a copy (File > Save As first) if
you are unsure.

## Port walls: calibrated ports at the cut

> **In this chapter:** calibrated ports where the region cuts your lines, instead of via ports.
>
> **Why it matters:** a via port at the cut includes the port's own inductance, which setupEM can only estimate. A
> port wall removes the port from the result by calibration, so the reference plane is exactly at the cut.

gds2palace can calibrate the ports at the cut: the side of the region becomes a *port wall*, a metal wall right at
the layout edge, and the port is removed from the result by two short line standards with the same cross-section
(see "Calibrated de-embedding at port walls" in the gds2palace user guide).

### Making port walls

1. Tick **as port walls** next to **Create Proposed Ports**. The proposed rows now say "in-plane, port wall ymin"
   (or xmin, xmax, ymax).
2. Press **Create Proposed Ports**. Each new port is an in-plane port on the cut metal, pointing into the region.
3. Export. The export makes every side of the region with an in-plane port on it a port wall in the .simcfg; the
   other sides keep their boundary. The status line names the port walls.

An in-plane port that you draw yourself on the region's edge also makes that side a port wall. A side that was a
port wall but has no in-plane port any more (you changed the ports to via ports) is no port wall after the export:
it gets the boundary, margin and air of the other sides.

Unticked, the plug-in makes via ports as before: they work with any boundary, so they stay the default.

### Where port walls work

Port walls need a region box that cuts the layout where the lines are simple:

- **Straight lines, cut at a right angle.** The cross-section at the cut must stay the same for some length into
  the region: at least D, the span of the lines plus twice their distance to ground, and better also half the
  device's size. setupEM shows both numbers and warns when the device is closer; a port wall can also be moved
  outward (Extension in setupEM). Only the metal within D of the lines counts: a pad frame or a slot in a plane
  farther away may end or change near the cut, which setupEM reports but accepts.
- **Ground metal that reaches the cut** next to or under the lines. Ground on the same metal is enough here,
  e.g. the ground strips of a coplanar line (a via port would need another metal). If the Ground line says
  "not found", mark the ground strips first (the EM Ground tool, or Mark Selected in the Ground details).
- **No cheesing holes at the cut.** The standards copy the cross-section at the wall along their whole length, so a
  hole that the cut goes through would become a slot in them. Run
  [Fill Density Holes and Merge Metal](#cheesed-metal-and-many-small-shapes) first; setupEM's check reports a
  cross-section that changes right at the wall.

## Splitting the region into pieces

> **In this chapter:** a large region simulated as several pieces, joined into one result.
>
> **Why it matters:** a large region takes long to simulate, and each change to one part means simulating all of it
> again. Split into pieces, each piece is simulated as its own model, and only a changed piece runs again.

### How it works

Each piece is simulated as its own model, and setupEM joins the results into one result of the whole region.

This works because of the [port walls](#port-walls-calibrated-ports-at-the-cut). Where two pieces meet, a line
crossing the cut gets one port wall port in each piece. Both ports are calibrated with their reference plane exactly
on the cut, so the two results connect there without an overlap or a guess.

### Splitting step by step

1. **Mark the region** as usual (one box on 800/0).
2. **Split it.** Press **Split Region** (Region details, or EM > Region > Split Region Tool) and click in the box where
   you want the cut: a click cuts vertically, Shift+click horizontally. The pieces are named p1, p2, ... and keep
   their names when you move or resize them. You can also draw more boxes yourself; boxes that share an edge meet at
   a cut.
3. **Mark the ground**, if not done yet. The ground must reach every cut.
4. **Create Proposed Ports.** The table lists the cut ports per piece ("p1: ... port wall at the cut to p2
   (joined)"). Ports at a cut are always port wall ports, whatever the **as port walls** box says, because only
   those can be joined.
5. **Export for EM.** The export writes the whole region as usual and every piece into a folder next to it
   (`<name>_pieces`). Open `<name>.simcfg` in setupEM: the Models list shows the pieces; Start Simulation runs them
   and writes the joined result where a single model would have it.

The **Export #** column shows each port's number in its piece and in the joined result. The **Ground of** choice
in the Region details picks the piece whose ground the Ground line shows.

### Where to cut

- **Across simple feed lines**, as for any port wall: straight lines, the same cross-section for at least D on both
  sides of the cut, no device closer than D. setupEM checks every piece's port walls as usual.
- **Ground metal at the cut.** The cut is a metal wall through the whole stack, the substrate included. The join
  was checked with ground metal along the cut lines (coplanar grounds, a Metal1 plate under a microstrip). Where the
  return current of a line flows in the substrate instead (no ground metal near it, e.g. a coil over bare
  substrate), the wall changes that current. Cut there only after a check against the full model.
- **Not through coupled parts.** The cut is a metal wall in both pieces, so nothing couples across it except
  through the lines that cross it. Two inductors side by side in different pieces do not see each other in the
  joined result. The export warns when metal lies close to both sides of a cut without crossing it.
- **One set of settings.** In setupEM the frequencies, mesh, solver and boundaries are those of the whole region,
  the same for all pieces; a cut is a port wall in both pieces. One piece can have its own mesh, e.g. a finer one.

### Reopened later, or a new revision

The boxes are part of your layout, so they are lost when you don't save it (a read-only layout, for example).
**Import Pieces...** in the Region details takes the boxes, their names and the ground marks from an earlier
export's .simcfg. Then Create Proposed Ports puts the cut ports back.

The import also works for a new revision of the design in another file, or another design on the same frame. It
warns when a cut no longer crosses the lines it crossed, runs through a device, or a ground mark hits no metal.
Because the names stay the same, setupEM reuses the results of the pieces that did not change.

## Why resistors should be replaced

> **In this chapter:** what goes wrong when a resistor stays in the EM model as drawn.
>
> **Why it matters:** an unreplaced resistor comes out too low, up to about 13 % for rhigh and rppd. Replaced by
> ports, it is the PDK model in the circuit, with the correct value and its temperature behaviour.

### The PDK's two corrections

The PDK does not compute a resistor's value from its drawn shape alone. Its pcells and SPICE models add two
corrections:

- **A width offset.** The PDK uses an effective width that differs from the drawn one: rhigh 0.04 µm narrower,
  rsil and rppd 0.01 µm and 0.006 µm wider. This changes the width only, not the length.
- **An end resistance.** Where the silicided contact head meets the resistor body, each end adds a resistance
  per µm of width. It is not part of any drawn sheet.

An unreplaced resistor stays in the EM model as a sheet of the drawn size, with the nominal sheet resistance. The
width offset is missing. Of the end resistance, the EM model has only what its contacts (Cont) contribute.

Both corrections are fixed amounts: a fixed width offset, and a fixed resistance at each end. They do not grow with
the resistor. So the smaller the resistor, the larger their share, and the larger the error: physically small
resistors are affected most. The width offset hurts narrow resistors, the end resistance hurts short ones.

### How large the error is

Palace simulations of the PDK cells, as drawn, give:

| Resistor (w × l) | PDK | EM model | Error |
| --- | --- | --- | --- |
| rhigh 0.655 µm × 1.245 µm (cascode, 3 kΩ) | 2997 Ω | 2599 Ω | −13 % |
| rppd 1 µm × 1.665 µm | 500 Ω | 442 Ω | −12 % |
| rhigh 0.5 µm × 4.29 µm (cascode, 13 kΩ) | 13.0 kΩ | 11.7 kΩ | −10 % |
| rhigh 2 µm × 1.325 µm | 999 Ω | 906 Ω | −9 % |
| rsil 0.5 µm × 2.33 µm (cascode, 50 Ω) | 50.0 Ω | 48.9 Ω | −2 % |
| rsil 2 µm × 13.06 µm | 50.0 Ω | 49.9 Ω | −0.2 % |

rhigh and rppd come out about 10 % to 13 % low. rsil is close: its contacts in the EM model happen to make up
for most of its end resistance.

That is why **include resistors** is ticked by default. If a resistor stays in the EM model, the **Devices** line
shows orange and says so.

## Dies in an assembly

> **In this chapter:** the devices and heat sources of dies placed in an assembly by chiplet_xml_composer.
>
> **Why it matters:** an assembly of dies (dies on an interposer or on each other) is saved as one flat layout, with
> the dies' layers on other numbers. The plug-in can't recognise devices there. So the devices are handled in each
> die's own layout, and they travel with the die into the assembly.

Both flows work the same way: the die's own export, made in the die's own layout, is the die's input in the composer.
The composer places it in the assembly. You need
[chiplet_xml_composer](https://github.com/volkermuehlhaus-claude/chiplet_xml_composer) from GitHub (it is not on
PyPI), with gds2palace 0.16.0 or newer and setupEM 0.25.0 or newer.

### Devices of dies in an assembly

For the EM flow, the devices are replaced in each die's own layout, and the ports travel with the die:

1. Open the die's own layout, with the die's own stackup. **Replace All** (with the resistors, if you want them as
   PDK models too), save the die, then **Export for EM** of the whole die.
2. In chiplet_xml_composer, choose EM at the top, give the die its EM export (Devices, on the die's page) and save
   the assembly. The die comes from its export: without the devices' shapes, with their REF patches and ports.
3. Open the assembly here, add your ports and **Export for EM**. The Devices line says how many devices of the dies
   are replaced; the port map names each one with its type and parameters.
4. After the simulation, **Create Circuit** on the assembly's port map puts the PDK models back, as for a single
   chip. For an assembly split at the bumps, use the port map the composer wrote next to the split
   (`<name>_split_portmap.json`): it finds the joined result by itself.

Each device port keeps its device's type and parameters (GDS property 205), so the port map has them also where
the device itself is gone. The port map of an EM export records the layout it was made from (`source`), as the
thermal map does: the composer tells you when the die changed after its export.

### Heat sources of dies in an assembly

For the thermal flow, the Sources line of an assembly layout says "no devices: an assembly of dies". The heat
sources of the dies come from each die instead:

1. Open the die's own layout, with the die's own stackup, and **Export for Thermal...** as for a single chip.
   Load the powers there or later.
2. In chiplet_xml_composer, give the part its thermal export, then save the assembly for thermal simulation. The
   composer places each die's export in the assembly and merges the heat sources, their names (`U2.Q1`) and their
   powers into one setupThermal file.
3. Open that file in setupThermal, choose the heat sink, and run.

The thermal map of each export records the layout it was made from (`source`). The composer uses it to tell you
when a die's layout changed after its export: then export the die again and save the assembly again. Powers set
for the assembly are kept, unless the die's own export brings new ones.

## openEMS instead of Palace

> **In this chapter:** using the export for an openEMS simulation.
>
> **Why it matters:** the export works for openEMS (gds2openEMS) too, but two choices must be made differently, and
> nothing stops you from mixing them up.

setupEM sets up Palace models only: for openEMS you write the model script yourself, as in the gds2openEMS examples.
It reads the exported layout (`cascode_em.gds`) and its cell. The `ports` list in `cascode_em.simcfg` has each
port's number, GDS layer, layers and direction, the values a port takes in a gds2openEMS script;
`cascode_em_portmap.json` says which port is what.

Prepare the export differently:

- **Stackup:** choose an openEMS stackup (from gds2openEMS), never a Palace one. They model some layers, e.g. the
  MIM dielectric, differently.
- **Devices:** don't replace them. Device ports end on a reference layer that only the Palace stackups have; for
  openEMS, simulate the layout without device replacement.

Check both before the export.

## Troubleshooting

> **In this chapter:** the messages of the plug-in, what they mean, and what to do, sorted by the step they belong
> to.

### Stackup and checks

| Message | Meaning | What to do |
| --- | --- | --- |
| Stackup: none chosen yet | no stackup for this layout | choose one ([The stackup](#the-stackup)) |
| Ground / Devices: needs a stackup | nothing can be checked without a stackup | choose one |
| not checked: no EM setup in this layout yet | the layout has no region box, ports or ground marks, and its stackup is only the last one used: it may be open for other work | choose the stackup, mark a region or draw a port; or press Run Checks |
| large region, not checked: Run Checks in the details | checks are skipped for speed | press Run Checks |
| no ground: mark a ground shape or add via ports | no via port reaches metal yet | place the pad ports, or mark ground ([Checks](#checks-ground-and-short-circuits)) |
| short circuit: both ends of via port(s) ... on the same net | the port is shorted by the layout, close to the port | check the port's from/to layers |
| the marked ground is N separate pieces in the region | the marked ground pieces connect only outside the region | enlarge the region, or check the marks |

### Ports and region

| Message | Meaning | What to do |
| --- | --- | --- |
| port N ... not simulated (incomplete) | port settings missing | set them (EM > Ports > Port Settings...) |
| layer '...' is not a metal of the stackup | a port uses a layer the stackup does not know | choose another layer in the port dialog |
| ... is not drawn at the port | the port's from/to layer has no metal at the port | check the port position and layers |
| All port layers 201..299 are used | no free port layer left | remove unused ports |
| N cut, no ground marked | the region box cuts metal, but no ground is marked yet, so every cut counts as signal (one row for all) | mark ground; the cuts are then sorted into ground and signal |
| N cut without ground | the region box cuts signal wires with no ground metal nearby | place those ports by hand |

### Devices

| Message | Meaning | What to do |
| --- | --- | --- |
| no PDK devices (SG13_dev pcells) in the cell | transistors not recognised | load the IHP PDK in KLayout |
| N read without the PDK library (SG13_dev not loaded) | KLayout did not load the IHP PDK (no SG13 menu; cells listed as `<defunct>`) | nothing for this layout: the devices are read as saved; start KLayout with the PDK to use its current cells |
| N pair(s) of REF patches touch | two devices would share a reference | keep devices apart, or check the layout |
| N terminal(s) not connected | a device terminal has no wiring in the region | enlarge the region, or check the layout |
| resistor "not replaced: EM gives R too low" | a resistor stays in the EM model as a sheet of drawn size, without the PDK's width offset and contact end resistance (about 10 % low) | tick include resistors and press Replace All ([Why resistors should be replaced](#why-resistors-should-be-replaced)) |
| exported EM model: N device(s) replaced by M port(s) | the open layout is an export (the GDS file of its own `.simcfg`): the export removed the replaced devices and kept their ports | nothing; Replace All and Undo Replace are off here, also when the stackup file is missing ("needs a stackup (exported EM model: ...)"). To change devices, edit the original layout and export again |
| N device(s) of the dies, replaced in their own layouts (M ports) | an assembly of dies: the device ports came with each die's EM export | nothing; to change a device, edit the die's layout, export it again and save the assembly again ([Dies in an assembly](#dies-in-an-assembly)) |

### Export and Create Circuit

| Message | Meaning | What to do |
| --- | --- | --- |
| This layout has not been exported yet | Open in setupEM or setupSim needs an export first | press Export for EM... |
| no 0 Hz point in the .sNp | the EM result has no DC point | start the sweep at 0 Hz ([Frequencies: start at 0](#frequencies-start-at-0)) |
| the port map has no signal layers (older export) | the export was made with an older plug-in | export again with the current plug-in |
| cmim (or rppd, rhigh) drawn with ..., but w x l is ... | KLayout redrew the PDK cell in a wrong size when it opened the file | set the cell's parameter Calculate to C (resistors: R), check w and l, and save |
| only ... is exported, ... is not. Create Circuit can't put this device back | the region cuts a replaced device | enlarge the region so that it holds all ports of the device |
| these devices do not have all their ports in the EM model | as above, found after the simulation | enlarge the region, then export and simulate again |
| UNSTABLE in the time domain | the equivalent circuit can grow on its own in transient and harmonic balance | [Fit order and stability](#fit-order-and-stability) |
| snp2le not found | the chosen Python has no snp2le | choose the Python of the environment where snp2le is installed |

### Thermal

| Message | Meaning | What to do |
| --- | --- | --- |
| Thermal: the stackup ... has no layer Activ | the heat sources sit in Activ, which this stackup lacks | choose a stackup for EM and thermal ([The Thermal tab](#the-thermal-tab)) |
| Thermal: no devices in the region | the export has no heat sources | choose another region, or draw your own heat sources |
| Thermal: N without a heat area (bounding box) | a device has no heat shapes and no layers to derive them from | check the device: its whole box heats, the temperature comes out too low |
| Thermal: N from the PDK's rule | the PDK cells draw no heat shapes (older PDK, static cells) | nothing: the rule gives the PDK's rectangles |
| Thermal: N cut by the region | a device is partly outside the region: only the part inside heats | enlarge the region |
| Names: no LVS device: ... | LVS has no device at this heat source | run LVS on this cell, or on a cell that contains it once |
| region outline: choose the target layer (setupThermal) | the placeholder boundary has no height yet | choose its target layer, e.g. BACKSIDEGND ([Boundaries](#boundaries)) |

## Reference

### Layers used by the plug-in

| Layer | Use |
| --- | --- |
| 201 ... 299 | ports: port number = layer − 200 (layers used by the stackup itself, e.g. SUBGND, are skipped) |
| 300 | REF_FOR_TRANSISTOR: the transistors' and resistors' REF patches |
| 800/0 | the EM region box; several boxes: the pieces of a split region |
| 201 upward (thermal export) | in the exported layout: the region outline, then one heat source per device (stackup layers and your own markers skipped) |
| 401 ... 499 (suggested) | your own thermal markers, apart from the EM ports |

### Stored in the layout

Saving the layout keeps its EM setup. The export copies none of this into `<name>_em.gds`.

| What | Where |
| --- | --- |
| Port settings (metals, direction, Z0) | GDS property 200 on each port shape |
| Boundary port mark | GDS property 201 on ports made by Create Proposed Ports |
| Replaced device | GDS property 202 on the device's REF patch and ports, 205 its type and parameters |
| Piece name (p1, p2, ...) | GDS property 203 on each EM region box of a split region |
| Piece of a cut port | GDS property 204 on ports made at a cut between two pieces |
| Stackup, last export, ground marks | layout meta info `klayout_em_export.stackup`, `.output`, `.ground` |
| Last thermal export, LVS database | layout meta info `klayout_em_export.thermal_output`, `.lvsdb` |

**Your original file is kept.** The first time the plug-in changes a layout that has none of its data yet (you
place a port, choose a stackup, mark ground, replace devices, ...), it copies the layout file as it is on disk to
`<name>.gds.bak`, next to it. The status bar says so. An existing `.bak` is never replaced. Saving the layout later
writes the EM setup into `<name>.gds`; the `.bak` is your original, without any of it. KLayout itself can keep
backups of every save as well: **File > Setup > Application > General**, number of backup files.

KLayout saves meta info in an extra cell `$$$CONTEXT_INFO$$$` in the GDS file. KLayout hides it, but other GDS
tools may show it as an empty top cell. (KLayout writes this cell anyway for a layout with PCells.)

The plug-in also keeps a copy of the stackup, the last export and the ground marks in `~/.klayout_em_export.json`.
It uses that copy only when the layout has none of its own.

### Before you pass the layout on

Before you pass the layout on, e.g. for tape-out, remove the EM setup:

1. Delete the shapes on the port layers, on layer 300 and on 800/0 (see [the layer table](#layers-used-by-the-plug-in)).
2. Remove the meta info in the Python console of the macro editor (**Macros > Macro Development**, F5), then
   save:

   ```python
   import pya
   ly = pya.CellView.active().layout()
   for key in ("klayout_em_export.stackup", "klayout_em_export.output", "klayout_em_export.ground",
               "klayout_em_export.thermal_output", "klayout_em_export.lvsdb"):
       ly.remove_meta_info(key)
   ```

A layout converted with **Fill Density Holes and Merge Metal** must not be passed on at all: use the original
([Cheesed metal and many small shapes](#cheesed-metal-and-many-small-shapes)).

### Files

| File | Written by | Content |
| --- | --- | --- |
| `<name>_em.gds` | Export | flat layout for the EM simulation |
| `<name>_em.simcfg` | Export | settings for setupEM |
| `<name>_em_portmap.json` | Export | ports: layout number, device and terminal, net |
| `<name>_em_pieces/` | Export of a split region | per piece `p1.gds`, `p1.simcfg`, `p1_portmap.json`; `full.simcfg` (the whole region as one model, to check the joined result) |
| `<name>_thermal.gds` | Export for Thermal | flat layout for the thermal simulation |
| `<name>_thermal.tsimcfg` | Export for Thermal | settings for setupThermal |
| `<name>_thermal_thermalmap.json` | Export for Thermal | heat sources: layer, device, instance name, heat area |
| `<model>_temperatures.csv` | setupThermal after Elmer | temperature per heat source and instance |
| `<model>.sNp`, `<model>_dc.sNp` | gds2palace after Palace | S-parameters, without and with the 0 Hz point |
| `..._<simulator>.cir` / `.inc` / `.scs` | Create Circuit | the circuit |
| `..._le.cir` / `_le.inc` | Create Circuit (snp2le) | the EM model's equivalent circuit |
| `~/.klayout_em_export.json` | the plug-in | remembered choices: stackup, the program that opens an export and where it is, Create Circuit settings |

### Limits

**Devices:**

- Only the IHP SG13G2 and SG13CMOS5L PDK cells are recognised as devices (npn13G2 family, nmos/pmos and their HV
  and RF variants, rsil, rppd, rhigh, moscap_n, moscap_p, SVaricap).
- Resistors from static cells (no PDK parameters) become ideal resistors of their label value: no temperature
  behaviour, no parasitics. A static npn cell (e.g. `npn13G2$1` in a layout saved without pcell context, as some fill
  tools write it) gets its size from its `Ae=Nx*Ny*we*le` label; without that label it is not replaced.
- Resistors left in the EM model (not replaced) come out too low: the sheet has the drawn size, without the PDK's
  width offset and contact end resistance. rhigh and rppd are about 10 % to 13 % low, rsil up to about 2 %
  ([Why resistors should be replaced](#why-resistors-should-be-replaced)). A resistor of several segments cannot be
  replaced yet.
- MOS capacitors and the varactor in Create Circuit (checked in the IIC-OSIC-TOOLS image of November 2026): ngspice
  runs both; VACASK runs moscap_n/p, but the PDK's VACASK model of SVaricap does not load; Xyce runs neither (the
  PDK's Xyce moscap model stops Xyce 7.10, and its Xyce models have no SVaricap). A static MOS capacitor or varactor
  cell (no pcell context) is not replaced: its label gives no size.

**The circuit:**

- The 1 mH ties are ideal: the wiring's DC resistance is not in the bias (in the cascode it would lower Icc by about
  6 %).
- The REF patch adds a few fF per transistor when the device is wired directly
  ([The cascode example: results](#the-cascode-example-results)).

**Split regions:**

- A split region's joined result has no coupling between the pieces other than through the lines that cross the
  cuts. Pieces are rectangles; a port wall covers the whole side of its piece, also beyond the cut.

**Thermal:**

- Resistor temperatures are not validated yet: from 0.5 × 0.5 µm to 4 × 4 µm, the thermal resistance was 0.75 to 1.9
  times the value of the PDK's resistor model ([Resistors](#resistors)).
- Instance names from LVS are tested with npn transistors and resistors. MOSFETs are supported, but not tested yet.
- The temperatures depend directly on the thermal conductivities in the stackup, above all of the silicon around the
  heat sources. For an npn13G2 with 8 emitters on a 750 µm substrate, the thermal resistance comes out within about
  1 % of the `rth` of IHP's npn13G2 model (1750 K/W), with a stackup that has the emitter contact; without it, about
  8 % above. The details are in the
  [README of the gds2palace IHP stackups](https://github.com/VolkerMuehlhaus/gds2palace_ihp_sg13g2/blob/main/XML_stackup/latest/IHP/README.md),
  section "Thermal properties". Use the temperatures as estimates, and for comparing devices and layouts.
