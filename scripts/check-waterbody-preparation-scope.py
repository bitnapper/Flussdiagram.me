import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from riverfahrplan import connected_waterbodies_rust as native
from riverfahrplan import connected_waterbodies as water
from riverfahrplan.catalogue import build_catalogue
from riverfahrplan.regional import build_regional_site
from riverfahrplan.resources import default_web_dir
from test_waterbody_preparation_scope import add_unrelated_objects
from test_connected_waterbodies_rust import data

worker = str(Path('rust/catalogue-geometry/target/release/riverfahrplan-catalogue-geometry').resolve())
encode = lambda value: json.dumps(value, ensure_ascii=False, allow_nan=False).encode()
digest = lambda value: hashlib.sha256(encode(value)).hexdigest()
execute = native._execute
rows = []
for case, noise in [('base', False), ('relation', False), ('base', True), ('no_success', True)]:
    dataset, ids = data(case)
    if noise:
        add_unrelated_objects(dataset)
    catalogue = build_catalogue(dataset, ids)
    expected = water.prepare_waterbodies_python(dataset, catalogue, ids)
    requests = []
    outputs = []
    for mode in ('full', 'compact'):
        def capture(request, command, decoder):
            if mode == 'full':
                for way in request['ways']:
                    way['tags'] = dataset.ways[way['key']].tags
            requests.append({'bytes': len(encode(request)),
                             'counts': {key: len(request[key]) for key in ('nodes', 'ways', 'relations')}})
            return execute(request, command, decoder)
        with patch.object(native, '_execute', capture):
            if mode == 'full':
                with patch.object(native, '_preparation_dataset', lambda source, rivers: source):
                    result = native.prepare(dataset, catalogue, ids, backend='compare', rust_command=worker,
                                            reference=lambda: expected)
            else:
                result = native.prepare(dataset, catalogue, ids, backend='compare', rust_command=worker,
                                        reference=lambda: expected)
        outputs.append(digest(result))
    assert outputs[0] == outputs[1]
    rows.append({'case': case, 'unrelated_objects_added': noise,
                 'full': requests[0], 'compact': requests[1],
                 'request_reduction_percent': round(100 * (1 - requests[1]['bytes'] / requests[0]['bytes']), 3),
                 'ordered_result_sha256': outputs[0]})

sites = []
for case in ('base', 'relation', 'shared_tangent'):
    dataset, ids = data(case)
    add_unrelated_objects(dataset)
    with TemporaryDirectory() as directory:
        snapshots = []
        for mode in ('full', 'compact'):
            root = Path(directory) / mode
            def original_request(request, command, decoder):
                if request.get('mode') == 'prepare':
                    for way in request['ways']:
                        way['tags'] = dataset.ways[way['key']].tags
                return execute(request, command, decoder)
            with patch.object(native, '_execute', original_request if mode == 'full' else execute):
                if mode == 'full':
                    with patch.object(native, '_preparation_dataset', lambda source, rivers: source):
                        report = build_regional_site(dataset, root, default_web_dir(), wikidata_ids=ids,
                                                     model_backend='rust', rust_command=worker)
                else:
                    report = build_regional_site(dataset, root, default_web_dir(), wikidata_ids=ids,
                                                 model_backend='rust', rust_command=worker)
            assert report['summary']['failed_rivers'] == 0
            snapshots.append({str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
                              for p in root.rglob('*') if p.is_file()
                              and not p.name.startswith(('.', 'build-'))})
        assert snapshots[0] == snapshots[1]
        sites.append({'case': case, 'public_files': len(snapshots[0]),
                      'all_public_bytes_equal': True, 'files_sha256': snapshots[0]})

proof = {'schema_version': 1, 'date': '2026-10-19',
         'base_commit': '76ad2f91d6862555ed5da3f46bc530048796eabd',
         'worker_schema': 108, 'adapter_schema': 54,
         'worker_sha256': hashlib.sha256(Path(worker).read_bytes()).hexdigest(),
         'scope': 'synthetic inputs; no PBF acceptance or overall time/RSS measurement',
         'request_encoding': 'UTF-8 json.dumps(ensure_ascii=False, allow_nan=False), as in graph_rust._run; no process framing',
         'comparisons': rows, 'site_comparisons': sites,
         'site_exclusions': 'dot-prefixed basenames (private cache state) and build-* reports/metrics'}
path = Path('docs/migration-proofs/waterbody-preparation-scope-20261019.json')
path.parent.mkdir(parents=True, exist_ok=True)
path.write_text(json.dumps(proof, ensure_ascii=False, indent=2) + '\n')
print(json.dumps({'comparisons': rows, 'sites': [{k: v for k, v in s.items() if k != 'files_sha256'} for s in sites]}, indent=2))
