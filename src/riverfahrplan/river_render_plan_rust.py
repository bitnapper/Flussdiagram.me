"""Native river planning for all presets; SVG fragments are native; Python assembles the document."""
from dataclasses import asdict, fields
import math
import re
from xml.etree import ElementTree

from .graph_rust import _run
from .shared_data import PAINT


FIELDS = {'schema_version', 'width', 'x', 'top', 'bottom', 'plot', 'height',
          'proportional_reference_plot', 'max_km', 'visible_branches',
          'visible_events', 'legend_kinds', 'branch_kinds', 'passage_kinds',
          'branch_signs', 'passage_placements', 'flexible_label_sides',
          'event_label_sides', 'label_positions', 'shared_event_km', 'y_values', 'metro_labels', 'event_label_offsets', 'event_label_lines', 'label_x_positions', 'main_stem_layer', 'branch_geometry', 'terminal_geometry', 'event_symbols', 'legend_layer', 'side_event_symbols', 'side_route_geometry', 'side_tributary_geometry', 'passage_shapes', 'passage_interactions', 'passage_labels', 'passage_containers', 'event_annotations', 'event_containers'}


def queries(model):
    """Transport model distances, not projected coordinates or layout decisions."""
    result = {0., float(model.main_length_km)}
    def visit(value, distance=False):
        if isinstance(value, dict):
            for key, item in value.items():
                visit(item, 'km' in key or 'sections' in key)
        elif isinstance(value, (tuple, list)):
            for item in value:
                visit(item, distance)
        elif type(value) in (int, float) and (distance or type(value) is float):
            if not math.isfinite(value):
                raise ValueError('non-finite render-plan distance')
            result.add(float(value))
    # Walk fields without asdict's recursive copy of the complete model. This
    # remains the independent check of queries derived by the retained worker.
    def visit_record(value, distance=False):
        from dataclasses import is_dataclass
        if is_dataclass(value):
            for f in fields(value):
                if value is model and f.name == 'metadata':
                    visit(model.metadata.get('underground_main_sections', []), True)
                else:
                    visit_record(getattr(value, f.name), 'km' in f.name or 'sections' in f.name)
        elif isinstance(value, (list, tuple)):
            for item in value: visit_record(item, distance)
        else:
            visit(value, distance)
    visit_record(model)
    return sorted(result)


def packet_options(model, layout, options):
    return {'schema_version': 73, 'layout': asdict(layout), **options, 'y_queries': queries(model)}


def object_tokens(objects):
    seen = {}
    return [seen.setdefault(id(obj), i) for i, obj in enumerate(objects)]


def packet(model, layout, options):
    data = asdict(model)
    data.pop('metadata', None)
    data['underground_main_sections'] = model.metadata.get('underground_main_sections', [])
    # IDs travel as decimal strings; serde_json must not round Python integers
    # larger than u64. Distances remain binary64 numbers.
    def identifiers(value, id_field=False):
        if isinstance(value, dict):
            return {k: identifiers(v, k.endswith(('_id', '_ids')) or k == 'main_path') for k, v in value.items()}
        if isinstance(value, list):
            return [identifiers(v, id_field) for v in value]
        return str(value) if id_field and type(value) is int else value
    data = identifiers(data)
    # Preserve object identity for repeated references, separately from OSM IDs.
    for field in ('events', 'passages'):
        for token, record in zip(object_tokens(getattr(model, field)), data[field]):
            record['_object_token'] = token
    return {**packet_options(model, layout, options), 'model': data}


def identifier(value):
    if value is None:
        return None
    if type(value) is str:
        try:
            parsed = int(value)
        except ValueError:
            raise ValueError('invalid render-plan identifier') from None
        if str(parsed) == value:
            return parsed
    raise ValueError('invalid render-plan identifier')


def key(value):
    if type(value) is not list or not value or type(value[0]) is not str:
        raise ValueError('invalid render-plan key')
    kind = value[0]
    if kind == 'receiver' and len(value) == 1:
        return (kind,)
    if kind in ('event', 'passage') and len(value) == 2 and type(value[1]) is list:
        return kind, key(value[1])
    if kind == 'branch' and len(value) == 2:
        return kind, identifier(value[1])
    if kind == 'side_tributary' and len(value) == 3:
        return kind, identifier(value[1]), identifier(value[2])
    if kind == 'side_event' and len(value) == 4 and type(value[2]) is str:
        return kind, identifier(value[1]), value[2], identifier(value[3])
    if len(value) == 2:
        return kind, identifier(value[1])
    raise ValueError('invalid render-plan key')


def finite(value):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError('non-finite native render-plan value')
    return value


