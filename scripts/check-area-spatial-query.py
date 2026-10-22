"""Compare identical held-area queries on two prebuilt workers (development helper)."""
import hashlib
import json
from pathlib import Path
import statistics
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'src'), str(ROOT / 'tests')]

from test_area_spatial_queries import sparse_dataset
from riverfahrplan.areas import AreaIndex
from riverfahrplan.osm import OsmNode
from riverfahrplan.worker_session import RustWorkerSession


def main():
    if len(sys.argv) != 3:
        raise SystemExit('usage: check-area-spatial-query.py BEFORE_BINARY AFTER_BINARY')
    dataset = sparse_dataset(5000)
    points = [(10 + (i % 100) * .02 + .005, 10 + .005) for i in range(100)]
    nodes = {i: OsmNode(i, *point) for i, point in enumerate([(-1, .5), (3, .5)])}
    reference = AreaIndex(dataset)
    expected = {
        'traversed_areas': reference.intersect(list(nodes), nodes),
        'junction_areas': [reference.containing_point(*p) for p in points],
    }
    results = []
    for binary in sys.argv[1:]:
        with RustWorkerSession(binary) as session:
            started = time.perf_counter()
            with AreaIndex(dataset, backend='rust', rust_command=session) as index:
                setup = time.perf_counter() - started
                samples = []
                for _ in range(4):
                    started = time.perf_counter()
                    actual = index.intersect_and_points(list(nodes), nodes, points)
                    samples.append(time.perf_counter() - started)
                    assert actual == expected
                results.append({
                    'binary': binary,
                    'setup_seconds': setup,
                    'query_seconds': samples,
                    'median_warm_seconds': statistics.median(samples[1:]),
                    'result_sha256': hashlib.sha256(json.dumps(actual, sort_keys=True).encode()).hexdigest(),
                })
    print(json.dumps({'polygons': len(reference.areas), 'queries_per_batch': 101,
                      'results': results}, indent=2))


if __name__ == '__main__':
    main()
