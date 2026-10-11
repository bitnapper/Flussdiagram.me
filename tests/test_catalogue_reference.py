"""Frozen catalogue contract and parity of the reused publication path."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path

import pytest

from riverfahrplan.catalogue import build_catalogue, catalogue_for_publication, write_catalogue
from riverfahrplan.osm import OsmDataset

FIXTURES = Path(__file__).parent / 'fixtures'
REFERENCE = json.loads((FIXTURES / 'catalogue_reference.json').read_text())


@pytest.mark.parametrize('case', REFERENCE['cases'])
def test_catalogue_paths_match_frozen_python_reference(case, tmp_path):
    data = (FIXTURES / case['fixture']).read_bytes()
    assert hashlib.sha256(data).hexdigest() == case['input_sha256']
    dataset = OsmDataset()
    dataset.merge_json(json.loads(data))
    source = build_catalogue(dataset)
    before = deepcopy(source)
    available = None if case['diagram_ids'] is None else set(case['diagram_ids'])
    assert build_catalogue(dataset, available, case['region_bbox']) == case['catalogue']
    assert catalogue_for_publication(source, available, case['region_bbox']) == case['catalogue']
    old_path, _ = write_catalogue(dataset, tmp_path/'old.geojson', available, case['region_bbox'])
    new_path, _ = write_catalogue(dataset, tmp_path/'new.geojson', available, case['region_bbox'],
                                  source_catalogue=source)
    assert old_path.read_bytes() == new_path.read_bytes()
    assert source == before


def test_publication_metadata_is_isolated_without_copying_coordinates():
    dataset = OsmDataset()
    dataset.merge_json(json.loads((FIXTURES/'simple_river.json').read_text()))
    source = build_catalogue(dataset)
    before = deepcopy(source)
    published = catalogue_for_publication(source, {'QTEST'})
    assert published['features'][0]['geometry'] is source['features'][0]['geometry']
    published['features'][0]['properties']['osm_way_ids'].append(123456789)
    published['features'][0]['properties']['diagram_available'] = False
    published['features'][0]['bbox'][0] = -180
    published['generator']['version'] = 'publication-only'
    published['features'].append({'type': 'Feature'})
    assert source == before


def test_regional_build_constructs_catalogue_once(tmp_path, monkeypatch):
    import riverfahrplan.catalogue as catalogue
    import riverfahrplan.regional as regional
    from riverfahrplan.web_assets import default_web_dir
    calls = []
    original = catalogue.build_catalogue

    def counted(*args, **kwargs):
        source = original(*args, **kwargs)
        calls.append((source, deepcopy(source)))
        return source

    monkeypatch.setattr(catalogue, 'build_catalogue', counted)
    monkeypatch.setattr(regional, 'build_catalogue', counted)
    dataset = OsmDataset()
    dataset.merge_json(json.loads((FIXTURES/'simple_river.json').read_text()))
    report = regional.build_regional_site(dataset, tmp_path/'dist',
        default_web_dir(), wikidata_ids=['QTEST'], jobs=1)
    assert report['summary']['rendered_rivers'] == 1
    assert len(calls) == 1
    assert calls[0][0] == calls[0][1]
