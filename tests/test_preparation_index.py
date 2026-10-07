"""Indexed preparation must select exactly the same bounding-box candidates."""
import json
import random

import pytest

from riverfahrplan.regional import BoundingBoxIndex, _bbox_intersects, build_regional_site
from riverfahrplan.resources import default_web_dir
from test_bridge_regional import _dataset


@pytest.mark.parametrize('seed', [0, 17, 81])
def test_index_matches_linear_scan_including_degenerate_and_touching_boxes(seed):
    rng = random.Random(seed)
    bounds = {1: (0, 0, 0, 0), 2: (0, 0, 0, 3), 3: (0, 0, 3, 0),
              4: (1, 1, 2, 2), 5: (-180, -90, 180, 90)}
    for ident in range(6, 506):
        x, y = rng.uniform(-20, 20), rng.uniform(-20, 20)
        bounds[ident] = (x, y, x + rng.random(), y + rng.random())
    index = BoundingBoxIndex(bounds)
    queries = list(bounds.values()) + [(2, 2, 3, 3), (0, 0, 0, 0)]
    for query in queries:
        assert index.intersecting(query) == {
            ident for ident, bbox in bounds.items() if _bbox_intersects(query, bbox)
        }
    assert BoundingBoxIndex({}).intersecting((0, 0, 0, 0)) == set()


@pytest.mark.parametrize('jobs', [1, 2])
def test_preparation_metrics_and_bridge_artifacts(tmp_path, jobs):
    build_regional_site(_dataset(), tmp_path, default_web_dir(),
                        wikidata_ids=['QTEST'], jobs=jobs)
    metrics = json.loads((tmp_path / 'build-metrics.json').read_text())
    phases = metrics['rivers'][0]['preparation_phase_seconds']
    assert set(phases) == {'subset_seconds', 'links_seconds', 'fingerprint_seconds', 'subset_stages_seconds'}
    assert all(value >= 0 for key, value in phases.items() if key != "subset_stages_seconds")
    assert all(value >= 0 for value in phases["subset_stages_seconds"].values())
    river = json.loads((tmp_path / 'rivers/QTEST/river.json').read_text())
    assert any(e['osm_id'] == 181726041 for e in river['events'])
