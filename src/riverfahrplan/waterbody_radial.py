"""Radial SVGs from evidenced standing-water connection ports."""
import math
from decimal import Decimal, ROUND_CEILING
import re
from html import escape
from textwrap import wrap

from shapely.geometry import LineString, Point, shape
from shapely.ops import nearest_points


def _rank_shore_ports(polygon, ports):
    """Rank positions clockwise when they belong to the same exterior ring."""
    if not ports:
        return
    parts = (polygon,) if polygon.geom_type == "Polygon" else polygon.geoms
    rings = []
    for part in parts:
        if part.is_empty:
            continue
        points = list(part.exterior.coords)[:-1]
        start = min(range(len(points)), key=points.__getitem__)
        points = points[start:] + points[:start]
        x, y = points[0]
        points.append(points[0])
        area = sum((ax-x)*(by-y) - (bx-x)*(ay-y)
                   for (ax, ay), (bx, by) in zip(points, points[1:]))
        if area > 0:
            points.reverse()
        rings.append(LineString(points))

    stations = []
    for port in ports:
        port["shore_order"] = None
        if port["evidence"] == "boundary_overlap":
            continue
        point = Point(port["lon"], port["lat"])
        matches = [i for i, ring in enumerate(rings) if ring.distance(point) <= 1e-9]
        if len(matches) == 1:
            index = matches[0]
            stations.append((index, rings[index].project(point), port))
    if len({index for index, _, _ in stations}) != 1:
        return
    previous = None
    group = 0
    for rank, (_, position, port) in enumerate(sorted(stations, key=lambda item: item[1])):
        if position != previous:
            group = rank
        port["shore_order"] = group
        previous = position


def connection_ports(waterbody, geometry, rivers):
    """Extract boundary ports, using explicit directed main stems only.

    Rivers contains (connection, river model, GeoJSON) tuples. Terminal
    source/mouth-waterbody evidence handles a line starting/ending on the rim.
    """
    polygon = shape(geometry)
    center = polygon.centroid
    ports = []
    osm_objects = {(o['object_type'], o['osm_id']) for o in waterbody['metadata']['osm_objects']}

    def same_body(value):
        return value and (value.get('object_type'), value.get('osm_id')) in osm_objects

    def points(value):
        if value.is_empty:
            return []
        if value.geom_type == 'Point':
            return [(value, False)]
        if value.geom_type == 'LineString':
            return [(value.interpolate(.5, normalized=True), True)]
        return [p for part in getattr(value, 'geoms', []) for p in points(part)]

    for connection, model, geojson in rivers:
        for feature in geojson['features']:
            if feature['properties'].get('feature_type') != 'main_stem':
                continue
            line = shape(feature['geometry'])
            if line.geom_type != 'LineString' or line.is_empty:
                continue
            directed = (feature['properties'].get('coordinate_order') == 'source_to_mouth'
                        and not any(f.get('severity') == 'error' or f.get('code') in
                                    {'reversed_main_way', 'mixed_main_way_direction'}
                                    for f in model.get('metadata', {}).get('qa_findings', [])))
            candidates = points(line.intersection(polygon.boundary))
            if not candidates and (same_body(model.get('source_waterbody')) or same_body(model.get('mouth_receiver'))):
                terminal = Point(line.coords[0] if same_body(model.get('source_waterbody')) else line.coords[-1])
                candidates = [(nearest_points(polygon.boundary, terminal)[0], False)]
            for point, overlap in sorted(candidates, key=lambda item: line.project(item[0])):
                station = line.project(point)
                step = min(1e-6, line.length / 1000)
                before = polygon.contains(line.interpolate(max(0, station - step)))
                after = polygon.contains(line.interpolate(min(line.length, station + step)))
                direction, evidence = 'unknown', 'boundary_contact'
                if overlap:
                    evidence = 'boundary_overlap'
                elif directed and station > step and station < line.length - step and before != after:
                    direction = 'outflow' if before else 'inflow'
                    evidence = 'directed_boundary_crossing'
                elif directed and station <= step and same_body(model.get('source_waterbody')):
                    direction, evidence = 'outflow', 'source_waterbody'
                elif directed and station >= line.length - step and same_body(model.get('mouth_receiver')):
                    direction, evidence = 'inflow', 'mouth_receiver'
                port = {'river_id': connection['river_id'], 'name': connection['name'],
                        'direction': direction, 'evidence': evidence,
                        'lon': point.x, 'lat': point.y}
                if not any(p['river_id'] == port['river_id'] and p['direction'] == direction
                           and abs(p['lon'] - point.x) < 1e-8 and abs(p['lat'] - point.y) < 1e-8 for p in ports):
                    ports.append(port)
    _rank_shore_ports(polygon, ports)
    return {'name': waterbody['name'], 'river_id': waterbody['river_id'],
            'area_m2': waterbody.get('area_m2'), 'waterbody_kind': waterbody.get('waterbody_kind'), 'center': [center.x, center.y], 'ports': ports}


