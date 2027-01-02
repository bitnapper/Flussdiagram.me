"""Direct Rust execution connects PBF, bounded models and publication files."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import pytest
from flussdiagramme.osm import OsmDataset
from flussdiagramme.structural_qa_rust import decode as decode_structural_qa
from flussdiagramme.worker_session import RustWorkerSession
from test_graph_rust import worker, osmium, pbf_fixtures, reference
from test_native_regional_driver import data

def execute(worker, plan, env=None):
    return subprocess.run([worker,'--build-rivers'],input=json.dumps(plan),
        capture_output=True,text=True,timeout=120,env=env)

def checked(process, output, expected_exit=0):
    assert process.returncode == expected_exit, process.stderr
    report=json.loads(process.stdout)
    assert report == json.loads((output/'build-report.json').read_text())
    assert report['schema_version']==127 and report['completed']
    assert all(value==0 for value in report['retained_after'].values())
    assert set(p.name for p in output.iterdir())=={'rivers','build-report.json','.native-build.json','.native-build.lock'}
    for row in report['rivers']:
        if row['status']=='error':
            assert not (output/'rivers'/row['river_id']).exists()
            continue
        assert len(row['files'])==3
        for file in row['files']:
            content=(output/file['path']).read_bytes()
            assert len(content)==file['bytes']
            assert hashlib.sha256(content).hexdigest()==file['sha256']
    return report


def test_isolated_import_budgets_paged_coordinates_before_retaining(worker, osmium, tmp_path):
    import sys

    config = tmp_path / "runtime.json"
    script = Path(__file__).resolve().parents[1] / "scripts/create-native-runtime-config.py"
    subprocess.run([sys.executable, script, config], check=True)
    # The full coordinate file plus way references exceeds 3 MiB. The page
    # index and references fit, even during the regional handoff.
    source = reference.load_case("simple_river.json").to_overpass_json()
    for i in range(125):
        ids = list(range(100000 + i * 1000, 101000 + i * 1000))
        source["elements"].extend(
            dict(type="node", id=n, lon=12 + i / 1000, lat=49 + (n % 1000) / 10000)
            for n in ids
        )
        source["elements"].append(dict(type="way", id=500000 + i, nodes=ids, tags={"waterway": "stream"}))
    pbf = pbf_fixtures.make_pbf(source, tmp_path / "paged.pbf", osmium)
    output = tmp_path / "output"
    result = subprocess.run(
        [worker, "--native-build", "--runtime-config", config, "--osmium-command", osmium,
         "--pbf-input", pbf, "--native-cache-mib", "3", "--workers", "1",
         "--river-id", "QTEST", "--output", output],
        env={**os.environ, "FLUSSDIAGRAMME_REGIONAL_ARCHIVE": "1", "FLUSSDIAGRAMME_REGION_PROCESS": "1",
             "FLUSSDIAGRAMME_MAPPED_NODES": "1"},
        capture_output=True, text=True, timeout=120,
    )
    assert result.returncode == 0, result.stderr
    assert "regional node membership: 125005 records" in result.stderr
    assert "isolated region-import process exited" in result.stderr
    report = json.loads((output / "build-report.json").read_text())
    assert report["summary"]["rendered"] == 1
    assert not any(report["retained_after"].values())


def test_regional_budget_drops_temporary_geos_tree_after_paging(worker, osmium, tmp_path):
    import sys

    config = tmp_path / "runtime.json"
    script = Path(__file__).resolve().parents[1] / "scripts/create-native-runtime-config.py"
    subprocess.run([sys.executable, script, config], check=True)
    source = reference.load_case("simple_river.json").to_overpass_json()
    # Disconnected bridges exercise the spatial index without enlarging QTEST.
    source["elements"].extend([
        dict(type="node", id=90001, lon=15, lat=49),
        dict(type="node", id=90002, lon=15, lat=49.01),
    ])
    source["elements"].extend(
        dict(type="way", id=100000 + i, nodes=[90001, 90002], tags={"waterway": "stream", "bridge": "yes"})
        for i in range(5000)
    )
    pbf = pbf_fixtures.make_pbf(source, tmp_path / "bridges.pbf", osmium)
    output = tmp_path / "output"
    result = subprocess.run(
        [worker, "--native-build", "--runtime-config", config, "--osmium-command", osmium,
         "--pbf-input", pbf, "--native-cache-mib", "6", "--workers", "1",
         "--river-id", "QTEST", "--output", output],
        env={**os.environ, "FLUSSDIAGRAMME_REGIONAL_ARCHIVE": "1", "FLUSSDIAGRAMME_REGION_PROCESS": "1",
             "FLUSSDIAGRAMME_MAPPED_NODES": "1"},
        capture_output=True, text=True, timeout=120,
    )
    assert result.returncode == 0, result.stderr
    assert "regional spatial index: 5000 entries in 50 pages" in result.stderr
    report = json.loads((output / "build-report.json").read_text())
    assert report["summary"]["rendered"] == 1
    assert not any(report["retained_after"].values())


@pytest.mark.parametrize("overlap", [False, True])
def test_mapped_coordinates_match_heap(worker, osmium, tmp_path, overlap):
    import sys
    from test_native_regional_driver import artifacts

    config = tmp_path / "runtime.json"
    script = Path(__file__).resolve().parents[1] / "scripts/create-native-runtime-config.py"
    subprocess.run([sys.executable, script, config], check=True)
    source = pbf_fixtures.make_pbf(data().to_overpass_json(), tmp_path / "input.pbf", osmium)
    args = [worker, "--native-build", "--runtime-config", config, "--osmium-command", osmium,
            "--workers", "2", "--river-id", "QTEST", "--river-id", "QOTHER",
            "--pbf-input", source]
    if overlap:
        args += ["--pbf-input", source]
    snapshots = []
    for mode, archive, isolated, region, shared in (
        "00000", "10000", "11000", "11101", "11010", "11110", "11111"
    ):
        output = tmp_path / (mode + archive + isolated + region + shared)
        native = mode == "1" and isolated == "1"
        handoff = archive == "1" and (region == "1" or isolated == "0")
        staged = mode == "1" and not native and (archive, isolated, region) != ("1", "0", "0")
        result = subprocess.run(
            [*args, "--waterbodies", "--publication", "--publication-bbox",
             "9.99,50.004,10.01,50.006", "--output", output], capture_output=True, text=True, timeout=120,
            env={**os.environ, "FLUSSDIAGRAMME_MAPPED_NODES": mode,
                 "FLUSSDIAGRAMME_FINALIZATION_ARCHIVE": "1" if handoff else "0",
                 "FLUSSDIAGRAMME_STAGE_PBF": "1" if staged else "0",
                 "FLUSSDIAGRAMME_NATIVE_PBF": "1" if native else "0",
                 "FLUSSDIAGRAMME_SHARED_PBF": shared,
                 "FLUSSDIAGRAMME_REGIONAL_ARCHIVE": archive,
                 "FLUSSDIAGRAMME_NATIVE_TRACE_MEMORY": region,
                 "FLUSSDIAGRAMME_TRACE_ARCHIVE_TARGETS": isolated,
                 "FLUSSDIAGRAMME_BATCH_PROCESS": isolated,
                 "FLUSSDIAGRAMME_REGION_PROCESS": region},
        )
        assert result.returncode == 0, result.stderr
        traces = (
            json.loads(line.removeprefix("Rust: memory trace "))
            for line in result.stderr.splitlines()
            if line.startswith("Rust: memory trace ")
        )
        checkpoints = [
            row for row in traces if row["event"].startswith(
                ("regional_selection_", "regional_signature_", "regional_records_")
            )
        ]
        if region == isolated == "1":
            assert [row["event"] for row in checkpoints] == [
                "regional_selection_begin", "regional_selection_ready",
                "regional_signature_ready", "regional_records_written",
            ]
            assert {row["details"]["position"] for row in checkpoints} == {1}
            assert len({row["river_id"] for row in checkpoints}) == 1
        else:
            assert not checkpoints
        assert ("isolated batch process exited" in result.stderr) == (isolated == "1")
        assert ("isolated region process exited" in result.stderr) == (region == "1")
        assert ("isolated region-import process exited" in result.stderr) == (region == "1")
        if region == "1":
            assert (result.stderr.index("regional import handoff complete")
                    < result.stderr.index("isolated region-import process exited")
                    < result.stderr.index("regional index input restored")
                    < result.stderr.index("preparing regional index"))
        if region == isolated == "1":
            assert result.stderr.index("isolated region process exited") < result.stderr.index("isolated batch process started")
        assert (result.stderr.index("finalization catalogue completed")
                < result.stderr.index("isolated catalogue process exited")
                < result.stderr.index("finalization site_reload started")
                < result.stderr.index("finalization catalogue_tiles started"))
        assert not list(output.glob(".flussdiagramme-build-*"))
        imports = 1 if handoff else 2
        assert ("regional snapshot restored" in result.stderr) == handoff
        assert not list(tmp_path.glob(".regional-snapshot-*"))
        assert result.stderr.count("regional node table:") == (imports if mode == "1" else 0)
        files = imports * (2 if overlap else 1)
        assert result.stderr.count("osmium filter exited; decoding staged PBF") == (files if staged else 0)
        prefiltered = region == shared == "1"
        assert ("isolated shared-pbf process exited" in result.stderr) == prefiltered
        if prefiltered:
            assert (result.stderr.index("isolated shared-pbf process exited")
                    < result.stderr.index("isolated region-import process started"))
            assert "isolated areas process started" not in result.stderr
        scans = files if native else 0
        if prefiltered:
            scans += 2 if overlap else 1
        assert result.stderr.count("native PBF selection:") == scans
        catalogue = json.loads((output / "site/catalogue.geojson").read_text())
        ids = {f["properties"].get("wikidata_id") for f in catalogue["features"]}
        assert "QTEST" in ids and "QOTHER" not in ids
        assert ("regional archive ready:" in result.stderr) == (archive == "1")
        report = json.loads((output / "build-report.json").read_text())
        assert report["summary"]["rendered"] == 2
        assert not any(report["retained_after"].values())
        snapshots.append(artifacts(output))
    assert snapshots[0] and all(snapshot == snapshots[0] for snapshot in snapshots)


@pytest.mark.parametrize("case", ["relation", "hole", "boundary", "touch", "way", "missing_outer", "overlap"])
def test_area_archive_matches_resident_polygons(worker, osmium, tmp_path, case):
    import sys
    from test_native_regional_driver import artifacts
    from test_native_river_areas import dataset

    config = tmp_path / "runtime.json"
    script = Path(__file__).resolve().parents[1] / "scripts/create-native-runtime-config.py"
    subprocess.run([sys.executable, script, config], check=True)
    source = pbf_fixtures.make_pbf(dataset(case).to_overpass_json(), tmp_path / "input.pbf", osmium)
    inputs = ["--pbf-input", source]
    if case == "overlap":
        inputs *= 2
    snapshots = []
    for mode, process, shared in (("0", "0", "0"), ("1", "0", "0"),
                                  ("1", "1", "0"), ("1", "1", "1")):
        output = tmp_path / (mode + process + ("-shared" if shared == "1" else ""))
        result = subprocess.run(
            [worker, "--native-build", "--runtime-config", config, "--osmium-command", osmium,
             "--areas", "--river-id", "QTEST", *inputs, "--output", output],
            capture_output=True, text=True, timeout=120,
            env={**os.environ, "FLUSSDIAGRAMME_AREA_ARCHIVE": mode,
                 "FLUSSDIAGRAMME_AREA_PROCESS": process,
                 "FLUSSDIAGRAMME_SHARED_PBF": shared,
                 "FLUSSDIAGRAMME_NATIVE_PBF": shared},
        )
        assert result.returncode == 0, result.stderr
        report = json.loads((output / "build-report.json").read_text())
        assert ("shared PBF prepared" in result.stderr) == (shared == "1")
        assert ("isolated shared-pbf process exited" in result.stderr) == (shared == "1")
        if shared == "1":
            assert result.stderr.index("isolated shared-pbf process exited") < result.stderr.index(
                "isolated areas process started"
            )
        assert ("isolated areas process exited" in result.stderr) == (process == "1")
        if process == "1":
            assert result.stderr.index("isolated areas process exited") < result.stderr.index("PBF import started")
        assert ("boundary archive:" in result.stderr) == (mode == "1")
        if case != "missing_outer":
            assert ("mapped boundary nodes:" in result.stderr) == (mode == "1")
        assert report["summary"]["rendered"] == 1
        assert not any(report["retained_after"].values())
        snapshots.append(artifacts(output))
    assert snapshots[0] and all(item == snapshots[0] for item in snapshots[1:])
    if case == "relation":
        assert b"Q20" in (tmp_path / "11/rivers/QTEST/river.json").read_bytes()


def test_main_edge_failure_categories(worker, osmium, tmp_path):
    import sys

    config = tmp_path / 'runtime.json'
    script = Path(__file__).resolve().parents[1] / 'scripts/create-native-runtime-config.py'
    subprocess.run([sys.executable, script, config], check=True)
    elements = data().to_overpass_json()['elements']
    elements.extend([
        dict(type='node', id=800001, lon=11, lat=50),
        dict(type='node', id=800002, lon=11.2, lat=50),
        dict(type='way', id=800012, nodes=[800001, 800002],
             tags={'man_made': 'pipeline', 'substance': 'water'}),
        dict(type='way', id=800013, nodes=[800001, 800001], tags={'waterway': 'stream'}),
        dict(type='way', id=800014, nodes=[800002, 899999], tags={'waterway': 'river'}),
    ])
    for i in range(1, 5):
        elements.append(dict(type='relation', id=800020 + i,
                             tags={'type': 'waterway', 'wikidata': f'Q{i}', 'name': f'Test {i}'},
                             members=[dict(type='way', ref=800010 + i, role='main_stream')]))
    source = pbf_fixtures.make_pbf({'elements': elements}, tmp_path / 'input.pbf', osmium)
    out = tmp_path / 'out'
    ids = ['QTEST', 'Q1', 'Q2', 'Q3', 'Q4']
    args = [worker, '--native-build', '--runtime-config', config, '--osmium-command', osmium,
            '--workers', '2', '--pbf-input', source, '--output', out, '--cli-report', 'summary']
    for river in ids:
        args.extend(['--river-id', river])
    result = subprocess.run(args, capture_output=True, text=True, timeout=120)
    assert result.returncode == 2, result.stderr
    report = json.loads((out / 'build-report.json').read_text())
    assert report['summary']['rendered'] == 1
    assert report['summary']['failed'] == 4
    for view in (report, json.loads(result.stdout)):
        assert view['failure_counts'] == {
            'incomplete_extract': 2, 'unsupported_waterway': 1, 'processing_error': 1}
        errors = {r['river_id']: r['error'] for r in view['rivers'] if r['status'] == 'error'}
        assert {k: v['category'] for k, v in errors.items()} == {
            'Q1': 'incomplete_extract', 'Q2': 'unsupported_waterway',
            'Q3': 'processing_error', 'Q4': 'incomplete_extract'}
        assert all(e['message'] == 'No main-river edges were found' for e in errors.values())


def test_direct_build_releases_regional_data_before_model_batches(worker, osmium, tmp_path):
    import sys

    config = tmp_path / 'runtime.json'
    script = Path(__file__).resolve().parents[1] / 'scripts/create-native-runtime-config.py'
    subprocess.run([sys.executable, script, config], check=True)
    source = pbf_fixtures.make_pbf(data().to_overpass_json(), tmp_path / 'input.pbf', osmium)
    args = [worker, '--native-build', '--runtime-config', config, '--osmium-command', osmium,
            '--pbf-input', source, '--river-id', 'QTEST', '--river-id', 'QOTHER', '--workers', '2']
    snapshots = []
    for archive, region, batch in ('000', '100', '110', '111'):
        out = tmp_path / (archive + region + batch)
        env = {**os.environ, 'FLUSSDIAGRAMME_REGIONAL_ARCHIVE': archive,
               'FLUSSDIAGRAMME_REGION_PROCESS': region, 'FLUSSDIAGRAMME_BATCH_PROCESS': batch,
               'FLUSSDIAGRAMME_NATIVE_PBF': '1', 'FLUSSDIAGRAMME_SHARED_PBF': '1',
               'FLUSSDIAGRAMME_MAPPED_NODES': '1'}
        result = subprocess.run([*args, '--output', out], env=env, capture_output=True,
                                text=True, timeout=120)
        report = checked(result, out)
        assert report['summary']['rendered'] == 2
        assert 'finalization_pending' not in report
        assert 'isolated finalize process started' not in result.stderr
        assert ('regional archive ready:' in result.stderr) == (archive == '1')
        assert ('isolated shared-pbf process exited' in result.stderr) == (region == '1')
        if batch == '1':
            assert (result.stderr.index('isolated region process exited')
                    < result.stderr.index('isolated batch process started'))
        snapshots.append((report['dataset_counts'], report['structural_qa'],
                          [(r['river_id'], r['files']) for r in report['rivers']]))
    assert all(snapshot == snapshots[0] for snapshot in snapshots)


def test_native_memory_defaults_match_explicit_modes(worker, osmium, tmp_path):
    import sys
    from test_native_river_areas import dataset

    config = tmp_path / 'runtime.json'
    script = Path(__file__).resolve().parents[1] / 'scripts/create-native-runtime-config.py'
    subprocess.run([sys.executable, script, config], check=True)
    source = pbf_fixtures.make_pbf(dataset().to_overpass_json(), tmp_path / 'input.pbf', osmium)
    args = [worker, '--native-build', '--runtime-config', config, '--osmium-command', osmium,
            '--pbf-input', source, '--areas', '--publication', '--waterbodies', '--river-id', 'QTEST']
    flags = ('NATIVE_PBF', 'SHARED_PBF', 'FINALIZATION_ARCHIVE', 'REGION_PROCESS',
             'BATCH_PROCESS', 'AREA_PROCESS', 'AREA_ARCHIVE', 'MAPPED_NODES', 'REGIONAL_ARCHIVE')
    env = {k: v for k, v in os.environ.items() if not k.startswith('FLUSSDIAGRAMME_')}
    snapshots = []
    for mode in ('default', '1', '0'):
        out = tmp_path / mode
        overrides = {} if mode == 'default' else {'FLUSSDIAGRAMME_' + k: mode for k in flags}
        result = subprocess.run([*args, '--output', out], env={**env, **overrides},
                                text=True, capture_output=True, timeout=120)
        assert result.returncode == 0, result.stderr
        for marker in ('native PBF selection:', 'isolated shared-pbf process exited',
                       'isolated areas process exited', 'boundary archive:', 'regional node table:',
                       'isolated region process exited', 'regional archive ready:',
                       'isolated batch process exited', 'regional snapshot restored'):
            assert (marker in result.stderr) == (mode != '0'), (mode, marker)
        report = json.loads((out / 'build-report.json').read_text())
        assert not any(report['retained_after'].values())
        assert not list(out.glob('.flussdiagramme-build-*'))
        assert not list(tmp_path.glob('.regional-snapshot-*'))
        snapshots.append((report['dataset_counts'], report['rivers'][0]['files'],
                          (out / 'site/catalogue.geojson').read_bytes()))
    assert snapshots[0] == snapshots[1] == snapshots[2]


def test_regional_water_qa_includes_unassigned_polygons(worker, osmium, tmp_path):
    import sys

    config = tmp_path / 'runtime.json'
    script = Path(__file__).resolve().parents[1] / 'scripts/create-native-runtime-config.py'
    subprocess.run([sys.executable, script, config], check=True)
    elements = data().to_overpass_json()['elements']
    elements.extend([
        dict(type='node', id=800001, lon=11, lat=50),
        dict(type='node', id=800002, lon=11.2, lat=50),
        dict(type='node', id=800003, lon=11.2, lat=50.1),
        dict(type='way', id=800012, nodes=[800001, 800002, 800003, 800001], tags={'natural': 'water'}),
    ])
    source = pbf_fixtures.make_pbf({'elements': elements}, tmp_path / 'water.pbf', osmium)
    out = tmp_path / 'out'
    result = subprocess.run([worker, '--native-build', '--runtime-config', config, '--osmium-command', osmium,
                             '--all-rivers', '--workers', '1', '--pbf-input', source, '--output', out],
                            capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr
    report = json.loads((out / 'build-report.json').read_text())
    findings = decode_structural_qa(report['structural_qa'])
    assert any(f.code == 'missing_water_type' and f.osm_id == 800012 for f in findings)


def test_automatic_selection_skips_only_identified_non_targets(worker, osmium, tmp_path):
    import sys
    from flussdiagramme.native_build_output import overview

    config = tmp_path / 'runtime.json'
    script = Path(__file__).resolve().parents[1] / 'scripts/create-native-runtime-config.py'
    subprocess.run([sys.executable, script, config], check=True)
    elements = data().to_overpass_json()['elements']
    elements.extend([
        dict(type='node', id=800001, lon=11, lat=50),
        dict(type='node', id=800002, lon=11.2, lat=50),
        dict(type='node', id=800003, lon=11.2, lat=50.1),
    ])

    def way(ref, tags, nodes=None):
        elements.append(dict(type='way', id=ref, nodes=nodes or [800001, 800002], tags=tags))

    def relation(number, refs, **tags):
        members = [dict(type='way', ref=ref, role='outer' if tags.get('type') == 'multipolygon'
                        else 'main_stream') for ref in refs]
        elements.append(dict(type='relation', id=810000 + number, members=members,
                             tags={'type': 'waterway', 'wikidata': f'Q{number}', **tags}))

    way(800011, {'man_made': 'pipeline', 'substance': 'water'})
    way(800012, {'bridge': 'aqueduct'})
    way(800013, {'waterway': 'dam'}, [800001, 800002, 800003, 800001])
    way(800014, {'waterway': 'stream'}, [800001, 899999])
    way(800015, {'waterway': 'stream'}, [800001, 800001])
    way(800016, {'waterway': 'river'})
    way(800017, {'waterway': 'unknown'})
    way(800018, {'waterway': 'pressurised', 'man_made': 'pipeline', 'substance': 'water'})
    way(800019, {})
    relation(1, [899998], waterway='river')
    relation(2, [800011, 800012])
    relation(3, [800013], type='multipolygon', waterway='yes', natural='water', water='lake')
    relation(4, [800014])
    relation(5, [800015])
    relation(6, [899997, 800016])
    relation(7, [800017])
    relation(8, [800018])
    relation(9, [800019], waterway='stream')
    relation(10, [899996])
    source = pbf_fixtures.make_pbf({'elements': elements}, tmp_path / 'input.pbf', osmium)
    out = tmp_path / 'out'
    result = subprocess.run([worker, '--native-build', '--runtime-config', config,
                             '--osmium-command', osmium, '--all-rivers', '--exclude-river-id', 'Q10',
                             '--workers', '1', '--pbf-input', source, '--output', out,
                             '--cli-report', 'summary'], capture_output=True, text=True, timeout=120)
    assert result.returncode == 2, result.stderr
    report = json.loads((out / 'build-report.json').read_text())
    selected = report['selection']
    skipped = {r['river_id']: r['reason'] for r in selected['skipped']}
    assert skipped == {'Q1': 'skipped_incomplete_extract', 'Q2': 'skipped_water_supply',
                       'Q3': 'skipped_standing_water', 'Q4': 'skipped_incomplete_extract'}
    assert selected['excluded_river_ids'] == ['Q10']
    assert selected['available'] == len(selected['river_ids']) + 5
    assert [r['river_id'] for r in report['rivers']] == selected['river_ids']
    assert {'Q5', 'Q6', 'Q7', 'Q8', 'Q9'} <= set(selected['river_ids'])
    assert {r['river_id'] for r in report['rivers'] if r['status'] == 'error'} == {'Q5', 'Q7'}
    findings = decode_structural_qa(report['structural_qa'])
    assert {(f.wikidata_id, f.code, f.osm_id) for f in findings if f.severity == 'info'} == {
        (qid, code, 810000 + int(qid[1:])) for qid, code in skipped.items()
    }
    assert any(f.wikidata_id == 'Q1' and f.code == 'missing_main_relation_members' for f in findings)
    cli = json.loads(result.stdout)
    assert cli['summary']['failed'] == 2
    assert cli['summary']['skipped_incomplete_extract'] == 2
    assert any('Unvollständiger Datenausschnitt (2)' in line for line in overview(cli) if 'übersprungen' in line)
