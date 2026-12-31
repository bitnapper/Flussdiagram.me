"""Generate review evidence for unnamed Catchment-DE watercourses."""

from collections import Counter, defaultdict

from pyproj import Transformer
from shapely import transform
from shapely.errors import GEOSException
from shapely.geometry import Point, shape
from shapely.ops import substring, unary_union

from .detail_io import detail_path, read_json
from . import catchment_de
from .catchments import _polygon

PROJECT = Transformer.from_crs(4326, 3035, always_xy=True).transform


def _project(geometry):
    # Shapely 2.0 passes a single coordinate array. Project only X/Y and
    # preserve any elevation supplied by the source geometry.
    def project_xy(coords):
        result = coords.copy()
        result[:, 0], result[:, 1] = PROJECT(coords[:, 0], coords[:, 1])
        return result

    return transform(geometry, project_xy, include_z=geometry.has_z)


def _evidence(output, row, polygons):
    river_id = row['river_id']
    root = output.resolve()
    folder = output / 'rivers' / river_id

    def load(filename):
        path = detail_path(folder / filename).resolve()
        if not path.is_relative_to(root):
            raise ValueError('Datei liegt außerhalb der Website')
        return read_json(path)

    model = load('river.json')
    if (model.get('river_id') or model.get('wikidata_id')) != river_id:
        raise ValueError('Gewässerkennung im Modell stimmt nicht überein')
    mouth_id = model.get('mouth_node_id')
    if type(mouth_id) is not int or mouth_id <= 0:
        raise ValueError('Kein eindeutiger Mündungsknoten')
    matches = [
        f for f in (model.get('geojson') or load(f'{river_id}.geojson'))['features']
        if f['properties'].get('feature_type') == 'main_stem'
        and f['properties'].get('coordinate_order') == 'source_to_mouth'
        and f['properties'].get('mouth_node_id') == mouth_id
    ]
    if len(matches) != 1 or matches[0]['geometry'].get('type') != 'LineString':
        raise ValueError('Keine eindeutige Hauptlaufgeometrie mit Mündung')
    line = _project(shape(matches[0]['geometry']))
    if not line.is_valid or not line.length:
        raise ValueError('Hauptlaufgeometrie ist ungültig oder leer')
    basin = unary_union([_project(geometry) for feature in polygons
                         if (geometry := _polygon(feature, repair_bfg=True)) is not None])
    if basin.is_empty or not basin.is_valid:
        raise ValueError('Keine gültige amtliche Gebietsfläche')

    mouth = Point(line.coords[-1])
    tail = substring(line, max(0, line.length - 250), line.length)
    distance = basin.distance(mouth)
    edge = basin.boundary.distance(mouth)
    course_share = line.intersection(basin).length / line.length
    tail_share = tail.intersection(basin).length / tail.length
    status = 'inconclusive'
    if distance > 1000:
        status = 'far_from_basin'
    elif edge <= 50 and course_share >= 0.95 and tail_share >= 0.80:
        status = 'candidate'
    return {'status': status, 'mouth_node_id': mouth_id,
            'mouth_distance_m': round(distance, 1), 'boundary_distance_m': round(edge, 1),
            'course_inside_percent': round(course_share * 100, 1),
            'terminal_inside_percent': round(tail_share * 100, 1)}


def add_spatial_review(output, archive, rows):
    """Attach evidence only. Keep the import status and reason intact."""
    claims = defaultdict(set)
    candidates = []
    for row in rows:
        code = row['gkz']
        if code:
            claims[code.removeprefix('DE:')].add(row['river_id'])
        for original in row.get('original_osm_codes', []):
            claims[original.removeprefix('DE:')].add(row['river_id'])
        if row['reason'] == 'official_name_mismatch' and row['official_name'] == 'NNN':
            candidates.append(row)

    selected = {row['gkz'] for row in candidates if len(claims[row['gkz']]) == 1}
    polygons = defaultdict(list)
    for feature in catchment_de.read_polygons(archive, selected):
        code = feature['properties']['gkz']
        for end in range(1, len(code) + 1):
            if code[:end] in selected:
                polygons[code[:end]].append(feature)
    for row in candidates:
        code = row['gkz']
        if code not in selected:
            row['spatial_review'] = {'status': 'shared_code'}
            continue
        try:
            row['spatial_review'] = _evidence(output, row, polygons[code])
        except (OSError, ValueError, KeyError, TypeError, GEOSException) as error:
            row['spatial_review'] = {'status': 'unavailable', 'reason': str(error)}
    return dict(Counter(row['spatial_review']['status'] for row in candidates))