def _arranged_ports(ports, primary):
    def stable(port):
        return (-port["lat"], port["lon"], port["river_id"], port["direction"], port["name"])

    inlets = [p for p in ports if p["direction"] == "inflow"]
    through = [p for p in inlets if primary and p["river_id"] == primary["river_id"]]
    anchor = through[0] if len(through) == 1 else min(inlets or ports, key=stable, default=None)
    known = sorted((p for p in ports if p.get("shore_order") is not None),
                   key=lambda p: (p["shore_order"], stable(p)))
    unknown = sorted((p for p in ports if p.get("shore_order") is None and p is not anchor),
                     key=stable)
    for index, port in enumerate(known):
        if port is anchor:
            return known[index:] + known[:index] + unknown
    return ([anchor] if anchor else []) + known + unknown


def choose_primary_outflow(data):
    """Select only a sole outlet or the sole evidenced through-watercourse."""
    outlets = [p for p in data['ports'] if p['direction'] == 'outflow']
    if len(outlets) == 1:
        return outlets[0]['river_id'], 'single_outflow'
    inlets = {p['river_id'] for p in data['ports'] if p['direction'] == 'inflow'}
    through = [p for p in outlets if p['river_id'] in inlets]
    if len(through) == 1:
        return through[0]['river_id'], 'unique_through_watercourse'
    return None, 'ambiguous_outflows' if outlets else 'no_proven_outflow'


