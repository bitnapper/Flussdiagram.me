"""Small test adapters to the sole Rust implementation; no reference algorithms."""
import os
from pathlib import Path

import pytest

from flussdiagramme.native_model import build_native_river_model, native_model_result
from flussdiagramme.native_svg import render_saved_svg
from flussdiagramme.river_render_plan_rust import build
from flussdiagramme.svg_layout import SVG_LAYOUT_PRESETS


def command(explicit=None):
    value = explicit or os.environ.get('FLUSSDIAGRAMME_TEST_RUST_COMMAND')
    if not value:
        pytest.skip('Rust worker required')
    return value


def build_graph(dataset, river_id, **options):
    # Decode native topology for assertions; no graph selection happens here.
    import networkx as nx
    from types import SimpleNamespace
    raw,_=native_model_result(dataset,river_id,rust_command=command(options.get('rust_command')),include_graph=True)
    graph=nx.Graph();graph.add_nodes_from(raw['node_order'])
    for edge in raw['edges']:
        graph.add_edge(*edge['nodes'],length_m=edge['length_m'],way_ids=set(edge['way_ids']),is_main=edge['is_main'])
    directed=nx.DiGraph()
    for edge in raw['directed_votes']:directed.add_edge(*edge['nodes'],votes=edge['votes'])
    return SimpleNamespace(graph=graph,directed_votes=directed,main_way_ids=set(raw['main_way_ids']),
        main_edge_keys={tuple(edge) for edge in raw['main_edge_keys']})


def build_river_model(dataset, graph, river_id, *, way_river_ids=None, rust_command=None, **options):
    return build_native_river_model(dataset, river_id, rust_command=command(rust_command),
                                    way_river_ids=way_river_ids)


def render_svg(model, output, *, backend='rust', rust_command=None, **options):
    if options.pop('native_publication', False):
        from flussdiagramme.native_svg import render_retained_svg
        return render_retained_svg(model, output, rust_command=command(rust_command), **options)
    return render_saved_svg(model, output, rust_command=command(rust_command), **options)


def _build_render_plan(model, layout, *, backend='rust', rust_command=None, **options):
    defaults = dict(debug=False, embedded=False, legend=False, show_unnamed_tributaries=False,
                    show_fish_passes=False, vertical_scale='uniform')
    return build(model, layout, {**defaults, **options}, command(rust_command))


def collect_osm_qa_findings(dataset, graph, model, **options):
    from flussdiagramme.model_qa_rust import collect
    options.pop('backend', None)
    options['rust_command']=command(options.get('rust_command'))
    return collect(dataset, graph, model, **options)

from flussdiagramme.osm_acquisition import load_dataset_file, load_osm_data, write_dataset_file
from flussdiagramme.model_io import load_river_model_file

def process(river_id,dataset,river_json_path,svg_path,**options):
    from flussdiagramme.native_publication import process_single
    options.pop('model_backend',None)
    options['rust_command']=command(options.get('rust_command'))
    process_single(river_id,dataset,river_json_path,svg_path,**options)
    return load_river_model_file(river_json_path)
