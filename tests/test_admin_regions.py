"""Geofabrik catalogue paths, offline cache and continent validation."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import shlex
import subprocess

import pytest

from flussdiagramme.admin_config import effective, validate
from flussdiagramme.admin_regions import GeofabrikRegions, MAX_AGE, parse_regions


def feature(path, name='Bereich'):
    return dict(properties=dict(name=name, urls=dict(pbf=path)))


def test_catalogue_paths_and_unusable_entries():
    root = 'https://download.geofabrik.de/'
    rows = parse_regions(dict(features=[
        feature(root + 'europe/dach/dach-latest.osm.pbf', 'Germany, Austria, Switzerland'),
        feature(root + 'europe/germany/niedersachsen-latest.osm.pbf', 'Niedersachsen'),
        feature(root + 'europe/europe-latest.osm.pbf', 'Europe'),
        feature('https://example.org/europe/evil-latest.osm.pbf'),
        feature(root + 'europe/../evil-latest.osm.pbf'),
        feature(root + 'europe/no-file.zip'),
        dict(properties=dict(name='Ohne PBF', urls={})),
    ]))
    assert [row['value'] for row in rows] == ['europe', 'europe/dach', 'europe/germany/niedersachsen']
    assert rows[1]['label'] == 'europe/dach — Germany, Austria, Switzerland'
    with pytest.raises(ValueError):
        parse_regions(dict(features=[]))


def test_cache_reused_across_instances_and_refreshed_when_expired(tmp_path):
    calls = []
    rows = [dict(value='europe/dach', label='DACH')]
    now = [1000]
    def fetch():
        calls.append(True)
        return rows
    path = tmp_path / 'cache/regions.json'
    catalogue = GeofabrikRegions(path, fetcher=fetch, clock=lambda: now[0])
    assert catalogue.listing()['regions'] == rows
    assert len(calls) == 1 and path.is_file()
    catalogue = GeofabrikRegions(path, fetcher=fetch, clock=lambda: now[0])
    catalogue.listing()
    assert len(calls) == 1
    now[0] += MAX_AGE + 1
    catalogue.listing()
    assert len(calls) == 2
    catalogue.listing(refresh=True)
    assert len(calls) == 3


@pytest.mark.parametrize('cache', [None, 'invalid JSON', json.dumps(dict(fetched_at=0,
    regions=[dict(value='europe/dach', label='DACH')]))])
def test_offline_cache_fallback_and_retry_backoff(tmp_path, cache):
    path = tmp_path / 'regions.json'
    if cache: path.write_text(cache)
    calls = []
    def offline():
        calls.append(True)
        raise OSError('offline')
    catalogue = GeofabrikRegions(path, fetcher=offline, clock=lambda: MAX_AGE + 1)
    result = catalogue.listing()
    assert result['stale'] and 'offline' in result['warning']
    assert bool(result['regions']) == bool(cache and cache != 'invalid JSON')
    catalogue.listing()
    assert len(calls) == 1
    catalogue.listing(refresh=True)
    assert len(calls) == 2


def test_concurrent_requests_share_one_fetch(tmp_path):
    calls = []
    def fetch():
        calls.append(True)
        return [dict(value='europe', label='Europe')]
    catalogue = GeofabrikRegions(tmp_path / 'regions.json', fetcher=fetch)
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: catalogue.listing(), range(8)))
    assert len(calls) == 1
    assert all(result['regions'][0]['value'] == 'europe' for result in results)


@pytest.mark.parametrize('regions,valid', [('europe', True), ('europe/dach', True),
    ('asia europe/dach', True), ('../europe', False), ('Europe', False),
    ('europe;touch', False), ('europe//dach', False)])
def test_python_and_shell_region_validation_agree(tmp_path, regions, valid):
    if valid:
        validate(effective({'PBF_REGIONS': regions}))
    else:
        with pytest.raises(ValueError): validate(effective({'PBF_REGIONS': regions}))
    script = Path(__file__).parents[1] / 'scripts/project-config.sh'
    source = f'repo_root={shlex.quote(str(tmp_path))}; . {shlex.quote(str(script))}; PBF_REGIONS={shlex.quote(regions)}; validate_pbf_regions'
    result = subprocess.run(['sh', '-c', source], capture_output=True)
    assert (result.returncode == 0) == valid
