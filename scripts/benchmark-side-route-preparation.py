#!/usr/bin/env python3
"""Compare per-group JSON route preparation with borrowed indexes in one worker."""
import argparse
import hashlib
import json
from pathlib import Path
import statistics
import time

from flussdiagramme.osm import OsmDataset, OsmNode, OsmWay
from flussdiagramme.worker_session import RustWorkerSession, model_configuration


def dataset(groups, inner_nodes=6):
    data = OsmDataset()
    main_count = 3*groups+3
    for node in range(1, main_count+1):
        data.nodes[node] = OsmNode(node, 10.+node*0.0001, 51.)
    data.ways[1] = OsmWay(1, list(range(1, main_count+1)),
                         {'waterway': 'river', 'wikidata': 'QMAIN', 'name': 'Main'})
    for group in range(groups):
        start = 2+3*group
        nodes = [start]
        for offset in range(inner_nodes):
            node = main_count+1+group*inner_nodes+offset
            fraction = (offset+1)/(inner_nodes+1)
            data.nodes[node] = OsmNode(node, 10.+(start+2*fraction)*0.0001,
                                      51.+0.0001)
            nodes.append(node)
        nodes.append(start+2)
        data.ways[1000+group] = OsmWay(1000+group, nodes,
            {'waterway': 'stream', 'name': f'Side {group}'})
    return data


def operation(reuse, *, save_as='result', sum_mode=None):
    config = model_configuration('side_networks')
    if reuse is not None:
        config['reuse_routes'] = reuse
    if sum_mode is not None:
        config['sum_mode'] = sum_mode
    return {'op': 'dataset_model_side_networks', 'key': 'data',
            'model_key': 'prefix', 'save_as': save_as, 'configuration': config}


def measure(worker, groups, repeats):
    timings = {'per_group_json': [], 'prepared_borrowed': []}
    with RustWorkerSession(worker) as session:
        session.import_dataset('data', dataset(groups))
        session.dataset_model_start('data', 'QMAIN', save_as='prefix')
        session.dataset_model_transfers('data', 'prefix', save_as='prefix')
        source = session.get('prefix')
        expected = None
        # Warm both paths, then alternate order. Retrieval/comparison/cleanup is
        # outside the timer; only the complete native side_networks call is timed.
        for repetition in range(repeats+1):
            for reuse in ([False, True] if repetition % 2 == 0 else [True, False]):
                started = time.perf_counter()
                session.operation(operation(reuse))
                elapsed = time.perf_counter()-started
                actual = session.get('result')
                if expected is None:
                    expected = actual
                assert actual == expected
                assert len(actual['side_network_branches']) == groups
                session.drop('result')
                if repetition:
                    timings['prepared_borrowed' if reuse else 'per_group_json'].append(elapsed)
        assert session.get('prefix') == source
    medians = {key: statistics.median(values) for key, values in timings.items()}
    return {'groups': groups, 'outputs_equal': True, 'samples_seconds': timings,
            'median_seconds': medians,
            'speedup': medians['per_group_json']/medians['prepared_borrowed']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--worker', required=True, type=Path)
    parser.add_argument('--groups', type=int, nargs='+', default=[1, 16, 64, 128])
    parser.add_argument('--repeats', type=int, default=5)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    if args.repeats < 1 or any(n < 1 or n > 1024 for n in args.groups):
        parser.error('repeats must be positive; groups must be in 1..1024')
    worker = args.worker.resolve(strict=True)
    digest = hashlib.sha256()
    with worker.open('rb') as stream:
        for block in iter(lambda: stream.read(1024*1024), b''):
            digest.update(block)
    rows = []
    for groups in args.groups:
        row = measure(str(worker), groups, args.repeats)
        rows.append(row)
        print(json.dumps(row), flush=True)
    report = {'schema_version': 1, 'scope': 'complete native side_networks operation; synthetic independent returning side routes',
              'worker_sha256': digest.hexdigest(), 'repeats': args.repeats, 'cases': rows}
    with args.output.open('x', encoding='utf-8') as stream:
        json.dump(report, stream, indent=2); stream.write('\n')


if __name__ == '__main__':
    main()
