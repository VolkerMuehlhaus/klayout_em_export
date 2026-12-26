"""Export part of a layout as one flat cell with only the layers the EM model reads."""
import pya

PORT_LAYERS = range(201, 300)   # gds2palace port polygons, layer numbers 201..299


def port_layer_numbers(stackup=None):
    """The port layer numbers: 201..299 without the stackup's own layers, which some stackups put in that range
    (SUBGND on 210 or 250, BACKSIDEGND on 251)."""
    if stackup is None:
        return tuple(PORT_LAYERS)
    used = {l.layer for l in stackup.layers} | set(stackup.gds_layers())
    return tuple(l for l in PORT_LAYERS if l not in used)


class ExportResult:
    def __init__(self, gds_path, cellname, box):
        self.gds_path = gds_path
        self.cellname = cellname
        self.box = box              # DBox in um, or None for the whole cell
        self.kept = {}              # (layer, datatype) -> polygon count in the output
        self.dropped = {}           # (layer, datatype) -> shape count left out (not in the stackup, or other purpose)

    def report(self):
        lines = [f"wrote {self.gds_path} (cell {self.cellname})",
                 "region: " + (f"{self.box}" if self.box else "whole cell")]
        lines.append("kept:    " + ", ".join(f"{l}/{d} ({n})" for (l, d), n in sorted(self.kept.items())))
        if self.dropped:
            lines.append("dropped: " + ", ".join(f"{l}/{d} ({n})" for (l, d), n in sorted(self.dropped.items())))
        return "\n".join(lines)


EM_REGION = (800, 0)      # marker layer: a box on it keeps the export region in the layout


def marker_box(layout, cell, marker):
    """Bounding box (DBox, um) of the shapes on the marker layer (layer, datatype) in cell, or None."""
    li = layout.find_layer(*marker)
    if li is None:
        return None
    region = pya.Region(cell.begin_shapes_rec(li))
    return None if region.is_empty() else region.bbox().to_dtype(layout.dbu)


def _copy_port_shape(layout, shape, trans, target, target_layout, port_properties=None):
    """Copy a port shape as it is: a via port is a zero-width line, which a Region would drop. User properties
    (the port settings) are copied too, as port_properties(properties) returns them if given; inserting into another
    layout does not carry them."""
    new = target.insert(shape, trans)
    properties = layout.properties(shape.prop_id) if shape.prop_id else []
    if port_properties:
        properties = port_properties(properties)
    if properties:
        new.prop_id = target_layout.properties_id(properties)


def _copy_port_shapes(layout, cell, li, box, target, target_layout, port_properties=None):
    it = cell.begin_shapes_rec(li) if box is None else cell.begin_shapes_rec_touching(li, box)
    count = 0
    while not it.at_end():
        if not it.shape().is_text():
            _copy_port_shape(layout, it.shape(), it.trans(), target, target_layout, port_properties)
            count += 1
        it.next()
    return count


def _is_kept(key, keep, purposes, ports, stackup=None):
    """A stackup layer is kept on the datatypes the model reads (stackup.reads: the Datatype the stackup names for
    it, else the export's datatypes), a port layer on the export's datatypes."""
    layer, datatype = key
    if layer in ports and datatype in purposes:
        return True
    if layer not in keep:
        return False
    return datatype in purposes if stackup is None else stackup.reads(layer, datatype, purposes)


