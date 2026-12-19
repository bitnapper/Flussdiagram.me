"""Compact single-river facts preserve QA and publication outputs."""
from pathlib import Path
import pytest
from flussdiagramme import native_model
from native_test_api import build_graph
from native_test_api import build_river_model
from flussdiagramme.publication_graph import PublicationGraph
from test_graph_rust import worker
FIXTURE = Path(__file__).parent / 'fixtures/simple_river.json'

def facts(graph):
    return PublicationGraph(graph.graph.number_of_nodes(), graph.graph.number_of_edges(),
                            graph.main_way_ids, graph.main_edge_keys)
