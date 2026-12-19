"""Publish held native results from compact facts, without a Python RiverModel."""
from dataclasses import dataclass
import math
from pathlib import Path
import time
from types import SimpleNamespace
from .worker_session import RustWorkerSession


@dataclass(frozen=True)
class NativePublicationView:
    wikidata_id: str
    name: str
    main_length_km: float
    main_path: list[int]
    source_node_id: int
    mouth_node_id: int
    node_count: int
    edge_count: int
    event_count: int
    branch_count: int
    passage_count: int
    diagnostic_branches: tuple
    source_waterbody: object


def read_view(session, key, river_id):
    if not isinstance(session, RustWorkerSession):
        raise ValueError('Native publication view requires its caller-owned worker')
    value = session.model_publication_view(key, river_id)
    if (type(value) is not dict or set(value) != {'schema_version','key','river_id','facts','counts','diagnostic_branches','source_waterbody'}
            or type(value['schema_version']) is not int or value['schema_version'] != 124
            or value['key'] != key or value['river_id'] != river_id):
        raise ValueError('invalid native publication view binding')
    facts = value['facts']; counts = value['counts']
    if (type(facts) is not dict or set(facts) != {'name','main_length_km','main_path','source_node_id','mouth_node_id'}
            or type(facts['name']) is not str or type(facts['main_length_km']) not in (int,float)
            or not math.isfinite(facts['main_length_km']) or facts['main_length_km'] < 0
            or type(facts['main_path']) is not list or len(facts['main_path']) < 2
            or any(type(n) is not int for n in facts['main_path'])
            or type(facts['source_node_id']) is not int or type(facts['mouth_node_id']) is not int
            or facts['main_path'][0] != facts['mouth_node_id'] or facts['main_path'][-1] != facts['source_node_id']):
        raise ValueError('invalid native publication facts')
    if (type(counts) is not dict or set(counts) != {'nodes','edges','events','branches','passages'}
            or any(type(n) is not int or n < 0 for n in counts.values())):
        raise ValueError('invalid native publication counts')
    branches = value['diagnostic_branches']
    if type(branches) is not list or len(branches) > counts['branches']:
        raise ValueError('invalid native publication diagnostics')
    for branch in branches:
        if (type(branch) is not dict or set(branch) != {'qa_flags','kind','label','way_id','relation_id','junction_node_id'}
                or type(branch['qa_flags']) is not list or any(type(f) is not str for f in branch['qa_flags'])
                or not set(branch['qa_flags']) & {'name_from_relation_missing_way_name','junction_in_way_interior'}
                or type(branch['kind']) is not str or branch['label'] is not None and type(branch['label']) is not str
                or type(branch['way_id']) is not int or type(branch['junction_node_id']) is not int
                or branch['relation_id'] is not None and type(branch['relation_id']) is not int):
            raise ValueError('invalid native publication diagnostic branch')
    source = value['source_waterbody']
    if source is not None and (type(source) is not dict or set(source) != {'name','object_type','osm_id'}
            or source['name'] is not None and type(source['name']) is not str
            or type(source['object_type']) is not str or source['object_type'] not in {'node','way','relation'} or type(source['osm_id']) is not int):
        raise ValueError('invalid native publication source waterbody')
    return NativePublicationView(river_id, **facts, node_count=counts['nodes'], edge_count=counts['edges'],
        event_count=counts['events'], branch_count=counts['branches'], passage_count=counts['passages'],
        diagnostic_branches=tuple(SimpleNamespace(**b) for b in branches),
        source_waterbody=None if source is None else SimpleNamespace(**source))


