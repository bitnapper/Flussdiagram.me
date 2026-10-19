"""Native fingerprints preserve schema 1; warm cache never exports river records."""
from contextlib import closing
from copy import deepcopy
import json
import pytest

from riverfahrplan.build_cache import DatasetFingerprints, STATE_FILE
from riverfahrplan.native_regional import RetainedRegionalIndex
from riverfahrplan.osm import OsmDataset
from riverfahrplan.worker_session import RustWorkerSession
from test_graph_rust import worker, osmium, pbf_fixtures, reference
from test_native_regional_driver import data, boundary, build, artifacts


@pytest.mark.parametrize('name,filename,identity,old', reference.CASES)
def test_fingerprint_matches_exported_reference(name, filename, identity, old, worker):
    source = reference.load_case(filename, old)
    with RustWorkerSession(worker) as session:
        with closing(RetainedRegionalIndex(source, session)) as index:
            subset = index.subset_for(identity)
            # Numeric link order, ignored out-of-subset links, nested options.
            links = {wid:'W1' for wid in reversed(list(source.ways))}
            links[2**62] = 'ignored'
            options = {'float':-0.0, 'unicode':'Söse 🦦\n', 'nested':{'b':True,'a':None}}
            selected_links = {wid:value for wid,value in links.items() if wid in subset.ways}
            before = session.stats()
            signature = index.fingerprint(identity, links, options, include_selection=True)
            # Export is the production adapter contract, including normalized members.
            exported = index.export_records(index._last_selection[1])
            assert signature == DatasetFingerprints().signature(exported, selected_links, options)
            assert session.stats() == before
            assert index.fingerprint(identity, links, {**options,'layout':'wide'}) != signature


@pytest.mark.parametrize('batch', [0,2])
def test_hits_skip_export_and_corrupt_artifact_rebuilds(batch, worker, osmium, tmp_path, monkeypatch):
    path = pbf_fixtures.make_pbf(data().to_overpass_json(), tmp_path/'input.pbf', osmium)
    options = dict(structural_qa_backend='rust', native_region_pbf_paths=[path],
                   osmium_command=osmium, boundary_dataset=boundary(),
                   native_model_batch_size=batch)
    target = tmp_path/'native'
    with RustWorkerSession(worker) as session:
        before = session.stats()
        # Old preparation provides an independent control with identical cache options.
        with monkeypatch.context() as patch:
            patch.setattr(RetainedRegionalIndex, '_native_cache_preparation', False)
            result = build(None,target,session,retained=True,**options)
        assert result['summary']['failed_rivers'] == 0
        expected = artifacts(target)
        states = {p.parent.name:json.loads(p.read_text()) for p in target.rglob(STATE_FILE)}
        def forbidden(*args, **kwargs):
            raise AssertionError('cache hit materialized a river dataset')
        with monkeypatch.context() as patch:
            patch.setattr(RetainedRegionalIndex, 'subset_for', forbidden)
            patch.setattr(DatasetFingerprints, 'signature', forbidden)
            warm = build(None,target,session,retained=True,incremental=True,**options)
        assert warm['summary']['reused_rivers'] == 2
        assert artifacts(target) == expected
        assert {p.parent.name:json.loads(p.read_text()) for p in target.rglob(STATE_FILE)} == states
        assert session.stats() == before
        (target/'rivers/QTEST/QTEST.svg').write_text('corrupt')
        original = RetainedRegionalIndex.subset_for
        seen = []
        def observed(self, identity, *args, **kwargs):
            seen.append(identity)
            return original(self, identity, *args, **kwargs)
        monkeypatch.setattr(RetainedRegionalIndex, 'subset_for', observed)
        rebuilt = build(None,target,session,retained=True,incremental=True,**options)
        assert rebuilt['summary']['reused_rivers'] == 1
        assert seen == ['QTEST']
        assert artifacts(target) == expected
        assert session.stats() == before


def test_fingerprint_errors_do_not_change_source_or_caller_state(worker):
    with RustWorkerSession(worker) as session:
        session.put('caller', {'keep':True})
        with closing(RetainedRegionalIndex(data(), session)) as index:
            before = session.stats()
            with pytest.raises(ValueError, match='unknown retained dataset'):
                session.dataset_regional_fingerprint('missing','QTEST',{}, {})
            with pytest.raises(ValueError, match='schema_version 117'):
                session.operation(dict(op='dataset_regional_fingerprint',schema_version=1,
                    key=index.key,river_id='QTEST',links={},options={},include_selection=False))
            assert session.stats() == before
            assert session.get('caller') == {'keep':True}


@pytest.mark.parametrize('change', ['signature','river_id','key','schema_version','selection'])
def test_bad_acknowledgement_is_rejected(change, monkeypatch):
    session = RustWorkerSession('unused')
    value = dict(schema_version=117,key='source',river_id='Q1',signature='a'*64,
                 selection=dict(schema_version=1,node_ids=[],way_ids=[],relation_ids=[]))
    value[change] = None
    monkeypatch.setattr(session,'operation',lambda *a,**kw:deepcopy(value))
    with pytest.raises(ValueError):
        session.dataset_regional_fingerprint('source','Q1',{}, {},include_selection=True)
