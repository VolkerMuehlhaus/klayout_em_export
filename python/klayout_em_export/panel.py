"""EM panel: the export workflow as a checklist beside the layout, for EM or (mode switch at the top) thermal.

Each step is one line: status mark, summary, and details behind the arrow. Stackup and region are shared by both
modes. EM: the ports table holds the ports of the cell and the ports proposed where the EM region box cuts conductors;
the ground and boundary checks run with every refresh (view or cell change, every action of the plug-in, Refresh), a
very large region runs them on request. Thermal: the heat sources of the region (thermal.py) with their schematic
names from the LVS database, and the boundaries in the last thermal export's setupThermal file.
Clicking a row only highlights it: selecting the port shape would make the export use it as the region.
"""
import json
import os

import pya

from . import gui
from .boundary import WALL_OF, find_crossings, movable_port
from .connectivity import check_ground, wiring
from .export import marker_box
from .lvs import assign_names, read_lvs_devices
from . import layernames
from .pipeline import metals_not_in_stackup, size_warnings, stackup_warning
from .pieces import outer_ports, piece_ports, split_state
from .ports import collect_ports, device_of, export_numbering, export_port_numbers, is_complete, port_problems
from .regions import cuts_of, is_split
from .stackup import find_layer as layer_index
from .thermal import (describe_footprints, describe_markers, footprint_summary, heat_sources, marker_layers,
                      marker_preview, target_names)

OK, WARN, ERROR = gui.OK, gui.WARN, gui.ERROR
COLUMNS = ("#", "Layer", "Port", "Export #", "Status")
FILE_CHECK_MS = 1500
DEVICE_COLUMNS = ("#", "Type", "Value", "Ports", "Status")
SOURCE_COLUMNS = ("Layer", "Device", "Instance", "Area µm²", "Heat area")
MODES = ("EM", "Thermal")
DEVICE_ROWS_SHOWN = 8               # the device table grows up to this many rows, then scrolls
AUTO_CHECK_LIMIT = 50000            # metal shapes in the region; above, the checks run on request only
MAX_MARKERS = 2000                  # ground outline: at most this many polygons
# a layout without EM setup (no region box, ports or ground marks; its stackup only the last one used): not checked
IDLE_TEXT = "not checked: no EM setup in this layout yet (Run Checks in the details)"
EXPORTED_DETAIL = ("This layout is the GDS file of {file}, an EM model written by Export for EM: the devices were "
                   "replaced by ports and their shapes removed. Replace All and Undo Replace are off here (Undo "
                   "Replace would delete the device ports). To change devices, edit the original layout and export "
                   "again.")
ASSEMBLY_DETAIL = ("An assembly of dies, saved by chiplet_xml_composer: each die's devices were replaced by ports in "
                   "the die's own layout, and its EM export brought the ports here, with each device's type and "
                   "parameters. Export for EM writes them into the port map, so Create Circuit puts the PDK models "
                   "back. To change a device, edit the die's layout, export it again and save the assembly again.")
IDLE_DETAIL = ("checks start with the first step: choose the stackup, mark a region or draw ports, or press "
               "Run Checks. A layout opened for other work is not checked, that keeps large layouts fast to open")


def _get(value):
    """KLayout's Qt binding exposes some getters as properties, others as methods; accept both."""
    return value() if callable(value) else value


def _button(text, handler, tip=""):
    button = pya.QPushButton(text)
    button.clicked += handler
    if tip:
        button.setToolTip(tip)
    return button


def _label(text=""):
    label = pya.QLabel(text)
    label.setWordWrap(True)
    return label


class Step(pya.QWidget):
    """One checklist line: status mark, title and summary; the arrow shows the details widget, if any."""

    def __init__(self, title, details=None):
        super().__init__()
        column = pya.QVBoxLayout(self)
        column.setContentsMargins(0, 2, 0, 2)
        row = pya.QHBoxLayout()
        self.mark = pya.QLabel()
        self.mark.setFixedWidth(16)
        heading = pya.QLabel(f"<b>{title}</b>")
        heading.setFixedWidth(64)
        self.summary = _label()
        row.addWidget(self.mark)
        row.addWidget(heading)
        row.addWidget(self.summary, 1)
        self.details = details
        if details is not None:
            self.arrow = pya.QToolButton()
            self.arrow.setArrowType(pya.Qt.RightArrow)
            self.arrow.setCheckable(True)
            self.arrow.setAutoRaise(True)
            self.arrow.setToolTip("details")
            self.arrow.toggled += self._toggled
            row.addWidget(self.arrow)
        column.addLayout(row)
        if details is not None:
            details.setVisible(False)
            column.addWidget(details)
        # why this line cannot be OK while another one warns (the stackup leaves out metal the layout draws): an OK
        # is then shown as WARN with this reason
        self.capped = None

    def _toggled(self, shown):
        self.details.setVisible(shown)
        self.arrow.setArrowType(pya.Qt.DownArrow if shown else pya.Qt.RightArrow)

    def set(self, state, text, tip=""):
        if state == OK and self.capped:
            state, text = WARN, f"{text} ({self.capped})"
        self.mark.setText(f'<span style="color:{state[1]}; font-weight:bold">{state[0]}</span>')
        self.summary.setText(text)
        self.summary.setToolTip(tip or text)


def _table(columns, tip):
    """A read-only table with whole-row selection, as the panel's port and device tables."""
    table = pya.QTableWidget(0, len(columns))
    table.setHorizontalHeaderLabels(list(columns))
    table.setSelectionBehavior(pya.QAbstractItemView.SelectRows)
    table.setEditTriggers(pya.QAbstractItemView.NoEditTriggers)
    _get(table.verticalHeader).setVisible(False)
    _get(table.horizontalHeader).setStretchLastSection(True)
    table.setToolTip(tip)
    return table


def _set_row(table, row, values, tip=""):
    for col, value in enumerate(values):
        item = pya.QTableWidgetItem(value)
        item.setToolTip(tip or value)
        table.setItem(row, col, item)


def _row_widget(*widgets):
    """The widgets side by side, left-aligned, in a widget of their own (which can be hidden as a whole)."""
    box = pya.QWidget()
    row = pya.QHBoxLayout(box)
    row.setContentsMargins(0, 0, 0, 0)
    for widget in widgets:
        row.addWidget(widget)
    row.addStretch(1)
    return box


def _details(*widgets):
    """A details widget: the given labels and button rows, indented under the step line."""
    box = pya.QWidget()
    column = pya.QVBoxLayout(box)
    column.setContentsMargins(24, 0, 0, 4)
    for widget in widgets:
        if isinstance(widget, list):
            row = pya.QHBoxLayout()
            for button in widget:
                row.addWidget(button)
            row.addStretch(1)
            column.addLayout(row)
        else:
            column.addWidget(widget)
    return box


