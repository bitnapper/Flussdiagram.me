import json
import time
from pathlib import Path

from .cache import JsonCache
from .worker_session import native_pipeline_session
from .graph import build_graph, determine_main_way_ids, is_flowing_waterway
from .structure_relations import is_waterway_relation
from .geojson import write_river_geojson
from .hydrology import build_river_model
from .metadata import collect_osm_metadata
from .model import RiverModel
from .osm import OsmDataset
from .overpass import OverpassClient
from .query_loader import QueryLoader
from .qa import collect_osm_qa_findings
from .svg_renderer import render_svg
from .backend_selection import model_options, validate_backend, validate_model_backend, model_adapter_backend


QUERY_FILES = (
    "main_river.overpass",
    "connected_waterways.overpass",
    "features.overpass",
)


def side_stream_relation_ids(dataset, wikidata_id):
    """Return side-network and transfer relations that need full geometry."""
    main_way_ids = determine_main_way_ids(dataset, wikidata_id)
    main_nodes = {
        node_id
        for way_id in main_way_ids
        if way_id in dataset.ways
        for node_id in dataset.ways[way_id].node_ids
    }
    outlet_way_ids = set()
    touching_way_ids = set()
    for way in dataset.ways.values():
        if way.osm_id in main_way_ids or not is_flowing_waterway(way.tags):
            continue
        if set(way.node_ids).intersection(main_nodes):
            touching_way_ids.add(way.osm_id)
        if any(
            a in main_nodes and b not in main_nodes
            for a, b in zip(way.node_ids, way.node_ids[1:])
        ):
            outlet_way_ids.add(way.osm_id)

    relation_ids = set()
    for relation in dataset.relations.values():
        if not is_waterway_relation(relation):
            continue
        member_way_ids = {
            int(member["ref"])
            for member in relation.members
            if member.get("type") == "way" and member.get("ref") is not None
        }
        has_transfer_hint = bool(relation.tags.get("destination")) or any(
            member.get("type") == "way"
            and (member.get("role") or "") in {"side_stream", "anabranch"}
            for member in relation.members
        )
        if member_way_ids.intersection(outlet_way_ids) or (
            has_transfer_hint and member_way_ids.intersection(touching_way_ids)
        ):
            relation_ids.add(relation.osm_id)
    return sorted(relation_ids)


def transfer_hint_relation_ids(dataset, relation_ids):
    """Return selected relations that may connect two river systems.

    The hints only control acquisition of waterways touching the expanded
    relation.  Hydrology still requires a complete directed connection and
    never promotes a relation from tags alone.
    """
    selected = set(relation_ids)
    return sorted(
        relation.osm_id
        for relation in dataset.relations.values()
        if relation.osm_id in selected
        and (
            relation.tags.get("destination")
            or any(
                member.get("type") == "way"
                and (member.get("role") or "") in {"side_stream", "anabranch"}
                for member in relation.members
            )
        )
    )


def _noop(_message):
    pass


def load_osm_data(
    wikidata_id,
    query_dir,
    cache_dir,
    use_cache=True,
    refresh_cache=False,
    client=None,
    progress=None,
):
    progress = progress or _noop
    loader = QueryLoader(query_dir)
    cache = JsonCache(cache_dir)
    client = client or OverpassClient(progress=progress)
    dataset = OsmDataset()

    for index, name in enumerate(QUERY_FILES, start=1):
        progress(f"[{index}/{len(QUERY_FILES)}] Query: {name}")
        query = loader.render(name, WIKIDATA_ID=wikidata_id)
        data = None
        if use_cache and not refresh_cache:
            data = cache.load(wikidata_id, name, query)
            progress(
                f"  Cache: Treffer ({len(data.get('elements', []))} Elemente)"
                if data is not None
                else "  Cache: kein Treffer"
            )
        elif refresh_cache:
            progress("  Cache: Aktualisierung erzwungen")
        else:
            progress("  Cache: deaktiviert")

        if data is None:
            progress("  Download: starte Overpass-Abfrage …")
            data = client.query(query)
            if use_cache:
                progress(f"  Cache: gespeichert als {cache.save(wikidata_id, name, query, data)}")

        dataset.merge_json(data)
        progress(
            f"  Datensatz: {len(dataset.nodes)} Nodes, {len(dataset.ways)} Ways, "
            f"{len(dataset.relations)} Relationen"
        )

    relation_ids = side_stream_relation_ids(dataset, wikidata_id)
    if relation_ids:
        name = "side_stream_relations.overpass"
        progress(
            f"[zusätzlich] Query: {name} "
            f"({len(relation_ids)} Ausleitungsrelationen)"
        )
        query = loader.render(
            name,
            RELATION_IDS=",".join(str(relation_id) for relation_id in relation_ids),
            TRANSFER_RELATION_IDS=",".join(
                str(relation_id)
                for relation_id in transfer_hint_relation_ids(dataset, relation_ids)
            ) or "0",
        )
        data = None
        if use_cache and not refresh_cache:
            data = cache.load(wikidata_id, name, query)
            progress(
                f"  Cache: Treffer ({len(data.get('elements', []))} Elemente)"
                if data is not None
                else "  Cache: kein Treffer"
            )
        elif refresh_cache:
            progress("  Cache: Aktualisierung erzwungen")
        else:
            progress("  Cache: deaktiviert")

        if data is None:
            progress("  Download: starte gezielte Overpass-Abfrage …")
            data = client.query(query)
            if use_cache:
                progress(
                    f"  Cache: gespeichert als {cache.save(wikidata_id, name, query, data)}"
                )
        dataset.merge_json(data)
        progress(
            f"  Datensatz: {len(dataset.nodes)} Nodes, {len(dataset.ways)} Ways, "
            f"{len(dataset.relations)} Relationen"
        )
    return dataset


