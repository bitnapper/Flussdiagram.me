"""Model-only native APIs stay independent of full graph decoding."""
import os
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.mark.parametrize("mode", ["dataset", "pbf", "result", "full"])
def test_native_model_graph_boundary(mode):
    code = r'''
import importlib.abc
import sys
from contextlib import contextmanager
mode = sys.argv[1]
if mode != "full":
    class Guard(importlib.abc.MetaPathFinder):
        def find_spec(self, fullname, path=None, target=None):
            names = ("networkx", "riverfahrplan.graph", "riverfahrplan.graph_rust",
                     "riverfahrplan.hydrology", "riverfahrplan.svg_renderer")
            if any(fullname == name or fullname.startswith(name + ".") for name in names):
                raise AssertionError("reference import: " + fullname)
    sys.meta_path.insert(0, Guard())
from riverfahrplan import native_model
from riverfahrplan.model import RiverModel
value = RiverModel("QTEST", "Test", 2, 1, 1.0, [1, 2],
                   metadata={"terminal_parent_connection": None}).as_dict()
reads = []
options = []
released = []
class Session:
    def get(self, key, *, pointer):
        assert key == "held"
        reads.append(pointer)
        if pointer == "/model":
            return value
        assert mode == "full" and pointer == "/graph"
        return dict(schema_version=1, node_order=[], edges=[], directed_votes=[],
                    main_way_ids=[], main_edge_keys=[], main_edge_order=[], main_way_parts=None)
@contextmanager
def retained(dataset, river_id, **kwargs):
    assert dataset == ["input"] and river_id == "QTEST"
    options.append(kwargs)
    try:
        yield Session(), "held"
    finally:
        released.append(True)
native_model.retained_native_model = retained
if mode == "dataset":
    model = native_model.build_native_river_model(["input"], "QTEST", rust_command="worker")
elif mode == "pbf":
    model = native_model.read_native_river_model(["input"], "QTEST", rust_command="worker")
else:
    graph, model = native_model.native_model_result(
        ["input"], "QTEST", rust_command="worker", include_graph=mode == "full")
    if mode == "full":
        from riverfahrplan.graph import GraphResult
        assert isinstance(graph, GraphResult)
        assert len(graph.graph) == 0
    else:
        assert graph is None
assert isinstance(model, RiverModel)
assert model.as_dict() == value
assert options[0]["pbf"] == (mode == "pbf")
assert reads == (["/graph", "/model"] if mode == "full" else ["/model"])
assert released == [True]
'''
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join(
        [str(Path(__file__).parents[1] / "src"), env.get("PYTHONPATH", "")]
    )
    result = subprocess.run(
        [sys.executable, "-c", code, mode], env=env,
        capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
