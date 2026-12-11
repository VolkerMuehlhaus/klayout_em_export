# Layer names and stackup of an assembly's layout. chiplet_xml_composer writes <name>.lyp next to <name>.gds, because
# the PDK's layer list does not know the layers of the dies and bumps. KLayout loads only a technology's .lyp by
# itself, so the plug-in loads this one when the layout is opened. Only the Layers list of that tab changes: the
# technology, its libraries and all other tabs stay as they are. The stackup is <name>.xml.
import os

import pya

MARK = b"made by chiplet_xml_composer"      # a comment at the start of the file; any other .lyp is left alone

_bound = []     # the event handlers' owners, kept alive


def layer_file(gds):
    """The assembly's layer properties file next to the layout file, or None."""
    if not gds:
        return None
    path = os.path.splitext(gds)[0] + ".lyp"
    try:
        with open(path, "rb") as f:
            return path if MARK in f.read(1000) else None
    except OSError:
        return None


def stackup_file(gds):
    """The stackup that chiplet_xml_composer saved with the layout file (<name>.xml), or None."""
    path = os.path.splitext(gds)[0] + ".xml" if layer_file(gds) else ""
    return path if os.path.isfile(path) else None


def load(view):
    """Show an assembly's layer names in view. A view with several layouts keeps its Layers list: the file would
    replace the other layouts' layers. Returns whether it was loaded."""
    if view is None or view.cellviews() != 1:
        return False
    path = layer_file(view.cellview(0).filename())
    if path is None:
        return False
    try:
        view.load_layer_props(path, True)       # True: the layout's other layers (ports drawn since) stay in the list
    except RuntimeError as e:                   # a damaged file must not keep the layout from opening
        print(f"klayout_em_export: {path}: {e}")
        return False
    return True


def _opened(view):
    try:
        load(view)
    except Exception as e:      # called by KLayout while it opens a file
        print(f"klayout_em_export: layer names not loaded: {e}")


def watch(main_window):
    """Load the layer names of assemblies that are open now and of those opened later, in a new tab or in this one.
    Not on Reload, and a session keeps the layers it was saved with."""
    if _bound:
        return
    _bound.append(main_window)

    def created(index):
        view = main_window.view(index)
        view.on_file_open += lambda: _opened(view)      # a layout opened in the same tab
        _opened(view)                                   # in a new tab, the layout is there already

    main_window.on_view_created += created
    for index in range(main_window.views()):
        created(index)
