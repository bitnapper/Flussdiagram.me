"""Publish manually verified EU-Hydro basin groups to a preview site."""

import argparse
import json
from pathlib import Path
import re

from shapely.geometry import mapping
from shapely.ops import unary_union

from .catchments import _polygon, area_km2, publish_catchment

SOURCE = {
    'name': 'Copernicus Land Monitoring Service – EU-Hydro (Modell, Pilot)',
    'url': 'https://land.copernicus.eu/en/products/eu-hydro/eu-hydro-river-network-database',
    'license': 'Copernicus CLMS Data Policy',
    'license_url': 'https://land.copernicus.eu/en/data-policy',
}


HYDROBASINS_SOURCE = {
    'name': 'HydroBASINS v1c, Level 12 – modelliertes Einzugsgebiet (Lehner & Grill, 2013)',
    'url': 'https://www.hydrosheds.org/products/hydrobasins',
    'license': 'HydroSHEDS License Agreement',
    'license_url': 'https://www.hydrosheds.org/products/hydrobasins#license',
}


def prepare_preview(data, groups, id_field, source=SOURCE):
    if data.get('type') != 'FeatureCollection':
        raise ValueError('EU-Hydro input must be a WGS84 GeoJSON FeatureCollection')
    by_id = {}
    for feature in data['features']:
        value = (feature.get('properties') or {}).get(id_field)
        if value is None:
            continue
        key = str(value)
        if key in by_id:
            raise ValueError(f'Duplicate EU-Hydro basin ID: {key}')
        by_id[key] = feature

    used = set()
    parts = []
    for name, ids in groups.items():
        if not name.strip() or not isinstance(ids, list) or not ids:
            raise ValueError('Each named group needs a nonempty list of basin IDs')
        keys = [str(value) for value in ids]
        if len(set(keys)) != len(keys) or used.intersection(keys):
            raise ValueError('A basin can only appear once in the selection')
        missing = set(keys) - by_id.keys()
        if missing:
            raise ValueError(f'Unknown EU-Hydro basin IDs: {", ".join(sorted(missing))}')
        used.update(keys)
        merged = unary_union([_polygon(by_id[key]) for key in keys])
        parts.append((name, merged))

    if not parts:
        raise ValueError('Select at least one group of EU-Hydro basins')
    for index, (_, geometry) in enumerate(parts):
        if any(geometry.intersection(other).area > 1e-10 for _, other in parts[:index]):
            raise ValueError('Selected groups overlap; use disjoint EU-Hydro basins')
    return {
        'type': 'FeatureCollection', 'schema_version': 1,
        'source': source, 'coverage': 'partial',
        'features': [
            {'type': 'Feature', 'geometry': mapping(geometry),
             'properties': {'part_id': str(index), 'name': name,
                            'area_km2': area_km2(geometry)}}
            for index, (name, geometry) in enumerate(parts, 1)
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True, help='Kopie des Website-Verzeichnisses')
    parser.add_argument('--river-id', required=True)
    parser.add_argument('--input', type=Path, required=True, help='EU-Hydro-Teilgebiete als WGS84-GeoJSON')
    parser.add_argument('--id-field', required=True, help='Eindeutiges ID-Feld im GeoJSON')
    parser.add_argument('--groups', type=Path, required=True, help='JSON-Objekt mit Namen und EU-Hydro-IDs je Gruppe')
    parser.add_argument('--source', choices=['eu-hydro', 'hydrobasins'], default='eu-hydro')
    args = parser.parse_args()
    try:
        if not re.fullmatch(r'[QRW][1-9][0-9]*', args.river_id):
            raise ValueError('Invalid river ID')
        if not (args.output / 'rivers' / args.river_id / 'river.json').is_file():
            raise ValueError('The selected river must exist in the preview site')
        data = json.loads(args.input.read_text())
        groups = json.loads(args.groups.read_text())
        if not isinstance(groups, dict):
            raise ValueError('The group selection must be a JSON object')
        source = HYDROBASINS_SOURCE if args.source == 'hydrobasins' else SOURCE
        result = prepare_preview(data, groups, args.id_field, source)
        print(publish_catchment(args.output, args.river_id, result))
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f'Fehler: {error}\n')


if __name__ == '__main__':
    main()
