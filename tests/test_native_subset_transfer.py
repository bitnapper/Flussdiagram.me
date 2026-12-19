"""Direct native subset files preserve graph inputs and fail atomically."""
import json
import math

import pytest

from flussdiagramme.worker_session import RustWorkerSession
from test_graph_rust import worker, reference


@pytest.mark.parametrize('filename,river_id', [
    ('simple_river.json','QTEST'),
    ('multiway_side_stream.json','QTEST'),
    ('multiway_side_stream.json','R901'),
    ('rhumekanal_terminal_connections.json','Q141637948'),
    ('muehlengraben_terminal_and_lake.json','Q89992007'),
    ('graph_contract_edges.json','R100'),
])
def test_native_file_roundtrip_preserves_graph_and_order(filename,river_id,worker,tmp_path):
    dataset=reference.load_case(filename)
    if filename=='simple_river.json':
        dataset.nodes[2].lat=math.nextafter(dataset.nodes[2].lat,51.)
        dataset.ways[200].tags['name']='Straße\u00a0🦦 Abzweig'
    with RustWorkerSession(worker) as source, RustWorkerSession(worker) as target:
        source.import_dataset('source',dataset)
        before=source.stats()
        selection={'node_ids':list(dataset.nodes),'way_ids':list(dataset.ways),
                   'relation_ids':list(dataset.relations)}
        path=tmp_path/'subset.json'
        exported=source.dataset_subset_file('source',path,**selection)
        assert exported['bytes']==path.stat().st_size
        assert source.stats()==before
        imported=target.import_subset_file('river',path)
        assert imported['dataset_counts']==exported['dataset_counts']
        assert target.dataset_records('river',**selection)==source.dataset_records('source',**selection)
        assert target.dataset_graph('river',river_id)==source.dataset_graph('source',river_id)


@pytest.mark.parametrize('selection', [{'node_ids':[999999]}, {'node_ids':[1,1]},
                                      {'way_ids':[999999]}, {'relation_ids':[999999]}])
def test_invalid_selection_leaves_no_file_or_retained_changes(selection,worker,tmp_path):
    with RustWorkerSession(worker) as session:
        session.import_dataset('source',reference.load_case('simple_river.json'))
        before=session.stats()
        with pytest.raises(ValueError): session.dataset_subset_file('source',tmp_path/'subset.json',**selection)
        assert list(tmp_path.iterdir())==[]
        assert session.stats()==before


def test_existing_destination_is_never_replaced(worker,tmp_path):
    path=tmp_path/'subset.json';path.write_text('keep')
    with RustWorkerSession(worker) as session:
        session.import_dataset('source',reference.load_case('simple_river.json'))
        before=session.stats()
        with pytest.raises(ValueError): session.dataset_subset_file('source',path)
        assert path.read_text()=='keep'
        assert list(tmp_path.iterdir())==[path]
        assert session.stats()==before


def test_relative_transfer_paths_follow_python_cwd(worker,tmp_path,monkeypatch):
    with RustWorkerSession(worker) as source, RustWorkerSession(worker) as target:
        dataset=reference.load_case('simple_river.json')
        source.import_dataset('source',dataset)
        monkeypatch.chdir(tmp_path)
        source.dataset_subset_file('source','subset.json',node_ids=dataset.nodes,
                                   way_ids=dataset.ways,relation_ids=dataset.relations)
        assert (tmp_path/'subset.json').is_file()
        target.import_subset_file('river','subset.json')
        assert target.dataset_graph('river','QTEST')==source.dataset_graph('source','QTEST')


@pytest.mark.parametrize('corruption', ['format','version','node','way','relation','unknown_field','trailing','truncated'])
def test_bad_file_preserves_existing_dataset(corruption,worker,tmp_path):
    with RustWorkerSession(worker) as session:
        dataset=reference.load_case('simple_river.json')
        session.import_dataset('source',dataset)
        path=tmp_path/'subset.json'
        session.dataset_subset_file('source',path,node_ids=dataset.nodes,way_ids=dataset.ways,relation_ids=dataset.relations)
        packet=json.loads(path.read_text())
        if corruption=='format': packet['format']='wrong'
        elif corruption=='version': packet['schema_version']=2
        elif corruption in {'node','way','relation'}: packet[corruption+'s'].append(packet[corruption+'s'][0])
        elif corruption=='unknown_field': packet['extra']=True
        content=json.dumps(packet)
        if corruption=='trailing':content+=' garbage'
        if corruption=='truncated':content=content[:len(content)//2]
        path.write_text(content)
        before=session.stats()
        with pytest.raises(ValueError):session.import_subset_file('source',path)
        assert session.stats()==before
        assert session.dataset_records('source',node_ids=dataset.nodes)['elements']


def test_file_limits_symlinks_and_rejected_replacement(worker,tmp_path):
    dataset=reference.load_case('simple_river.json')
    path=tmp_path/'subset.json'
    with RustWorkerSession(worker) as source:
        source.import_dataset('source',dataset)
        source.dataset_subset_file('source',path,node_ids=dataset.nodes,way_ids=dataset.ways,relation_ids=dataset.relations)
    with RustWorkerSession(worker,cache_limit_bytes=1024) as target:
        target.put('caller',{'keep':1});before=target.stats()
        with pytest.raises(ValueError,match='limit'):target.import_subset_file('river',path)
        link=tmp_path/'link';link.symlink_to(path)
        with pytest.raises(ValueError,match='regular file'):target.import_subset_file('river',link)
        with pytest.raises(ValueError,match='regular file'):target.import_subset_file('river',tmp_path)
        huge=tmp_path/'huge'
        with huge.open('wb') as f:f.seek(512*1024**2);f.write(b'x')
        with pytest.raises(ValueError,match='byte limit'):target.import_subset_file('river',huge)
        assert target.stats()==before and target.get('caller')=={'keep':1}