def load_dataset_file(path, progress=None):
    progress = progress or _noop
    path = Path(path)
    progress(f"OSM-Rohdaten: lese {path}")
    dataset = OsmDataset()
    dataset.merge_json(json.loads(path.read_text(encoding="utf-8")))
    progress(
        f"OSM-Rohdaten: {len(dataset.nodes)} Nodes, {len(dataset.ways)} Ways, "
        f"{len(dataset.relations)} Relationen"
    )
    return dataset


def load_river_model_file(path, progress=None):
    progress = progress or _noop
    path = Path(path)
    progress(f"River-JSON: lese {path}")
    model = RiverModel.from_dict(json.loads(path.read_text(encoding="utf-8")))
    progress(
        f"River-JSON: {len(model.events)} Ereignisse, "
        f"{len(model.branches)} Nebenäste, {len(model.passages)} Abschnitte"
    )
    return model


def write_dataset_file(dataset, path, progress=None):
    progress = progress or _noop
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(dataset.to_overpass_json(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    progress(f"OSM-Rohdaten: gespeichert als {path}")
    return path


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
            publication_counts = (result.node_count, result.edge_count)
        else:
            progress("Hydrologie: berechne vollständiges Modell im nativen Worker …")
            result,model=native_model_result(dataset,wikidata_id,rust_command=rust_command,
                way_river_ids=way_river_ids,stage_timings=model_stages,retained_dataset_key=native_dataset_key)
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
    qa_findings = prepared_findings if prepared_findings is not None else collect_osm_qa_findings(dataset, result, model,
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
        write_river_geojson(model, dataset, geojson_path, progress=progress,
            **({"prepared_geojson": prepared_geojson} if prepared_geojson is not None else {}),
            **({} if geojson_backend == "python" else {"backend": geojson_backend, "rust_command": rust_command,
                **({"retained_model_key": native_model_key} if native_model_key is not None else {})}))

    if phase_timings is not None:
        phase_timings["data_export_seconds"] = round(time.perf_counter() - phase_started, 3)
    phase_started = time.perf_counter()
    progress("SVG: rendere Fahrplan …")
    render_svg(
        model,
        svg_path,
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
        **({} if model_backend == "python" else {"backend": adapter_backend, "rust_command": rust_command}),
        **({"retained_model_key": native_model_key} if native_model_key is not None else {}),
    )
    progress(f"SVG: geschrieben nach {Path(svg_path)}")
    if phase_timings is not None:
        phase_timings["svg_seconds"] = round(time.perf_counter() - phase_started, 3)
    return model


def _report_model_diagnostics(branches, source_waterbody, source_node_id, metadata, progress):
    branch_kind_titles = {
        "tributary": "Zufluss",
        "distributary": "Abfluss",
        "side_stream": "Seitennetz",
        "transfer": "Überleitung",
    }
    for branch in branches:
        if "name_from_relation_missing_way_name" in branch.qa_flags:
            kind = branch_kind_titles.get(branch.kind, branch.kind)
            progress(
                f"QA-Hinweis: {kind} {branch.label!r}: OSM-Way {branch.way_id} "
                f"ohne name=*; Name aus OSM-Relation {branch.relation_id}"
            )
        if "junction_in_way_interior" in branch.qa_flags:
            progress(
                f"QA-Hinweis [junction_in_way_interior]: OSM-Way "
                f"{branch.way_id} berührt den Hauptlauf am inneren Node "
                f"{branch.junction_node_id}; Zu-/Abflussrichtung ist dadurch "
                "nicht eindeutig"
            )
    source_candidates = metadata.get("source_waterbody_candidates", [])
    if source_waterbody is not None and not source_waterbody.name:
        progress(
            "QA-Hinweis: Unbenannte Wasserfläche am Quellknoten "
            f"{source_node_id}: OSM-{source_waterbody.object_type} "
            f"{source_waterbody.osm_id}"
        )
    if len(source_candidates) > 1:
        objects = ", ".join(
            f"OSM-{candidate['object_type']} {candidate['osm_id']}"
            for candidate in source_candidates
        )
        progress(
            f"QA-Hinweis: Mehrere Wasserflächen am Quellknoten "
            f"{source_node_id}; gewählt wurde {objects.split(', ', 1)[0]}; "
            f"Kandidaten: {objects}"
        )
    if metadata.get("source_formation_rejected_reason") == "target_continuation":
        progress(
            "QA-Hinweis: Gewässer mit der Identität des Hauptflusses endet am "
            f"oberen Endpunkt {source_node_id}; keine Entstehung aus "
            "gleichrangigen Quellflüssen angenommen"
        )