def validate(value, model, layout, request):
    if type(value) is not dict or set(value) != FIELDS or type(value['schema_version']) is not int or value['schema_version'] != 1:
        raise ValueError('invalid native render-plan schema')
    for field in ('width', 'x', 'top', 'bottom', 'plot', 'height', 'proportional_reference_plot'):
        integer = field in ('width', 'x', 'proportional_reference_plot') or not layout.diagonal
        if finite(value[field]) < 0 or (integer and type(value[field]) is not int):
            raise ValueError('invalid native render-plan dimensions')
    if ((not layout.diagonal and (value['width'] != layout.width or value['x'] != layout.main_x))
            or value['width'] < layout.width or value['x'] < layout.main_x or value['plot'] < 300
            or value['height'] != value['top'] + value['plot'] + value['bottom']
            or finite(value['max_km']) <= 0):
        raise ValueError('inconsistent native render-plan dimensions')
    for field, objects in [('visible_branches', model.branches), ('visible_events', model.events)]:
        indices = value[field]
        if (type(indices) is not list or any(type(i) is not int or not 0 <= i < len(objects) for i in indices)
                or indices != sorted(set(indices))):
            raise ValueError('invalid native visibility indices')
    for field in ('legend_kinds', 'branch_kinds', 'passage_kinds'):
        if type(value[field]) is not list or any(type(v) is not str for v in value[field]) or len(set(value[field])) != len(value[field]):
            raise ValueError('invalid native legend kinds')
    for field in ('branch_signs', 'flexible_label_sides', 'event_label_sides', 'label_positions'):
        if type(value[field]) is not list:
            raise ValueError('invalid native label mappings')
        for pair in value[field]:
            if type(pair) is not list or len(pair) != 2:
                raise ValueError('invalid native label pair')
            (identifier if field == 'branch_signs' else key)(pair[0])
            finite(pair[1])
            if field != 'label_positions' and (type(pair[1]) is not int or pair[1] not in (-1, 1)):
                raise ValueError('invalid native label side')
    if type(value['shared_event_km']) is not list:
        raise ValueError('invalid shared event identities')
    for item in value['shared_event_km']:
        key(item)
    event_id = lambda e: (e.object_type or 'node', e.osm_id if e.osm_id is not None else e.node_id)
    branch_ids = {model.branches[i].way_id for i in value['visible_branches']}
    event_ids = {event_id(model.events[i]) for i in value['visible_events']}
    passage_ids = {(p.object_type, p.osm_id) for p in model.passages}
    if {identifier(k) for k, _ in value['branch_signs']} != branch_ids:
        raise ValueError('native branch sign identities do not match visibility')
    if {key(k) for k, _ in value['event_label_sides']} != event_ids:
        raise ValueError('native event sides do not match visibility')
    flexible_keys = {('event', k) for k in event_ids} | {('passage', k) for k in passage_ids}
    if {key(k) for k, _ in value['flexible_label_sides']} != flexible_keys:
        raise ValueError('native flexible-label identities do not match model')
    if not {key(k) for k in value['shared_event_km']} <= event_ids:
        raise ValueError('native shared-km identities do not match events')
    receiver_keys = {('receiver',)} if (layout.diagonal and model.mouth_receiver
        and model.mouth_receiver.name and model.mouth_receiver.connection_kind == 'continuation') else set()
    known_keys = flexible_keys | receiver_keys
    for i in value['visible_branches']:
        branch = model.branches[i]
        known_keys.add(('branch', branch.way_id))
        known_keys.update(('side_tributary', branch.way_id, c.way_id) for c in branch.side_tributaries)
        known_keys.update(('side_event', branch.way_id, *event_id(e)) for e in branch.side_events)
    positions = {key(k): finite(v) for k, v in value['label_positions']}
    from .svg_contract import _unnamed_water_area
    hidden_passages = {('passage', (p.object_type, p.osm_id)) for p in model.passages
                       if not request['debug'] and _unnamed_water_area(p.kind, p.label)}
    if not ((flexible_keys - hidden_passages) | receiver_keys) <= set(positions) <= known_keys:
        raise ValueError('native label position identities do not match model')
    # The reference spreading algorithm can extend dense labels into the
    # footer. Keep those finite baselines byte-identical in this migration.
    metro_maps = ('event_label_lines', 'label_x_positions')
    for field in ('event_label_offsets', *metro_maps):
        if type(value[field]) is not list:
            raise ValueError('invalid native label mapping')
        for pair in value[field]:
            if type(pair) is not list or len(pair) != 2:
                raise ValueError('invalid native label mapping pair')
            k, v = key(pair[0]), pair[1]
            if field == 'label_x_positions':
                if k not in known_keys:
                    raise ValueError('unknown metro label identity')
            elif k not in event_ids:
                raise ValueError('unknown native event identity')
            if field == 'event_label_lines':
                if type(v) is not list or any(type(line) is not str for line in v):
                    raise ValueError('invalid metro line text')
            elif finite(v) < 0:
                raise ValueError('invalid native label offset or position')
    if type(value['metro_labels']) is not list:
        raise ValueError('invalid metro labels')
    label_keys = set()
    required_label = {'key', 'km', 'sign', 'origin_x', 'length', 'outgoing', 'lines', 'horizontal', 'line_width', 'outer_x', 'outer_y', 'x', 'y', 'angle', 'box'}
    for label in value['metro_labels']:
        if type(label) is not dict or set(label) != required_label:
            raise ValueError('invalid metro label fields')
        k = key(label['key'])
        if k not in known_keys or k in label_keys or k[0] not in ('branch', 'side_tributary'):
            raise ValueError('invalid metro label identity')
        label_keys.add(k)
        if type(label['sign']) is not int or label['sign'] not in (-1, 1):
            raise ValueError('invalid metro label sign')
        if any(type(label[f]) is not bool for f in ('outgoing', 'horizontal')):
            raise ValueError('invalid metro label direction')
        if type(label['lines']) is not list or any(type(t) is not str for t in label['lines']):
            raise ValueError('invalid metro text lines')
        for f in ('km', 'origin_x', 'length', 'line_width', 'outer_x', 'outer_y', 'x', 'y', 'angle'):
            finite(label[f])
        if label['length'] < 0 or label['line_width'] <= 0:
            raise ValueError('invalid metro connector dimensions')
        box = label['box']
        if type(box) is not list or len(box) != 4:
            raise ValueError('invalid metro text box')
        for n in box:
            finite(n)
        if box[0] > box[2] or box[1] > box[3]:
            raise ValueError('inverted metro text box')
    if layout.diagonal:
        if {k for k in label_keys if k[0] == 'branch'} != {('branch', i) for i in branch_ids}:
            raise ValueError('metro branch identities do not match visibility')
    elif value['metro_labels'] or any(value[f] for f in metro_maps):
        raise ValueError('metro labels returned for straight layout')
    placements = value['passage_placements']
    if type(placements) is not list or len(placements) != len(model.passages):
        raise ValueError('invalid passage placement count')
    indices = []
    for p in placements:
        required = {'passage_index', 'key', 'depth', 'width', 'top_y', 'bottom_y', 'desired_label_y', 'blocked_sides'}
        if type(p) is not dict or not required <= set(p) or set(p) - required - {'label_offset'}:
            raise ValueError('invalid passage placement fields')
        i = p['passage_index']
        if type(i) is not int or not 0 <= i < len(model.passages):
            raise ValueError('invalid passage index')
        indices.append(i)
        passage = model.passages[i]
        if key(p['key']) != (passage.object_type, passage.osm_id):
            raise ValueError('invalid passage identity')
        if type(p['depth']) is not int or p['depth'] < 0 or finite(p['width']) < 34:
            raise ValueError('invalid passage depth/width')
        for field in ('top_y', 'bottom_y', 'desired_label_y', 'label_offset'):
            if field in p:
                finite(p[field])
        if type(p['blocked_sides']) is not list or any(type(s) is not int or s not in (-1, 1) for s in p['blocked_sides']):
            raise ValueError('invalid blocked passage sides')
    if len(set(indices)) != len(indices):
        raise ValueError('duplicate passage index')
    values = value['y_values']
    if (type(values) is not list or len(values) != len(request['y_queries'])
            or any(type(p) is not list or len(p) != 2 for p in values)):
        raise ValueError('invalid native projected coordinates')
    for pair, expected in zip(values, request['y_queries']):
        if finite(pair[0]) != expected:
            raise ValueError('invalid native projection query identity')
        finite(pair[1])
    validate_main_stem(value, model)
    validate_branch_geometry(value, model, layout)
    validate_terminal_geometry(value, model)
    validate_event_symbols(value, model)
    validate_side_event_symbols(value, model, request)
    validate_side_route_geometry(value, model, request)
    validate_side_tributary_geometry(value, model, layout, request)
    validate_passage_shapes(value, model)
    validate_passage_interactions(value, model)
    validate_passage_labels(value, model, request)
    validate_passage_containers(value, model)
    validate_event_annotations(value, model, request)
    validate_event_containers(value, model)
    validate_legend_layer(value, model, request)
    return value


def paint_attributes(attributes, *, symbols=False):
    result = {**attributes, 'rect': attributes.get('rect', set()) | {'class','fill','transform'}}
    if symbols:
        result['use'] = {'href','x','y','width','height'}
    return result


def validate_paint_fragment(root):
    from .svg_reuse import known_symbol_attributes
    from .shared_data import PAINT
    for element in root.iter('use'):
        if not known_symbol_attributes(element.attrib) or len(element) or element.text is not None:
            raise ValueError('invalid native paint symbol reference')
    for element in root.iter('rect'):
        if element.get('class') != 'flow-pattern':
            if 'fill' in element.attrib:
                raise ValueError('unexpected native paint fill')
            continue
        attrs = {'class','x','y','width','height','fill'} | ({'transform'} if 'transform' in element.attrib else set())
        if set(element.attrib) != attrs or len(element) or element.text is not None:
            raise ValueError('invalid native pattern rectangle')
        try:
            x,y,width,height = (finite(float(element.get(k))) for k in ('x','y','width','height'))
        except (ValueError,TypeError) as error:
            raise ValueError('invalid native pattern coordinate') from error
        ident = 'rfp-chevron-'+f'{height:.2f}'.replace('.', 'p')
        transform = f'translate({-x:.2f} 0)' if x else None
        if (not 0 <= x < PAINT["pattern"]["pitch"] or width < 0 or height <= 0 or abs(y+height/2) > .00501
                or element.get('fill') != f'url(#{ident})' or element.get('transform') != transform):
            raise ValueError('invalid native pattern reference or phase')


def validate_main_stem(value, model):
    lines = value['main_stem_layer']
    if type(lines) is not list or not lines or any(type(s) is not str for s in lines):
        raise ValueError('invalid native main-stem layer')
    markup = "\n".join(lines)
    if "<!" in markup or "<?" in markup:
        raise ValueError('invalid declaration in native main-stem layer')
    try:
        root = ElementTree.fromstring(markup)
    except ElementTree.ParseError as error:
        raise ValueError('invalid native main-stem XML') from error
    if root.tag != "g" or root.get("id") != "main-stem-layer" or root.get("class") != "svg-layer main-stem-layer":
        raise ValueError('invalid native main-stem identity')
    attributes = {'g': {'id', 'class', 'transform', 'clip-path'},
                  'line': {'id', 'class', 'x1', 'y1', 'x2', 'y2'},
                  'clipPath': {'id'}, 'rect': {'x', 'y', 'width', 'height'},
                  'polygon': {'class', 'points'}}
    attributes = paint_attributes(attributes)
    validate_paint_fragment(root)
    if any(e.tag not in attributes or not set(e.attrib) <= attributes[e.tag] for e in root.iter()):
        raise ValueError('invalid native main-stem SVG element/attribute')
    stem_lines = root.findall("line")
    expected = [f"underground-main-{i}" for i, _ in enumerate(model.metadata.get("underground_main_sections", []))] + ["main-stem"]
    if [e.get("id") for e in stem_lines] != expected:
        raise ValueError('invalid native main-stem intervals')
    for line in stem_lines:
        if line.get("x1") != str(value["x"]) or line.get("x2") != str(value["x"]):
            raise ValueError('invalid native main-stem x')
        try:
            for axis in ("y1", "y2"):
                finite(float(line.get(axis)))
        except (TypeError, ValueError) as error:
            raise ValueError('invalid native main-stem coordinate') from error


