"""Publication filters preserve evidence, ordering and original branch aliases."""
from copy import deepcopy
import pytest
from riverfahrplan import model_finalize as f
from riverfahrplan.model import RiverBranch
from test_passage_nodes_rust import fixtures

worker = fixtures.worker
reference = fixtures.reference


def branch():
    return RiverBranch(10, "side_stream", "Canal", 1, 0., rejoin_node_id=3,
                       relation_id=20, connections=[{"node_id": 1}, {"node_id": 3}])


@pytest.mark.parametrize("case", ["full", "reverse", "intermediate", "missing_contact", "no_contacts",
                                 "foreign", "string_contact", "float_contact", "bool_contact", "other_kind",
                                 "other_parent", "null_parent", "zero_parent", "float_parent", "bool_parent",
                                 "string_parent", "multiple_parents", "no_parent", "same_end", "no_rejoin"])
@pytest.mark.parametrize("backend", ["rust", "compare"])
def test_uncertain_parent_publication(case, backend, worker):
    b = branch(); diagnostics = [{"relation_id": 20}]; path = [1, 2, 3]
    if case == "reverse": b.junction_node_id, b.rejoin_node_id = 3, 1
    if case == "intermediate": b.junction_node_id = 2
    if case == "missing_contact": b.connections = [{}]
    if case == "no_contacts": b.connections = []
    if case == "foreign": b.connections.append({"node_id": 2})
    if case == "string_contact": b.connections = [{"node_id": "1"}]
    if case == "float_contact": b.connections = [{"node_id": 1.0}, {"node_id": 3.0}]
    if case == "bool_contact": b.connections = [{"node_id": True}]
    if case == "other_kind": b.kind = "tributary"
    if case == "other_parent": b.relation_id = 21
    if case == "null_parent": b.relation_id = None; diagnostics = [{"relation_id": None}]
    if case == "zero_parent": b.relation_id = 0; diagnostics = [{"relation_id": False}]
    if case == "float_parent": diagnostics = [{"relation_ids": [20.0]}]
    if case == "bool_parent": b.relation_id = 1; diagnostics = [{"relation_ids": [True]}]
    if case == "string_parent": diagnostics = [{"relation_id": "20"}]
    if case == "multiple_parents": diagnostics = [{"relation_ids": [19, 20, 21]}]
    if case == "no_parent": diagnostics = []
    if case == "same_end": path = [1]; b.rejoin_node_id = 1; b.connections = [{"node_id": 1}]
    if case == "no_rejoin": b.rejoin_node_id = None
    branches = [b, deepcopy(b), b, RiverBranch(12, "tributary", "Child", 2, 1.)]
    expected = f.filter_uncertain_parents(branches, diagnostics, path)
    actual = f.filter_uncertain_parents(branches, diagnostics, path, backend=backend, rust_command=worker)
    assert [id(b) for b in actual] == [id(b) for b in expected]


@pytest.mark.parametrize("case", ["none", "way", "donor", "equal_other", "both", "foreign", "all", "float", "bool", "string"])
@pytest.mark.parametrize("backend", ["rust", "compare"])
def test_consumed_sources_and_donor_aliases(case, backend, worker):
    first = branch(); second = deepcopy(first); third = RiverBranch(12, "tributary", "Child", 2, 1.)
    branches = [first, second, first, third]
    consumed = []; donor = None
    if case == "way": consumed = [10]
    if case == "donor": donor = first
    if case == "equal_other": donor = second
    if case == "both": consumed = [12]; donor = first
    if case == "foreign": donor = deepcopy(first)
    if case == "all": consumed = [10, 12]
    if case == "float": consumed = [10.0]
    if case == "bool": first.way_id = 1; consumed = [True]
    if case == "string": consumed = ["10"]
    expected = f.prune_branches(branches, consumed, donor)
    actual = f.prune_branches(branches, iter(consumed), donor, backend=backend, rust_command=worker)
    assert [id(b) for b in actual] == [id(b) for b in expected]


def test_no_python_filtering(worker, monkeypatch):
    b = branch(); branches = [b, deepcopy(b), b]
    def forbidden(*args, **kwargs): raise AssertionError("Python publication filtering executed")
    monkeypatch.setattr(f, "filter_uncertain_parents_python", forbidden)
    monkeypatch.setattr(f, "prune_branches_python", forbidden)
    assert f.filter_uncertain_parents(branches, [{"relation_id": 20}], [1, 3], backend="rust", rust_command=worker) == []
    actual = f.prune_branches(branches, donor=b, backend="rust", rust_command=worker)
    assert len(actual) == 1 and actual[0] is branches[1]


@pytest.mark.parametrize("name,filename,identity,old", reference.CASES)
@pytest.mark.parametrize("backend", ["rust", "compare"])
def test_frozen_models(name, filename, identity, old, backend, worker):
    dataset = reference.load_case(filename, old)
    if name == "equal_paths": del dataset.ways[13]
    expected = reference.snapshot(dataset, identity)
    actual = reference.snapshot(dataset, identity, finalize_backend=backend, rust_command=worker)
    assert not reference.differences(expected, actual)


@pytest.mark.parametrize("indices", [[True], [-1], [99], [1, 0], [0, 0], "invalid"])
def test_invalid_permutations(indices, monkeypatch):
    def fake(command, flag, payload, timeout, *, decoder):
        return decoder({"schema_version": 1, "keep_indices": indices})
    monkeypatch.setattr(f, "_run", fake)
    with pytest.raises(ValueError):
        f.prune_branches([branch(), branch()], backend="rust", rust_command="unused")
