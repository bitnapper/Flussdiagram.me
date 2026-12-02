"""Adapter for the BfG Catchment-DE File Geodatabase."""

from collections import defaultdict
from datetime import datetime
import json
from pathlib import Path
import subprocess
from tempfile import NamedTemporaryFile

import requests

FEED = 'https://geoportal.bafg.de/inspire/download/HY/catchment/datasetfeed.xml'
ARCHIVE = 'HY-P-Catchment-DE_GDB.zip'
LAYER = 'HY_P_DrainBasin_DE'
SOURCE = {
    'name': 'WasserBLIcK / BfG und zuständige Behörden der Länder – Catchment-DE',
    'url': FEED,
    'license': 'CC BY 4.0',
    'license_url': 'https://creativecommons.org/licenses/by/4.0/',
}
DEFAULT_CACHE = 'var/catchments/catchment-de.zip'


def archive_path(cache):
    # Existing BUILD_CATCHMENT_CACHE values used to point to a GeoJSON file.
    return Path(cache).with_suffix('.zip')


def download_archive(path, progress):
    path.parent.mkdir(parents=True, exist_ok=True)
    progress('Catchment-DE: lade amtliche Geodatenbank …')
    with NamedTemporaryFile(dir=path.parent, suffix='.zip', delete=False) as target:
        temporary = Path(target.name)
        try:
            with requests.get(f'{FEED.rsplit("/", 1)[0]}/{ARCHIVE}', stream=True, timeout=60) as response:
                response.raise_for_status()
                for chunk in response.iter_content(1024 * 1024):
                    target.write(chunk)
            target.close()
            # Check the layer and attributes before replacing a usable cache.
            read_inventory(temporary)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def _records(path, sql, geometry):
    database = f'/vsizip/{path.resolve()}/HY-P-Catchment-DE.gdb'
    command = ['ogr2ogr', '-f', 'GeoJSONSeq', '-dialect', 'SQLite', '-sql', sql]
    if geometry:
        command += ['-t_srs', 'EPSG:4326']
    else:
        command += ['-nlt', 'NONE']
    command += ['/vsistdout/', database]
    try:
        # Keep the continental export off the Python heap.
        with NamedTemporaryFile() as output:
            subprocess.run(command, stdout=output, check=True)
            output.seek(0)
            for line in output:
                yield json.loads(line.lstrip(b'\x1e'))
    except FileNotFoundError as error:
        raise ValueError('Catchment-DE benötigt ogr2ogr aus dem GDAL-Paket') from error
    except subprocess.CalledProcessError as error:
        raise ValueError('Catchment-DE-Geodatenbank konnte nicht gelesen werden') from error


def read_inventory(path):
    sql = f'SELECT DISTINCT GEW_KZ, DRAIN_NA FROM {LAYER} WHERE GEW_KZ IS NOT NULL'
    result = []
    for row in _records(path, sql, False):
        properties = row['properties']
        code = str(properties['GEW_KZ']).strip()
        name = properties['DRAIN_NA']
        if code and isinstance(name, str) and name.strip():
            result.append({'type': 'Feature', 'properties': {
                'gkz': code, 'gwz': code, 'gew_name': name,
            }})
    if not result:
        raise ValueError('Catchment-DE enthält keine Gewässerkennzahlen mit Namen')
    return result


def read_polygons(path, selected):
    groups = defaultdict(list)
    for code in sorted(selected):
        if not any(code[:length] in selected for length in range(1, len(code))):
            groups[len(code)].append(code)
    # Disjoint prefix groups keep rows unique even across bounded GDAL queries.
    criteria = [
        f"substr(GEB_KZ, 1, {length}) IN (" + ','.join(f"'{c}'" for c in codes[start:start + 800]) + ')'
        for length, codes in groups.items()
        for start in range(0, len(codes), 800)
    ]
    for start in range(0, len(criteria), 6):
        sql = f'SELECT GEB_KZ, GEW_KZ, AREA_CALC, SHAPE FROM {LAYER} WHERE ' + ' OR '.join(criteria[start:start + 6])
        for feature in _records(path, sql, True):
            properties = feature['properties']
            feature['properties'] = {
                'gkz': str(properties['GEB_KZ']).strip(),
                'official_watercourse_code': properties.get('GEW_KZ'),
                'official_area_km2': properties.get('AREA_CALC'),
            }
            yield feature


def source_for(path):
    return {**SOURCE, 'retrieved': datetime.fromtimestamp(path.stat().st_mtime).date().isoformat(),
            'changes': 'Teilflächen nach Gebietskennzahl zusammengefasst'}


