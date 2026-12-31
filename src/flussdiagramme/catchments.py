"""Optional, source-backed catchment partitions; independent of river topology."""
import argparse
from datetime import date
from hashlib import sha256
import json
import math
from pathlib import Path
import re

from pyproj import Geod
import requests
from shapely import make_valid
from shapely.errors import GEOSException
from shapely.geometry import shape, mapping
from shapely.ops import unary_union
from shapely.strtree import STRtree

from .detail_io import detail_path, read_json
from .wikidata_gkz import build_candidates
from . import catchment_de

GEOD = Geod(ellps='WGS84')
NLWKN = 'https://www.umweltkarten-niedersachsen.de/arcgis/rest/services/Hydro_wms/MapServer/13'
SOURCE = {
    'name': 'NLWKN / Nds. Ministerium für Umwelt, Energie und Klimaschutz',
    'url': NLWKN,
    'license': 'Datenlizenz Deutschland – Namensnennung 2.0',
    'license_url': 'https://www.govdata.de/dl-de/by-2-0',
}


def _code(value):
    text = str(value or '').strip()
    if not re.fullmatch(r'[1-9][0-9]{0,14}', text):
        raise ValueError(f'Invalid catchment code: {value!r}')
    return text


def area_km2(geometry):
    # Each polygon must have consistently oriented rings for geodesic area.
    from shapely.geometry.polygon import orient
    polygons = list(geometry.geoms) if geometry.geom_type == 'MultiPolygon' else [geometry]
    return sum(abs(GEOD.geometry_area_perimeter(orient(p, sign=1))[0]) for p in polygons) / 1e6


def download_nlwkn(code=None, session=None, geometry=True, progress=None):
    """Fetch one subtree or the whole layer; attributes suffice for audits."""
    code = _code(code) if code is not None else None
    session = session or requests.Session()
    features, seen = [], set()
    for page in range(100):
        where = f"gkz LIKE '{code}%'" if code else '1=1'
        response = session.get(NLWKN + '/query', params={
            'f': 'geojson' if geometry else 'json', 'where': where, 'outFields': '*',
            'returnGeometry': 'true' if geometry else 'false',
            'outSR': 4326, 'orderByFields': 'objectid',
            'resultOffset': len(features), 'resultRecordCount': 1000,
        }, timeout=30)
        response.raise_for_status()
        result = response.json()
        if result.get('error') or (geometry and result.get('type') != 'FeatureCollection') or not isinstance(result.get('features'), list):
            raise ValueError(f'NLWKN query failed: {result.get("error", "not GeoJSON")}')
        batch = result['features'] if geometry else [
            {'type':'Feature', 'properties':item.get('attributes', {})} for item in result['features']]
        for feature in batch:
            ident = feature['properties'].get('objectid', feature.get('id'))
            if ident is None or ident in seen:
                raise ValueError('NLWKN pagination returned missing or duplicate object IDs')
            seen.add(ident)
        features.extend(batch)
        if not batch and result.get('exceededTransferLimit'):
            raise ValueError('NLWKN pagination returned an empty truncated page')
        if progress:
            progress(f'NLWKN: {len(features)} Datensätze geladen …')
        if len(batch) < 1000 and not result.get('exceededTransferLimit'):
            break
    else:
        raise ValueError('NLWKN pagination exceeded 100 pages')
    return {'type': 'FeatureCollection', 'features': features,
            'selection': {'where':where, 'geometry':geometry},
            'source': {**SOURCE, 'retrieved': date.today().isoformat()}}


