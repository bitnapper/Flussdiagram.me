"""OSM input and Overpass/cache acquisition without model-building imports."""
import json
from pathlib import Path

from .cache import JsonCache
from .osm import OsmDataset
from .query_loader import QueryLoader
from .structure_relations import is_waterway_relation
from .waterway_selection import determine_main_way_ids, is_flowing_waterway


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
    if not client:
        from .overpass import OverpassClient
        client = OverpassClient(progress=progress)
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


