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
            def operation(self, request, **kw):
                self.request = request
                self.state['side'] = [1, 2]
            def __getattr__(self, key): return lambda *a, **kw: None
        module = types.ModuleType('riverfahrplan.worker_session')
        module.RustWorkerSession = Worker
        module.model_configuration = lambda stage: {'schema_version': 79}
        with patch.dict('sys.modules', {'riverfahrplan.worker_session': module}):
            first = m.trial('worker', 'subset', 'Q1', False, 1024, 10)
            second = m.trial('worker', 'subset', 'Q1', True, 1024, 10)
        self.assertEqual(first['final_sha256'], second['final_sha256'])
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
        module = types.ModuleType('riverfahrplan.worker_session')
        module.RustWorkerSession = Worker
        args = types.SimpleNamespace(selection=selection, worker=worker, pbf_input=pbf,
            osmium_command='osmium', work_dir=self.root/'work', native_cache_mib=128,
            timeout=10, runs=2)
        with patch.dict('sys.modules', {'riverfahrplan.worker_session': module}), \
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


if __name__ == '__main__':
    unittest.main()
