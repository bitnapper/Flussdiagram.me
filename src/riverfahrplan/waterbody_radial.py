"""Prototype radial SVGs from evidenced standing-water connection ports."""
import json
import math
from html import escape
from pathlib import Path

from shapely.geometry import Point, shape
from shapely.ops import nearest_points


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
            return [value]
        if value.geom_type == 'LineString':
            return [value.interpolate(.5, normalized=True)]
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
                candidates = [nearest_points(polygon.boundary, terminal)[0]]
            for point in sorted(candidates, key=line.project):
                station = line.project(point)
                step = min(1e-6, line.length / 1000)
                before = polygon.contains(line.interpolate(max(0, station - step)))
                after = polygon.contains(line.interpolate(min(line.length, station + step)))
                direction, evidence = 'unknown', 'boundary_contact'
                if directed and station > step and station < line.length - step and before != after:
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
    return {'name': waterbody['name'], 'river_id': waterbody['river_id'],
            'area_m2': waterbody['area_m2'], 'waterbody_kind': waterbody.get('waterbody_kind'), 'center': [center.x, center.y], 'ports': ports}


def _bearing(center, port):
    x = (port['lon'] - center[0]) * math.cos(math.radians(center[1]))
    y = port['lat'] - center[1]
    return math.degrees(math.atan2(x, y)) % 360