def validate_branch_geometry(value, model, layout):
    fragments = value['branch_geometry']
    if type(fragments) is not list or len(fragments) != len(value['visible_branches']):
        raise ValueError('invalid native branch geometry list')
    attributes = {'g': {'id', 'class', 'transform', 'clip-path'},
                  'path': {'id', 'class', 'd'}, 'clipPath': {'id'},
                  'rect': {'x', 'y', 'width', 'height'}, 'polygon': {'class', 'points'},
                  'title': set(), 'ellipse': {'class', 'cx', 'cy', 'rx', 'ry'},
                  'circle': {'class', 'cx', 'cy', 'r'}}
    attributes = paint_attributes(attributes, symbols=True)
    for pair, index in zip(fragments, value['visible_branches']):
        branch = model.branches[index]
        if type(pair) is not list or len(pair) != 2 or identifier(pair[0]) != branch.way_id:
            raise ValueError('invalid native branch geometry identity')
        lines = pair[1]
        if type(lines) is not list or not lines or any(type(s) is not str for s in lines):
            raise ValueError('invalid native branch geometry markup')
        markup = "\n".join(lines)
        if '<!' in markup or '<?' in markup:
            raise ValueError('invalid declaration in native branch geometry')
        try:
            root = ElementTree.fromstring('<g>' + markup + '</g>')
        except ElementTree.ParseError as error:
            raise ValueError('invalid native branch geometry XML') from error
        validate_paint_fragment(root)
        for element in root.iter():
            if element.tag not in attributes or not set(element.attrib) <= attributes[element.tag]:
                raise ValueError('invalid native branch geometry element/attribute')
        fish = [e for e in root.iter('g') if 'fish-pass-symbol' in e.get('class', '').split()]
        if len(fish) != int(branch.waterway_type == 'fish_pass'):
            raise ValueError('invalid native branch fish symbol count')
        if fish:
            glyph = fish[0]
            from .svg_reuse import symbol_attributes
            expected_children = [('title', {}, PAINT['events']['fish_pass']),
                ('use', symbol_attributes('fish_pass'), None)]
            if (glyph.get('id') != f'fish-pass-symbol-way-{branch.way_id}'
                    or glyph.get('class') != 'fish-pass-symbol'
                    or [(e.tag, e.attrib, e.text) for e in glyph] != expected_children
                    or any(len(e) for e in glyph)
                    or not re.fullmatch(r'translate\([+-]?[0-9]+\.[0-9]{2} [+-]?[0-9]+\.[0-9]{2}\) rotate\((?:0|90|180|-90)\)', glyph.get('transform', ''))):
                raise ValueError('invalid native branch fish symbol')
        for element in root.iter():
            if element.tag in {'title', 'ellipse', 'circle', 'use'} and (not fish or element not in list(fish[0])):
                raise ValueError('invalid native branch fish element placement')
        paths = root.findall('path')
        side = branch.kind == 'side_stream' and branch.rejoin_km is not None
        expected = ([f'underground-branch-way-{branch.way_id}'] if branch.underground else
                    [f'underground-branch-way-{branch.way_id}-{i}' for i, _ in enumerate(branch.underground_sections)] if side else [])
        expected.append(f'branch-path-way-{branch.way_id}')
        if [e.get('id') for e in paths] != expected:
            raise ValueError('invalid native branch path identities')
        # SVG path/transform/point grammars here are numeric only.
        for element in root.iter():
            for name in ('d', 'points', 'transform'):
                if name in element.attrib:
                    if fish and element is fish[0][1] and name == 'd':
                        continue
                    text = element.attrib[name]
                    number = r'[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?'
                    if name == 'd' and not (text == '' and layout.diagonal and element.get('id', '').startswith('underground-branch-way-')) and not re.fullmatch(rf'(?:[ML]\s+{number}\s+{number}\s*)+', text):
                        raise ValueError('invalid native branch path grammar')
                    if name == 'transform' and not re.fullmatch(rf'translate\({number} {number}\)(?: rotate\({number}\))?', text):
                        raise ValueError('invalid native branch flow transform')
                    if name == 'points' and not re.fullmatch(rf'(?:{number},{number}\s*){{6}}', text):
                        raise ValueError('invalid native branch flow polygon')
                    numeric = re.sub(r'translate|rotate|[ML]', '', text)
                    if re.search(r'[^0-9eE+.,()\s-]', numeric):
                        raise ValueError('invalid native branch geometry numeric markup')
                    for token in re.findall(r'[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?', numeric):
                        finite(float(token))
            if 'clip-path' in element.attrib:
                ids = {e.get('id') for e in root.iter('clipPath')}
                if element.get('clip-path') not in {f'url(#{clip_id})' for clip_id in ids}:
                    raise ValueError('invalid native branch clip reference')
            if element.tag == 'rect':
                for name in ('x', 'y', 'width', 'height'):
                    try:
                        finite(float(element.get(name)))
                    except (TypeError, ValueError) as error:
                        raise ValueError('invalid native branch flow coordinate') from error


def validate_water_area_event(symbol, shape_id=None):
    from .svg_reuse import symbol_attributes
    attributes = {'class', 'transform'} | ({'id'} if shape_id is not None else set())
    number = r'[+-]?[0-9]+\.[0-9]{2}'
    coordinates = re.fullmatch(rf'translate\(({number}) ({number})\)', symbol.get('transform', ''))
    if (symbol.tag != 'g' or set(symbol.attrib) != attributes
            or symbol.get('id') != shape_id or symbol.get('class') != 'event-symbol event-waterbody'
            or coordinates is None or symbol.text is not None or symbol.tail is not None
            or len(symbol) != 1):
        raise ValueError('invalid native water area event')
    expected = symbol_attributes('waterbody')
    use = symbol[0]
    if (use.tag != 'use' or use.attrib != expected or len(use)
            or use.text is not None or use.tail is not None):
        raise ValueError('invalid native water area event pictogram')
    return tuple(finite(float(coordinate)) for coordinate in coordinates.groups())


