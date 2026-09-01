import json
from pathlib import Path

from .cache import JsonCache
from .graph import build_graph
from .hydrology import build_river_model
from .osm import OsmDataset
from .overpass import OverpassClient
from .query_loader import QueryLoader
from .svg_renderer import render_svg


QUERY_FILES = (
    "main_river.overpass",
    "connected_waterways.overpass",
    "features.overpass",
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


def process(
    wikidata_id,
    dataset,
    river_json_path,
    svg_path,
    progress=None,
    debug=False,
    show_unnamed_tributaries=False,
    legend=False,
):
    progress = progress or _noop
    progress("Graph: baue Gewässergraph …")
    result = build_graph(dataset, wikidata_id)
    progress(
        f"Graph: {result.graph.number_of_nodes()} Knoten, "
        f"{result.graph.number_of_edges()} Kanten"
    )

    progress("Hydrologie: bestimme Hauptlauf, Mündung, Distanzen und Ereignisse …")
    model = build_river_model(dataset, result, wikidata_id)
    progress(
        f"Hydrologie: Hauptlauf {model.main_length_km:.1f} km, "
        f"{len(model.events)} Ereignisse, {len(model.branches)} Nebenäste"
    )

    river_json_path = Path(river_json_path)
    river_json_path.parent.mkdir(parents=True, exist_ok=True)
    river_json_path.write_text(
        json.dumps(model.as_dict(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    progress(f"River-JSON: geschrieben nach {river_json_path}")

    progress("SVG: rendere Fahrplan …")
    render_svg(
        model,
        svg_path,
        debug=debug,
        show_unnamed_tributaries=show_unnamed_tributaries,
        legend=legend,
    )
    progress(f"SVG: geschrieben nach {Path(svg_path)}")
    return model
