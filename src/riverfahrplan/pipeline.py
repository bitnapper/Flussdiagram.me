import json
import time
from pathlib import Path

from .worker_session import native_pipeline_session
from .model_diagnostics import report_model_diagnostics as _report_model_diagnostics
from .model_io import load_river_model_file
from .osm_acquisition import (
    QUERY_FILES, side_stream_relation_ids, transfer_hint_relation_ids,
    load_osm_data, load_dataset_file, write_dataset_file, _noop,
)
from .backend_selection import model_options, validate_backend, validate_model_backend, model_adapter_backend


# Lazy compatibility entry points: compact native publication needs none of these.

def build_graph(*args, **kwargs):
    from .graph import build_graph as implementation
    return implementation(*args, **kwargs)


def build_river_model(*args, **kwargs):
    from .hydrology import build_river_model as implementation
    return implementation(*args, **kwargs)


def collect_osm_metadata(*args, **kwargs):
    from .metadata import collect_osm_metadata as implementation
    return implementation(*args, **kwargs)


def collect_osm_qa_findings(*args, **kwargs):
    from .qa import collect_osm_qa_findings as implementation
    return implementation(*args, **kwargs)


def write_river_geojson(*args, **kwargs):
    from .geojson import write_river_geojson as implementation
    return implementation(*args, **kwargs)


def render_svg(*args, **kwargs):
    from .svg_renderer import render_svg as implementation
    return implementation(*args, **kwargs)