def process_single(river_id, dataset, river_json_path, svg_path, *, rust_command,
                   progress=None, geojson_path=None, way_river_ids=None,
                   native_dataset_key=None, phase_timings=None, standalone_svg_path=None,
                   **svg_options):
    """Publish a single river while its complete model remains in Rust."""
    from .native_model import retained_native_model
    progress = progress or (lambda message: None)
    started = time.perf_counter()
    model_stages = {} if phase_timings is not None else None
    progress('Hydrologie: berechne vollständiges Modell im nativen Worker …')
    with retained_native_model(
        dataset, river_id, rust_command=rust_command, way_river_ids=way_river_ids,
        stage_timings=model_stages, retained_dataset_key=native_dataset_key,
    ) as (session, key):
        return _publish_held(
            river_id, dataset, river_json_path, svg_path, key, session,
            started=started, model_timing='native_model_seconds', model_stages=model_stages,
            progress=progress, geojson_path=geojson_path, phase_timings=phase_timings,
            standalone_svg_path=standalone_svg_path, **svg_options,
        )


def process_held(river_id, dataset, river_json_path, svg_path, key, session, *,
                 progress=None, geojson_path=None, phase_timings=None, standalone_svg_path=None,
                 prepared_qa=None, prepared_geojson=None, **svg_options):
    """Publish an already computed batch model owned by the caller."""
    progress = progress or (lambda message: None)
    started = time.perf_counter()
    progress('Hydrologie: übernehme fertig berechnetes natives Batch-Modell …')
    return _publish_held(
        river_id, dataset, river_json_path, svg_path, key, session,
        started=started, model_timing='native_model_decode_seconds', model_stages={},
        progress=progress, geojson_path=geojson_path, phase_timings=phase_timings,
        standalone_svg_path=standalone_svg_path, prepared_qa=prepared_qa,
        prepared_geojson=prepared_geojson, **svg_options,
    )


def _publish_held(river_id, dataset, river_json_path, svg_path, key, session, *,
                  started, model_timing, model_stages, progress, geojson_path, phase_timings,
                  standalone_svg_path, prepared_qa=None, prepared_geojson=None, **svg_options):
    from .native_model import restore_native_metadata
    from .osm_metadata_rust import collect as collect_metadata
    from .model_qa_rust import collect as collect_qa
    from .model_diagnostics import report_model_diagnostics as _report_model_diagnostics
    from .json_writer_rust import write_model_json
    from .river_geojson_rust import write as write_geojson
    from .native_svg import render_retained_svg
    view = read_view(session, key, river_id)
    # Only metadata crosses the boundary, not events/branches or the graph.
    model = SimpleNamespace(**vars(view), metadata=restore_native_metadata(
        session.get(key, pointer='/model/metadata')))
    if phase_timings is not None:
        phase_timings[model_timing] = round(time.perf_counter()-started, 3)
        phase_timings['model_stages_seconds'] = model_stages
    progress(f'Graph: {view.node_count} Knoten, {view.edge_count} Kanten')
    phase_started = time.perf_counter()
    model.metadata['osm_objects'] = collect_metadata(dataset, model, None,
        backend='rust', rust_command=session, reference=None, retained_model_key=key)
    if phase_timings is not None:
        phase_timings['metadata_seconds'] = round(time.perf_counter()-phase_started, 3)
    progress(f'Hydrologie: Hauptlauf {view.main_length_km:.1f} km, {view.event_count} Ereignisse, '
             f'{view.branch_count} Nebenäste, {view.passage_count} durchflossene Abschnitte')
    phase_started = time.perf_counter()
    findings = collect_qa(dataset, None, model, backend='rust', rust_command=session,
                          reference=None, retained_model_key=key, prepared_qa=prepared_qa)
    if phase_timings is not None:
        phase_timings['qa_seconds'] = round(time.perf_counter()-phase_started, 3)
    model.metadata['qa_findings'] = [finding.as_dict() for finding in findings]
    for finding in findings:
        progress(f'QA-Hinweis [{finding.code}]: {finding.message}')
    _report_model_diagnostics(view.diagnostic_branches, view.source_waterbody,
                              view.source_node_id, model.metadata, progress)
    if phase_timings is not None:
        phase_timings['model_and_qa_seconds'] = round(time.perf_counter()-started, 3)
    phase_started = time.perf_counter()
    write_model_json(model, river_json_path, backend='rust', rust_command=session,
                     retained_model_key=key)
    progress(f'River-JSON: geschrieben nach {Path(river_json_path)}')
    if geojson_path is not None:
        write_geojson(model, dataset, geojson_path, progress=progress,
                      rust_command=session, retained_model_key=key, prepared_geojson=prepared_geojson)
    if phase_timings is not None:
        phase_timings['data_export_seconds'] = round(time.perf_counter()-phase_started, 3)
    phase_started = time.perf_counter()
    progress('SVG: rendere Fahrplan …')
    render_retained_svg(view, svg_path, rust_command=session,
               retained_model_key=key, **svg_options)
    progress(f'SVG: geschrieben nach {Path(svg_path)}')
    if phase_timings is not None:
        phase_timings['svg_seconds'] = round(time.perf_counter()-phase_started, 3)
    if standalone_svg_path is not None:
        phase_started = time.perf_counter()
        standalone_options = {**svg_options, 'embedded': False, 'waterway_link_mode': 'standalone'}
        render_retained_svg(view, standalone_svg_path, rust_command=session,
                            retained_model_key=key, **standalone_options)
        if phase_timings is not None:
            phase_timings['standalone_svg_seconds'] = round(time.perf_counter()-phase_started, 3)
    return view


