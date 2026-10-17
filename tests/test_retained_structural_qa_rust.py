"""Retained structural QA preserves rules without a full OSM transport packet."""
import pytest

from riverfahrplan import qa, regional
from riverfahrplan.resources import default_web_dir
from riverfahrplan.worker_session import RustWorkerSession
from test_graph_rust import worker, osmium, pbf_fixtures, reference
from test_native_regional_driver import artifacts
from test_structural_qa_rust import CASES, data


@pytest.mark.parametrize('case', [c for c in CASES if c != 'unknown_type'])
@pytest.mark.parametrize('selected', [None, [], ['Q1'], ['R20'], ['missing']])
def test_retained_findings_match_python_and_standalone(case, selected, worker):
    dataset = data(case)
    expected = qa.collect_structural_qa_findings(dataset, selected)
    with RustWorkerSession(worker) as session:
        session.import_dataset('source', dataset)
        before = session.stats()
        assert session.dataset_structural_qa('source', selected) == expected
        assert session.stats() == before
        assert qa.collect_structural_qa_findings(dataset, selected,
            backend='rust', rust_command=session) == expected


@pytest.mark.parametrize('name,filename,identity,old', reference.CASES)
def test_frozen_retained_findings(name, filename, identity, old, worker):
    dataset = reference.load_case(filename, old)
    with RustWorkerSession(worker) as session:
        session.import_dataset('source', dataset)
        for selected in [None, [identity]]:
            assert session.dataset_structural_qa('source', selected) == qa.collect_structural_qa_findings(dataset, selected)


def test_read_only_errors_replacement_and_drop(worker):
    with RustWorkerSession(worker) as session:
        session.import_dataset('source', data('missing'))
        session.put('json', {})
        expected = session.dataset_structural_qa('source')
        before = session.stats()
        for operation in [
            {'op':'dataset_structural_qa', 'key':'unknown', 'selected_ids':None},
            {'op':'dataset_structural_qa', 'key':'json', 'selected_ids':None},
        ]:
            with pytest.raises(ValueError):
                session.operation(operation)
            assert session.stats() == before
            assert session.dataset_structural_qa('source') == expected
        session.import_dataset('source', data('empty'))
        assert session.dataset_structural_qa('source') == qa.collect_structural_qa_findings(data('empty'))
        session.drop('source')
        with pytest.raises(ValueError):
            session.dataset_structural_qa('source')
        assert session.stats()['retained_datasets'] == 0


@pytest.mark.parametrize('change', [{'selected_ids':[7]}, {'extra':True}])
def test_invalid_operation_schema_is_rejected(worker, change):
    with RustWorkerSession(worker) as session:
        session.import_dataset('source', data('base'))
        with pytest.raises(ValueError):
            session.operation({'op':'dataset_structural_qa', 'key':'source', 'selected_ids':None, **change})


def test_comparison_mismatch_frees_owned_handles(worker, tmp_path, monkeypatch):
    dataset = data('missing_node')
    before_data = dataset.to_overpass_json()
    monkeypatch.setattr(RustWorkerSession, 'dataset_structural_qa', lambda *args, **kwargs: [])
    with RustWorkerSession(worker) as session:
        session.put('caller', {'keep':True})
        before = session.stats()
        with pytest.raises(ValueError, match='structural QA mismatch'):
            regional.build_regional_site(dataset, tmp_path/'mismatch', default_web_dir(),
                wikidata_ids=['Q1'], jobs=1, model_backend='native', regional_backend='native',
                structural_qa_backend='compare', rust_command=session)
        assert session.stats() == before
        assert session.get('caller') == {'keep':True}
    assert dataset.to_overpass_json() == before_data


@pytest.mark.parametrize('backend', ['rust', 'compare'])
@pytest.mark.parametrize('filename,identity', [
    ('simple_river.json', 'QTEST'),
    ('graph_contract_edges.json', 'R100'),
    ('muehlengraben_terminal_and_lake.json', 'Q89992007'),
])
def test_regional_retained_qa_avoids_legacy_packet(filename, identity, backend, worker, tmp_path, monkeypatch):
    dataset = reference.load_case(filename)
    expected = regional.build_regional_site(dataset, tmp_path/'python', default_web_dir(),
        wikidata_ids=[identity], jobs=1)
    from riverfahrplan import structural_qa_rust
    def forbidden(*args, **kwargs):
        raise AssertionError('full structural QA transport packet used')
    monkeypatch.setattr(structural_qa_rust, '_run', forbidden)
    with RustWorkerSession(worker) as session:
        before = session.stats()
        actual = regional.build_regional_site(dataset, tmp_path/'native', default_web_dir(),
            wikidata_ids=[identity], jobs=1, model_backend='native', regional_backend='native',
            structural_qa_backend=backend, rust_command=session)
        assert actual['qa'] == expected['qa']
        assert actual['summary'] == expected['summary']
        assert session.stats() == before
    assert artifacts(tmp_path/'native') == artifacts(tmp_path/'python')


def test_compact_pbf_qa_uses_held_source(worker, osmium, tmp_path, monkeypatch):
    dataset = data('missing_node')
    # PBF references may be incomplete; structural findings must remain intact.
    source = pbf_fixtures.make_pbf(dataset.to_overpass_json(), tmp_path/'input.pbf', osmium)
    from riverfahrplan.native_regional import RetainedRegionalIndex
    seen = []
    original = RetainedRegionalIndex.structural_findings
    def check(self, selected, backend):
        assert self.owns_dataset
        seen.append(True)
        return original(self, selected, backend)
    monkeypatch.setattr(RetainedRegionalIndex, 'structural_findings', check)
    with RustWorkerSession(worker) as session:
        before = session.stats()
        result = regional.build_regional_site(None, tmp_path/'compact', default_web_dir(),
            wikidata_ids=['Q1'], jobs=1, model_backend='native', regional_backend='native',
            structural_qa_backend='compare', rust_command=session,
            native_region_pbf_paths=[source], osmium_command=osmium)
        assert result['qa']['findings']
        assert session.stats() == before
    assert seen == [True]