def validate_terminal_geometry(value, model):
    from .svg_contract import (_terminal_geometry_keys, AREA_RECEIVERS, _mouth_confluence_branch,
                               _unnamed_water_area)
    fragments = value['terminal_geometry']
    if type(fragments) is not dict or set(fragments) != _terminal_geometry_keys(model):
        raise ValueError('invalid native terminal geometry schema')
    required = set()
    if model.source_waterbody is not None: required.add('source-waterbody-shape')
    if model.source_donor is not None: required.add('source-donor-line')
    for i in range(len(model.source_branches) if len(model.source_branches) >= 2 else 0):
        required.update({f'source-branch-path-{i}', f'flow-source-branch-{i}'})
    receiver = model.mouth_receiver
    suppressed = receiver is not None and receiver.kind in AREA_RECEIVERS and any(
        p.object_type == receiver.object_type and p.osm_id == receiver.osm_id and
        p.downstream_node_id == model.mouth_node_id and p.downstream_km == 0 for p in model.passages)
    if receiver is not None and not suppressed:
        required.add('mouth-receiver-shape' if receiver.kind in AREA_RECEIVERS and receiver.connection_kind != 'continuation' else 'mouth-receiver-line')
    co = _mouth_confluence_branch(model)
    attrs = {'g': {'id', 'class', 'transform', 'clip-path'}, 'path': {'id', 'class', 'd'},
             'line': {'id', 'class', 'x1', 'y1', 'x2', 'y2'}, 'clipPath': {'id'},
             'rect': {'x', 'y', 'width', 'height'}, 'polygon': {'class', 'points'}}
    attrs = paint_attributes(attrs)
    for key, markup in fragments.items():
        if type(markup) is not str or (key in required and not markup) or '<!' in markup or '<?' in markup:
            raise ValueError('invalid native terminal markup')
        if not markup: continue
        try:
            root = ElementTree.fromstring(markup)
        except ElementTree.ParseError as error:
            raise ValueError('invalid native terminal XML') from error
        expected_id = key
        if key.startswith(('source-branch-path-', 'flow-source-branch-')):
            i = int(key.rsplit('-', 1)[1]); prefix = 'flow-source-branch-way-' if key.startswith('flow-') else 'source-branch-path-way-'
            expected_id = prefix + str(model.source_branches[i].way_id)
        elif key in {'mouth-co-inflow-path', 'flow-mouth-co-inflow'}:
            if co is None: raise ValueError('unexpected native co-inflow')
            expected_id = key + '-way-' + str(co.way_id)
        waterbody = {'source-waterbody-shape': model.source_waterbody,
                     'mouth-receiver-shape': receiver}.get(key)
        if waterbody is not None and _unnamed_water_area(waterbody.kind, waterbody.name):
            validate_water_area_event(root, expected_id)
            continue
        identity = root.find('g') if key.startswith('flow-') else root
        if identity is None or identity.get('id') != expected_id:
            raise ValueError('invalid native terminal identity')
        validate_paint_fragment(root)
        for element in root.iter():
            if element.tag not in attrs or not set(element.attrib) <= attrs[element.tag]:
                raise ValueError('invalid native terminal element/attribute')
            for name, text in element.attrib.items():
                if name in {'d', 'transform', 'points'}:
                    number = r'[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?'
                    if name == 'd' and not re.fullmatch(rf'(?:(?:[ML]\s+{number}\s+{number}|A(?:\s+{number}){{7}})\s*)+', text):
                        raise ValueError('invalid native terminal path')
                    if name == 'transform' and not re.fullmatch(rf'translate\({number} {number}\)(?: rotate\({number}\))?', text):
                        raise ValueError('invalid native terminal transform')
                    if name == 'points' and not re.fullmatch(rf'(?:{number},{number}\s*){{6}}', text):
                        raise ValueError('invalid native terminal polygon')
                    for token in re.findall(number, text): finite(float(token))
                elif name in {'x', 'y', 'x1', 'y1', 'x2', 'y2', 'width', 'height'}:
                    try: finite(float(text))
                    except ValueError as error: raise ValueError('invalid native terminal coordinate') from error
            if 'clip-path' in element.attrib and element.get('clip-path') not in {f"url(#{c.get('id')})" for c in root.iter('clipPath')}:
                raise ValueError('invalid native terminal clip reference')


def validate_event_containers(value, model):
    from .svg_contract import _event_identity
    entries, visible = value['event_containers'], value['visible_events']
    if type(entries) is not list or len(entries) != len(visible):
        raise ValueError('invalid native event container list')
    for entry, index in zip(entries, visible):
        if (type(entry) is not list or len(entry) != 2 or type(entry[0]) is not int or entry[0] != index
                or type(entry[1]) is not list or len(entry[1]) != 2
                or any(type(part) is not str for part in entry[1])):
            raise ValueError('invalid native event container identity/parts')
        opening, closing = entry[1]
        if (closing != '</g>' or '<!' in opening or '<?' in opening
                or opening.count('<') != 1 or not opening.endswith('>')):
            raise ValueError('invalid native event container boundaries')
        try: root = ElementTree.fromstring(opening + closing)
        except ElementTree.ParseError as error: raise ValueError('invalid native event container XML') from error
        event = model.events[index]; object_type, osm_id = _event_identity(event)
        attrs = {'id': f'event-{object_type}-{osm_id}',
                 'class': f'event event-object event-object-{event.kind}',
                 f'data-osm-{object_type}-id': str(osm_id)}
        if root.tag != 'g' or root.attrib != attrs or len(root) or root.text is not None or root.tail is not None:
            raise ValueError('invalid native event container element/attributes')


def validate_event_annotations(value, model, request):
    from .svg_contract import _event_identity
    entries, visible = value['event_annotations'], value['visible_events']
    if type(entries) is not list or len(entries) != len(visible):
        raise ValueError('invalid native event annotation list')
    sides = {key(k): v for k, v in value['event_label_sides']}
    shared = {key(k) for k in value['shared_event_km']}
    lines = {key(k): v for k, v in value['event_label_lines']}
    number = r'[+-]?(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?'
    def coordinate(text):
        if type(text) is not str or not re.fullmatch(number, text):
            raise ValueError('invalid native event annotation coordinate')
        finite(float(text))
    for entry, index in zip(entries, visible):
        if (type(entry) is not list or len(entry) != 2 or type(entry[0]) is not int or entry[0] != index
                or type(entry[1]) is not list or not 1 <= len(entry[1]) <= 3
                or any(type(part) is not str for part in entry[1])):
            raise ValueError('invalid native event annotation identity/parts')
        event = model.events[index]; identity = _event_identity(event)
        slug = f'{identity[0]}-{identity[1]}'
        roots = []
        for part in entry[1]:
            if '<!' in part or '<?' in part:
                raise ValueError('invalid native event annotation declaration')
            try: roots.append(ElementTree.fromstring(part))
            except ElementTree.ParseError as error: raise ValueError('invalid native event annotation XML') from error
        paths = [root for root in roots if root.tag == 'path']
        texts = [root for root in roots if root.tag == 'text']
        if (len(paths) not in (1, 2) or len(texts) > 1 or roots != paths + texts
                or any(root.tail is not None for root in roots)):
            raise ValueError('invalid native event annotation element/order')
        for j, path in enumerate(paths):
            hitbox = j == len(paths) - 1
            prefix = 'event-hitbox' if hitbox else 'event-label-leader'
            attrs = {'id', 'class', 'd'} | ({'aria-hidden'} if hitbox else set())
            if (set(path.attrib) != attrs or path.get('id') != f'{prefix}-{slug}'
                    or path.get('class') != ('interaction-hitbox event-hitbox' if hitbox else 'label-leader event-label-leader')
                    or (hitbox and path.get('aria-hidden') != 'true') or len(path) or path.text is not None
                    or (not hitbox and (event.kind == 'mouth' or (identity in shared and not event.label)))):
                raise ValueError('invalid native event annotation path')
            if not re.fullmatch(rf'M {number} {number} L {number} {number}', path.get('d')):
                raise ValueError('invalid native event annotation path geometry')
            for token in re.findall(number, path.get('d')): finite(float(token))
        planned = lines.get(identity, [])
        has_planned_lines = len(planned) > 1
        expected_label = bool(has_planned_lines or identity not in shared or event.label or request['debug'])
        if bool(texts) != expected_label:
            raise ValueError('invalid native event annotation label presence')
        if not texts: continue
        root = texts[0]; spans = [child for child in root if child.tag == 'tspan']
        wrapped = bool(spans)
        if (root.tag != 'text' or set(root.attrib) != {'id', 'class', 'x', 'y', 'text-anchor'}
                or root.get('id') != f'event-label-{slug}'
                or root.get('class') != f'event-label event-label-{event.kind}' + (' label-wrapped' if wrapped else '')
                or root.get('text-anchor') != ('end' if sides[identity] < 0 else 'start')):
            raise ValueError('invalid native event annotation text attributes')
        coordinate(root.get('x')); coordinate(root.get('y'))
        children = list(spans)
        if request['debug']:
            if not len(root): raise ValueError('missing native event debug link')
            link = root[-1]; children.append(link)
            if (link.tag != 'a' or link.attrib != {'class': 'debug-trigger', 'href': f'#debug-card-event-{slug}'}
                    or link.text is not None or link.tail is not None or len(link) != 1):
                raise ValueError('invalid native event debug link')
            glyph = link[0]
            if (glyph.tag != 'tspan' or glyph.attrib != {'class': 'debug-trigger-text'}
                    or glyph.text != 'ⓘ' or glyph.tail is not None or len(glyph)):
                raise ValueError('invalid native event debug glyph')
        if list(root) != children:
            raise ValueError('invalid native event annotation text children')
        dys = ([str(-(len(planned)-1)*20)] + ['20']*(len(planned)-1)) if has_planned_lines else ['-0.35em', '1.1em']
        if (spans and len(spans) != len(dys)) or (has_planned_lines and not spans):
            raise ValueError('invalid native event annotation wrapping')
        for span, dy in zip(spans, dys):
            if set(span.attrib) != {'x', 'dy'} or span.get('dy') != dy or len(span):
                raise ValueError('invalid native event annotation span')
            coordinate(span.get('x'))
        km = f'{event.km:.1f} km'
        if has_planned_lines: expected_text = ''.join(planned)
        elif identity in shared: expected_text = event.label or ''
        elif event.label:
            expected_text = f'{event.label} — {km}' if sides[identity] < 0 else f'{km} — {event.label}'
        else: expected_text = km
        expected_text += ' ⓘ' if request['debug'] else ''
        expected_text = expected_text.replace('\r\n', '\n').replace('\r', '\n')
        if ''.join(root.itertext()) != expected_text:
            raise ValueError('invalid native event annotation visible text')


