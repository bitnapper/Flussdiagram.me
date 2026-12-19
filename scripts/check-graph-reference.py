#!/usr/bin/env python3
"""Fixed topology expectations through the native worker."""
import math
import json
import os
from pathlib import Path
from flussdiagramme.osm import OsmDataset
from flussdiagramme.native_model import native_model_result
from flussdiagramme.cli import resolve_rust_command
FIXTURES=Path(__file__).resolve().parents[1]/'tests/fixtures'
def load_case(filename, old_canal=False):
    dataset = OsmDataset()
    dataset.merge_json(json.loads((FIXTURES / filename).read_text()))
    if old_canal:
        # Same documented reconstruction as test_terminal_connections.py.
        del dataset.relations[21484910]
        for ident in (323027049, 323027051, 323027052, 323027053):
            dataset.ways[ident].node_ids.reverse()
    return dataset


def differences(expected, actual, path="", field=None):
    """No sorting of semantic lists and no tolerance for integer identities."""
    if type(expected) is not type(actual):
        return [f"{path}: type {type(expected).__name__} != {type(actual).__name__}"]
    if isinstance(expected, dict):
        if expected.keys() != actual.keys():
            return [f"{path}: missing keys {sorted(expected.keys()-actual.keys())}; "
                    f"unexpected keys {sorted(actual.keys()-expected.keys())}"]
        return [d for key in expected for d in
                differences(expected[key], actual[key], f"{path}/{key}", key)]
    if isinstance(expected, list):
        if len(expected) != len(actual):
            return [f"{path}: length {len(expected)} != {len(actual)}"]
        return [d for index, (a, b) in enumerate(zip(expected, actual)) for d in
                differences(a, b, f"{path}/{index}", field)]
    if isinstance(expected, float):
        if not math.isfinite(expected) or not math.isfinite(actual):
            return [f"{path}: non-finite measurement"]
        kilometer_measurement = (
            field in {"km", "matched_km_range", "underground_main_sections"}
            or (field or "").endswith("_km")
        )
        tolerance = 1e-6 if field == "length_m" else (1e-9 if kilometer_measurement else 0)
        if math.isfinite(expected) and math.isfinite(actual) and abs(expected-actual) <= tolerance:
            return []
    return [] if expected == actual else [f"{path}: {expected!r} != {actual!r}"]



def snapshot(dataset,river_id,include_model=True,*,rust_command=None):
    worker=rust_command or os.environ.get('FLUSSDIAGRAMME_TEST_RUST_COMMAND') or resolve_rust_command()
    graph,model=native_model_result(dataset,river_id,rust_command=worker,include_graph=True)
    graph={k:graph[k] for k in ('node_order','edges','directed_votes','main_way_ids','main_edge_keys')}
    graph['edges']=sorted([{**e,'nodes':sorted(e['nodes']),'way_ids':sorted(e['way_ids'])} for e in graph['edges']],key=lambda e:e['nodes'])
    graph['directed_votes']=sorted(graph['directed_votes'],key=lambda e:e['nodes'])
    graph['main_way_ids'].sort();graph['main_edge_keys'].sort()
    return dict(graph=graph,**({'model':model.as_dict()} if include_model else {}))
