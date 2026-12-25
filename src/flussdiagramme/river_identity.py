"""Stable internal identities for waterways with or without Wikidata IDs."""

import re

from .relation_members import relation_way_ids
from .structure_relations import is_waterway_relation


OSM_RIVER_ID = re.compile(r"^R([1-9][0-9]*)$")
OSM_WAY_ID = re.compile(r"^W([1-9][0-9]*)$")


def relation_river_id(relation):
    return relation.tags.get("wikidata") or f"R{relation.osm_id}"


def matching_relation(relation, river_id):
    return relation_river_id(relation) == river_id


def actual_wikidata_id(river_id):
    return None if OSM_RIVER_ID.fullmatch(river_id) or OSM_WAY_ID.fullmatch(river_id) else river_id


def way_only_components(dataset, waterway_types):
    """Group named, connected Ways not covered by a waterway relation.

    A name alone is never an identity: disconnected waterways of the same
    name receive different IDs. A single adjacent QID takes precedence over
    the local ID derived from the lowest member Way ID.
    """
    related = set()
    for relation in dataset.relations.values():
        if is_waterway_relation(relation):
            way_ids, _missing = relation_way_ids(dataset, relation)
            related.update(way_ids)

    candidates = {
        way.osm_id: way for way in dataset.ways.values()
        if way.osm_id not in related
        and not way.tags.get("wikidata")
        and way.tags.get("waterway") in waterway_types
        and (way.tags.get("name") or "").strip()
        and len(way.node_ids) >= 2
    }
    node_ways = {}
    for way in candidates.values():
        name = way.tags["name"].strip().casefold()
        for node_id in set(way.node_ids):
            node_ways.setdefault((name, node_id), []).append(way.osm_id)

    parent = {way_id: way_id for way_id in candidates}

    def find(way_id):
        while parent[way_id] != way_id:
            parent[way_id] = parent[parent[way_id]]
            way_id = parent[way_id]
        return way_id

    for connected in node_ways.values():
        first = connected[0]
        for way_id in connected[1:]:
            parent[find(way_id)] = find(first)

    groups = {}
    for way_id in sorted(candidates):
        groups.setdefault(find(way_id), set()).add(way_id)
    anchors = {}
    for way in dataset.ways.values():
        qid = way.tags.get("wikidata") or ""
        if (way.osm_id in related or not re.fullmatch(r"Q[1-9][0-9]*", qid)
                or way.tags.get("waterway") not in waterway_types or len(way.node_ids) < 2):
            continue
        name = (way.tags.get("name") or "").strip().casefold()
        for node in way.node_ids:
            adjacent = node_ways.get((name, node))
            if adjacent:
                anchors.setdefault(find(adjacent[0]), set()).add(qid)

    components = {}
    for root, ids in groups.items():
        matches = anchors.get(root, set())
        identity = next(iter(matches)) if len(matches) == 1 else f"W{min(ids)}"
        components.setdefault(identity, set()).update(ids)
    return components
