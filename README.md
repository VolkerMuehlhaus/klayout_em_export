# klayout_em_export

**Set up EM simulations where you draw: in KLayout.** A plug-in for RFIC designers that turns part of a layout into a
[Palace](https://github.com/VolkerMuehlhaus/gds2palace_ihp_sg13g2) or
[openEMS](https://github.com/VolkerMuehlhaus/gds2openEMS) model, made for the IHP SG13G2 PDK.

- **Ports in your layout:** click a metal edge; the settings are saved with the layout.
- **Simulate only the part that matters:** ports are proposed where the region cuts conductors.
- **Split a large region into pieces:** each piece is its own model, setupEM joins the results at calibrated cuts and
  reuses the pieces that did not change.
- **Back to your circuit:** transistors and resistors become ports, and the result returns as a circuit with the PDK
  devices, for ngspice, VACASK or Xyce (Palace only).
- **Fewer wasted runs:** checks for ground, shorted ports and floating device terminals before you simulate.
- **Tape-out layouts made simulation-ready:** removes dummy fill and fills density holes (60 GHz PA: 2899 → 387 metal
  polygons).
- **Thermal from the same layout:** one heat source per device, named from LVS (experimental).

![The EM panel next to the layout: stackup, region, ground, devices and ports, all checked](doc/userguide/images/11_main_window_ready.png)

## Status

Version 0.9.1, in active development. SG13CMOS5L works like SG13G2. Ports, the export and the checks work with any
gds2palace or gds2openEMS stackup; device recognition needs a [technology module](doc/ARCHITECTURE.md#technologies).

| To use | You need |
| --- | --- |
| EM export, device replacement, Create Circuit | gds2palace 0.9.3 or newer, setupEM 0.16 or newer (both on PyPI), snp2le |
| openEMS models | gds2openEMS, with an openEMS stackup; the model script is written by hand from the export |
| Thermal (experimental) | gds2palace 0.9.4 or newer, setupEM 0.17 or newer (both on PyPI); gds2palace 0.10.0 for the stackups with heat target layers, 0.13.0 for the resistors' polysilicon heads |
| Export again into a setupEM that is already open | Unreleased: branch `klayout-handover` of [setupEM](https://github.com/volkermuehlhaus-claude/setupEM/tree/klayout-handover) |
| Port walls, split regions (pieces) | gds2palace 0.10.1 or newer, setupEM 0.18.1 or newer (both on PyPI) |
| Ctrl+S in setupEM saving into the export's `.simcfg` (Open in setupEM) | setupEM 0.18.4 or newer |
| Create Circuit for Xyce with valid noise results | snp2le with its Xyce format, newer than snp2le 0.1.20 on PyPI: from [GitHub](https://github.com/iic-jku/snp2le) until its next release |

## Install

1. [KLayout](https://www.klayout.de) 0.29 or newer (tested: 0.29.4 on Windows, 0.30.12 on Linux) with the
   [IHP SG13G2 PDK](https://github.com/IHP-GmbH/IHP-Open-PDK).
2. setupEM with gds2palace and the Palace solver: the [install script of gds2palace](https://github.com/VolkerMuehlhaus/gds2palace_ihp_sg13g2/tree/main/scripts)
   (Linux, or Windows with Palace in WSL) sets up all three. Then `pip install snp2le` in that Python environment,
   for Create Circuit. By hand instead: `pip install setupEM snp2le`, and Palace on Linux as described for
   gds2palace.
3. The plug-in, from KLayout's package manager: **Tools > Manage Packages**, tab **Install New Packages**, select
   **klayout_em_export**, mark it for installation and press **Apply**; restart KLayout. Updates come in the tab
   **Update Packages**.

For development, clone this repo and link it into KLayout's `salt` folder instead (where KLayout loads its packages
from at every start), then restart KLayout:

```powershell
# Windows, PowerShell
New-Item -ItemType Junction -Path "$HOME\KLayout\salt\klayout_em_export" -Target <path to this repo>
```

```bash
# Linux
ln -s <path to this repo> ~/.klayout/salt/klayout_em_export
```

Don't install or update the plug-in from the package manager on a machine with that link: the package manager
replaces the folder `salt/klayout_em_export`, and through the link it can delete your clone (it did on Windows).

KLayout now has an **EM** menu, an **EM Port** button and the EM panel.

## Try it

Open the cascode `examples/cascode/cascode.gds` and go through the panel from top to bottom:

1. **Stackup:** choose `SG13G2_FEM_200um.xml` from gds2palace.
2. **Ports:** click a pad's metal edge with the **EM Port** tool.
3. **Devices:** press **Replace All**.
4. **Export for EM...** opens setupEM with your model. Run Palace.
5. **EM > Create Circuit from EM Result...** gives the circuit for your testbench.

## Documentation

- [User's guide](doc/userguide/klayout_em_export_userguide.md): step by step with screenshots, for designers
  ([PDF](doc/userguide/klayout_em_export_userguide.pdf)).
- [Examples](examples/README.md): the guide's cascode (with its EM result, to try Create Circuit), and two
  inductors in a region split into pieces, with port walls and reference results.
- [FAQ](doc/FAQ.md): the questions designers ask, from ground and ports to port walls, split regions and Create
  Circuit.
- [What's new](doc/CHANGES.md): the changes of each version.
- [Reference](doc/REFERENCE.md): every panel step, menu item and rule; the circuit wrapper; the headless JSON interface.
- [Cascode test report](doc/test_cascode_wrapper/README.md): from layout to circuit, with results.
- [Architecture](doc/ARCHITECTURE.md): modules, data formats and design decisions.
- [Notes for AI agents](doc/FOR_AI_AGENTS.md): for an AI assistant that helps you use the plug-in: the headless
  interface, and which tools take the export on to Palace, back to the circuit and to the thermal model.
- [AGENTS.md](AGENTS.md): working rules, tests and KLayout pitfalls for development.
- [Which tool for what](https://github.com/VolkerMuehlhaus/gds2palace_ihp_sg13g2/blob/main/doc/toolchain_overview.md):
  the other tools around this plug-in, from setupEM and the solver workflows to result plots and circuit models.

## Known limits

- Device recognition: IHP SG13G2 and SG13CMOS5L cells only. Device replacement is for Palace only.
- Capacitors and inductors are never replaced, and neither is a resistor of several segments.
- The Spectre circuit is written but not tested.
- A layout saved after **Fill Density Holes** must not go to tape-out.
- A split region's joined result has no coupling between the pieces other than through the lines that cross the
  cuts: cut across simple feed lines, not between coupled parts.
- Thermal: resistor temperatures are not validated yet. For an npn13G2 with 8 emitters, the thermal resistance
  is within about 1 % of the `rth` of IHP's npn13G2 model. Use the
  temperatures as estimates, and for comparing devices and layouts.

More in the [guide's limits](doc/userguide/klayout_em_export_userguide.md#limits).

## Tests

```bash
tests/setup_pdk.sh       # once: a small checkout of the IHP PDK in ../klayout_em_export_pdk (or set IHP_PDK_ROOT)
python tests/run_all.py  # all batch tests in KLayout, one table, about 3 minutes
```

They need the [gds2palace repo](https://github.com/VolkerMuehlhaus/gds2palace_ihp_sg13g2) next to this one, or in
`GDS2PALACE`. Tests whose inputs are not in the repo are reported as skipped.

## License

[GPL-3.0](LICENSE).
