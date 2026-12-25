"""Bounded report selection and controlled same-binary A/B orchestration."""
import gzip
import importlib.util
import io
import json
import os
from pathlib import Path
import tempfile
import types
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('diagnose_side', Path(__file__).resolve().parents[1]/'scripts/diagnose-side-routes.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


def row(identity, seconds, **extra):
    return dict(river_id=identity, status='ok', phase_seconds={'side_networks': seconds}, **extra)


class Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def report(self, rows, **extra):
        path = self.root/'build.json'
        path.write_text(json.dumps(dict(schema_version=127, completed=True,
            dataset_counts={'nodes': 3}, structural_qa={'text': 'quotes " and \\ brackets ]}'},
            rivers=rows, **extra)))
        return path

    def test_select_windows_and_global_rank_deduplicated(self):
        result = m.choose(self.report([row('Q1', 1), row('Q2', 4), row('Q3', 3)]), [(1, 2)], 2)
        self.assertEqual([r['river_id'] for r in result['rivers']], ['Q2', 'Q3'])
        self.assertEqual(len(result['rivers'][0]['reasons']), 2)
        self.assertEqual(result['report_rows'], 3)

    def test_reused_failed_and_unmeasured_are_not_benchmark_candidates(self):
        rows = [row('Q1', 99, cache_status='reused'), row('Q2', 2),
                {'river_id': 'Q3', 'status': 'error'}, {'river_id': 'Q4', 'status': 'ok'}]
        result = m.choose(self.report(rows), [(1, 1)], 2)
        self.assertEqual([r['river_id'] for r in result['rivers']], ['Q2'])
        self.assertEqual(result['missing_windows'], [(1, 1)])

    def test_no_timed_jobs_rejected(self):
        with self.assertRaisesRegex(ValueError, 'no freshly'):
            m.choose(self.report([row('Q1', 2, cache_status='reused')]), [], 1)

    def test_gzip_and_unicode(self):
        source = self.report([row('Q1', 1)], extra='🦦')
        path = self.root/'report.json.gz'
        with gzip.open(path, 'wb') as stream:
            stream.write(source.read_bytes())
        self.assertEqual(m.choose(path, [], 1)['rivers'][0]['river_id'], 'Q1')

    def test_truncated_report_rejected(self):
        path = self.report([row('Q1', 1)])
        path.write_text(path.read_text()[:-8])
        with self.assertRaises(ValueError):
            m.choose(path, [], 1)

    def test_bad_identity_and_phase(self):
        for bad in [row('../bad', 1), row('Q1', -1), row('Q1', float('nan'))]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                m.choose(self.report([bad]), [], 1)

    def test_incomplete_and_wrong_schema(self):
        for key, value in [('completed', False), ('schema_version', 1)]:
            path = self.report([row('Q1', 1)])
            data = json.loads(path.read_text()); data[key] = value
            path.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                m.choose(path, [], 1)

    def test_skipped_section_spans_chunks_without_retaining(self):
        source = io.StringIO(json.dumps({'huge': ['\\"}'*50000], 'rivers': [row('Q1', 1)]}))
        reader = m.Reader(source)
        reader.expect('{'); self.assertEqual(reader.value(), 'huge'); reader.expect(':')
        self.assertIsNone(reader.value(False))
        self.assertLessEqual(len(reader.buffer), 65536)
        reader.expect(','); self.assertEqual(reader.value(), 'rivers')

    def test_selection_will_not_overwrite_output(self):
        path = self.report([row('Q1', 1)])
        output = self.root/'chosen.json'; output.write_text('keep')
        with self.assertRaises(FileExistsError):
            m.main(['select', '--build-report', str(path), '--output', str(output)])
        self.assertEqual(output.read_text(), 'keep')

    def test_duplicate_rivers_rejected(self):
        path = self.root/'duplicate.json'
        path.write_text('{"rivers":[],"rivers":[]}')
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            list(m.report_rows(path, {}))

    def test_memory_fields(self):
        stat = '1 (worker with spaces) '+ ' '.join(['0']*9+['17']+['0']*30)
        def read(path):
            return 'VmRSS:\t2048 kB\nVmHWM:\t4096 kB\nVmSwap:\t1024 kB\n' if str(path).endswith('/status') else stat
        with patch.object(Path, 'read_text', read):
            self.assertEqual(m.memory(1), dict(VmRSS_mib=2, VmHWM_mib=4, VmSwap_mib=1, major_faults=17))

    def test_trial_uses_fresh_worker_and_updates_one_model_in_place(self):
        instances = []
        class Worker:
            def __init__(self, *a, **kw):
                self.state = {'value': 1}; self.process = types.SimpleNamespace(pid=os.getpid())
                self.closed = False; instances.append(self)
            def __enter__(self): return self
            def __exit__(self, *a): self.closed = True
            def get(self, key): return self.state.copy()
            def stats(self): return {'retained_values': 0, 'retained_datasets': 0}
            def operation(self, request, **kw):
                self.request = request
                self.state['side'] = [1, 2]
            def __getattr__(self, key): return lambda *a, **kw: None
        module = types.ModuleType('flussdiagramme.worker_session')
        module.RustWorkerSession = Worker
        module.model_configuration = lambda stage: {'schema_version': 79}
        with patch.dict('sys.modules', {'flussdiagramme.worker_session': module}):
            first = m.trial('worker', 'subset', 'Q1', False, 1024, 10)
            phases = []
            second = m.trial('worker', 'subset', 'Q1', True, 1024, 10, phases=phases)
            self.assertEqual([p['phase'] for p in phases], ['import_subset', 'start', 'features',
                'connections', 'transfers', 'diagnostic_prefix_hash', 'side_networks',
                'diagnostic_side_hash', 'branches', 'finalize', 'diagnostic_final_hash',
                'release_model', 'release_dataset'])
        self.assertEqual(first['final_sha256'], second['final_sha256'])
        self.assertEqual(second['store_after_release'], {'retained_values': 0, 'retained_datasets': 0})
        self.assertIsNone(first['store_after_release'])
        self.assertEqual(len(instances), 2)
        self.assertTrue(all(x.closed for x in instances))
        self.assertEqual(instances[0].request['save_as'], 'prefix')
        self.assertFalse(instances[0].request['configuration']['reuse_routes'])
        self.assertTrue(instances[1].request['configuration']['reuse_routes'])


    def fake_run(self, *, mismatch=False, bad_counts=False):
        worker = self.root/'worker'; worker.write_text('binary')
        pbf = self.root/'input.pbf'; pbf.write_text('pbf')
        selection = self.root/'selection.json'
        selection.write_text(json.dumps({'rivers': [{'river_id': 'Q1'}],
            'source': {'dataset_counts': {'nodes': 3}}}))
        events = []
        class Worker:
            def __init__(self, *a, **kw): pass
            def __enter__(self): events.append('import'); return self
            def __exit__(self, *a): events.append('closed')
            def import_pbf(self, *a, **kw):
                return {'dataset_counts': {'nodes': 4 if bad_counts else 3}}
            def dataset_regional_index(self, *a, **kw): pass
            def dataset_regional_select(self, *a, **kw):
                return dict(node_ids=[1], way_ids=[2], relation_ids=[])
            def dataset_subset_file(self, key, path, **kw): path.write_text('subset')
        def trial(worker, subset, identity, reuse, *a):
            self.assertEqual(events[-1], 'closed')
            return dict(reuse_routes=reuse, seconds=1., prefix_sha256='same',
                side_sha256=str(reuse) if mismatch else 'same', final_sha256='same')
        module = types.ModuleType('flussdiagramme.worker_session')
        module.RustWorkerSession = Worker
        args = types.SimpleNamespace(selection=selection, worker=worker, pbf_input=pbf,
            osmium_command='osmium', work_dir=self.root/'work', native_cache_mib=128,
            timeout=10, runs=2)
        with patch.dict('sys.modules', {'flussdiagramme.worker_session': module}), \
                patch.object(m.shutil, 'which', return_value=str(worker)), patch.object(m, 'trial', trial):
            if mismatch or bad_counts:
                with self.assertRaisesRegex(ValueError, 'mismatch|counts differ'):
                    m.run(args)
            else:
                m.run(args)
        return json.loads((args.work_dir/'comparison.json').read_text())

    def test_run_alternates_pairs_after_region_exit(self):
        result = self.fake_run()
        self.assertTrue(result['completed'])
        self.assertEqual([r['reuse_routes'] for r in result['runs']], [False, True, True, False])
        self.assertTrue(result['summary'][0]['models_equal'])

    def test_mismatch_preserves_incomplete_report(self):
        result = self.fake_run(mismatch=True)
        self.assertFalse(result['completed'])
        self.assertIn('mismatch', result['error'])
        self.assertEqual(len(result['runs']), 2)

    def test_changed_dataset_rejected_before_trial(self):
        result = self.fake_run(bad_counts=True)
        self.assertFalse(result['completed'])
        self.assertEqual(result['runs'], [])


    def test_phase_failure_records_memory_and_reraises(self):
        records = []
        session = types.SimpleNamespace(process=types.SimpleNamespace(pid=os.getpid()))
        with self.assertRaisesRegex(ValueError, 'broken'):
            m.phase_call(session, records, 'features', lambda: (_ for _ in ()).throw(ValueError('broken')))
        self.assertEqual(records[0]['status'], 'error')
        self.assertEqual(records[0]['phase'], 'features')
        self.assertIn('after', records[0]['memory'])

    def test_batch_context_uses_timing_overlap_not_just_membership(self):
        def timed(identity, start, end, **extra):
            return row(identity, 1, parallel=dict(started_seconds=start, finished_seconds=end), **extra)
        path = self.report([timed('Q1', 0, 2), timed('Q2', 1, 3), timed('Q3', 3, 4),
                            timed('Q4', 0, 2, cache_status='reused')], batch_size=4, workers=4)
        selection = dict(report_sha256=m.digest(path), rivers=[dict(river_id='Q1', position=1)])
        result = m.batch_context(path, selection)
        peers = result['targets'][0]['peers']
        self.assertEqual([p['overlaps_target'] for p in peers], [True, False, None])
        self.assertEqual(result['targets'][0]['batch'], 1)
        selection['report_sha256'] = 'changed'
        with self.assertRaisesRegex(ValueError, 'does not match'):
            m.batch_context(path, selection)

    def test_batch_boundary_does_not_include_next_batch(self):
        path = self.report([row('Q'+str(i), 1) for i in range(1, 7)], batch_size=2)
        selection = dict(report_sha256=m.digest(path), rivers=[dict(river_id='Q2', position=2)])
        self.assertEqual([r['river_id'] for r in m.batch_context(path, selection)['targets'][0]['peers']], ['Q1'])

    def phase_profile(self, *, tamper=False, mismatch=False, fail=False, new_worker=False, allow=False):
        worker = self.root/'worker'; worker.write_text('binary')
        subset = self.root/'Q1.json'; subset.write_text('subset')
        previous = self.root/'comparison.json'
        hashes = dict(prefix_sha256='a', side_sha256='b', final_sha256='c')
        previous.write_text(json.dumps(dict(completed=True,
            inputs_sha256={str(worker.resolve()): m.digest(worker)}, subset_sha256={'Q1': m.digest(subset)},
            selection={'rivers': [{'river_id': 'Q1', 'position': 1}]},
            runs=[dict(river_id='Q1', **hashes)])))
        if tamper: subset.write_text('changed')
        if new_worker: worker.write_text('new binary')
        args = types.SimpleNamespace(previous=previous, worker=worker, build_report=None,
            output_dir=self.root/'profile', native_cache_mib=128, timeout=10, allow_worker_change=allow)
        def trial(*a, phases):
            phases.append(dict(phase='import_subset', status='ok'))
            if fail: raise ValueError('stage failed')
            return dict(hashes, final_sha256='wrong' if mismatch else 'c')
        with patch.object(m, 'trial', trial):
            if tamper or mismatch or fail or (new_worker and not allow):
                with self.assertRaises(ValueError): m.profile(args)
            else: m.profile(args)
        if tamper or (new_worker and not allow):
            self.assertFalse(args.output_dir.exists())
            return
        return json.loads((args.output_dir/'phases.json').read_text())

    def test_new_worker_requires_explicit_opt_in(self):
        self.phase_profile(new_worker=True)

    def test_new_worker_still_checks_model_hashes(self):
        result = self.phase_profile(new_worker=True, allow=True, mismatch=True)
        self.assertFalse(result['completed'])
        self.assertTrue(result['worker_changed'])
        self.assertNotEqual(result['worker_sha256'], result['previous_worker_sha256'])

    def test_new_worker_opt_in_preserves_previous_hash(self):
        result = self.phase_profile(new_worker=True, allow=True)
        self.assertTrue(result['completed'])
        self.assertTrue(result['worker_changed'])

    def test_profile_reuses_verified_subsets_and_compares_old_hashes(self):
        result = self.phase_profile()
        self.assertTrue(result['completed'])
        self.assertTrue(result['runs'][0]['models_equal_previous'])

    def test_profile_rejects_tampered_subset_before_output(self):
        self.phase_profile(tamper=True)

    def test_profile_mismatch_keeps_incomplete_result(self):
        result = self.phase_profile(mismatch=True)
        self.assertFalse(result['completed'])
        self.assertIn('mismatch', result['error'])

    def test_profile_stage_error_keeps_partial_phases(self):
        result = self.phase_profile(fail=True)
        self.assertFalse(result['completed'])
        self.assertEqual(result['runs'][0]['phases'][0]['phase'], 'import_subset')


    def repeated_profile(self, failure=None):
        worker = self.root/'worker'; worker.write_text('binary')
        ids = ['Q1', 'Q2']
        for identity in ids:
            (self.root/(identity+'.json')).write_text(identity)
        previous = self.root/'comparison.json'
        hashes = dict(prefix_sha256='a', side_sha256='b', final_sha256='c')
        previous.write_text(json.dumps(dict(completed=True,
            inputs_sha256={str(worker.resolve()): m.digest(worker)},
            subset_sha256={i: m.digest(self.root/(i+'.json')) for i in ids},
            selection={'rivers': [dict(river_id=i) for i in ids]},
            runs=[dict(river_id=i, **hashes) for i in ids])))
        instances, seen = [], []
        class Worker:
            def __init__(self, *a, **kw):
                self.closed = False
                instances.append(self)
            def __enter__(self): return self
            def __exit__(self, *a): self.closed = True
        module = types.ModuleType('flussdiagramme.worker_session')
        module.RustWorkerSession = Worker
        def trial(worker, subset, identity, *a, phases, session):
            self.assertIs(session, instances[0])
            self.assertFalse(session.closed)
            seen.append(identity)
            phases.append(dict(phase='start', status='ok'))
            if failure == 'stage' and len(seen) == 3:
                raise ValueError('stage failed')
            counts = dict.fromkeys(('retained_values', 'retained_datasets',
                'retained_area_indices', 'retained_regional_indices', 'retained_json_bytes',
                'retained_dataset_estimated_bytes', 'retained_area_index_estimated_bytes',
                'retained_regional_index_estimated_bytes'), 0)
            if failure == 'store' and len(seen) == 3: counts['retained_values'] = 1
            result = dict(hashes, store_after_release=counts, worker_pid=123)
            if failure == 'hash' and len(seen) == 3: result['final_sha256'] = 'wrong'
            return result
        args = types.SimpleNamespace(previous=previous, worker=worker, build_report=None,
            output_dir=self.root/'repeat', native_cache_mib=128, timeout=10,
            allow_worker_change=False, repeat_in_worker=3)
        with patch.dict('sys.modules', {'flussdiagramme.worker_session': module}), patch.object(m, 'trial', trial):
            if failure:
                with self.assertRaises(ValueError): m.profile(args)
            else: m.profile(args)
        self.assertEqual(len(instances), 1)
        self.assertTrue(instances[0].closed)
        result = json.loads((args.output_dir/'phases.json').read_text())
        self.assertEqual(result['completed'], not bool(failure))
        return result, seen

    def test_repeat_uses_one_worker_and_selection_order(self):
        result, seen = self.repeated_profile()
        self.assertEqual(seen, ['Q1', 'Q2']*3)
        self.assertEqual([r['round'] for r in result['runs']], [1, 1, 2, 2, 3, 3])
        self.assertTrue(all(r['models_equal_previous'] for r in result['runs']))

    def test_repeat_rejects_retained_store(self):
        result, seen = self.repeated_profile('store')
        self.assertEqual(len(seen), 3)
        self.assertIn('Store not empty', result['error'])

    def test_repeat_checks_hashes_after_first_round(self):
        result, seen = self.repeated_profile('hash')
        self.assertEqual(len(seen), 3)
        self.assertIn('model mismatch', result['error'])

    def test_repeat_failure_closes_worker_and_saves_partial_phase(self):
        result, seen = self.repeated_profile('stage')
        self.assertEqual(len(seen), 3)
        self.assertEqual(result['runs'][-1]['phases'][0]['phase'], 'start')

    def test_repeat_rejects_invalid_round_count_before_io(self):
        for count in (0, 1, 21):
            with self.subTest(count=count), self.assertRaisesRegex(ValueError, '2..20'):
                m.profile(types.SimpleNamespace(repeat_in_worker=count))

    def test_shared_hash_normalizes_only_import_revision(self):
        def session(revision, content):
            return types.SimpleNamespace(get=lambda key: dict(
                dataset_snapshot=dict(revision=revision, counts={'nodes': 2}),
                model=content))
        baseline = m.state_hash(session(1, 'original'), 'model')
        self.assertEqual(baseline, m.state_hash(session(3, 'original'), 'model', normalize_revision=True))
        self.assertNotEqual(baseline, m.state_hash(session(3, 'changed'), 'model', normalize_revision=True))
        self.assertNotEqual(baseline, m.state_hash(session(3, 'original'), 'model'))
        for revision in (None, True, 0, '1'):
            with self.subTest(revision=revision), self.assertRaises(ValueError):
                m.state_hash(session(revision, 'original'), 'model', normalize_revision=True)


if __name__ == '__main__':
    unittest.main()