def _polygon(feature, *, repair_bfg=False):
    raw = feature.get('geometry')
    if not isinstance(raw, dict) or raw.get('type') not in {'Polygon', 'MultiPolygon'}:
        raise ValueError('Catchment geometry must be Polygon/MultiPolygon')
    try:
        geometry = shape(raw)
    except (TypeError, ValueError, KeyError) as error:
        raise ValueError('Invalid catchment coordinates') from error
    if geometry.has_z:
        raise ValueError('Catchment coordinates must have two dimensions')
    if geometry.is_empty:
        if repair_bfg and feature['properties'].get('official_area_km2') == 0:
            return None
        raise ValueError('Catchments require valid, nonempty Polygon/MultiPolygon geometry')
    lo, la, hi, ha = geometry.bounds
    if not (-180 <= lo <= hi <= 180 and -90 <= la <= ha <= 90):
        raise ValueError('Catchment input must use WGS84 longitude/latitude')
    if not geometry.is_valid:
        if not repair_bfg:
            raise ValueError('Catchments require valid, nonempty Polygon/MultiPolygon geometry')
        geometry = _repair_bfg_polygon(geometry, feature['properties'])
    return geometry


def _repair_bfg_polygon(original, properties):
    try:
        repaired = make_valid(original)
    except GEOSException:
        # Some invalid multipart geometries fail GEOS linework repair.
        # Apply the same area checks to the polygon-only fallback below.
        repaired = original.buffer(0)
    parts = repaired.geoms if repaired.geom_type == 'GeometryCollection' else [repaired]
    polygons = [part for part in parts if part.geom_type in {'Polygon', 'MultiPolygon'} and not part.is_empty]
    reference = properties.get('official_area_km2')
    if not polygons and reference == 0 and original.area == 0:
        return None
    if not polygons or not isinstance(reference, (int, float)) or not math.isfinite(reference) or reference < 0:
        raise ValueError('Catchment-DE repair requires polygonal area and a finite official reference')
    geometry = unary_union(polygons)
    measured = area_km2(geometry)
    # AREA_CALC is rounded to 0.001 km². Allow small projection differences
    # while bounding the absolute change from the original polygon.
    if (not geometry.is_valid or measured <= 0 or
            abs(measured - reference) > max(0.001, reference * 0.001) or
            abs(measured - area_km2(original)) > 0.01):
        raise ValueError('Catchment-DE repair changes area beyond tolerance')
    return geometry


def leaf_basins(collection, code):
    """The official layer also contains nested totals: retain terminal codes."""
    code = _code(code)
    by_code = {}
    for feature in collection.get('features', []):
        key = _code(feature.get('properties', {}).get('gkz'))
        if not key.startswith(code):
            continue
        if key in by_code:
            raise ValueError(f'Duplicate basin code {key}')
        by_code[key] = feature
    if not by_code:
        raise ValueError(f'No catchment polygons for {code}')
    # Prefix ancestors are totals, never additional contributions.
    ancestors = {key[:i] for key in by_code for i in range(1, len(key))}
    leaves = [f for key, f in sorted(by_code.items()) if key not in ancestors]
    return leaves, by_code.get(code)


def branch_codes(river, parent_code):
    """Only exact OSM identities of direct tributaries may label a partition."""
    records = river.get('metadata', {}).get('osm_objects', [])
    result = {}
    for branch in river.get('branches', []):
        if branch.get('kind') != 'tributary':
            continue
        ways = set(branch.get('way_ids') or [branch.get('way_id')])
        codes = set()
        for record in records:
            if ((record.get('object_type') == 'way' and record.get('osm_id') in ways)
                    or (record.get('object_type') == 'relation' and record.get('osm_id') == branch.get('relation_id'))):
                for value in record.get('tags', {}).get('ref:fgkz', '').split(';'):
                    try:
                        candidate = _code(value)
                    except ValueError:
                        continue
                    if candidate != parent_code and candidate.startswith(parent_code):
                        codes.add(candidate)
        if len(codes) != 1:
            continue
        code = codes.pop()
        if code not in result:
            result[code] = branch
            continue
        previous = result[code]
        relation = branch.get('relation_id')
        if type(relation) is not int or relation <= 0 or relation != previous.get('relation_id'):
            raise ValueError(f'Ambiguous tributary catchment code {code}')
        previous_ways = previous.get('way_ids') or [previous.get('way_id')]
        junctions = set(previous.get('junction_node_ids') or [previous.get('junction_node_id')])
        junctions.add(branch.get('junction_node_id'))
        result[code] = {
            **previous,
            'way_ids': sorted({way for way in ways.union(previous_ways) if type(way) is int and way > 0}),
            'junction_node_ids': sorted(node for node in junctions if type(node) is int and node > 0),
        }
    return result