class EMPanel(pya.QWidget):
    def __init__(self, parent=None, is_open=None):
        super().__init__(parent)
        self.rows = []              # per table row: ("port", Port) / ("proposed", Crossing) / ("cut", Crossing)
        self.crossings = []         # boundary.Crossings of the last refresh, for the table and the EM Port tool
        self.numbering = {}         # {layout port layer: exported layer} for the current region
        self.result = None          # GroundCheck of the last refresh, None if not run
        self.idle = False           # the last refresh skipped the checks: a layout without EM setup (_no_em_setup)
        # whether the panel is open (gui._panel_open); closed is EM switched off: no refresh, no checks
        self.is_open = is_open or (lambda: True)
        self.ground_markers = []
        self.highlight = []
        self.piece_markers = []     # outlines and names of the EM region pieces (several boxes)
        self.pieces, self.cuts, self.piece_problems = [], [], []
        self.active_name = None     # the piece whose ground the Ground step shows (several boxes)
        self._bound = set()
        self.source_rows = []       # the HeatSource of each row of sources_table
        self._lvs_cache = {}        # {(lvsdb, mtime, layout, cell): (LVS devices, notes)}
        self.shown = {}             # {port layer: ShownPort}: the ports of the last export as they are in its settings file
        self._files = []            # the files that self.shown was read from, and their times then
        self._file_times = []
        self._seen = None           # _fingerprint at the last refresh: the region and ports the table was made from
        # a change by hand (Del, Undo, move) only changes the selection: check after the event, then refresh
        self._change_timer = pya.QTimer(self)
        self._change_timer.setSingleShot(True)
        self._change_timer.timeout += self._check_changed
        # the model was saved in setupEM or setupSim: the table shows it. Runs only while there is a model
        self._file_timer = pya.QTimer(self)
        self._file_timer.setInterval(FILE_CHECK_MS)
        self._file_timer.timeout += self._check_files
        column = pya.QVBoxLayout(self)

        self.mode_bar = pya.QTabBar()
        for mode in MODES:
            self.mode_bar.addTab(mode)
        self.mode_bar.setToolTip("EM: ports and devices; Thermal: the devices as heat sources")
        self.mode_bar.setCurrentIndex(1 if gui._load_settings().get("panel_mode") == "thermal" else 0)
        self.mode_bar.currentChanged += self._mode_changed
        column.addWidget(self.mode_bar)

        self.stackup_detail = _label()
        self.stackup_step = Step("Stackup", _details(self.stackup_detail, [_button("Change...", self._change_stackup)]))
        self.region_detail = _label()
        self.piece_choice = pya.QComboBox()
        self.piece_choice.setToolTip("the piece whose ground the Ground step shows")
        self.piece_choice.currentIndexChanged += self._piece_chosen
        self.piece_label = pya.QLabel("Ground of:")
        split_button = _button("Split Region", lambda: self._run(gui.split_tool),
                               "Split Region tool: click in the EM region box to cut it there into two pieces "
                               "(Shift+click: a horizontal cut). Each piece is exported and simulated as its own "
                               "model; the results are joined at the cuts")
        split_button.setIcon(pya.QIcon(gui.SPLIT_ICON))
        draw_button = _button("Draw Region", lambda: self._run(gui.region_tool),
                              "Draw Region tool: drag a rectangle in the layout, it becomes the EM region box "
                              "(Shift+drag: one more box, a piece of a split region)")
        draw_button.setIcon(pya.QIcon(gui.REGION_ICON))
        self.region_step = Step("Region", _details(self.region_detail, [
            _button("Mark Region from Selection", lambda: self._run(gui.mark_region),
                    f"draw the selection's bounding box on layer {gui.EM_REGION[0]}/{gui.EM_REGION[1]}"),
            draw_button,
            split_button,
            _button("Remove Region", lambda: self._run(gui.remove_region),
                    "remove the EM region box (all pieces of a split region); asks whether to delete the ports made "
                    "at its edges and cuts too (default: yes). Undo restores both"),
            _button("Import Pieces...", lambda: self._run(gui.import_pieces),
                    "the region box(es), piece numbers and ground marks of an earlier export (its .simcfg): for this "
                    "layout reopened unsaved, a new revision of it, or another design on the same frame")],
            [self.piece_label, self.piece_choice]))
        self.ground_detail = _label()
        self.show_ground = _button("Show in Layout", self._show_ground, "outline the ground net in green")
        self.show_ground.setCheckable(True)
        self.ground_step = Step("Ground", _details(self.ground_detail, [
            _button("Mark Selected", lambda: self._run(gui.mark_ground), "mark the selected metal shapes as ground"),
            _button("Mark at Click", lambda: self._run(gui.ground_tool),
                    "EM Ground tool: click a metal to mark it as ground, every metal under the click (also in "
                    "subcells: one click marks a stacked pad frame); Shift+click unmarks"),
            _button("Use Ports", lambda: self._run(gui.clear_ground),
                    "forget the marks: ground is the net that most via ports reach"),
            self.show_ground,
            _button("Run Checks", lambda: self.refresh(run_checks=True),
                    "ground and boundary checks for a region too large to check on every refresh")]))
        self.devices_table = _table(DEVICE_COLUMNS, "click: highlight the device; double-click: zoom to it; right-click: "
                                    "replace or undo the selected devices only. #: its number in Create Circuit (X# "
                                    "in the subcircuit, R# for a resistor from its label)")
        self.devices_table.itemSelectionChanged += self._devices_selected
        self.devices_table.cellDoubleClicked += lambda row, col: self._zoom_to_device(row)
        # right-click: replace or undo only the selected devices (one that does not touch the EM signal path can
        # stay as drawn)
        self.devices_table.setContextMenuPolicy(pya.Qt.CustomContextMenu)
        self.devices_table.customContextMenuRequested += self._device_menu
        self.device_rows = []       # the Device of each row of devices_table
        self.device_numbers = {}    # {device id: its # in devices_table}, for the port table
        self.device_types = {}      # {device id: its type, e.g. rhigh}, for the port table
        self.devices_detail = _label()
        self.include_resistors = pya.QCheckBox("include resistors")
        self.include_resistors.setChecked(True)
        self.include_resistors.setToolTip("also replace rsil, rppd, rhigh by two via ports each (recommended); "
                                          "unreplaced, the stackup models them as sheet resistors of the drawn size, "
                                          "without the PDK's width offset and contact end resistance: R too low")
        self.replace_button = _button("Replace All", self._replace_devices,
                                      "replace each PDK transistor (and, if ticked, each resistor) by ports at its "
                                      "pins: a REF_FOR_TRANSISTOR patch and one via port per terminal; the export "
                                      "removes the device's shapes below its pins")
        self.unreplace_button = _button("Undo Replace", self._unreplace_devices,
                                        "remove the patches and ports made by Replace All")
        self.exported = None        # the .simcfg / .tsimcfg file name if the layout is an exported EM model
        self.devices_step = Step("Devices", _details(self.devices_table, self.devices_detail, [
            self.replace_button, self.include_resistors, self.unreplace_button]))
        self.ports_step = Step("Ports")
        self.resistors_box = pya.QCheckBox("resistors as heat sources")
        self.resistors_box.setChecked(True)
        self.resistors_box.setToolTip(gui.THERMAL_RESISTORS_TIP + " (also EM > Thermal)")
        self.resistors_box.stateChanged += self._resistors_changed
        self.sources_step = Step("Sources", _details([self.resistors_box]))
        self.sources_step.arrow.setChecked(True)    # the switch is seen without a click
        self.names_detail = _label()
        self.names_step = Step("Names", _details(self.names_detail, [
            _button("Choose...", self._choose_lvsdb, "the LVS database (.lvsdb) of KLayout's LVS of this layout "
                    "against your schematic: each heat source gets its schematic instance name"),
            _button("Clear", self._clear_lvsdb, "no LVS database: the export keeps the names of the last export")]))
        self.boundary_detail = _label()
        self.boundary_step = Step("Boundary", _details(self.boundary_detail))
        for step in (self.stackup_step, self.region_step, self.ground_step, self.devices_step, self.ports_step,
                     self.sources_step, self.names_step, self.boundary_step):
            column.addWidget(step)

        self.table = _table(COLUMNS, "click: highlight; double-click: settings, or create a port at this cut; "
                            "right-click: more")
        self.table.itemSelectionChanged += self._rows_selected
        self.table.cellDoubleClicked += lambda row, col: self._activate(row)
        self.table.setContextMenuPolicy(pya.Qt.CustomContextMenu)
        self.table.customContextMenuRequested += self._context_menu
        column.addWidget(self.table, 1)
        self.sources_table = _table(SOURCE_COLUMNS, "click: highlight the device; double-click: zoom to it. Layer: "
                                    "its marker layer in the export")
        self.sources_table.itemSelectionChanged += self._sources_selected
        self.sources_table.cellDoubleClicked += lambda row, col: self._zoom_to(self.source_rows[row].device.bbox)
        column.addWidget(self.sources_table, 1)
        tool = _button("EM Port tool", lambda: self._run(gui.port_tool),
                       "click a metal edge: via port; Shift+click into a gap: in-plane port; click a cut at the "
                       "edge of the EM region: the port there, as a double-click in the table")
        tool.setIcon(pya.QIcon(gui.PORT_ICON))
        self.create_button = _button("Create Proposed Ports", self._create_proposed,
                                     "ports where the EM region box cuts signal conductors, one per piece of metal: via "
                                     "ports to the ground metal at the cut, or, as port walls, in-plane ports on the "
                                     "cut metal. To choose the cut yourself, double-click it in the table first")
        self.port_walls = pya.QCheckBox("as port walls")
        self.port_walls.setToolTip("proposed ports as in-plane ports on the cut metal, pointing into the region; the "
                                   "export makes those sides gds2palace port walls (PEC at the layout edge, the "
                                   "ports calibrated). Unticked: via ports to the ground metal at the cut")
        self.port_walls.stateChanged += lambda state: self.refresh()
        self.tool_row = _row_widget(tool, self.create_button, self.port_walls)
        self.refresh_button = _button("Refresh", lambda: self.refresh())
        row = pya.QHBoxLayout()
        row.addWidget(self.tool_row)
        row.addWidget(self.refresh_button)
        row.addStretch(1)
        column.addLayout(row)

        line = pya.QFrame()
        line.setFrameShape(pya.QFrame.HLine)
        column.addWidget(line)
        self.open_button = _button(f"Open in {gui.open_with()}", lambda: gui.open_last_export())
        self.em_buttons = _row_widget(_button("Export for EM...", lambda: self._run(gui.export_region)),
                                      self.open_button)
        self.open_thermal_button = _button(f"Open in {gui.open_with(thermal=True)}", lambda: gui.open_last_thermal_export())
        self.thermal_buttons = _row_widget(_button("Export for Thermal...", lambda: self._run(gui.export_thermal_region),
                                                   "the devices as heat sources"),
                                           self.open_thermal_button)
        column.addWidget(self.em_buttons)
        column.addWidget(self.thermal_buttons)
        self.update_button = _button("Check for Updates", gui.check_for_updates,
                                     "is a newer release of klayout_em_export out? Says how to update; installs "
                                     "nothing (also EM > Check for Updates...)")
        self.update_button.setFlat(True)
        row = pya.QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self.update_button)
        column.addLayout(row)
        self._show_mode()

        main_window = pya.Application.instance().main_window()
        if main_window is not None:
            main_window.on_current_view_changed += lambda: self.refresh()
        self.refresh()

    # ---------- state ----------

    def _thermal(self):
        return _get(self.mode_bar.currentIndex) == 1

    def _show_mode(self):
        """Show the steps, table and buttons of the current mode."""
        thermal = self._thermal()
        for widget in (self.ground_step, self.devices_step, self.ports_step, self.table, self.tool_row, self.em_buttons):
            widget.setVisible(not thermal)
        for widget in (self.sources_step, self.names_step, self.boundary_step, self.sources_table,
                       self.thermal_buttons):
            widget.setVisible(thermal)
        self.refresh_button.setToolTip("e.g. after editing devices or running LVS again" if thermal else
                                       "e.g. after drawing ports by hand")

    def _mode_changed(self, index):
        settings = gui._load_settings()
        settings["panel_mode"] = "thermal" if index == 1 else "em"
        gui._save_settings(settings)
        self._show_mode()
        self.refresh()

    def _view(self):
        main_window = pya.Application.instance().main_window()
        view = main_window.current_view() if main_window is not None else None
        if view is None or view.active_cellview().layout() is None:
            return None, None
        return view, view.active_cellview()

    def _bind(self, view):
        if id(view) in self._bound:
            return
        self._bound.add(id(view))
        view.on_selection_changed += self._selection_changed
        # a layer deleted (Edit > Layer > Delete Layer: the shapes go) or its entry deleted or hidden in the Layers list
        # (the shapes stay): no selection change, but the same check
        view.on_layer_list_changed += lambda flags: self._selection_changed()
        view.on_active_cellview_changed += lambda: self.refresh()
        view.on_cellview_changed += lambda index: self.refresh()

    def _clear_markers(self, markers):
        for marker in markers:
            marker._destroy()
        markers.clear()

    # ---------- changes by hand ----------

    @staticmethod
    def _fingerprint(layout, cell):
        """The region boxes and port shapes of cell (with their properties): what the table, the proposed ports and
        the stored port shapes were made from. Deleting the region box by hand, Undo or moving a port changes it."""
        out = []
        for li in layout.layer_indexes():
            info = layout.get_info(li)
            if (info.layer, info.datatype) != tuple(gui.EM_REGION) and not 201 <= info.layer <= 299:
                continue
            it = cell.begin_shapes_rec(li)
            while not it.at_end():
                shape = it.shape()
                out.append((info.layer, info.datatype, str(shape.bbox().transformed(it.trans())), shape.prop_id))
                it.next()
        return (cell.cell_index(), tuple(sorted(out)))

    def _changed(self):
        """Whether the region or the ports changed since the last refresh (by hand, not through the plug-in)."""
        view, cv = self._view()
        if view is None or cv.cell is None:
            return self._seen is not None
        return self._fingerprint(cv.layout(), cv.cell) != self._seen or self._times() != self._file_times

    def _times(self):
        """When the files of self.shown were written, None for one that is not there"""
        def time(path):
            try:
                return os.stat(path).st_mtime_ns
            except OSError:
                return None
        return [time(path) for path in self._files]

    def _check_files(self):
        if self.is_open() and self._times() != self._file_times and pya.QApplication.activeModalWidget() is None:
            self.refresh()

    def _check_changed(self):
        if self.is_open() and self._changed():
            self.refresh()

    def _selection_changed(self):
        self._update_region()
        self._change_timer.start(0)         # after the event: Del may clear the selection before the shapes go

    def _up_to_date(self):
        """Before acting on table rows: they hold the crossings and port shapes of the last refresh. If the region or
        the ports changed since (the region box deleted by hand, Undo), refresh instead: the proposed ports would be
        drawn on the edge of a box that is gone, and a port shape deleted by hand must not be touched."""
        if not self._changed():
            return True
        self.refresh()
        gui._status("The region or the ports changed since the panel's last check: the panel is updated, try again", 10)
        return False

    def refresh(self, run_checks=False):
        self.shown, self._files, self._file_times = {}, [], []
        self._file_timer.stop()
        if not self.is_open():
            return      # EM switched off (panel closed): opening it again (gui.show_panel) refreshes
        self._clear_markers(self.highlight)
        self._clear_markers(self.ground_markers)
        self._clear_markers(self.piece_markers)
        self.show_ground.setChecked(False)
        view, cv = self._view()
        if view is None:
            for step in (self.stackup_step, self.region_step, self.ground_step, self.devices_step, self.ports_step,
                         self.sources_step, self.names_step, self.boundary_step):
                step.set(ERROR, "no layout loaded")
            self.table.setRowCount(0)
            self.devices_table.setRowCount(0)
            self.sources_table.setRowCount(0)
            self.source_rows = []
            self.device_rows, self.device_numbers, self.device_types = [], {}, {}
            self._seen = None
            return
        self._bind(view)
        layout, cell = cv.layout(), cv.cell
        kind = "thermal" if self._thermal() else "em"
        path = gui.stackup_path(layout, kind)
        stackup, error = gui.read_stackup(path) if path else (None, "none chosen yet")
        if stackup is None:
            for step in (self.devices_step, self.sources_step):
                step.capped = None
            self.stackup_step.set(ERROR, f"{error}: open the details to choose one")
            self.stackup_detail.setText(path or "")
        else:
            unresolved = stackup.unresolved()
            missing = stackup_warning(metals_not_in_stackup(layout, cv.cell, stackup, gui.layout_technology(layout)[0]),
                                      stackup)
            for step in (self.devices_step, self.sources_step):
                step.capped = "but the stackup leaves out metal of the layout, see Stackup" if missing else None
            if missing:
                self.stackup_step.set(WARN, f"{gui.stackup_label(layout, kind)[1]}: {missing}", path)
            elif unresolved:
                self.stackup_step.set(WARN, f"{os.path.basename(path)}: height of {', '.join(unresolved)} is not "
                                      "resolved (given by a variable), so it is left out of nets and ground", path)
            else:
                self.stackup_step.set(*gui.stackup_label(layout, kind))
            self.stackup_detail.setText(path)
        if self._thermal():
            self._update_region()           # with the heat sources of the region, the names and the boundaries
            last = gui.last_tsimcfg(layout)
            self.open_thermal_button.setEnabled(last is not None)
            tool = gui.open_with(thermal=True)
            self.open_thermal_button.setText(f"Open in {tool}")
            self.open_thermal_button.setToolTip(
                f"open {last} in {tool}, without exporting again (the other program: EM menu > Thermal)" if last
                else "this layout has no thermal export yet")
            self._seen = self._fingerprint(layout, cell)
            return

        # ground and boundary: in the EM region box (else the whole cell), not in a selection - one selects metal
        # to mark it as ground
        # several EM region boxes: the pieces of a split region (regions.py), each checked on its own
        self.pieces, self.cuts, self.piece_problems = [], [], []
        if is_split(layout, cell):
            gui.number_pieces(view, cv)
            self.pieces, self.cuts, self.piece_problems = split_state(layout, cell)
        self._show_pieces(view, layout)
        marker = marker_box(layout, cell, gui.EM_REGION)
        clip = None if marker is None else marker.to_itype(layout.dbu)
        self.result, crossings = None, []
        # a layout opened for other work (no EM setup, the stackup only the last one used): no checks unless asked
        self.idle = not run_checks and marker is None and self._no_em_setup(layout, cell, kind)
        if stackup is not None and not self.idle:
            size = self._region_size(layout, cell, stackup, clip)
            if run_checks or size <= AUTO_CHECK_LIMIT:
                seeds = gui.ground_seeds(layout)
                if self.pieces:
                    active = self._active_piece()
                    for piece in self.pieces:
                        if piece.name is None:
                            continue
                        ground = check_ground(layout, cell, stackup, piece.box, seeds,
                                              piece_ports(layout, cell, stackup, piece, self.cuts))
                        if piece is active:
                            self.result = ground
                        crossings += find_crossings(layout, cell, stackup, piece.box, ground, piece.name,
                                                    cuts_of(self.cuts, piece.name))
                else:
                    self.result = check_ground(layout, cell, stackup, clip, seeds,
                                               collect_ports(layout, cell, clip, stackup=stackup))
                    if clip is not None:
                        crossings = find_crossings(layout, cell, stackup, clip, self.result)
        self._show_ground_step(stackup, layout)
        self._show_devices_step(stackup, layout, cell, clip)
        self._fill_table(layout, cell, stackup, crossings)
        self._update_region()
        last = gui.last_simcfg(layout)
        tool = gui.open_with()                  # as last chosen in the export dialog
        self.open_button.setText(f"Open in {tool}")
        self.open_button.setEnabled(last is not None)
        self.open_button.setToolTip(f"open {last} in {tool}, without exporting again (the other program: EM menu)"
                                    if last else "this layout has not been exported yet")
        self._seen = self._fingerprint(layout, cell)     # after number_pieces, which rewrites the region boxes

    @staticmethod
    def _no_em_setup(layout, cell, kind):
        """True if the layout has nothing of an EM setup: its stackup is only the last one used (for another layout),
        and it has no ground marks and no shapes on the port layers 201..299 in cell itself (the ports the plug-in
        draws; ports in a subcell belong to an EM setup of that block). The region box is checked by the caller."""
        if gui.stackup_source(layout, kind)[1] != gui.STACKUP_LAST or gui.ground_seeds(layout):
            return False
        return all(cell.shapes(li).is_empty() for li in layout.layer_indexes()
                   if 201 <= layout.get_info(li).layer <= 299)

    def _region_size(self, layout, cell, stackup, clip):
        layers = set()
        for layer in wiring(stackup)[0]:        # a derived metal counts by its drawn operands
            layers |= stackup.sources(layer) if layer in stackup.derived_spec else {layer}
        total = 0
        for layer in layers:
            li = layer_index(layout, layer)
            if li is not None:
                total += pya.Region(cell.begin_shapes_rec(li) if clip is None else
                                    cell.begin_shapes_rec_touching(li, clip)).count()
        return total

    def _show_ground_step(self, stackup, layout):
        marks = len(gui.ground_seeds(layout))
        how = f"{marks} marked shape(s)" if marks else "from the via ports"
        if stackup is None:
            self.ground_step.set(ERROR, "needs a stackup")
            self.ground_detail.setText("")
        elif self.result is None and self.idle:
            self.ground_step.set(WARN, IDLE_TEXT)
            self.ground_detail.setText(IDLE_DETAIL)
        elif self.result is None:
            self.ground_step.set(WARN, "large region, not checked: Run Checks in the details")
            self.ground_detail.setText(f"more than {AUTO_CHECK_LIMIT} metal shapes in the region")
        elif not self.result.net:
            self.ground_step.set(WARN, f"not found ({how})")
            self.ground_detail.setText(self.result.source)
        else:
            names = ", ".join(self.result.names[l] for l in sorted(self.result.net))
            state = WARN if self.result.pieces > 1 else OK
            self.ground_step.set(state, f"{names} ({how})", self.result.summary())
            self.ground_detail.setText(self.result.summary())

    def _show_devices_step(self, stackup, layout, cell, clip=None):
        self._fill_devices([], layout)
        self._set_exported(None)
        if stackup is None:
            # Undo Replace needs no stackup, so the exported-model guard below must hold without one too: a layout
            # that is the GDS file of an export's setupEM / setupThermal file and has device ports is taken as an
            # exported model (Undo Replace would delete its device ports). Replace All needs the stackup anyway.
            from .devices import has_device_ports
            exported = gui.exported_model(layout) if has_device_ports(layout, cell) else None
            self._set_exported(exported)
            self.replace_button.setEnabled(False)
            self.devices_step.set(ERROR, "needs a stackup" + (f" (exported EM model: {exported})" if exported else ""))
            self.devices_detail.setText(EXPORTED_DETAIL.format(file=exported) if exported else "")
            return
        technology, reason = gui.layout_technology(layout)
        self.devices_step.summary.setToolTip(f"technology: {technology.LABEL} ({reason})")
        if self.idle:
            self.devices_step.set(WARN, IDLE_TEXT.replace("in the details", "under Ground"))
            self.devices_detail.setText(IDLE_DETAIL)
            self.devices_detail.setVisible(True)
            return
        from .devices import (REF_NAME, cut_device_text, cut_devices, devices_in, missing_library_note, orphaned_tags,
                              replaced_elsewhere_tags, touching_patches, unconnected_terminals)
        in_cell, unknown = gui.find_layout_devices(layout, cell, stackup)
        devices = devices_in(in_cell, clip)
        capacitor_pcells = getattr(technology, "CAPACITOR_PCELLS", {})
        capacitors = [d for d in devices if d.pcell in capacitor_pcells]
        transistors = [d for d in devices if not d.is_resistor and d.pcell not in capacitor_pcells]
        resistors = [d for d in devices if d.is_resistor]
        self._fill_devices(devices, layout, technology)
        lines = [f"{count} x {qname}: cannot be read, not in the EM model as a device" for qname, count in unknown]
        library_note = missing_library_note(devices)
        if library_note:
            lines.insert(0, library_note[1])
        # device ports end on the REF_FOR_TRANSISTOR sheet: a stackup without it cannot replace devices; Replace All
        # would only say so afterwards. Device replacement is for Palace only (gds2palace stackups have the layer).
        no_ref = stackup.layer(REF_NAME) is None and any(not d.replaced for d in devices)
        if no_ref:
            lines.insert(0, f"this stackup has no {REF_NAME} layer: devices cannot be replaced by ports (device "
                            "replacement is for Palace, with a gds2palace stackup)")
        touching = touching_patches(layout, cell, stackup)
        loose = unconnected_terminals(layout, devices, self.result) if self.result is not None else []
        cut = [] if clip is None else cut_devices(devices, collect_ports(layout, cell, clip, stackup=stackup))
        orphans = orphaned_tags(layout, cell, in_cell)      # a device outside the region is still there
        # an assembly of dies: the dies' device ports come from their own EM exports, with the devices' info
        from_dies = (replaced_elsewhere_tags(layout, cell, in_cell)
                     if layernames.layer_file(gui._layout_file(layout)) else {})
        orphans = {i: p for i, p in orphans.items() if i not in from_dies}
        # an exported EM model (the GDS file of its own setupEM file): the export removed the replaced devices' shapes
        # and kept the tagged ports, so every one looks "no longer there". Undo Replace would delete the device ports.
        if orphans and not in_cell and gui.exported_model(layout):
            self._set_exported(gui.exported_model(layout))
            ports = sum(len(p) for p in orphans.values())
            self.devices_step.set(OK, f"exported EM model: {len(orphans)} device(s) replaced by {ports} port(s)")
            self.devices_detail.setText(EXPORTED_DETAIL.format(file=self.exported))
            self.devices_detail.setVisible(True)
            return
        lines += [f"{t} of {d.pcell} {d.id.split('@')[0]} is not connected to any wiring (floats in the EM model)"
                  for d, t in loose]
        lines += [cut_device_text(*c) for c in cut]
        wrong_sizes = size_warnings(layout, cell, technology, None if clip is None else clip.to_dtype(layout.dbu))
        lines += wrong_sizes
        lines += [f"REF patches of {a.split('@')[0]} and {b.split('@')[0]} touch: one shared reference"
                  for a, b in touching]
        lines += [f"ports {', '.join(str(n) for _, n in sorted(p.items())) or '(none)'} and the REF patch of "
                  f"{i.split('@')[0]} at {i.split('@')[1]} dbu: that device is no longer there (moved or deleted); "
                  "Undo Replace, then Replace All" for i, p in sorted(orphans.items())]
        self.devices_detail.setText("\n".join(lines) or ("" if devices else technology.NO_DEVICES))
        self.devices_detail.setVisible(bool(_get(self.devices_detail.text)))
        if from_dies:
            lines.insert(0, ASSEMBLY_DETAIL)
            self.devices_detail.setText("\n".join(lines))
            self.devices_detail.setVisible(True)
        dies_text = (f"{len(from_dies)} device(s) of the dies, replaced in their own layouts "
                     f"({sum(len(p) for p in from_dies.values())} ports)") if from_dies else ""
        if not devices and not unknown and not orphans:
            none = "none" if technology.KLAYOUT_TECHNOLOGIES else "no device support"
            self.devices_step.set(OK if not (touching or loose or wrong_sizes) else WARN,
                                  (dies_text or none) + (", PDK cells drawn in a wrong size" if wrong_sizes else ""))
            return
        parts = [dies_text] if dies_text else []
        if transistors:
            parts.append(f"{len(transistors)} transistor(s), {sum(d.replaced for d in transistors)} replaced")
        if resistors:
            parts.append(f"{len(resistors)} resistor(s), {sum(d.replaced for d in resistors)} replaced")
        if capacitors:
            parts.append(f"{len(capacitors)} MOS capacitor(s)/varactor(s), {sum(d.replaced for d in capacitors)} "
                         "replaced")
        if unknown:
            parts.append(f"{sum(c for _, c in unknown)} cannot be read")
        if library_note:
            parts.append(library_note[0])
        if touching:
            parts.append(f"{len(touching)} pair(s) of REF patches touch")
        if loose:
            parts.append(f"{len(loose)} terminal(s) not connected")
        if cut:
            parts.append(f"{len(cut)} cut by the region")
        if wrong_sizes:
            parts.append("PDK cells drawn in a wrong size")
        if orphans:
            parts.append(f"ports of {len(orphans)} device(s) no longer there")
        if no_ref:
            parts.append(f"stackup has no {REF_NAME}")
        # an unreplaced resistor is a warning too: its sheet in the EM model lacks the PDK's width offset and contact
        # end resistance, so its R is too low (Palace: rhigh and rppd by 9 to 13 %, see tests/resistor_palace)
        state = (OK if all(d.replaced for d in devices) and not unknown and not touching and not loose and not cut
                 and not wrong_sizes and not orphans and not library_note else WARN)
        if clip is not None and parts and (transistors or resistors or capacitors):
            parts[0] = "in the region: " + parts[0]
        self.devices_step.set(state, ", ".join(parts))

    def _set_exported(self, name):
        """name: the setupEM / setupThermal file of an exported EM model, else None. Replace All and Undo Replace are
        off for an exported model."""
        self.exported = name
        self.replace_button.setEnabled(name is None)
        self.unreplace_button.setEnabled(name is None)

    def _fill_devices(self, devices, layout, technology=None):
        """One row per device, ordered by device id. # is the device's number k in Create Circuit (X<k>, or R<k> for
        a resistor from its label): the wrapper numbers the replaced devices of the port map in id order."""
        self.device_rows = sorted(devices, key=lambda d: d.id)
        self.devices_table.setRowCount(len(self.device_rows))
        number = {i: k for k, i in enumerate(sorted(d.id for d in devices if d.replaced), start=1)}
        self.device_numbers = number
        self.device_types = {d.id: d.pcell for d in devices}
        dbu = layout.dbu
        for row, d in enumerate(self.device_rows):
            if d.replaced:
                state, why = "replaced", "replaced by ports; Create Circuit puts the PDK model back"
            elif d.problems:
                # the reason in short in the cell (the full text in the tooltip)
                short = d.problems[0].split(" (")[0].split(":")[0]
                state, why = f"cannot be replaced: {short}", "; ".join(d.problems)
            elif d.is_resistor:
                state, why = "not replaced: EM gives R too low", technology.resistor_note(d)
            else:
                state, why = "not replaced", "simulated as drawn layout"
            ports = ", ".join(f"{t} {n}" for t, n in sorted(d.ports.items(), key=lambda item: item[1]))
            center = d.bbox.center()
            where = f"{d.id.split('@')[0]} at ({center.x * dbu:.2f}, {center.y * dbu:.2f}) µm"
            _set_row(self.devices_table, row, (str(number.get(d.id, "")), d.pcell, technology.describe(d), ports,
                                               state), f"{where}\n{why}")
        self.devices_table.resizeColumnsToContents()
        # as high as its rows, up to DEVICE_ROWS_SHOWN; then it scrolls
        rows = min(len(self.device_rows), DEVICE_ROWS_SHOWN)
        height = (_get(_get(self.devices_table.horizontalHeader).height) + 2 * _get(self.devices_table.frameWidth)
                  + sum(self.devices_table.rowHeight(r) for r in range(rows)))
        self.devices_table.setFixedHeight(height)
        self.devices_table.setVisible(bool(self.device_rows))

    def _device_boxes(self):
        return [self.device_rows[r].bbox for r in sorted({_get(i.row) for i in self.devices_table.selectedItems()})]

    def _devices_selected(self):
        """Highlight the selected devices (markers, not a selection) and bring them into view."""
        self._clear_markers(self.highlight)
        view, cv = self._view()
        if view is None:
            return
        self._mark(view, cv.layout().dbu, self._device_boxes())

    def _zoom_to_device(self, row):
        view, cv = self._view()
        if view is not None and row < len(self.device_rows):
            box = self.device_rows[row].bbox.to_dtype(cv.layout().dbu)
            margin = max(box.width(), box.height())
            view.zoom_box(box.enlarged(margin, margin))

    def _replace_devices(self):
        view, cv = self._view()
        if view is not None and not self.exported:
            done = gui.replace_devices(view, cv, self.include_resistors.isChecked())
            self.refresh()
            gui._status(f"{len(done)} device(s) replaced by ports", 10)

    def _unreplace_devices(self):
        view, cv = self._view()
        if view is not None and not self.exported:     # an exported model: it would delete the device ports
            removed = gui.unreplace_devices(view, cv)
            self.refresh()
            gui._status(f"device replacement undone ({removed} shape(s) removed)", 10)

    def _selected_devices(self):
        return [self.device_rows[r] for r in sorted({_get(i.row) for i in self.devices_table.selectedItems()})]

    def _device_menu(self, pos):
        row = self.devices_table.rowAt(_get(pos.y))
        if row < 0:
            return
        if row not in {_get(i.row) for i in self.devices_table.selectedItems()}:
            self.devices_table.selectRow(row)
        chosen = self._selected_devices()
        menu = pya.QMenu(self)
        actions = []
        todo = [d for d in chosen if not d.replaced and not d.problems]
        done = [d for d in chosen if d.replaced]
        if todo:
            actions.append((menu.addAction(f"Replace {len(todo)} Selected"), lambda: self._replace_selected(todo)))
        if done:
            actions.append((menu.addAction(f"Undo Replace of {len(done)} Selected"),
                            lambda: self._unreplace_selected(done)))
        if not actions:
            menu.addAction("cannot be replaced (see Status)").setEnabled(False)
        chosen_action = menu.exec_(_get(pya.QCursor.pos))
        for action, handler in actions:
            if chosen_action is not None and chosen_action == action:
                handler()

    def _replace_selected(self, devices):
        view, cv = self._view()
        if view is not None:
            done = gui.replace_devices(view, cv, True, ids=[d.id for d in devices])
            self.refresh()
            gui._status(f"{len(done)} selected device(s) replaced by ports", 10)

    def _unreplace_selected(self, devices):
        view, cv = self._view()
        if view is not None:
            removed = gui.unreplace_devices(view, cv, ids=[d.id for d in devices])
            self.refresh()
            gui._status(f"replacement of {len(devices)} device(s) undone ({removed} shape(s) removed)", 10)

    def _fill_table(self, layout, cell, stackup, crossings):
        self.table.setRowCount(0)
        self.rows = []
        self.crossings = crossings
        ports = collect_ports(layout, cell, stackup=stackup)
        self.shown, self._files = gui.shown_ports(layout, cell, ports, stackup)
        self._file_times = self._times()
        if self._files:
            self._file_timer.start()
        shorted = set(self.result.shorted) if self.result is not None else set()
        problems_total = 0
        for layer in sorted(ports):
            port, model = ports[layer], self.shown.get(layer)
            removed = model is not None and model.values is None and is_complete(port)
            s = port.settings if model is None or model.values is None else model.settings
            problems = list(port_problems(port, stackup)) if stackup is not None else []
            if port.number in shorted:
                problems.append("short circuit: both ends on one net")
            if not is_complete(port) and (model is None or model.values is None):
                problems.insert(0, "not simulated (incomplete)")
            elif model is not None and model.values and device_of(port) and "direction" in model.changed:
                problems.append("direction changed in the model: Create Circuit needs the layout's")
            if removed:
                problems = []
            problems_total += bool(problems)
            text = "" if s is None else (f"{s.direction} {s.from_layer} → {s.to_layer}" if s.is_via
                                         else f"{s.direction} on {s.target}")
            if s is not None and s.z0 != 50:
                text += f", {s.z0:g} Ω"
            if s is not None and s.voltage == 0:
                text += " (not excited)"
            device = device_of(port)
            if device is not None:
                k = self.device_numbers.get(device[0])      # the device's # in the Devices table
                name = self.device_types.get(device[0]) or device[0].split("@")[0]    # the type, not a cell name
                text += f"  [{device[1]} of {'#' + str(k) + ' ' if k else ''}{name}]"
            self._add_row(("port", port), (str(port.number), str(layer), text, "", "; ".join(problems) or (
                "removed in the model" if removed else "ok")), grey=removed)
            if model is not None and model.changed:
                row = _get(self.table.rowCount) - 1
                self.table.item(row, 2).setToolTip(f"as in {model.model}: {model.changed}" if model.values else
                                                   f"not in {model.model}. Right-click: Use in the Model Again")
        wall = self.port_walls.isChecked()
        proposed = [c for c in crossings if c.needs(wall)]
        # the other cuts of a piece of metal that has a port, or a proposed one: to choose another place
        same = [c for c in crossings if not c.ground and not c.plane and c.port is None and not c.needs(wall)
                and (c.group.port is not None or c.group.pick(wall) is not None)]
        unground = [c for c in crossings if not c.ground and not c.plane and c.port is None and not c.needs(wall)
                    and c not in same]

        def length(c):
            return f"{c.edge.length() * layout.dbu:.1f} µm"

        def same_rows(cuts, status):
            for c in cuts:
                where = f"{c.piece}: " if c.piece else ""
                self._add_row(("same", c), ("–", "–", f"{where}{c.name} cut ({c.side} edge, {length(c)})", "",
                                            status if c.can_port(wall) else status.split(":")[0] +
                                            ", no ground metal " + ("reaching this side" if wall else "at the cut")))

        for c in proposed:
            if c.cut is not None:
                to = f"port wall at the cut to {c.cut.other(c.piece)} (joined)"
            else:
                to = f"in-plane, port wall {WALL_OF[c.side]}" if wall else c.ground_layer[1]
            where = f"{c.piece}: " if c.piece else ""
            self._add_row(("proposed", c), ("–", "–", f"{where}{c.name} cut ({c.side} edge, {length(c)}) → {to}",
                                            "", "proposed: double-click or Create Proposed Ports"))
            same_rows([o for o in same if o.group is c.group], "same metal as the cut above: double-click for the port "
                                                               "here instead")
        for c in [c for c in same if c.group.port is not None]:
            same_rows([c], f"same metal as port {c.group.port}: right-click to move the port here or add one")
        no_ground = self.result is not None and not self.result.net
        if unground and no_ground:
            # without any ground, every cut metal counts as signal: one line instead of a long list
            self._add_row(("cut", unground[0]), ("–", "–", f"{len(unground)} metal cut(s) at the box edge", "",
                                                 "no ground marked yet: mark ground (Ground details), then the cuts "
                                                 "are sorted into ground and signal"))
        else:
            for c in unground:
                where = f"{c.piece}: " if c.piece else ""
                self._add_row(("cut", c), ("–", "–", f"{where}{c.name} cut ({c.side} edge)", "",
                                           "signal cut, but no ground metal reaching this side: mark the ground" if wall else
                                           "signal cut, but no ground metal at the cut: mark the ground there, or move "
                                           "the region's edge"))
        self.table.resizeColumnsToContents()
        self.create_button.setText(f"Create {len(proposed)} Proposed Port(s)" if proposed else "Create Proposed Ports")
        self.create_button.setEnabled(bool(proposed))
        removed = sum(is_complete(ports[layer]) and model.values is None for layer, model in self.shown.items())
        parts = [f"{len(ports) - removed} port(s)"]
        if removed:
            parts.append(f"{removed} removed in the model")
        if problems_total:
            parts.append(f"{problems_total} with problems")
        if proposed:
            parts.append(f"{len(proposed)} proposed at the cut")
        if unground:
            parts.append(f"{len(unground)} cut, no ground marked" if no_ground else f"{len(unground)} cut without ground")
        state = ERROR if not ports and not proposed else WARN if (problems_total or proposed or unground) else OK
        self.ports_step.set(state, ", ".join(parts) if ports or proposed else
                            "none yet: EM Port tool, or ports proposed where the EM region box cuts conductors")

    def _add_row(self, kind, values, grey=False):
        row = _get(self.table.rowCount)
        self.table.insertRow(row)
        for col, value in enumerate(values):
            item = pya.QTableWidgetItem(value)
            item.setToolTip(value)
            if grey or kind[0] != "port":
                item.setForeground(pya.QBrush(pya.QColor("#888888")))
            self.table.setItem(row, col, item)
        self.rows.append(kind)

    def _update_region(self):
        """Region line and the Export # column: they follow the selection."""
        if not self.is_open():
            return
        view, cv = self._view()
        if view is None:
            return
        layout, cell = cv.layout(), cv.cell
        box, source, selection = gui.region_source(view, cv)
        state = WARN if selection is not None or gui.descended_from(cv) else OK
        split = bool(self.pieces) and selection is None and not self._thermal()
        self.piece_label.setVisible(split)
        self.piece_choice.setVisible(split)
        # the box is in the layout but its layer is not shown: the export still uses it
        hidden = selection is None and box is not None and not gui.region_layer_shown(view, cv)
        note = (f" - NOT SHOWN: layer {gui.EM_REGION[0]}/{gui.EM_REGION[1]} is hidden or not in the Layers list"
                if hidden else "")
        if split:
            cuts = ", ".join(f"{c.a}|{c.b}" for c in self.cuts) or "none (the boxes do not touch)"
            self.region_step.set(ERROR if self.piece_problems else WARN if hidden else OK, source + note,
                                 "cuts: " + cuts)
        else:
            self.region_step.set(WARN if hidden else state, source + ("" if box is None else f": {box}") + note)
        thermal = self._thermal()
        if selection is not None:
            detail = ("The export uses the bounding box of the selection" +
                      (". " if thermal else " (or, chosen in the export dialog, the selected shapes only). ") +
                      "Clear the selection to use the EM region box.")
        else:
            detail = (f"Keep the region with the layout: select shapes and Mark Region (layer {gui.EM_REGION[0]}/"
                      f"{gui.EM_REGION[1]})." + ("" if thermal else " Ports proposed at the cut need this box."))
        if split:
            detail = ("The region is split: each box is a piece (p1, p2, ...), exported and simulated as its own model; "
                      "the results are joined at the cuts (where two boxes share an edge). Lines crossing a cut get "
                      "one port wall port per piece. Split Region cuts a box at a click; moving a box keeps its number." +
                      ("\nProblems: " + "; ".join(self.piece_problems) if self.piece_problems else ""))
        if hidden:
            detail = (f"The EM region box is still in the layout and the export uses it, but its layer "
                      f"{gui.EM_REGION[0]}/{gui.EM_REGION[1]} is not shown: its entry in the Layers list was deleted "
                      "or hidden, which does not delete the box. Remove Region deletes it; to see it again, add the "
                      "entry (Layers list: right-click > Add Other Layer Entries) or make it visible.\n" + detail)
        self.region_detail.setText(detail + "\nA selection of port shapes only does not count as a region.")
        path = gui.stackup_path(layout, "thermal" if thermal else "em")
        stackup = gui.read_stackup(path)[0] if path else None
        if thermal:
            self._show_thermal(layout, cell, stackup, box)
            return
        clip = None if box is None else box.to_itype(layout.dbu)
        if split and stackup is not None:
            self._piece_numbers(layout, cell, stackup)
            return
        try:
            self.numbering = export_numbering(collect_ports(layout, cell, clip, stackup=stackup), stackup)
        except ValueError:
            self.numbering = {}
        numbers = export_port_numbers(self.numbering)
        for row, (kind, item) in enumerate(self.rows):
            if kind == "port":
                new = numbers.get(item.layer)
                cell_item = self.table.item(row, 3)
                text = "– (outside)" if new is None else str(new)
                cell_item.setText(text)
                cell_item.setToolTip("number in the .simcfg and .snp" if new else "not in the region")

    def _piece_numbers(self, layout, cell, stackup):
        """Export # column of a split region: the port's number in its piece, and in the joined result."""
        texts = {}
        for piece in self.pieces:
            if piece.name is None:
                continue
            try:
                numbering = export_numbering(piece_ports(layout, cell, stackup, piece, self.cuts), stackup)
            except ValueError:
                continue
            for layer, n in export_port_numbers(numbering).items():
                texts.setdefault(layer, []).append(f"{piece.name} #{n}")
        try:
            joined = export_port_numbers(export_numbering(outer_ports(layout, cell, stackup, self.pieces, self.cuts),
                                                          stackup))
        except ValueError:
            joined = {}
        for layer, n in joined.items():
            texts.setdefault(layer, []).append(f"joined #{n}")
        for row, (kind, item) in enumerate(self.rows):
            if kind == "port":
                cell_item = self.table.item(row, 3)
                text = ", ".join(texts.get(item.layer, [])) or "– (outside)"
                cell_item.setText(text)
                cell_item.setToolTip("number in its piece's model, and in the joined result of all "
                                     "pieces")
        self.table.resizeColumnsToContents()        # the numbers are longer than the column was sized for

    # ---------- pieces ----------

    def _active_piece(self):
        named = [p for p in self.pieces if p.name is not None]
        active = next((p for p in named if p.name == self.active_name), named[0] if named else None)
        self.active_name = active.name if active is not None else None
        return active

    def _show_pieces(self, view, layout):
        """The piece choice and the pieces' outlines and names in the layout view."""
        names = sorted((p.name for p in self.pieces if p.name), key=lambda n: int(n[1:]))
        active = self._active_piece()
        self.piece_choice.blockSignals(True)
        self.piece_choice.clear()
        for name in names:
            self.piece_choice.addItem(name)
        if active is not None:
            self.piece_choice.setCurrentIndex(names.index(active.name))
        self.piece_choice.blockSignals(False)
        for piece in self.pieces:
            b = piece.dbox(layout.dbu)
            outline = pya.Marker(view)
            outline.set(b)
            outline.color = 0xdc6e14 if piece is active else 0x808080
            outline.line_width = 2 if piece is active else 1
            outline.dither_pattern = 1          # hollow
            self.piece_markers.append(outline)
            if piece.name:
                label = pya.Marker(view)
                label.set(pya.DText(piece.name, pya.DTrans(b.center())))
                label.color = outline.color
                self.piece_markers.append(label)

    def _piece_chosen(self, index):
        text = self.piece_choice.itemText(index) if index >= 0 else None
        if text and text != self.active_name:
            self.active_name = text
            self.refresh()

    # ---------- thermal ----------

    def _resistors_changed(self, _state):
        """The check box of the Sources step: the layout's setting, then the heat sources again."""
        if getattr(self, "_setting_resistors", False):
            return          # set by a refresh, not by the user
        view, cv = self._view()
        if view is None:
            return
        gui.set_thermal_resistors(cv.layout(), self.resistors_box.isChecked())
        gui.sync_thermal_resistors()
        self.refresh()

    def _show_thermal(self, layout, cell, stackup, box):
        """Sources, Names and Boundary steps and the heat source table, for the region box (DBox, None: whole cell)."""
        self._clear_markers(self.highlight)
        self.sources_table.setRowCount(0)
        self.source_rows = []
        self._setting_resistors = True
        self.resistors_box.setChecked(gui.thermal_resistors(layout))
        self._setting_resistors = False
        gui.sync_thermal_resistors()
        if stackup is None:
            for step in (self.sources_step, self.names_step):
                step.set(ERROR, "needs a stackup")
            self.names_detail.setText("")
            self._show_boundary(layout, None)
            return
        technology = gui.layout_technology(layout)[0]
        supported = getattr(technology, "HEAT_TARGET", None) is not None
        blocked = None          # devices in the region, but the stackup has no layer for their heat sources
        try:
            resistors = gui.thermal_resistors(layout)
            sources = heat_sources(layout, cell, stackup, technology, box, resistors) if supported else []
        except ValueError as e:
            sources, blocked = [], str(e)
        kinds, origin, _ = marker_preview(layout, cell, stackup, box, gui._layout_file(layout) or None,
                                          gui.last_output(layout, thermal=True),
                                          technology)
        own_sources = sum(k == "source" for k in kinds.values())
        own = f", {own_sources} from your layout" if own_sources else ""
        own_tip = f"\nYour own markers stay on their layers: {describe_markers(kinds, origin)}" if kinds else ""
        layers = marker_layers(stackup, len(sources) + 1, avoid=kinds)
        names = self._show_names(layout, cell, sources, technology)
        self._fill_sources(layout, technology, sources, layers[1:], names)
        self._show_boundary(layout, layers[0])
        if not supported:
            self.sources_step.set(OK, "no device support for this technology")
        elif blocked:
            self.sources_step.set(ERROR, "no layer for the heat sources", blocked)
        elif not sources and layernames.layer_file(gui._layout_file(layout)):
            # an assembly of dies from chiplet_xml_composer: flat, renamed cells; its devices are not found here
            self.sources_step.set(WARN, f"no devices: an assembly of dies{own}",
                                  "The heat sources of the dies come from each die's own thermal export: export each "
                                  "die from its own layout, then save the assembly for thermal simulation in "
                                  "chiplet_xml_composer, which merges them." + own_tip)
        elif not sources:
            self.sources_step.set(OK if own_sources else WARN, f"no devices{own}" if own_sources else
                                  "no devices in the region: the export has no heat sources", own_tip.strip())
        else:
            parts = [f"{len(sources)} heat source(s) in {target_names(sources, '')}"]
            fallback = sum(not s.from_pdk for s in sources)
            from_rule = sum(s.how == "rule" for s in sources)
            cut = sum(s.cut for s in sources)
            if fallback:
                parts.append(f"{fallback} without a heat area (bounding box)")
            if from_rule:
                parts.append(f"{from_rule} from the PDK's rule (this PDK draws no heat shapes)")
            if cut:
                parts.append(f"{cut} cut by the region")
            if not gui.thermal_resistors(layout):
                parts.append("resistors left out")
            from .devices import missing_library_note
            library_note = missing_library_note([s.device for s in sources])
            if library_note:
                parts.append(library_note[0])
            self.sources_step.set(WARN if fallback or cut or library_note else OK, ", ".join(parts) + own,
                                  "one per device, on its own marker layer; power 0 W until set "
                                  f"in {gui.open_with(thermal=True)} (Load powers...)" + own_tip + ("\n" + library_note[1] if library_note else "")
                                  + "".join("\n" + line for line in describe_footprints(footprint_summary(sources))))

    def _fill_sources(self, layout, technology, sources, layers, names):
        self.source_rows = list(sources)
        self.sources_table.setRowCount(len(sources))
        dbu = layout.dbu
        for row, (layer, s) in enumerate(zip(layers, sources)):
            d = s.device
            heat = {"shapes": "PDK heat shapes", "rule": "PDK rule (no heat shapes)"}.get(s.how, "bounding box")
            if s.cut:
                heat += ", cut by the region"
            center = d.bbox.center()
            where = f"{d.id.split('@')[0]} at ({center.x * dbu:.2f}, {center.y * dbu:.2f}) µm"
            _set_row(self.sources_table, row, (str(layer), f"{d.pcell} {technology.describe(d)}".strip(),
                                               names.get(d.id, ""), f"{s.area.area() * dbu * dbu:.3g}", heat), where)
        self.sources_table.resizeColumnsToContents()

    def _last_map(self, layout):
        """The thermal map of the layout's last thermal export, or {}."""
        tsimcfg = gui.last_tsimcfg(layout)
        if tsimcfg is None:
            return {}
        try:
            with open(os.path.splitext(tsimcfg)[0] + "_thermalmap.json") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _lvs_devices(self, lvsdb, layout, cell):
        """read_lvs_devices, kept until the file changes (else every refresh would read it again)."""
        key = (lvsdb, os.path.getmtime(lvsdb), id(layout), cell.cell_index())
        if key not in self._lvs_cache:
            self._lvs_cache = {key: read_lvs_devices(lvsdb, layout, cell)}
        return self._lvs_cache[key]

    def _show_names(self, layout, cell, sources, technology):
        """The Names step; returns {device id: schematic instance name} for the table."""
        lvsdb = gui.lvsdb_path(layout)
        about = ("The schematic instance name of each heat source, from KLayout's LVS of this layout against your "
                 "schematic (LVS of this cell, or of a cell that contains it once). Load powers... in "
                 f"{gui.open_with(thermal=True)} assigns the powers of your circuit simulation by these names.")
        if not lvsdb:
            previous = {r.get("device"): r.get("instance") for r in self._last_map(layout).get("sources", [])
                        if r.get("instance")}
            names = {s.device.id: previous[s.device.id] for s in sources if s.device.id in previous}
            self.names_step.set(OK, f"{len(names)} of {len(sources)} from the last export (no LVS database)" if names
                                else "none: optional, from an LVS database (details)")
            self.names_detail.setText(about)
            return names
        if not os.path.isfile(lvsdb):
            self.names_step.set(ERROR, f"{os.path.basename(lvsdb)} not found", lvsdb)
            self.names_detail.setText(f"{lvsdb}\n{about}")
            return {}
        try:
            lvs_devices, notes = self._lvs_devices(lvsdb, layout, cell)
        except ValueError as e:
            self.names_step.set(ERROR, str(e), lvsdb)
            self.names_detail.setText(f"{lvsdb}\n{about}")
            return {}
        instances, report = assign_names(sources, lvs_devices, technology, layout.dbu)
        problems = list(notes)
        if report["unnamed"]:
            problems.append("no LVS device: " + ", ".join(i.split("@")[0] for i in report["unnamed"]))
        if report["conflicts"]:
            problems.append("several LVS devices with different names (none used): " + "; ".join(report["conflicts"]))
        self.names_step.set(WARN if problems else OK,
                            f"{len(instances)} of {len(sources)} from {os.path.basename(lvsdb)}" +
                            (": " + "; ".join(problems) if problems else ""), lvsdb)
        self.names_detail.setText("\n".join([lvsdb] + problems + [about]))
        return {device: name for device, (name, _) in instances.items()}

    def _show_boundary(self, layout, outline_layer):
        """The Boundary step: the constant temperatures in the last thermal export's .tsimcfg."""
        tool = gui.open_with(thermal=True)
        tsimcfg = gui.last_tsimcfg(layout)
        about = (f"Constant temperatures are chosen in {tool}. The export writes the region outline on a marker "
                 "layer of its own; without a boundary yet, it adds a placeholder there whose target layer (the height "
                 f"of the fixed temperature, e.g. the substrate backside) you choose in {tool}. The side faces "
                 "of the model are adiabatic.")
        rows = []
        if tsimcfg is not None:
            try:
                with open(tsimcfg) as f:
                    rows = [t for t in json.load(f).get("thermal", [])
                            if "SOURCE" not in str(t.get("type", "")).upper()]
            except (OSError, ValueError, AttributeError):
                tsimcfg = None
        if tsimcfg is None:
            where = f" (layer {outline_layer})" if outline_layer else ""
            self.boundary_step.set(OK, f"chosen in {tool}; the export adds the region outline{where} as a "
                                   "placeholder")
            self.boundary_detail.setText(about)
            return
        outline = self._last_map(layout).get("outline_layer")
        parts = []
        for t in rows:
            layer = t.get("source_layernum")
            name = f"layer {layer}" + (" (region outline)" if layer == outline else "")
            temp = t.get("temp")
            parts.append(f"{name} → {t.get('target_layername') or 'no target layer yet'}, "
                         f"{format(temp, 'g') if isinstance(temp, (int, float)) else '?'} K")
        open_target = any(not t.get("target_layername") for t in rows)
        if not rows:
            self.boundary_step.set(WARN, f"none in the last export: add one in {tool}", tsimcfg)
        else:
            self.boundary_step.set(WARN if open_target else OK, "; ".join(parts) +
                                   (f": choose the target layer in {tool}" if open_target else ""), tsimcfg)
        self.boundary_detail.setText(f"From {tsimcfg}\n{about}")

    def _sources_selected(self):
        self._clear_markers(self.highlight)
        view, cv = self._view()
        if view is None:
            return
        rows = sorted({_get(i.row) for i in self.sources_table.selectedItems()})
        self._mark(view, cv.layout().dbu, [self.source_rows[r].device.bbox for r in rows if r < len(self.source_rows)])

    def _zoom_to(self, bbox):
        view, cv = self._view()
        if view is not None:
            box = bbox.to_dtype(cv.layout().dbu)
            margin = max(box.width(), box.height())
            view.zoom_box(box.enlarged(margin, margin))

    def _choose_lvsdb(self):
        view, cv = self._view()
        if view is not None and gui.ask_lvsdb(cv.layout()):
            self.refresh()

    def _clear_lvsdb(self):
        view, cv = self._view()
        if view is not None:
            gui.clear_lvsdb(cv.layout())
            self.refresh()

    # ---------- table ----------

    def _selected_rows(self):
        return sorted({_get(index.row) for index in _get(self.table.selectionModel).selectedRows()})

    def _rows_selected(self):
        """Highlight the selected rows in the layout (markers, not a selection) and bring them into view."""
        self._clear_markers(self.highlight)
        view, cv = self._view()
        if view is None:
            return
        boxes = []
        for r in self._selected_rows():
            kind, item = self.rows[r]
            boxes += ([s.bbox().transformed(t) for s, t, _ in item.items] if kind == "port" else [item.edge.bbox()])
        self._mark(view, cv.layout().dbu, boxes)

    def _mark(self, view, dbu, boxes):
        """Highlight markers on boxes (in the cell, dbu); zoom out to them if they are not all in view."""
        box = pya.Box()
        for b in boxes:
            marker = pya.Marker(view)
            marker.set(b.to_dtype(dbu))
            marker.color = 0xff00ff
            marker.line_width = 4
            marker.vertex_size = 6
            self.highlight.append(marker)
            box += b
        if box.empty():
            return
        dbox = box.to_dtype(dbu)
        if not dbox.inside(view.box()):
            margin = max(dbox.width(), dbox.height(), 5.0)
            view.zoom_box(dbox.enlarged(margin, margin))

    def _activate(self, row):
        if not self._up_to_date():
            return
        kind, item = self.rows[row]
        if kind == "port":
            self._edit([item])
        elif kind in ("proposed", "same"):
            self.choose_cut(item, checked=True)

    def choose_cut(self, crossing, checked=False):
        """The port of a piece of metal at this cut (double-click in the table, or a click with the EM Port tool). If
        another cut of the metal has the port already, only a hint: moving it or adding one is a right-click."""
        if not checked and not self._up_to_date():
            return
        wall = self.port_walls.isChecked()
        if crossing.can_port(wall) and crossing.group.port is None:
            self._create([crossing])
        elif crossing.port is not None:
            gui._status(f"{crossing.name} cut at the {crossing.side} edge: has port {crossing.port}", 10)
        elif crossing.group.port is not None:
            gui._status(f"{crossing.name} cut at the {crossing.side} edge: same metal as port {crossing.group.port}. To "
                        "move the port here or add one, right-click this cut in the EM panel's table", 10)
        else:
            gui._status(f"{crossing.name} cut at the {crossing.side} edge: no ground metal " +
                        ("reaching this side" if wall or crossing.cut is not None else "at the cut"), 10)

    def cut_at(self, view, point, tol, layers=None):
        """The Crossing of the last refresh at point (Point in dbu, within tol) for the EM Port tool: a signal cut, not a
        plane and not ground. The nearest; at the same place first one that can get a port, then the topmost metal.
        layers: only these (layer keys as tool.visible_layers, a derived metal if one of its operands is), None for all."""
        if not self.is_open() or self._thermal() or self.result is None or self._view()[0] != view:
            return None
        stackup, wall = self.result.stackup, self.port_walls.isChecked()
        order = {l.key: i for i, l in enumerate(stackup.layers)}        # top to bottom

        def seen(layer):
            return (layers is None or layer in layers
                    or (layer in stackup.derived_spec and bool(stackup.sources(layer) & layers)))

        found = [(c.edge.distance_abs(point), not c.can_port(wall), order.get(c.layer, 0), i, c)
                 for i, c in enumerate(self.crossings) if not c.ground and not c.plane and seen(c.layer)
                 and c.edge.bbox().enlarged(tol, tol).contains(point)]
        return min(found)[-1] if found else None

    def _context_menu(self, pos):
        row = self.table.rowAt(_get(pos.y))
        if row < 0:
            return
        if not self._up_to_date():
            return
        if row not in self._selected_rows():
            self.table.selectRow(row)
        chosen = [self.rows[r] for r in self._selected_rows()]
        ports = [item for kind, item in chosen if kind == "port"]
        wall = self.port_walls.isChecked()
        cuts = [item for kind, item in chosen if kind in ("proposed", "same") and item.can_port(wall)]
        menu = pya.QMenu(self)
        actions = []
        if ports:
            actions.append((menu.addAction("Settings..."), lambda: self._edit(ports)))
            actions.append((menu.addAction("Delete"), lambda: self._delete(ports)))
            removed = [port for port in ports if port.layer in self.shown and self.shown[port.layer].values is None
                       and is_complete(port)]
            if removed:
                actions.append((menu.addAction("Use in the Model Again"), lambda: self._use_again(removed)))
        if len(ports) == 1 and len(chosen) == 1:
            # the port number: a port is the shapes on layer 200 + its number
            view, cv = self._view()
            allowed = gui.port_numbers(cv.layout()) if view is not None else []
            port = ports[0]
            if port.layer in allowed:
                menu.addSeparator()
                k = allowed.index(port.layer)
                up = menu.addAction("Move Up (Number - 1)")
                up.setEnabled(k > 0)
                down = menu.addAction("Move Down (Number + 1)")
                down.setEnabled(k < len(allowed) - 1)
                actions.append((up, lambda: self._renumber(port, allowed[k - 1])))
                actions.append((down, lambda: self._renumber(port, allowed[k + 1])))
                actions.append((menu.addAction("Set Number..."), lambda: self._ask_number(port, allowed)))
        if len(chosen) == 1 and chosen[0][0] == "same" and chosen[0][1].group.port is not None:
            cut, cv = chosen[0][1], self._view()[1]
            move = menu.addAction(f"Move Port {cut.group.port} Here")
            move.setEnabled(movable_port(cv.layout(), cv.cell, cut) is not None)
            actions.append((move, lambda: self._move_here(cut)))
        if cuts:
            actions.append((menu.addAction("Create Port Here" if len(cuts) == 1 else f"Create {len(cuts)} Ports"),
                            lambda: self._create(cuts)))
        chosen_action = menu.exec_(_get(pya.QCursor.pos))
        for action, handler in actions:
            if chosen_action is not None and chosen_action == action:
                handler()

    # ---------- actions ----------

    def _run(self, action):
        action()
        self.refresh()

    def _change_stackup(self):
        view, cv = self._view()
        if view is not None and gui.ask_stackup(cv.layout()):
            self.refresh()

    def _show_ground(self, shown):
        self._clear_markers(self.ground_markers)
        view, cv = self._view()
        if not shown or view is None or self.result is None:
            return
        dbu = cv.layout().dbu
        for region in self.result.net.values():
            for polygon in region.each():
                if len(self.ground_markers) >= MAX_MARKERS:
                    return
                marker = pya.Marker(view)
                marker.set(polygon.to_dtype(dbu))
                marker.color = 0x00d000
                marker.line_width = 2
                self.ground_markers.append(marker)

    def _edit(self, ports):
        view, cv = self._view()
        if view is None or not ports:
            return
        gui.edit_ports(view, cv, [(shape, trans) for port in ports for shape, trans, _ in port.items])
        self.refresh()

    def _use_again(self, ports):
        view, cv = self._view()
        if view is None:
            return
        gui.use_ports_again(view, cv, ports)
        self.refresh()

    def _renumber(self, port, target):
        view, cv = self._view()
        if view is None:
            return
        moves = gui.renumber_port(view, cv, port.layer, target)
        self.refresh()
        if moves:
            shifted = len(moves) - 1
            gui._status(f"port {port.number} is now port {target - 200}" +
                        (f"; {shifted} other port number(s) moved by one" if shifted > 1 else
                         f"; port {target - 200} is now {port.number}" if shifted == 1 else ""), 10)

    def _ask_number(self, port, allowed):
        numbers = [layer - 200 for layer in allowed]
        # KLayout's ask_int: title, label, start value only (no range): the range is checked here
        number = pya.InputDialog.ask_int("Set Port Number",
                                         f"New number for port {port.number}, {numbers[0]}..{numbers[-1]} (the ports "
                                         "from there up to it move by one place):", port.number)
        if number is None or number == port.number:
            return
        if number + 200 not in allowed:
            why = (f"layer {number + 200} is a layer of the stackup" if numbers[0] <= number <= numbers[-1]
                   else f"port numbers are {numbers[0]}..{numbers[-1]}")
            pya.MessageBox.warning("EM Export", f"No port number {number}: {why}.", pya.MessageBox.Ok)
            return
        self._renumber(port, number + 200)

    def _delete(self, ports):
        view, cv = self._view()
        if view is None or not ports:
            return
        numbers = ", ".join(str(p.number) for p in ports)
        if pya.MessageBox.question("EM Export", f"Delete the shapes of port(s) {numbers}?",
                                   pya.MessageBox.Yes | pya.MessageBox.No) != pya.MessageBox.Yes:
            return
        gui.backup_original(cv.layout())
        view.transaction("Delete ports")
        try:
            for port in ports:
                for shape, _, _ in port.items:
                    shape.delete()
        finally:
            view.commit()
        self.refresh()

    def _create(self, crossings):
        view, cv = self._view()
        if view is None or not crossings:
            return
        numbers = gui.create_boundary_ports(view, cv, crossings, self.port_walls.isChecked(), chosen=True)
        self.refresh()
        gui._status(f"port(s) {', '.join(map(str, numbers))} created at the cut", 10)

    def _move_here(self, crossing):
        view, cv = self._view()
        if view is None:
            return
        number = gui.move_boundary_port(view, cv, crossing)
        self.refresh()
        if number is not None:
            gui._status(f"port {number} moved to the {crossing.name} cut at the {crossing.side} edge", 10)

    def _create_proposed(self):
        if not self._up_to_date():
            return
        self._create([item for kind, item in self.rows if kind == "proposed"])