def validate_passage_containers(value, model):
    from .svg_contract import PASSAGE_TITLES
    entries, placements = value['passage_containers'], value['passage_placements']
    if type(entries) is not list or len(entries) != len(placements):
        raise ValueError('invalid native passage container list')
    for entry, p in zip(entries, placements):
        index = p['passage_index']
        if (type(entry) is not list or len(entry) != 2 or type(entry[0]) is not int
                or entry[0] != index or type(entry[1]) is not list or len(entry[1]) != 3
                or any(type(part) is not str for part in entry[1])):
            raise ValueError('invalid native passage container identity/parts')
        opening, title, closing = entry[1]
        markup = opening + title + closing
        if '<!' in markup or '<?' in markup or closing != '</g>':
            raise ValueError('invalid native passage container declaration/closing')
        try: root = ElementTree.fromstring(markup)
        except ElementTree.ParseError as error: raise ValueError('invalid native passage container XML') from error
        passage = model.passages[index]
        kind = passage.kind
        name = PASSAGE_TITLES.get(kind or 'unknown', kind or 'Gewässer')
        if passage.label: name += ': ' + passage.label
        normalized = name.replace('\r\n', '\n').replace('\r', '\n')
        side = next((v for k, v in value['flexible_label_sides'] if k == ['passage', p['key']]), None)
        attrs = {'id': f'passage-{passage.object_type}-{passage.osm_id}',
                 'class': f'passage passage-{kind} passage-depth-{p["depth"]} render-side-{"right" if side == 1 else "left"}',
                 f'data-osm-{passage.object_type}-id': str(passage.osm_id),
                 'role': 'group', 'aria-label': normalized.replace('\n', ' ').replace('\t', ' '), 'tabindex': '0'}
        if (side not in (-1, 1) or root.tag != 'g' or root.attrib != attrs or root.text is not None
                or root.tail is not None or len(root) != 1):
            raise ValueError('invalid native passage container element/attributes')
        child = root[0]
        if (child.tag != 'title' or child.attrib or len(child) or child.tail is not None
                or (child.text or '') != normalized):
            raise ValueError('invalid native passage accessible title')
        # Keep each fragment in its own slot; prevent injected sibling elements.
        if opening.count('<') != 1 or not opening.endswith('>'):
            raise ValueError('invalid native passage opening fragment')
        try: standalone_title = ElementTree.fromstring(title)
        except ElementTree.ParseError as error: raise ValueError('invalid native passage title fragment') from error
        if standalone_title.tag != 'title':
            raise ValueError('invalid native passage title fragment')


def validate_passage_labels(value, model, request):
    from .svg_contract import PASSAGE_TITLES, _unnamed_water_area
    entries, placements = value['passage_labels'], value['passage_placements']
    if type(entries) is not list or len(entries) != len(placements):
        raise ValueError('invalid native passage label list')
    for entry, p in zip(entries, placements):
        index = p['passage_index']
        if (type(entry) is not list or len(entry) != 2 or type(entry[0]) is not int
                or entry[0] != index or type(entry[1]) is not str):
            raise ValueError('invalid native passage label identity/markup')
        markup = entry[1]
        passage = model.passages[index]
        unnamed = _unnamed_water_area(passage.kind, passage.label)
        if unnamed and not request['debug']:
            if markup:
                raise ValueError('unexpected unnamed passage label')
            continue
        if '<!' in markup or '<?' in markup:
            raise ValueError('invalid native passage label declaration')
        try: root = ElementTree.fromstring(markup)
        except ElementTree.ParseError as error: raise ValueError('invalid native passage label XML') from error
        slug = f'{passage.object_type}-{passage.osm_id}'
        side = next((v for k, v in value['flexible_label_sides'] if k == ['passage', p['key']]), None)
        if (root.tag != 'text' or set(root.attrib) != {'id', 'class', 'x', 'y', 'text-anchor'}
                or root.get('id') != f'passage-label-{slug}'
                or root.get('class') != f'passage-label passage-label-{passage.kind}'
                or side not in (-1, 1) or root.get('text-anchor') != ('start' if side > 0 else 'end')):
            raise ValueError('invalid native passage label element/attribute')
        for name in ('x', 'y'):
            text = root.get(name)
            if not re.fullmatch(r'[+-]?[0-9]+\.[0-9]{2}', text):
                raise ValueError('invalid native passage label coordinate')
            finite(float(text))
        label = '' if unnamed else (passage.label or PASSAGE_TITLES.get(passage.kind, passage.kind))
        # XML normalizes literal carriage returns when parsing; output bytes do not.
        label = label.replace('\r\n', '\n').replace('\r', '\n')
        expected_text = label + (' ' if request['debug'] else '')
        if (root.text or '') != expected_text or len(root) != int(request['debug']):
            raise ValueError('invalid native passage label text/debug state')
        if request['debug']:
            link = root[0]
            if (link.tag != 'a' or link.attrib != {'class': 'debug-trigger', 'href': f'#debug-card-passage-{slug}'}
                    or link.text is not None or link.tail is not None or len(link) != 1):
                raise ValueError('invalid native passage label debug link')
            span = link[0]
            if (span.tag != 'tspan' or span.attrib != {'class': 'debug-trigger-text'}
                    or span.text != 'ⓘ' or span.tail is not None or len(span)):
                raise ValueError('invalid native passage label debug glyph')


def validate_passage_interactions(value, model):
    from .svg_contract import _unnamed_water_area
    entries, placements = value['passage_interactions'], value['passage_placements']
    if type(entries) is not list or len(entries) != len(placements):
        raise ValueError('invalid native passage interaction list')
    number = r'[+-]?[0-9]+\.[0-9]{2}'
    for entry, placement in zip(entries, placements):
        index = placement['passage_index']
        if (type(entry) is not list or len(entry) != 2 or type(entry[0]) is not int
                or entry[0] != index or type(entry[1]) is not list or len(entry[1]) != 2
                or any(type(s) is not str for s in entry[1])):
            raise ValueError('invalid native passage interaction identity/markup')
        passage = model.passages[index]
        slug = f'{passage.object_type}-{passage.osm_id}'
        if _unnamed_water_area(passage.kind, passage.label):
            if entry[1] != ['', '']:
                raise ValueError('unexpected unnamed passage pointer')
            continue
        for j, markup in enumerate(entry[1]):
            if j == 0 and markup == '': continue
            if '<!' in markup or '<?' in markup:
                raise ValueError('invalid native passage interaction declaration')
            try: path = ElementTree.fromstring(markup)
            except ElementTree.ParseError as error: raise ValueError('invalid native passage interaction XML') from error
            attrs = {'id', 'class', 'd'} | ({'aria-hidden'} if j else set())
            prefix, css = ('passage-hitbox', 'interaction-hitbox passage-hitbox') if j else ('passage-label-leader', 'label-leader passage-label-leader')
            if (path.tag != 'path' or len(path) or path.text is not None or set(path.attrib) != attrs
                    or path.get('id') != f'{prefix}-{slug}' or path.get('class') != css
                    or (j and path.get('aria-hidden') != 'true')):
                raise ValueError('invalid native passage interaction element/attribute')
            text = path.get('d')
            if not re.fullmatch(rf'M {number} {number} L {number} {number}', text):
                raise ValueError('invalid native passage interaction path')
            for token in re.findall(number, text): finite(float(token))