def render_radial(data, primary_outflow=None):
    """Primary is explicit when multiple outlets exist; never infer by length."""
    ports = data['ports']
    outlets = [p for p in ports if p['direction'] == 'outflow']
    choices = [p for p in outlets if p['river_id'] == primary_outflow] if primary_outflow else outlets
    if len(choices) != 1:
        raise ValueError('Primären Abfluss eindeutig auswählen; mehrere oder keine belegten Abflüsse')
    primary = choices[0]
    rotation = _bearing(data['center'], primary)
    arranged = sorted([(0 if p is primary else (_bearing(data['center'], p) - rotation) % 360, p)
                       for p in ports], key=lambda item: item[0])
    gap = min(30, 360 / max(1, len(ports)) - 1)
    angles = [0]
    for original, port in arranged[1:]:
        angles.append(max(original, angles[-1] + gap))
    for i in range(len(angles) - 1, 0, -1):
        angles[i] = min(angles[i], 360 - gap * (len(angles) - i))
    cx, cy, radius = 520, 420, 158

    def position(angle, distance):
        theta = math.radians(angle)
        return cx + math.sin(theta) * distance, cy - math.cos(theta) * distance

    area_text = f"{data['area_m2']/1e6:.3f}".replace('.', ',')
    kind_text = {'reservoir':'Stausee','lake':'See','pond':'Teich','basin':'Becken'}.get(data.get('waterbody_kind'), 'Wasserfläche')
    output = ['<svg xmlns="http://www.w3.org/2000/svg" width="1040" height="830" viewBox="0 0 1040 830" role="img" aria-labelledby="title description">',
              f'<title id="title">{escape(data["name"])} – Radiales Anschlussdiagramm</title>',
              '<desc id="description">Prototyp mit belegten Anschlüssen. Primärer Abfluss oben. Andere Anschlüsse nach Uferlage angeordnet und für lesbare Labels entzerrt.</desc>',
              '<style>text{font-family:system-ui,sans-serif;fill:#183344} .small{font-size:14px;fill:#506678} .name{font-size:19px;font-weight:600} a:hover .name{text-decoration:underline} .inflow{stroke:#087ea0}.outflow{stroke:#b76814}.unknown{stroke:#66737c;stroke-dasharray:5 5} .pipe{fill:none;stroke-width:9;stroke-linejoin:round;stroke-linecap:round} .chevron{fill:none;stroke:#fff;stroke-width:3;stroke-linejoin:round} @media(prefers-color-scheme:dark){.background{fill:#12232e}text{fill:#e7f3f7}.small{fill:#b7cad4}.lake{fill:#153f52;stroke:#4dc4dd}.inflow{stroke:#52cbe7}.outflow{stroke:#ffc26d}.chevron{stroke:#12232e}}</style>',
              '<rect class="background" width="1040" height="830" fill="#f6fafc"/>',
              '<text x="60" y="60" font-size="15" letter-spacing="2">STEHENDES GEWÄSSER · PROTOTYP</text>',
              f'<text x="60" y="101" font-size="32" font-weight="650">{escape(data["name"])}</text>',
              '<text x="60" y="128" class="small">Anschlüsse nach Uferlage · zum primären Abfluss gedreht · schematische Abstände</text>',
              f'<circle class="lake" cx="{cx}" cy="{cy}" r="{radius}" fill="#d9eff5" stroke="#087ea0" stroke-width="6"/>',
              f'<text x="{cx}" y="{cy-10}" text-anchor="middle" font-size="26" font-weight="650">{escape(data["name"])}</text>',
              f'<text x="{cx}" y="{cy+23}" text-anchor="middle" font-size="18">{area_text} km² Wasserfläche</text>',
              f'<text x="{cx}" y="{cy+51}" text-anchor="middle" class="small">{kind_text}</text>']
    names = {'inflow':'Zufluss', 'outflow':'Abfluss', 'unknown':'Richtung ungeklärt'}
    for (original, port), angle in zip(arranged, angles):
        start = position(original, radius)
        end = position(angle, 230)
        kind = port['direction']
        qid = port['river_id']
        hash_value = f'wikidata={qid}' if qid.startswith('Q') else f'osm={"relation" if qid.startswith("R") else "way"}/{qid[1:]}'
        output.append(f'<a href="https://flussdiagram.me/#{hash_value}"><title>{escape(port["name"])} – {names[kind]}</title>')
        output.append(f'<path class="pipe {kind}" d="M {start[0]:.2f} {start[1]:.2f} L {end[0]:.2f} {end[1]:.2f}"/>')
        if kind != 'unknown':
            dx, dy = end[0] - start[0], end[1] - start[1]
            length = math.hypot(dx, dy)
            ux, uy = dx / length, dy / length
            if kind == 'inflow': ux, uy = -ux, -uy
            for fraction in (.38, .7):
                mx, my = start[0] + dx * fraction, start[1] + dy * fraction
                output.append(f'<path class="chevron" d="M {mx-ux*4-uy*4:.2f} {my-uy*4+ux*4:.2f} L {mx+ux*3:.2f} {my+uy*3:.2f} L {mx-ux*4+uy*4:.2f} {my-uy*4-ux*4:.2f}"/>')
        lx, ly = end
        if abs(lx - cx) < 25:
            anchor = 'middle'; ly += -31 if ly < cy else 31
        else:
            anchor = 'start' if lx > cx else 'end'; lx += 18 if lx > cx else -18
        label = 'Primärer Abfluss' if port is primary else names[kind]
        output.append(f'<text class="name" x="{lx:.2f}" y="{ly:.2f}" text-anchor="{anchor}">{escape(port["name"])}</text>')
        output.append(f'<text class="small" x="{lx:.2f}" y="{ly+22:.2f}" text-anchor="{anchor}">{label}</text></a>')
    source = data.get('source', {})
    source_text = source.get('url') or 'OSM-basierte Gewässermodelle'
    if source.get('retrieved'):
        source_text += ' · geprüft ' + source['retrieved']
    north = math.radians(-rotation)
    nx, ny = 90 + 26 * math.sin(north), 695 - 26 * math.cos(north)
    output += [f'<path d="M 90 695 L {nx:.1f} {ny:.1f}" stroke="#506678" stroke-width="2"/>',
               f'<text x="{nx:.1f}" y="{ny+18 if ny>695 else ny-8:.1f}" text-anchor="middle" class="small">N</text>',
               '<text x="150" y="722" class="small">Blau: Zufluss · Ocker: Abfluss · Chevrons zeigen die Fließrichtung</text>',
               f'<text x="60" y="774" class="small">Primärer Abfluss für diesen Entwurf ausdrücklich gewählt: {escape(primary["name"])}.</text>',
               f'<text x="60" y="797" class="small">Quelle: {escape(source_text)}</text>', '</svg>']
    return '\n'.join(output)