def render_radial_python(data, primary_outflow=None, *, allow_unresolved=False, embedded=True):
    """Render equal radial ports; unresolved diagrams never invent a primary."""
    ports = data['ports']
    outlets = [p for p in ports if p['direction'] == 'outflow']
    choices = [p for p in outlets if p['river_id'] == primary_outflow] if primary_outflow else outlets
    if len(choices) != 1 and not allow_unresolved:
        raise ValueError('Primären Abfluss eindeutig auswählen; mehrere oder keine belegten Abflüsse')
    primary = choices[0] if len(choices) == 1 else None
    arranged = _arranged_ports(ports, primary)
    shore_note = (' Die Uferreihenfolge ist für mindestens einen Anschluss ungeklärt.'
                  if any(p.get("shore_order") is None for p in ports) else '')
    body_lines = wrap(data['name'], width=22) or [data['river_id']]
    # Reserve room for the complete central name, including its widest glyphs.
    radius = max(158, len(ports) * 14, 26 * (len(body_lines) - 1) + 48,
                 max(map(len, body_lines)) * 13 + 16)
    reach = radius + 72
    cx, cy = reach + 290, reach + 190
    labels = []
    names = {'inflow':'Zufluss', 'outflow':'Abfluss', 'unknown':'Richtung ungeklärt'}

    def position(angle, distance):
        theta = math.radians(angle)
        return cx + math.sin(theta) * distance, cy - math.cos(theta) * distance

    for index, port in enumerate(arranged):
        lines = wrap(port['name'], width=26) or [port['river_id']]
        angle = index * 360 / len(arranged)
        end = position(angle, reach)
        lx, ly = end
        if abs(lx - cx) < 25:
            alignment = 'middle'
            ly += -17 - 22 * (len(lines) - 1) if ly < cy else 31
        else:
            alignment = 'start' if lx > cx else 'end'
            ly += 7 - 11 * (len(lines) - 1)
        labels.append({'port':port, 'angle':angle, 'end':end, 'x':lx, 'y':ly,
                       'alignment':alignment, 'lines':lines, 'height':22*(len(lines)-1)+24})
    # Keep side labels clear of the pipes and centered labels.
    # A font-size-wide envelope is conservative for system-font glyphs, including
    # CJK/emoji, and is shared exactly with the native renderer.
    middle_width = max((max(map(len, l['lines'])) * 19 for l in labels
                        if l['alignment'] == 'middle'), default=0)
    for alignment in ('start', 'end'):
        side = sorted((l for l in labels if l['alignment'] == alignment), key=lambda l: l['end'][1])
        previous = None
        for label in side:
            if previous:
                label['y'] = max(label['y'], previous['y'] + previous['height'] + 8)
            top = label['y'] - 19
            distance = max(top - cy, cy - (top + label['height']), 0)
            # Use the widest part of the pipe envelope at the label's height.
            pipe_edge = math.sqrt(max(0, reach * reach - distance * distance))
            offset = max(abs(label['end'][0] - cx), pipe_edge, middle_width // 2 + 16) + 12
            label['x'] = cx + offset if alignment == 'start' else cx - offset
            previous = label
    # Grow symmetrically and shift all geometry so viewBox still starts at x=0.
    extent = max([cx] + [abs(l['x'] - cx) + max(map(len, l['lines'])) * 19 /
        (2 if l['alignment'] == 'middle' else 1) + 16 for l in labels])
    shift = math.ceil(extent) - cx
    cx += shift
    for label in labels:
        label['x'] += shift
        label['end'] = (label['end'][0] + shift, label['end'][1])
    width = 2 * cx
    top = min(cy-radius, min((l['y']-24 for l in labels), default=cy-radius)) - 16
    if not embedded:
        # Keep standalone headings above even the tallest top label.
        heading_lines = wrap(data['name'], width=max(1, (width - 120) // 32)) or [data['river_id']]
        heading_bottom = 101 + 38 * (len(heading_lines) - 1)
        vertical_shift = max(0, math.ceil(heading_bottom + 48 - top))
        cy += vertical_shift
        for label in labels:
            label['y'] += vertical_shift
            label['end'] = (label['end'][0], label['end'][1] + vertical_shift)
        top = 0
    bottom = max(cy+radius, max((l['y']+l['height'] for l in labels), default=cy+radius)) + 16
    height = bottom - top
    area_m2 = data.get('area_m2')
    area = float((Decimal(str(area_m2)) / Decimal('1000000')).quantize(Decimal('0.01'), rounding=ROUND_CEILING)) if isinstance(area_m2, (int, float)) and math.isfinite(area_m2) and area_m2 > 0 else 0
    area_text = f"{area:.2f}".rstrip("0").rstrip(".").replace(".", ",") if area > 0 else None
    kind_text = {'reservoir':'Stausee','lake':'See','pond':'Teich','basin':'Becken'}.get(data.get('waterbody_kind'), 'Wasserfläche')
    css = ('text{font-family:system-ui,sans-serif;fill:#183344}.small{font-size:14px;fill:#506678}'
           '.name{font-size:19px;font-weight:600}a:hover .name{text-decoration:underline}'
           '.inflow{stroke:#21875b}.outflow{stroke:#b76814}.main-flow{stroke:#087ea0}'
           '.unknown{stroke:#66737c;stroke-dasharray:5 5}.pipe{fill:none;stroke-width:9;stroke-linecap:round}'
           '.chevron{fill:none;stroke:#fff;stroke-width:3;stroke-linejoin:round}'
           '.label-guide{fill:none;stroke:#8ca3ae;stroke-width:1}'
           '@media(prefers-color-scheme:dark){.background{fill:#12232e}text{fill:#e7f3f7}'
           '.small{fill:#b7cad4}.lake{fill:#153f52;stroke:#4dc4dd}.inflow{stroke:#83dbab}'
           '.outflow{stroke:#ffc26d}.main-flow{stroke:#52cbe7}.chevron{stroke:#12232e}}')
    css = re.sub(r'(^|[{}])([^{}@]+)\{',
                 lambda match: match[1] + 'svg.waterbody-diagram ' + match[2] + '{', css)
    output = [f'<svg class="waterbody-diagram" xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 {top} {width} {height}" data-embedded="{str(embedded).lower()}" role="img" aria-labelledby="waterbody-title waterbody-description">',
              f'<title id="waterbody-title">{escape(data["name"])} – Anschlussdiagramm</title>',
              f'<desc id="waterbody-description">Schematisches Anschlussdiagramm. Anschlüsse gleichmäßig verteilt und senkrecht zur Kreislinie. Chevrons zeigen belegte Fließrichtungen.{shore_note}</desc>',
              f'<style>{css}</style>',
              f'<rect class="background" y="{top}" width="{width}" height="{height}" fill="#f6fafc"/>',
              f'<circle class="lake" cx="{cx}" cy="{cy}" r="{radius}" fill="#d9eff5" stroke="#087ea0" stroke-width="6"/>']
    if not embedded:
        output.append('<text class="heading" x="60" y="60" font-size="15" letter-spacing="2">STEHENDES GEWÄSSER</text>')
        for index, text in enumerate(heading_lines):
            output.append(f'<text class="heading" x="60" y="{101+38*index}" font-size="32" font-weight="650">{escape(text)}</text>')
    for index, text in enumerate(body_lines):
        output.append(f'<text x="{cx}" y="{cy-10-26*(len(body_lines)-1)+26*index}" text-anchor="middle" font-size="26" font-weight="650">{escape(text)}</text>')
    if area_text:
        output.append(f'<text x="{cx}" y="{cy+23}" text-anchor="middle" font-size="18">{area_text} km² Wasserfläche</text>')
    output.append(f'<text x="{cx}" y="{cy+51}" text-anchor="middle" class="small">{kind_text}</text>')
    for label in labels:
        port = label['port']
        start = position(label['angle'], radius)
        end = label['end']
        kind, qid = port['direction'], port['river_id']
        role = ' main-flow' if primary and qid == primary['river_id'] and kind != 'unknown' else ''
        hash_value = f'wikidata={qid}' if qid.startswith('Q') else f'osm={"relation" if qid.startswith("R") else "way"}/{qid[1:]}'
        shore = ' – Uferposition in der Reihenfolge ungeklärt' if port.get("shore_order") is None else ''
        output.append(f'<a href="https://flussdiagram.me/#{hash_value}" data-river-id="{escape(qid, quote=True)}" role="link" tabindex="0" class="waterway-link waterway-link-hosted"><title>{escape(port["name"])} – {names[kind]}{shore}</title>')
        output.append(f'<path class="pipe {kind}{role}" d="M {start[0]:.2f} {start[1]:.2f} L {end[0]:.2f} {end[1]:.2f}"/>')
        if kind != 'unknown':
            dx, dy = end[0] - start[0], end[1] - start[1]
            length = math.hypot(dx, dy)
            ux, uy = dx / length, dy / length
            if kind == 'inflow': ux, uy = -ux, -uy
            for fraction in (.38, .7):
                mx, my = start[0] + dx * fraction, start[1] + dy * fraction
                output.append(f'<path class="chevron" d="M {mx-ux*4-uy*4:.2f} {my-uy*4+ux*4:.2f} L {mx+ux*3:.2f} {my+uy*3:.2f} L {mx-ux*4+uy*4:.2f} {my-uy*4-ux*4:.2f}"/>')
        lx, ly, alignment = label['x'], label['y'], label['alignment']
        if alignment != 'middle':
            guide_y = ly + 11 * (len(label['lines']) - 1) - 7
            if abs(lx - end[0]) > 24 or abs(guide_y - end[1]) > 16:
                guide_x = lx - 4 if alignment == 'start' else lx + 4
                output.append(f'<path class="label-guide" d="M {end[0]:.2f} {end[1]:.2f} L {guide_x:.2f} {guide_y:.2f}"/>')
        for index, text in enumerate(label['lines']):
            output.append(f'<text class="name" x="{lx:.2f}" y="{ly+22*index:.2f}" text-anchor="{alignment}">{escape(text)}</text>')
        output.append('</a>')
    output.append('</svg>')
    return '\n'.join(output)


def render_radial(data, primary_outflow=None, *, allow_unresolved=False, embedded=True, backend="python", rust_command=None):
    from .backend_selection import validate_backend
    validate_backend(backend, rust_command)
    if backend == "python":
        return render_radial_python(data, primary_outflow, allow_unresolved=allow_unresolved, embedded=embedded)
    from .radial_svg_rust import render
    return render(data, primary_outflow, allow_unresolved=allow_unresolved, embedded=embedded,
                  backend=backend, rust_command=rust_command)
