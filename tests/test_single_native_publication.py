"""Single-river publication transfers graph facts, not a NetworkX graph."""
from copy import deepcopy
import unittest
from unittest.mock import patch

from riverfahrplan import native_model
from riverfahrplan.model import RiverModel
from riverfahrplan.worker_session import RustWorkerSession


class Worker(RustWorkerSession):
    def __init__(self):
        self._closed = True
        self.calls = []
        self.fail_stage = None
        self.fail_drop = False
        model = RiverModel('Q1', 'Test', 1, 2, 1.0, [1, 2],
                           metadata={'terminal_parent_connection': None})
        self.response = {'schema_version': 87, 'river_id': 'Q1', 'model': model.as_dict(),
                         'graph': {'node_count': 2, 'edge_count': 1, 'main_way_ids': [10],
                                   'main_way_parts': None, 'main_edge_order': [[1, 2]]}}

    def import_dataset(self, key, dataset, **kwargs):
        self.calls.append(('import', key))

    def model_publication(self, key, river_id, **kwargs):
        self.calls.append(('publication', key, river_id))
        return deepcopy(self.response)

    def get(self, key, *, pointer=''):
        self.calls.append(('get', pointer))
        return deepcopy(self.response['model'] if pointer == '/model' else self.response['graph'])

    def drop(self, key):
        self.calls.append(('drop', key))
        if self.fail_drop:
            raise ValueError('drop failed')


def stage_method(stage):
    def call(self, *args, **kwargs):
        self.calls.append(('stage', stage))
        if self.fail_stage == stage:
            raise ValueError('stage failed')
    return call


for stage in ('start', 'features', 'connections', 'transfers', 'side_networks', 'branches', 'finalize'):
    setattr(Worker, 'dataset_model_' + stage, stage_method(stage))


class SingleNativePublicationTests(unittest.TestCase):
    def test_publication_never_fetches_or_decodes_full_graph(self):
        worker = Worker()
        with patch.object(native_model, '_decode', side_effect=AssertionError('graph decoded')):
            graph, model = native_model.native_model_result(None, 'Q1', rust_command=worker,
                                                           publication_graph=True)
        self.assertEqual((graph.node_count, graph.edge_count), (2, 1))
        self.assertEqual(graph.main_way_ids, {10})
        self.assertEqual(graph.main_edge_keys, {(1, 2)})
        self.assertEqual(model.wikidata_id, 'Q1')
        self.assertFalse(any(call[0] == 'get' for call in worker.calls))
        self.assertEqual(len([call for call in worker.calls if call[0] == 'stage']), 7)
        self.assertEqual(len([call for call in worker.calls if call[0] == 'drop']), 2)

    def test_caller_dataset_remains_owned_by_caller(self):
        worker = Worker()
        native_model.native_model_result(None, 'Q1', rust_command=worker,
                                         publication_graph=True, retained_dataset_key='caller')
        self.assertFalse(any(call[0] == 'import' for call in worker.calls))
        drops = [call[1] for call in worker.calls if call[0] == 'drop']
        self.assertEqual(len(drops), 1)
        self.assertNotIn('caller', drops)

    def test_invalid_publication_is_rejected_and_handles_released(self):
        for field, value in [('schema_version', 1), ('river_id', 'Q2'), ('graph', {})]:
            with self.subTest(field=field):
                worker = Worker()
                worker.response[field] = value
                with self.assertRaises(ValueError):
                    native_model.native_model_result(None, 'Q1', rust_command=worker, publication_graph=True)
                self.assertEqual(len([c for c in worker.calls if c[0] == 'drop']), 2)
        worker = Worker()
        worker.response['model']['wikidata_id'] = 'Q2'
        with self.assertRaisesRegex(ValueError, 'different river'):
            native_model.native_model_result(None, 'Q1', rust_command=worker, publication_graph=True)

    def test_original_error_survives_cleanup_failure(self):
        worker = Worker()
        worker.fail_stage = 'features'
        worker.fail_drop = True
        with self.assertRaisesRegex(ValueError, 'stage failed'):
            native_model.native_model_result(None, 'Q1', rust_command=worker, publication_graph=True)
        self.assertEqual(len([c for c in worker.calls if c[0] == 'drop']), 2)
        self.assertFalse(any(c[0] == 'publication' for c in worker.calls))

    def test_full_graph_api_remains_available(self):
        worker = Worker()
        sentinel = object()
        with patch.object(native_model, '_decode', return_value=sentinel) as decode:
            graph, model = native_model.native_model_result(None, 'Q1', rust_command=worker)
        self.assertIs(graph, sentinel)
        decode.assert_called_once()
        self.assertEqual([c[1] for c in worker.calls if c[0] == 'get'], ['/graph', '/model'])

    def test_model_only_api_still_omits_graph(self):
        worker = Worker()
        graph, model = native_model.native_model_result(None, 'Q1', rust_command=worker, include_graph=False)
        self.assertIsNone(graph)
        self.assertEqual([c[1] for c in worker.calls if c[0] == 'get'], ['/model'])

    def test_conflicting_options_fail_before_work(self):
        worker = Worker()
        with self.assertRaisesRegex(ValueError, 'include_graph'):
            native_model.native_model_result(None, 'Q1', rust_command=worker,
                                             include_graph=False, publication_graph=True)
        self.assertEqual(worker.calls, [])


if __name__ == '__main__':
    unittest.main()


def test_retained_model_lives_until_publication_finishes_and_cleans_up_errors():
    worker = Worker()
    with patch.object(native_model, '_restore', side_effect=AssertionError('model decoded')):
        with native_model.retained_native_model(None, 'Q1', rust_command=worker) as (session, key):
            assert session is worker
            assert key.startswith('native-model-')
            assert not any(c[0] in {'drop', 'get', 'publication'} for c in worker.calls)
    assert len([c for c in worker.calls if c[0] == 'drop']) == 2
    worker = Worker()
    worker.fail_drop = True
    try:
        with native_model.retained_native_model(None, 'Q1', rust_command=worker):
            raise RuntimeError('publication failed')
    except RuntimeError as error:
        assert str(error) == 'publication failed'
    else:
        raise AssertionError('publication failure was swallowed')
    assert len([c for c in worker.calls if c[0] == 'drop']) == 2
