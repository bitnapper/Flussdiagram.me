#!/usr/bin/env python3
"""Write an admin review report for downstream OSM waterway ends near other ways."""

import argparse
from collections import Counter
import json
from pathlib import Path

from pyproj import Proj
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import nearest_points
from shapely.strtree import STRtree

FLOWING = {'river', 'stream', 'canal', 'ditch', 'drain', 'flowline'}


def separate_level(tags):
    return (any(tags.get(key, 'no') not in ('no', '0') for key in ('tunnel', 'bridge', 'covered'))
            or tags.get('layer', '0') != '0'
            or tags.get('location') == 'underground')


def scan(data, bbox, radius, limit):
    west, south, east, north = bbox
    projection = Proj(proj='aeqd', lat_0=(south + north) / 2, lon_0=(west + east) / 2)
    border = Polygon([projection(lon, lat) for lon, lat in
                      [(west, south), (east, south), (east, north), (west, north)]])
    nodes = {e['id']: e for e in data['elements'] if e['type'] == 'node'}
    ways = [e for e in data['elements'] if e['type'] == 'way'
            and e.get('tags', {}).get('waterway') in FLOWING and len(e['nodes']) >= 2]
    degree = Counter(n for w in ways for n in set(w['nodes']))
    if not ways:
        return []
    lines = [LineString([projection(nodes[n]['lon'], nodes[n]['lat']) for n in way['nodes']])
             for way in ways]
    tree = STRtree(lines)
    rows = []
    for way in ways:
        end = way['nodes'][-1]
        node = nodes[end]
        tags = way['tags']
        if (degree[end] != 1 or way['nodes'].count(end) != 1 or separate_level(tags)
                or node.get('tags', {}).get('natural') == 'sinkhole'):
            continue
        lon, lat = node['lon'], node['lat']
        if not (west < lon < east and south < lat < north):
            continue
        point = Point(projection(lon, lat))
        if border.boundary.distance(point) <= radius:
            continue

        candidates = []
        for index in tree.query(point, predicate='dwithin', distance=radius):
            other = ways[index]
            if other is way or separate_level(other['tags']):
                continue
            candidates.append((point.distance(lines[index]), other['id'], index))
        if not candidates:
            continue
        distance, target_id, index = min(candidates)
        target = ways[index]
        _, hit = nearest_points(point, lines[index])
        hit_lon, hit_lat = projection(hit.x, hit.y, inverse=True)
        source_name = tags.get('name') or f'OSM-Weg {way["id"]}'
        target_name = target['tags'].get('name') or f'OSM-Weg {target_id}'
        if distance < .05:
            reason = f'Wegende liegt auf {target_name}, ohne gemeinsamen OSM-Knoten.'
        else:
            meters = f'{distance:.1f}'.replace('.', ',')
            reason = f'Wegende liegt {meters} m von {target_name} entfernt.'
        rows.append(dict(
            name=source_name, status='review', reason=reason,
            action='Vor Ort oder anhand geeigneter Quellen prüfen, ob hier ein Anschluss besteht.',
            bbox=[min(lon, hit_lon), min(lat, hit_lat), max(lon, hit_lon), max(lat, hit_lat)],
            osm_node_ids=[end], osm_way_ids=[way['id'], target_id],
            source_way_id=way['id'], target_way_id=target_id, target_name=target_name,
            distance_m=round(distance, 2), candidates_in_radius=len(candidates),
        ))
    rows.sort(key=lambda row: (row['distance_m'], row['source_way_id'], row['target_way_id']))
    return rows[:limit]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path, help='OSM JSON with complete waterway ways and nodes')
    parser.add_argument('--bbox', required=True, nargs=4, type=float,
                        metavar=('WEST', 'SOUTH', 'EAST', 'NORTH'),
                        help='Bounds covered by the source extract')
    parser.add_argument('--radius', default=12, type=float, help='Search distance in metres (default 12)')
    parser.add_argument('--limit', default=30, type=int, help='Maximum report rows (default 30)')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    west, south, east, north = args.bbox
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90
            and east - west <= 2 and north - south <= 2):
        parser.error('Use a local extract of at most two degrees in each direction')
    if not (0 < args.radius <= 100 and args.limit > 0):
        parser.error('Radius must be greater than zero and at most 100 m; limit must be positive')
    if args.input.resolve() == args.output.resolve():
        parser.error('Input and output must be different files')
    try:
        data = json.loads(args.input.read_text(encoding='utf-8'))
        rows = scan(data, args.bbox, args.radius, args.limit)
    except (OSError, ValueError, TypeError, KeyError) as error:
        parser.exit(1, f'Incomplete or invalid OSM extract: {error}\n')
    args.output.write_text(json.dumps(dict(schema_version=1, bounds=args.bbox, radius_m=args.radius,
                                          rows=rows), ensure_ascii=False, indent=2) + '\n',
                           encoding='utf-8')
    print(f'{len(rows)} Prüfkandidaten: {args.output}')


if __name__ == '__main__':
    main()
