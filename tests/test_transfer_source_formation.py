from types import SimpleNamespace

import pytest

from riverfahrplan.model import RiverBranch
from riverfahrplan.sources import find_source_formation


@pytest.mark.parametrize("roles,expected", [
    (["destination", "destination"], 2),
    (["source", "destination"], 0),
    (["source", "source"], 0),
])
def test_transfer_headwaters_require_incoming_direction(roles, expected):
    # Röthenbach: both named headwaters end at node 4457729354.
    names = ["Schwarzenbach", "Ellhofner Tobelbach"]
    way_ids = [669476559, 675849238]
    dataset = SimpleNamespace(relations={}, ways={
        way_id: SimpleNamespace(tags={"name": name, "waterway": "stream"})
        for way_id, name in zip(way_ids, names)
    })
    branches = [
        RiverBranch(
            way_id=way_id, kind="transfer", label=name,
            junction_node_id=4457729354, junction_km=2.075,
            transfer_role=role,
        )
        for way_id, name, role in zip(way_ids, names, roles)
    ]
    sources, consumed, _, _ = find_source_formation(
        dataset, [64079736, 4457729354], "Röthenbach", "Q124261171", branches
    )
    assert len(sources) == expected
    assert consumed == (set(way_ids) if expected else set())
    if expected:
        assert {source.name for source in sources} == set(names)