def prepare_catchment(collection, river, code):
    code = _code(code)
    source = collection.get('source', {})
    if not source.get('name') or not source.get('url') or not source.get('license'):
        raise ValueError('Source name, URL and license are required')
    is_bfg = source['url'] == catchment_de.FEED
    if is_bfg:
        # GEB_KZ values may occur more than once or be prefixes of other
        # records. Every polygon is an elementary area in this layer.
        leaves, outline = collection['features'], None
        if not leaves:
            raise ValueError(f'No catchment polygons for {code}')
    else:
        leaves, outline = leaf_basins(collection, code)
    geometries = []
    retained = []
    repaired = skipped = 0
    for feature in leaves:
        geometry = _polygon(feature, repair_bfg=is_bfg)
        if geometry is None:
            skipped += 1
            continue
        if is_bfg and not shape(feature['geometry']).is_valid:
            repaired += 1
        geometries.append(geometry)
        retained.append(feature)
    if not geometries:
        raise ValueError(f'No catchment polygons for {code}')
    branches = branch_codes(river, code)
    if any(a != b and a.startswith(b) for a in branches for b in branches):
        raise ValueError('Nested direct tributary catchment codes are ambiguous')
    part_ids = []
    fallback_count = 0
    for feature in retained:
        properties = feature['properties']
        raw_code = properties['gkz']
        if is_bfg and re.fullmatch(r'[1-9][0-9]{0,14}!', raw_code):
            key = _code(properties.get('official_watercourse_code'))
            if not key.startswith(code) or not raw_code.startswith(key):
                raise ValueError(f'Invalid catchment code: {raw_code!r}')
            fallback_count += 1
        else:
            key = _code(raw_code)
        matches = [c for c in branches if key.startswith(c)]
        part_ids.append(max(matches, key=len) if matches else 'other')
    within_overlap = 0.0
    if is_bfg:
        groups = {}
        for part, geometry in zip(part_ids, geometries):
            groups.setdefault(part, []).append(geometry)
        part_ids = sorted(groups)
        merged_groups = [unary_union(groups[part]) for part in part_ids]
        within_overlap = sum(max(0.0, sum(area_km2(g) for g in groups[part]) - area_km2(merged))
                             for part, merged in zip(part_ids, merged_groups))
        geometries = merged_groups
    tree = STRtree(geometries)
    removed_overlap = 0.0
    for i, geometry in enumerate(geometries):
        for j in tree.query(geometry, predicate='intersects'):
            if j > i:
                intersection = geometry.intersection(geometries[j])
                if intersection.area > 1e-10:
                    polygons = list(intersection.geoms) if intersection.geom_type == 'GeometryCollection' else [intersection]
                    overlap = sum(area_km2(p) for p in polygons if p.geom_type in {'Polygon', 'MultiPolygon'})
                    share = intersection.area / min(geometry.area, geometries[j].area)
                    if overlap > 0.01 or share > 0.005:
                        if is_bfg:
                            raise ValueError(f'Catchment-DE overlap between displayed parts {part_ids[i]} and {part_ids[j]} '
                                             f'({overlap:.6f} km²)')
                        raise ValueError('Overlapping leaf basins would double-count catchment area')
                    # Resolve only small boundary slivers, in stable code order.
                    # Record the correction instead of silently counting twice.
                    geometries[j] = geometries[j].difference(geometry)
                    removed_overlap += overlap
    groups = {}
    for part, geometry in zip(part_ids, geometries):
        groups.setdefault(part, []).append(geometry)
    features = []
    for key, items in sorted(groups.items()):
        branch = branches.get(key)
        merged = items[0] if is_bfg else unary_union(items)
        properties = {
            'part_id': key, 'name': branch.get('label') if branch else 'Hauptlauf / nicht zugeordnete Teilgebiete',
            'area_km2': round(area_km2(merged), 6), 'role': 'tributary' if branch else 'other',
            'osm_way_ids': sorted(set(branch.get('way_ids') or [branch['way_id']])) if branch else [],
            'osm_relation_ids': [branch['relation_id']] if branch and branch.get('relation_id') else [],
            'junction_node_id': branch.get('junction_node_id') if branch else None,
        }
        if branch and branch.get('junction_node_ids'):
            properties['junction_node_ids'] = branch['junction_node_ids']
        features.append({'type': 'Feature', 'id': key, 'properties': properties, 'geometry': mapping(merged)})
    complete = False
    if outline:
        union = unary_union(geometries)
        reference = _polygon(outline)
        complete = reference.symmetric_difference(union).area <= reference.area * 1e-5
    if repaired or skipped:
        changes = source.get('changes')
        repair_note = f'{repaired} Geometrien repariert, {skipped} flächenlose Geometrien ausgelassen'
        source = {**source, 'changes': ' · '.join(filter(None, (changes, repair_note)))}
    if fallback_count:
        note = f'{fallback_count} Teilflächen mit fehlerhafter Gebietskennzahl über die amtliche Gewässerkennzahl zugeordnet'
        source = {**source, 'changes': ' · '.join(filter(None, (source.get('changes'), note)))}
    if within_overlap >= 0.000001:
        note = 'Überlappungen innerhalb eines angezeigten Teilgebiets durch Vereinigung bereinigt'
        source = {**source, 'changes': ' · '.join(filter(None, (source.get('changes'), note)))}
    return {'type': 'FeatureCollection', 'schema_version': 1, 'source': source,
            **({'within_part_overlap_km2': round(within_overlap, 9)} if is_bfg else {}),
            **({'geometry_repairs': {'repaired': repaired, 'skipped_zero_area': skipped}} if repaired or skipped else {}),
            **({'coverage_note': 'Dargestellt sind die vorhandenen amtlichen Teilflächen. Die vollständige Abdeckung wurde nicht unabhängig geprüft.'} if is_bfg else {}),
            'coverage': 'complete' if complete else 'partial', 'gkz': code,
            'gkz_candidates': [] if is_bfg else build_candidates(collection, river, code),
            'removed_overlap_km2': round(removed_overlap, 9),
            'total_area_km2': round(sum(f['properties']['area_km2'] for f in features), 6),
            'features': features}