def process_prepared(river_id, dataset, river_json_path, svg_path, key, session,
                     prepared_metadata, prepared_geojson, prepared_qa, *, progress=None,
                     phase_timings=None, geojson_path=None, **svg_options):
    """Publish a retained batch model and its prepared artifacts."""
    if any(value is None for value in (
        key, prepared_metadata, prepared_geojson, prepared_qa, geojson_path,
    )):
        raise ValueError('Compact native publication requires its model, metadata, GeoJSON and QA')
    from .prepared_metadata import read
    from .model_diagnostics import report_model_diagnostics as _report_model_diagnostics
    from .json_writer_rust import write_model_json
    from .river_geojson_rust import write as write_geojson
    from .native_svg import render_retained_svg
    progress = progress or (lambda message: None)
    started = time.perf_counter()
    progress('Hydrologie: übernehme fertig berechnetes natives Batch-Modell …')
    view = read_view(session, key, river_id)
    if phase_timings is not None:
        phase_timings['native_model_decode_seconds'] = round(time.perf_counter()-started, 3)
        phase_timings['model_stages_seconds'] = {}
    progress(f'Graph: {view.node_count} Knoten, {view.edge_count} Kanten')
    metadata_started = time.perf_counter()
    metadata, findings = read(prepared_metadata, dataset, river_id, key, session, prepared_qa)
    if phase_timings is not None:
        phase_timings['metadata_seconds'] = round(time.perf_counter()-metadata_started, 3)
        phase_timings['qa_seconds'] = 0.0
    progress(f'Hydrologie: Hauptlauf {view.main_length_km:.1f} km, {view.event_count} Ereignisse, '
             f'{view.branch_count} Nebenäste, {view.passage_count} durchflossene Abschnitte')
    for finding in findings: progress(f'QA-Hinweis [{finding.code}]: {finding.message}')
    _report_model_diagnostics(view.diagnostic_branches, view.source_waterbody, view.source_node_id, metadata, progress)
    if phase_timings is not None: phase_timings['model_and_qa_seconds'] = round(time.perf_counter()-started, 3)
    started = time.perf_counter()
    write_model_json(view, river_json_path, backend='rust', rust_command=session, retained_model_key=key,
                     prepared_metadata=prepared_metadata)
    progress(f'River-JSON: geschrieben nach {Path(river_json_path)}')
    write_geojson(view, dataset, geojson_path, progress=progress, rust_command=session,
                  retained_model_key=key, prepared_geojson=prepared_geojson)
    if phase_timings is not None: phase_timings['data_export_seconds'] = round(time.perf_counter()-started, 3)
    started = time.perf_counter()
    progress('SVG: rendere Fahrplan …')
    render_retained_svg(view, svg_path, rust_command=session, retained_model_key=key,
               **svg_options)
    progress(f'SVG: geschrieben nach {Path(svg_path)}')
    if phase_timings is not None: phase_timings['svg_seconds'] = round(time.perf_counter()-started, 3)
    return view