@native_pipeline_session
def process(
    wikidata_id,
    dataset,
    river_json_path,
    svg_path,
    progress=None,
    debug=False,
    show_unnamed_tributaries=False,
    show_fish_passes=False,
    legend=False,
    layout_preset="compact",
    vertical_scale="uniform",
    stylesheet_path=None,
    stylesheet_reference=None,
    embedded=False,
    waterway_link_mode="direct",
    geojson_path=None,
    phase_timings=None,
    way_river_ids=None,
    metadata_backend=None,
    rust_command=None,
    qa_backend=None,
    geojson_backend=None,
    model_backend="python",
    model_json_backend=None,
    native_dataset_key=None,
    native_model_key=None,
    prepared_qa=None,
    prepared_geojson=None,
    prepared_metadata=None,
    compact_native_publication=False,
):
    if native_dataset_key is not None and model_backend != "native":
        raise ValueError("A retained dataset requires the native model backend")
    if native_model_key is not None and (model_backend != "native" or native_dataset_key is not None):
        raise ValueError("A retained model requires native backend and no retained dataset key")
    if prepared_qa is not None and native_model_key is None:
        raise ValueError("Prepared QA requires its retained native model")
    if prepared_geojson is not None and (native_model_key is None or geojson_path is None):
        raise ValueError("Prepared GeoJSON requires its retained native model and output path")
    if prepared_metadata is not None and (native_model_key is None or prepared_qa is None):
        raise ValueError("Prepared metadata requires its retained native model and QA")
    validate_model_backend(model_backend, rust_command)
    adapter_backend=model_adapter_backend(model_backend)
    metadata_backend = adapter_backend if metadata_backend is None else metadata_backend
    qa_backend = adapter_backend if qa_backend is None else qa_backend
    geojson_backend = adapter_backend if geojson_backend is None else geojson_backend
    model_json_backend = adapter_backend if model_json_backend is None else model_json_backend
    for backend in (metadata_backend, qa_backend, geojson_backend, model_json_backend):
        validate_backend(backend, rust_command)
    if compact_native_publication:
        if native_model_key is None or prepared_metadata is None or prepared_geojson is None or prepared_qa is None:
            raise ValueError('Compact native publication requires its model, metadata, GeoJSON and QA')
        if all(backend == 'rust' for backend in (metadata_backend, qa_backend, geojson_backend, model_json_backend)):
            from .native_publication import process_prepared
            return process_prepared(wikidata_id, dataset, river_json_path, svg_path, native_model_key, rust_command,
                prepared_metadata, prepared_geojson, prepared_qa, progress=progress, phase_timings=phase_timings,
                geojson_path=geojson_path, debug=debug, show_unnamed_tributaries=show_unnamed_tributaries,
                show_fish_passes=show_fish_passes, legend=legend, layout_preset=layout_preset,
                vertical_scale=vertical_scale, stylesheet_path=stylesheet_path, stylesheet_reference=stylesheet_reference,
                embedded=embedded, waterway_link_mode=waterway_link_mode)
    progress = progress or _noop
    phase_started = time.perf_counter()
    model_stages = {} if phase_timings is not None else None
    publication_counts = None
    if model_backend == "native":
        from .native_model import native_model_result, read_retained_native_publication
        if native_model_key is not None:
            progress("Hydrologie: übernehme fertig berechnetes natives Batch-Modell …")
            result, model = read_retained_native_publication(rust_command, native_model_key, wikidata_id)
        else:
            progress("Hydrologie: berechne vollständiges Modell im nativen Worker …")
            result,model=native_model_result(dataset,wikidata_id,rust_command=rust_command,
                way_river_ids=way_river_ids,stage_timings=model_stages,retained_dataset_key=native_dataset_key,
                publication_graph=True)
        publication_counts = (result.node_count, result.edge_count)
        if phase_timings is not None:
            phase_timings["native_model_decode_seconds" if native_model_key is not None else "native_model_seconds"]=round(time.perf_counter()-phase_started,3)
    else:
        progress("Graph: baue Gewässergraph …")
        result = build_graph(dataset, wikidata_id,
            **({} if model_backend == "python" else {"backend": model_backend, "rust_command": rust_command}))
        if phase_timings is not None:
            phase_timings["graph_seconds"] = round(time.perf_counter() - phase_started, 3)
        phase_started = time.perf_counter()
        progress("Hydrologie: bestimme Hauptlauf, Mündung, Distanzen und Ereignisse …")
        model = build_river_model(dataset, result, wikidata_id, stage_timings=model_stages,
            way_river_ids=way_river_ids,**model_options(model_backend, rust_command))
    node_count, edge_count = publication_counts or (result.graph.number_of_nodes(), result.graph.number_of_edges())
    progress(f"Graph: {node_count} Knoten, {edge_count} Kanten")
    if phase_timings is not None:phase_timings["model_stages_seconds"] = model_stages
    metadata_started = time.perf_counter()
    prepared_findings = None
    if prepared_metadata is not None:
        if metadata_backend not in {'rust', 'compare'} or qa_backend not in {'rust', 'compare'}:
            raise ValueError('Prepared metadata requires native metadata and QA adapters')
        from .prepared_metadata import read as read_prepared_metadata
        metadata, prepared_findings = read_prepared_metadata(prepared_metadata, dataset, wikidata_id,
            native_model_key, rust_command, prepared_qa)
        if metadata_backend == 'compare':
            expected = collect_osm_metadata(dataset, model, result.main_way_ids)
            if metadata['osm_objects'] != expected:
                raise ValueError('Rust/Python prepared metadata mismatch')
        if qa_backend == 'compare':
            expected = collect_osm_qa_findings(dataset, result, model)
            if prepared_findings != expected:
                raise ValueError('Rust/Python prepared QA mismatch')
        if 'compare' in (metadata_backend, qa_backend):
            expected = {**model.metadata, 'osm_objects':metadata['osm_objects'],
                        'qa_findings':[finding.as_dict() for finding in prepared_findings]}
            if json.dumps(metadata, ensure_ascii=False, separators=(',', ':')) != json.dumps(expected, ensure_ascii=False, separators=(',', ':')):
                raise ValueError('Rust/Python prepared metadata byte mismatch')
        model.metadata = metadata
    elif metadata_backend == "rust":
        from .osm_metadata_rust import collect
        model.metadata["osm_objects"] = collect(
            dataset, model, result.main_way_ids, backend="rust", rust_command=rust_command,
            reference=None, retained_model_key=native_model_key,
        )
    else:
        model.metadata["osm_objects"] = collect_osm_metadata(
            dataset, model, result.main_way_ids,
            backend=metadata_backend, rust_command=rust_command,
            **({"retained_model_key": native_model_key} if native_model_key is not None and metadata_backend != "python" else {}),
        )
    if phase_timings is not None:
        phase_timings["metadata_seconds"] = round(time.perf_counter() - metadata_started, 3)
    progress(
        f"Hydrologie: Hauptlauf {model.main_length_km:.1f} km, "
        f"{len(model.events)} Ereignisse, {len(model.branches)} Nebenäste, "
        f"{len(model.passages)} durchflossene Abschnitte"
    )
    qa_started = time.perf_counter()
    if prepared_findings is not None:
        qa_findings = prepared_findings
    elif qa_backend == "rust":
        from .model_qa_rust import collect
        qa_findings = collect(
            dataset, result, model, backend="rust", rust_command=rust_command, reference=None,
            retained_model_key=native_model_key, prepared_qa=prepared_qa,
        )
    else:
        qa_findings = collect_osm_qa_findings(dataset, result, model,
            **({"prepared_qa": prepared_qa} if prepared_qa is not None else {}),
            **({} if qa_backend == "python" else {"backend": qa_backend, "rust_command": rust_command,
                **({"retained_model_key": native_model_key} if native_model_key is not None else {})}))
    if phase_timings is not None:
        phase_timings["qa_seconds"] = round(time.perf_counter() - qa_started, 3)
    model.metadata["qa_findings"] = [
        finding.as_dict() for finding in qa_findings
    ]
    for finding in qa_findings:
        progress(f"QA-Hinweis [{finding.code}]: {finding.message}")
    _report_model_diagnostics(model.branches, model.source_waterbody, model.source_node_id, model.metadata, progress)

    if phase_timings is not None:
        phase_timings["model_and_qa_seconds"] = round(time.perf_counter() - phase_started, 3)
    phase_started = time.perf_counter()
    river_json_path = Path(river_json_path)
    from .json_writer_rust import write_model_json
    write_model_json(model, river_json_path, backend=model_json_backend, rust_command=rust_command,
                     retained_model_key=native_model_key)
    progress(f"River-JSON: geschrieben nach {river_json_path}")

    if geojson_path is not None:
        if geojson_backend == "rust":
            from .river_geojson_rust import write
            write(
                model, dataset, geojson_path, progress=progress, rust_command=rust_command,
                retained_model_key=native_model_key, prepared_geojson=prepared_geojson,
            )
        else:
            write_river_geojson(model, dataset, geojson_path, progress=progress,
                **({"prepared_geojson": prepared_geojson} if prepared_geojson is not None else {}),
                **({} if geojson_backend == "python" else {"backend": geojson_backend, "rust_command": rust_command,
                    **({"retained_model_key": native_model_key} if native_model_key is not None else {})}))

    if phase_timings is not None:
        phase_timings["data_export_seconds"] = round(time.perf_counter() - phase_started, 3)
    phase_started = time.perf_counter()
    progress("SVG: rendere Fahrplan …")
    svg_options = dict(
        debug=debug,
        show_unnamed_tributaries=show_unnamed_tributaries,
        show_fish_passes=show_fish_passes,
        legend=legend,
        layout_preset=layout_preset,
        vertical_scale=vertical_scale,
        stylesheet_path=stylesheet_path,
        stylesheet_reference=stylesheet_reference,
        embedded=embedded,
        waterway_link_mode=waterway_link_mode,
    )
    if adapter_backend == "rust":
        from .native_svg import render_saved_svg
        render_saved_svg(
            model, svg_path, rust_command=rust_command,
            retained_model_key=native_model_key, **svg_options,
        )
    else:
        render_svg(
            model, svg_path,
            **({} if model_backend == "python" else {"backend": adapter_backend, "rust_command": rust_command}),
            **({"retained_model_key": native_model_key} if native_model_key is not None else {}),
            **svg_options,
        )
    progress(f"SVG: geschrieben nach {Path(svg_path)}")
    if phase_timings is not None:
        phase_timings["svg_seconds"] = round(time.perf_counter() - phase_started, 3)
    return model