def _write_json(path, value):
    content = json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(content, encoding='utf-8')
    temporary.replace(path)
    return content


def publish_catchment(output, river_id, collection):
    if not re.fullmatch(r'(Q|R|W)[1-9][0-9]*', river_id):
        raise ValueError('Invalid river ID')
    output = Path(output)
    index_path = output / 'catchments-index.json'
    index = json.loads(index_path.read_text()) if index_path.exists() else {'schema_version': 1, 'rivers': {}}
    if index.get('schema_version') != 1 or not isinstance(index.get('rivers'), dict):
        raise ValueError('Unsupported catchment index')
    content = json.dumps(collection, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    digest = sha256(content.encode()).hexdigest()[:16]
    relative = f'catchments/{river_id}-{digest}.geojson'
    _write_json(output / relative, collection)
    index['rivers'][river_id] = relative
    _write_json(index_path, index)
    return output / relative


def main():
    parser = argparse.ArgumentParser(description='Echte Einzugsgebiete einer bestehenden Gewässerseite hinzufügen')
    parser.add_argument('--output', required=True, type=Path)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument('--river-id')
    target.add_argument('--all', action='store_true', help='alle aktuellen Gewässer des Buildordners gegen NLWKN prüfen/importieren')
    parser.add_argument('--gkz', help='bestätigte amtliche Gebietskennzahl, z.B. 482 für Oker; nur Einzelimport')
    source = parser.add_mutually_exclusive_group()
    source.add_argument('--catchment-de', action='store_true', help='bundesweite BfG-Daten verwenden (Standard)')
    source.add_argument('--nlwkn', action='store_true', help='bisherige niedersächsische Quelle ausdrücklich verwenden')
    source.add_argument('--input', type=Path, help='Catchment-DE-ZIP oder bisheriger NLWKN-GeoJSON-Export')
    parser.add_argument('--save-input', type=Path, help='abgerufene Quelldaten für spätere Offline-Imports speichern')
    parser.add_argument('--cache', type=Path, help='Pfad zum Quellcache außerhalb der Website')
    parser.add_argument('--refresh', action='store_true', help='gemeinsamen NLWKN-Cache erneut herunterladen')
    parser.add_argument('--audit-only', action='store_true', help='mit --all nur Kennzahlen und Zuordnungen prüfen, keine Polygone importieren')
    parser.add_argument('--spatial-review', action='store_true',
                        help='mit --all räumliche Prüfvorschläge für Catchment-DE-Fälle ohne amtlichen Namen erzeugen')
    parser.add_argument('--jobs', type=int, default=1, help='parallele Vorbereitungen im Gesamtlauf, 1 bis 32')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--quiet', action='store_true', help='laufende Meldungen unterdrücken')
    mode.add_argument('-v', '--verbose', action='store_true', help='jeden Fortschritt als eigene Zeile ausgeben')
    args = parser.parse_args()
    use_bfg = not args.nlwkn and (not args.input or args.input.suffix.lower() == '.zip')
    if args.spatial_review and not (args.all and use_bfg):
        parser.error('--spatial-review benötigt --all und Catchment-DE')
    if args.cache is None:
        args.cache = Path(catchment_de.DEFAULT_CACHE if use_bfg else 'var/catchments/nlwkn-all.geojson')
    try:
        if args.all:
            if args.gkz or args.save_input:
                raise ValueError('--gkz und --save-input gelten nur für Einzelimporte; --all verwendet --cache')
            from .catchment_batch import run_batch
            from .console_progress import ProgressWriter
            with ProgressWriter(quiet=args.quiet, verbose=args.verbose) as progress:
                report = run_batch(args.output, cache=args.cache, refresh=args.refresh,
                                   input_path=args.input, audit_only=args.audit_only, jobs=args.jobs, progress=progress,
                                   use_bfg=use_bfg, spatial_review=args.spatial_review)
            return int(report['summary'].get('error', 0) > 0)
        if not args.gkz or args.audit_only or args.refresh:
            raise ValueError('Einzelimport benötigt --gkz; --audit-only und --refresh gelten nur mit --all')
        if not re.fullmatch(r'(Q|R|W)[1-9][0-9]*', args.river_id):
            raise ValueError('Invalid river ID')
        river = read_json(detail_path(args.output / 'rivers' / args.river_id / 'river.json'))
        if (river.get('river_id') or river.get('wikidata_id')) != args.river_id:
            raise ValueError('River identity does not match the requested diagram')
        if use_bfg:
            if args.save_input:
                raise ValueError('Catchment-DE: das Quellarchiv liegt im Cache; --save-input ist für NLWKN')
            cache = args.input or catchment_de.archive_path(args.cache)
            if cache.resolve().is_relative_to(args.output.resolve()):
                raise ValueError('Catchment-DE cache must be outside the published build directory')
            if not args.input and not cache.exists():
                catchment_de.download_archive(cache, print)
            data = {'source': catchment_de.source_for(cache),
                    'features': list(catchment_de.read_polygons(cache, {_code(args.gkz)}))}
        else:
            data = json.loads(args.input.read_text()) if args.input else download_nlwkn(args.gkz)
        if args.save_input:
            _write_json(args.save_input, data)
        result = prepare_catchment(data, river, _code(args.gkz))
        path = publish_catchment(args.output, args.river_id, result)
        print(f'Einzugsgebiet: {result["total_area_km2"]:.2f} km², {len(result["features"])} Teilgebiete, {result["coverage"]}; {path}')
    except (OSError, ValueError, requests.RequestException) as error:
        parser.exit(1, f'Fehler: {error}\n')


if __name__ == '__main__':
    raise SystemExit(main())