def validate_passage_shapes(value, model):
    from .svg_contract import _unnamed_water_area
    shapes, placements = value['passage_shapes'], value['passage_placements']
    if type(shapes) is not list or len(shapes) != len(placements):
        raise ValueError('invalid native passage shape list')
    for entry, placement in zip(shapes, placements):
        index = placement['passage_index']
        if (type(entry) is not list or len(entry) != 2 or type(entry[0]) is not int
                or entry[0] != index or type(entry[1]) is not str):
            raise ValueError('invalid native passage shape identity')
        markup = entry[1]
        if '<!' in markup or '<?' in markup:
            raise ValueError('invalid native passage shape declaration')
        try: shape = ElementTree.fromstring(markup)
        except ElementTree.ParseError as error: raise ValueError('invalid native passage shape XML') from error
        passage = model.passages[index]
        if _unnamed_water_area(passage.kind, passage.label):
            if (shape.tag != 'g' or shape.attrib != {'class': 'passage-event'}
                    or shape.text is not None or len(shape) != 1):
                raise ValueError('invalid native passage event')
            x, y = validate_water_area_event(shape[0])
            midpoint = (placement['top_y'] + placement['bottom_y']) / 2
            if x != value['x'] or abs(y - midpoint) > 0.00501:
                raise ValueError('native passage event is not centered on the main stem')
            continue
        if (shape.tag != 'rect' or len(shape) or shape.text is not None
                or set(shape.attrib) != {'class', 'x', 'y', 'width', 'height', 'rx'}
                or shape.get('class') != f'passage-shape passage-shape-{model.passages[index].kind}'):
            raise ValueError('invalid native passage shape element/attribute')
        for name in ('x', 'y', 'width', 'height', 'rx'):
            text = shape.get(name)
            if not re.fullmatch(r'[+-]?[0-9]+\.[0-9]{2}', text):
                raise ValueError('invalid native passage shape coordinate')
            number = finite(float(text))
            if (name in {'width', 'height'} and number <= 0) or (name == 'rx' and not 0 <= number <= 18):
                raise ValueError('invalid native passage shape size')


def validate_side_tributary_geometry(value, model, layout, request):
    from types import SimpleNamespace
    expected = [(i, j) for i in value['visible_branches'] if model.branches[i].kind == 'side_stream'
                and (not layout.diagonal or model.branches[i].rejoin_km is not None)
                for j, child in enumerate(model.branches[i].side_tributaries)
                if (request['show_fish_passes'] if child.waterway_type == 'fish_pass' else
                    child.kind != 'tributary' or bool(child.label) or request['show_unnamed_tributaries'])]
    entries = value['side_tributary_geometry']
    if type(entries) is not list or len(entries) != len(expected):
        raise ValueError('invalid native side tributary list')
    for entry, (i, j) in zip(entries, expected):
        if (type(entry) is not list or len(entry) != 3 or type(entry[0]) is not int
                or type(entry[1]) is not int or entry[:2] != [i, j]):
            raise ValueError('invalid native side tributary indices')
        child = model.branches[i].side_tributaries[j]
        proxy = SimpleNamespace(way_id=child.way_id, kind='tributary', rejoin_km=None,
                                waterway_type='river', underground=False, underground_sections=[])
        validate_branch_geometry({'visible_branches': [0], 'branch_geometry': [[str(child.way_id), entry[2]]]},
                                 SimpleNamespace(branches=[proxy]), layout)
        root = ElementTree.fromstring('<g>' + '\n'.join(entry[2]) + '</g>')
        expected_class = f'branch branch-{child.kind if layout.diagonal else "tributary"} branch-side-tributary'
        if root.find('path').get('class') != expected_class:
            raise ValueError('invalid native side tributary class')
        allowed = {f'branch-path-way-{child.way_id}', f'flow-branch-way-{child.way_id}', f'flow-branch-way-{child.way_id}-clip'}
        ids = [e.get('id') for e in root.iter() if e.get('id') is not None]
        if len(ids) != len(set(ids)) or not set(ids) <= allowed:
            raise ValueError('invalid native side tributary flow identity')


def validate_side_route_geometry(value, model, request):
    expected = [i for i in value['visible_branches'] if model.branches[i].kind == 'side_stream'
                and (not request['layout']['diagonal'] or model.branches[i].rejoin_km is not None)]
    entries = value['side_route_geometry']
    if type(entries) is not list or len(entries) != len(expected):
        raise ValueError('invalid native side route list')
    attrs = {'g': {'id', 'class', 'transform', 'clip-path'}, 'clipPath': {'id'},
             'rect': {'x', 'y', 'width', 'height'}, 'polygon': {'class', 'points'},
             'path': {'id', 'class', 'd', 'data-osm-way-id', 'data-osm-way-ids'}}
    attrs = paint_attributes(attrs)
    number = r'[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?'
    for entry, i in zip(entries, expected):
        if type(entry) is not list or len(entry) != 3 or type(entry[0]) is not int or entry[0] != i:
            raise ValueError('invalid native side route parent')
        branch = model.branches[i]
        count = 0
        if branch.side_paths and branch.connections:
            ports = {c['role']: c['km'] for c in branch.connections
                     if c['node_id'] in (branch.path_node_ids[0], branch.path_node_ids[-1])}
            if 'outlet' in ports and 'inlet' in ports and branch.path_length_km:
                count = len(branch.side_paths)
        lines, offsets = entry[1:]
        if type(lines) is not list or any(type(line) is not str for line in lines):
            raise ValueError('invalid native side route markup')
        if type(offsets) is not list or len(offsets) != count:
            raise ValueError('invalid native side route offsets')
        for j, pair in enumerate(offsets):
            if type(pair) is not list or len(pair) != 2 or type(pair[0]) is not int or pair[0] != j:
                raise ValueError('invalid native side route offset identity')
            finite(pair[1])
        markup = '\n'.join(lines)
        if '<!' in markup or '<?' in markup:
            raise ValueError('invalid native side route declaration')
        try: root = ElementTree.fromstring('<g>' + markup + '</g>')
        except ElementTree.ParseError as error: raise ValueError('invalid native side route XML') from error
        paths = root.findall('path')
        if [e.get('id') for e in paths] != [f'side-route-{branch.way_id}-{j}' for j in range(count)]:
            raise ValueError('invalid native side route path identities')
        for j, path in enumerate(paths):
            ids = branch.side_paths[j]['way_ids']
            if (path.get('data-osm-way-id') != str(ids[0])
                    or path.get('data-osm-way-ids') != ','.join(map(str, ids))
                    or path.get('class') != 'branch branch-side-stream side-route'):
                raise ValueError('invalid native side route OSM identity')
        ids = [e.get('id') for e in root.iter() if e.get('id') is not None]
        if len(ids) != len(set(ids)):
            raise ValueError('duplicate native side route identity')
        clips = {e.get('id') for e in root.iter('clipPath')}
        validate_paint_fragment(root)
        for element in root.iter():
            if element.tag not in attrs or not set(element.attrib) <= attrs[element.tag]:
                raise ValueError('invalid native side route element/attribute')
            identity = element.get('id')
            if identity and element.tag != 'path' and not any(
                    re.fullmatch(re.escape(f'flow-side-route-{branch.way_id}-{j}') + r'(?:-outlet|-inlet)?(?:-clip)?', identity)
                    for j in range(count)):
                raise ValueError('invalid native side route flow identity')
            for name, text in element.attrib.items():
                if name in {'d', 'points', 'transform'}:
                    grammar = {'d': rf'(?:[ML]\s+{number}\s+{number}\s*)+',
                               'points': rf'(?:{number},{number}\s*){{6}}',
                               'transform': rf'translate\({number} {number}\)(?: rotate\({number}\))?'}[name]
                    if not re.fullmatch(grammar, text): raise ValueError('invalid native side route grammar')
                    for token in re.findall(number, text): finite(float(token))
                elif name == 'clip-path' and text not in {f'url(#{c})' for c in clips}:
                    raise ValueError('invalid native side route clip')
                elif name in {'x', 'y', 'width', 'height'}:
                    coordinate = finite(float(text))
                    if name in {'width', 'height'} and coordinate < 0: raise ValueError('negative side route size')