def export_flat(layout, cell, stackup, gds_path, box=None, purposes=(0,), cellname=None, selection=None,
                port_layers=None, remove=None, with_ports=True, drop=(), extra=None, numbered_ports_only=False,
                port_properties=None, region_boxes=()):
    """Write cell, flattened and clipped to box (DBox in um, None = whole cell), to gds_path. With a selection
    (selection.Selection), only its shapes are written, uncut, and box is ignored.

    Kept: the stackup's GDS layers (derived layers by their sources) and the port layers (port_layer_numbers),
    only for the given purposes (datatypes); a stackup layer with a Datatype (stackup format 3.2) on that datatype
    instead, whatever the purposes are, as gds2palace reads it. Everything else is reported in result.dropped. Metal is merged per layer and cut
    at the box edge; port shapes are copied uncut if they touch the box. port_layers {layout port layer:
    exported layer} renumbers the ports (ports.export_numbering). port_properties {(port layer, datatype) in the
    layout: function} changes the user properties of the exported port shapes (ports.export_properties); the layout
    keeps its own. region_boxes [(Box, properties)] are written on the EM region layer (gds_entries); the layout's own
    boxes there are never copied.
    remove {GDS layer: Region} is cut out of those layers (the replaced devices' own shapes below Metal1,
    devices.device_shapes).
    Thermal export (thermal.py): with_ports False leaves the port shapes out, drop leaves out these stackup layer
    numbers, extra {(layer, datatype): Region} is written as given (heat sources, region outline).
    numbered_ports_only: only the port layers in port_layers are written (a piece of a split region: the other
    piece's port at a shared cut, and ports joined away, touch the box but are not this model's).
    """
    port_layers = port_layers or {}
    remove = remove or {}
    port_properties = port_properties or {}
    keep = set(stackup.gds_layers()) - set(drop)
    ports = set(port_layer_numbers(stackup)) if with_ports else set()
    clip = None if box is None or selection is not None else box.to_itype(layout.dbu)
    result = ExportResult(gds_path, cellname or cell.name, None if selection is not None else box)

    em = pya.Layout()
    em.dbu = layout.dbu
    top = em.create_cell(result.cellname)
    if selection is not None:
        for key, region in selection.regions.items():
            if not _is_kept(key, keep, purposes, ports, stackup):
                result.dropped[key] = region.count()
                continue
            merged = ((region - remove[key[0]]) if key[0] in remove else region).merged()
            top.shapes(em.layer(*key)).insert(merged)
            result.kept[key] = merged.count()
        for key, shape, trans in selection.ports:
            if not _is_kept(key, keep, purposes, ports, stackup):
                result.dropped[key] = result.dropped.get(key, 0) + 1
                continue
            out = (port_layers.get(key[0], key[0]), key[1])
            _copy_port_shape(layout, shape, trans, top.shapes(em.layer(*out)), em, port_properties.get(key))
            result.kept[out] = result.kept.get(out, 0) + 1
        _insert_extra(em, top, extra, result)
        _insert_region_boxes(em, top, region_boxes, result)
        em.write(gds_path)
        return result
    for li in layout.layer_indexes():
        info = layout.get_info(li)
        key = (info.layer, info.datatype)
        is_port = info.layer in ports
        if is_port and numbered_ports_only and info.layer not in port_layers:
            continue
        if not _is_kept(key, keep, purposes, ports, stackup):
            it = cell.begin_shapes_rec(li) if clip is None else cell.begin_shapes_rec_touching(li, clip)
            count = sum(1 for _ in it.each())
            if count:
                result.dropped[key] = count
            continue
        changed = port_properties.get(key)
        if is_port:
            key = (port_layers.get(info.layer, info.layer), info.datatype)
        target = em.layer(*key)
        if is_port:
            count = _copy_port_shapes(layout, cell, li, clip, top.shapes(target), em, changed)
        else:
            region = pya.Region(cell.begin_shapes_rec(li) if clip is None else cell.begin_shapes_rec_touching(li, clip))
            if clip is not None:
                region &= pya.Region(clip)
            if info.layer in remove:
                region -= remove[info.layer]
            region.merge()
            top.shapes(target).insert(region)
            count = region.count()
        if count:
            result.kept[key] = count
    _insert_extra(em, top, extra, result)
    _insert_region_boxes(em, top, region_boxes, result)
    em.write(gds_path)
    return result


def _insert_region_boxes(em, top, region_boxes, result):
    for box, properties in region_boxes:
        top.shapes(em.layer(*EM_REGION)).insert(box, em.properties_id(properties))
        result.dropped.pop(EM_REGION, None)         # the layout's own box: this one takes its place


def _insert_extra(em, top, extra, result):
    for key, region in (extra or {}).items():
        top.shapes(em.layer(*key)).insert(region)
        result.kept[key] = result.kept.get(key, 0) + region.count()