def validate_side_event_symbols(value, model, request):
    from types import SimpleNamespace
    expected = [(i, j) for i in value['visible_branches']
                if model.branches[i].kind == 'side_stream'
                and (not request['layout']['diagonal'] or model.branches[i].rejoin_km is not None)
                for j, event in enumerate(model.branches[i].side_events)
                if event.kind != 'fish_pass' or request['show_fish_passes']]
    symbols = value['side_event_symbols']
    if type(symbols) is not list or len(symbols) != len(expected):
        raise ValueError('invalid native side event symbol list')
    for entry, (i, j) in zip(symbols, expected):
        if (type(entry) is not list or len(entry) != 3
                or type(entry[0]) is not int or type(entry[1]) is not int
                or entry[:2] != [i, j]):
            raise ValueError('invalid native side event symbol indices')
        validate_event_symbols({'visible_events': [0], 'event_symbols': [[0, entry[2]]]},
                               SimpleNamespace(events=[model.branches[i].side_events[j]]))


def validate_event_symbols(value, model):
    from .svg_contract import _event_slug, _source_area_replaces_marker
    symbols = value['event_symbols']
    if type(symbols) is not list or len(symbols) != len(value['visible_events']):
        raise ValueError('invalid native event symbol list')
    attrs = {'g': {'id', 'class', 'transform'}, 'title': set(),
             'circle': {'id', 'class', 'cx', 'cy', 'r'},
             'path': {'class', 'd'}, 'ellipse': {'class', 'cx', 'cy', 'rx', 'ry'}}
    attrs = paint_attributes(attrs, symbols=True)
    for pair, index in zip(symbols, value['visible_events']):
        if type(pair) is not list or len(pair) != 2 or type(pair[0]) is not int or pair[0] != index or type(pair[1]) is not str:
            raise ValueError('invalid native event symbol identity/markup')
        markup = pair[1]
        event = model.events[index]
        if not markup:
            if _source_area_replaces_marker(model, event):
                continue
            raise ValueError('missing native event symbol')
        if '<!' in markup or '<?' in markup:
            raise ValueError('invalid declaration in native event symbol')
        try:
            root = ElementTree.fromstring('<g>' + markup + '</g>')
        except ElementTree.ParseError as error:
            raise ValueError('invalid native event symbol XML') from error
        objects = [e for e in root.iter() if e.get('id') is not None]
        if len(objects) != 1 or objects[0].get('id') != 'event-symbol-' + _event_slug(event):
            raise ValueError('invalid native event symbol ID')
        from .svg_reuse import symbol_attributes
        uses = list(root.iter('use'))
        if len(uses) != 1 or uses[0].attrib != symbol_attributes(event.kind):
            raise ValueError('invalid native event glyph reference')
        number = r'[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?'
        validate_paint_fragment(root)
        for element in root.iter():
            if element.tag not in attrs or not set(element.attrib) <= attrs[element.tag]:
                raise ValueError('invalid native event symbol element/attribute')
            for name, text in element.attrib.items():
                if name == 'transform':
                    if not re.fullmatch(rf'translate\({number} {number}\)(?: rotate\({number}\))?', text):
                        raise ValueError('invalid native event symbol transform')
                    for token in re.findall(number, text): finite(float(token))
                elif name == 'd':
                    # Pictograms use fixed M/L/Q/T/H/V/Z paths.
                    if not re.fullmatch(rf'(?:(?:[MLT](?:\s+{number}){{2}}|Q(?:\s+{number}){{4}}|[HV]\s+{number}|Z)\s*)+', text):
                        raise ValueError('invalid native event symbol path')
                    for token in re.findall(number, text): finite(float(token))
                elif name in {'cx', 'cy', 'r', 'rx', 'ry'}:
                    try:
                        coordinate = finite(float(text))
                        if name in {'r', 'rx', 'ry'} and coordinate < 0:
                            raise ValueError('negative symbol radius')
                    except ValueError as error: raise ValueError('invalid native event symbol coordinate') from error


def validate_legend_layer(value, model, request):
    lines = value['legend_layer']
    if not request['legend']:
        if lines != [] or type(lines) is not list:
            raise ValueError('unexpected native legend')
        return
    if type(lines) is not list or not lines or any(type(s) is not str for s in lines):
        raise ValueError('invalid native legend list')
    markup = "\n".join(lines)
    if '<!' in markup or '<?' in markup:
        raise ValueError('invalid declaration in native legend')
    try:
        root = ElementTree.fromstring(markup)
    except ElementTree.ParseError as error:
        raise ValueError('invalid native legend XML') from error
    if root.tag != 'g' or root.get('id') != 'legend' or root.get('class') != 'legend':
        raise ValueError('invalid native legend identity')
    rows = 1 + sum(len(value[k]) for k in ['branch_kinds', 'passage_kinds', 'legend_kinds']) + sum(
        getattr(model, k) is not None for k in ['mouth_receiver', 'source_waterbody', 'source_donor'])
    texts = root.findall('text')
    if len(texts) != rows + 1 or texts[0].get('class') != 'legend-title' or texts[0].text != 'Legende' or any(t.get('class') != 'legend-text' for t in texts[1:]):
        raise ValueError('invalid native legend rows')
    attrs = {'g': {'id', 'class', 'transform', 'clip-path'}, 'text': {'class', 'x', 'y'},
             'title': set(), 'circle': {'id', 'class', 'cx', 'cy', 'r'},
             'path': {'id', 'class', 'd'}, 'line': {'class', 'x1', 'y1', 'x2', 'y2'},
             'rect': {'class', 'x', 'y', 'width', 'height', 'rx'},
             'ellipse': {'class', 'cx', 'cy', 'rx', 'ry'}, 'clipPath': {'id'},
             'polygon': {'class', 'points'}}
    attrs = paint_attributes(attrs, symbols=True)
    ids = [e.get('id') for e in root.iter() if e.get('id') is not None]
    if len(ids) != len(set(ids)) or any(i != 'legend' and not i.startswith('legend-') for i in ids):
        raise ValueError('invalid native legend object IDs')
    number = r'[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?'
    validate_paint_fragment(root)
    for element in root.iter():
        if element.tag not in attrs or not set(element.attrib) <= attrs[element.tag]:
            raise ValueError('invalid native legend element/attribute')
        for name, text in element.attrib.items():
            if name == 'd':
                if not re.fullmatch(rf'(?:(?:[MLT](?:\s+{number}){{2}}|Q(?:\s+{number}){{4}}|A(?:\s+{number}){{7}}|[HV]\s+{number}|Z)\s*)+', text):
                    raise ValueError('invalid native legend path')
                for token in re.findall(number, text): finite(float(token))
            elif name == 'transform':
                if not re.fullmatch(rf'translate\({number} {number}\)(?: rotate\({number}\))?', text):
                    raise ValueError('invalid native legend transform')
                for token in re.findall(number, text): finite(float(token))
            elif name == 'points':
                if not re.fullmatch(rf'(?:{number},{number}\s*){{6}}', text):
                    raise ValueError('invalid native legend polygon')
                for token in re.findall(number, text): finite(float(token))
            elif name in {'x', 'y', 'x1', 'y1', 'x2', 'y2', 'cx', 'cy', 'width', 'height', 'r', 'rx', 'ry'}:
                try:
                    coordinate = finite(float(text))
                    if name in {'width', 'height', 'r', 'rx', 'ry'} and coordinate < 0:
                        raise ValueError('negative legend size')
                except ValueError as error: raise ValueError('invalid native legend coordinate') from error
        if 'clip-path' in element.attrib and element.get('clip-path') not in {f"url(#{c.get('id')})" for c in root.iter('clipPath')}:
            raise ValueError('invalid native legend clip reference')


def build(model, layout, options, command):
    request = packet(model, layout, options)
    return _run(command, '--river-render-plan', request, 300,
                decoder=lambda value: decode(value, model, layout, options, command, request))


def decode(result, model, layout, options, command, request):
    """Validate and decode standalone and document-associated native plans alike."""
    from .svg_contract import SvgRenderPlan
    validate(result, model, layout, request)
    projected = dict(result['y_values'])
    def y(km):
        finite(km)
        if km not in projected:
            # Public plans also allow arbitrary interpolation/extrapolation.
            # These uncommon queries are still calculated by Rust, never by a
            # duplicated Python geometry implementation.
            source = request if 'model' in request else packet(model, layout, options)
            extra_request = {**source, 'y_queries': [float(km)]}
            extra = _run(command, '--river-render-plan', extra_request, 300,
                         decoder=lambda value: validate(value, model, layout, extra_request))
            projected[km] = extra['y_values'][0][1]
        return projected[km]
    placements = []
    for raw in result['passage_placements']:
        p = dict(raw)
        p['passage'] = model.passages[p.pop('passage_index')]
        p['key'] = key(p['key'])
        p['blocked_sides'] = set(p['blocked_sides'])
        placements.append(p)
    mapping = lambda field: {(identifier if field == 'branch_signs' else key)(k): v for k, v in result[field]}
    from .metro_layout import MetroLabel
    metro_labels = {}
    for raw in result['metro_labels']:
        label = {**raw, 'key': key(raw['key']), 'box': tuple(raw['box'])}
        metro_labels[label['key']] = MetroLabel(**label)
    return SvgRenderPlan(layout=layout, y=y, debug=options["debug"],
        **{field: result[field] for field in ('width', 'top', 'x', 'bottom', 'plot', 'height', 'proportional_reference_plot', 'max_km')},
        visible_branches=tuple(model.branches[i] for i in result['visible_branches']),
        visible_events=tuple(model.events[i] for i in result['visible_events']),
        **{field: tuple(result[field]) for field in ('legend_kinds', 'branch_kinds', 'passage_kinds')},
        branch_signs=mapping('branch_signs'), passage_placements=tuple(placements),
        flexible_label_sides=mapping('flexible_label_sides'), event_label_sides=mapping('event_label_sides'),
        label_positions=mapping('label_positions'), shared_event_km=frozenset(key(k) for k in result['shared_event_km']),
        metro_labels=metro_labels, event_label_offsets=mapping('event_label_offsets'),
        event_label_lines=mapping('event_label_lines'), label_x_positions=mapping('label_x_positions'), main_stem_layer=tuple(result['main_stem_layer']),
        legend_layer=tuple(result['legend_layer']),
        event_symbols={id(model.events[i]): markup for i, markup in result['event_symbols']},
        event_annotations=tuple(tuple(parts) for _, parts in result['event_annotations']),
        event_containers=tuple(tuple(parts) for _, parts in result['event_containers']),
        side_event_symbols={(id(model.branches[i]), j): markup for i, j, markup in result['side_event_symbols']},
        side_route_geometry={id(model.branches[i]): (tuple(lines), dict(offsets)) for i, lines, offsets in result['side_route_geometry']},
        side_tributary_geometry={(id(model.branches[i]), j): tuple(lines) for i, j, lines in result['side_tributary_geometry']},
        passage_shapes=tuple(markup for _, markup in result['passage_shapes']),
        passage_interactions=tuple(tuple(lines) for _, lines in result['passage_interactions']),
        passage_labels=tuple(markup for _, markup in result['passage_labels']),
        passage_containers=tuple(tuple(parts) for _, parts in result['passage_containers']),
        terminal_geometry=dict(result['terminal_geometry']),
        branch_geometry=None if result['branch_geometry'] is None else {id(model.branches[i]): tuple(pair[1]) for i, pair in zip(result['visible_branches'], result['branch_geometry'])})


def equivalent(actual, expected, model):
    from .svg_renderer import _render_main_stem_layer_python, _render_branch_geometry_python, _render_metro_branch_geometry_python
    if actual.main_stem_layer != tuple(_render_main_stem_layer_python(model, expected)):
        raise ValueError("Rust/Python main-stem SVG mismatch")
    if actual.branch_geometry is not None:
        for branch in expected.visible_branches:
            if actual.branch_geometry[id(branch)] != tuple((_render_metro_branch_geometry_python if expected.layout.diagonal else _render_branch_geometry_python)(branch, expected)):
                raise ValueError("Rust/Python branch SVG mismatch")
    from .svg_renderer import _terminal_geometry_python
    if actual.terminal_geometry != _terminal_geometry_python(model, expected):
        raise ValueError("Rust/Python terminal SVG mismatch")
    from .svg_renderer import _render_planned_event_symbol
    for event in expected.visible_events:
        if actual.event_symbols[id(event)] != _render_planned_event_symbol(event, expected, model):
            raise ValueError("Rust/Python event symbol mismatch")
    from .svg_renderer import _side_route_geometry_python
    for branch in expected.visible_branches:
        if id(branch) in actual.side_route_geometry:
            lines, offsets = _side_route_geometry_python(branch, expected)
            native_lines, native_offsets = actual.side_route_geometry[id(branch)]
            if native_lines != tuple(lines) or native_offsets != offsets or any(type(native_offsets[i]) is not type(v) for i, v in offsets.items()):
                raise ValueError("Rust/Python side route geometry mismatch")
    from .svg_renderer import _side_tributary_geometry_python
    for branch in expected.visible_branches:
        for j, child in enumerate(branch.side_tributaries):
            cache_key = (id(branch), j)
            if cache_key in actual.side_tributary_geometry and actual.side_tributary_geometry[cache_key] != tuple(_side_tributary_geometry_python(branch, child, expected)):
                raise ValueError("Rust/Python side tributary geometry mismatch")
    from .svg_renderer import _passage_shape_python
    if actual.passage_shapes != tuple(_passage_shape_python(p, expected.x) for p in expected.passage_placements):
        raise ValueError("Rust/Python passage shape mismatch")
    from .svg_renderer import _passage_interactions_python
    if actual.passage_interactions != _passage_interactions_python(expected):
        raise ValueError("Rust/Python passage interaction mismatch")
    from .svg_renderer import _event_container_python
    if actual.event_containers != tuple(_event_container_python(e) for e in expected.visible_events):
        raise ValueError('Rust/Python event container mismatch')
    from .svg_renderer import _event_annotation_python
    if actual.event_annotations != tuple(_event_annotation_python(e, model, expected, expected.debug)
                                         for e in expected.visible_events):
        raise ValueError('Rust/Python event annotation mismatch')
    from .svg_renderer import _passage_containers_python
    if actual.passage_containers != _passage_containers_python(expected):
        raise ValueError('native passage container mismatch')
    from .svg_renderer import _passage_labels_python
    if actual.passage_labels != _passage_labels_python(expected, expected.debug):
        raise ValueError("Rust/Python passage label mismatch")
    from .svg_renderer import _side_event_symbol_python
    for branch in expected.visible_branches:
        for j, event in enumerate(branch.side_events):
            cache_key = (id(branch), j)
            if cache_key in actual.side_event_symbols and actual.side_event_symbols[cache_key] != _side_event_symbol_python(branch, event, expected):
                raise ValueError("Rust/Python side event symbol mismatch")
    from .svg_renderer import _render_legend_layer_python
    if actual.legend_layer and actual.legend_layer != tuple(_render_legend_layer_python(model, expected)):
        raise ValueError("Rust/Python legend SVG mismatch")
    for field in fields(expected):
        if field.name not in ('y', 'main_stem_layer', 'branch_geometry', 'terminal_geometry', 'event_symbols', 'legend_layer', 'side_event_symbols', 'side_route_geometry', 'side_tributary_geometry', 'passage_shapes', 'passage_interactions', 'passage_labels', 'passage_containers', 'event_annotations', 'event_containers') and getattr(actual, field.name) != getattr(expected, field.name):
            raise ValueError(f'Rust/Python river render-plan mismatch: {field.name}')
    for name in ('width', 'x', 'top', 'plot', 'bottom', 'height'):
        if type(getattr(actual, name)) is not type(getattr(expected, name)):
            raise ValueError(f'Rust/Python render-plan number spelling mismatch: {name}')
    for k, v in actual.event_label_offsets.items():
        if type(v) is not type(expected.event_label_offsets[k]):
            raise ValueError(f'Rust/Python event offset spelling mismatch: {k}')
    for km in queries(model):
        a, b = actual.y(km), expected.y(km)
        if a != b or (a == 0 and math.copysign(1, a) != math.copysign(1, b)):
            raise ValueError(f'Rust/Python river projection mismatch: {km}')
