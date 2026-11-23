"""Shared OSM water feature classification and relation selection."""
from .shared_data import WATER_RULES

_FLOWING_AREAS = frozenset(WATER_RULES["flowing_areas"])


def water_area_event_kind(water):
    """Area subtypes represented as an event rather than a standing-water span."""
    return WATER_RULES["area_events"].get(water)


def is_flowing_water_area(tags):
    """Recognize mapped water surfaces of flowing watercourses."""
    return tags.get("water") in _FLOWING_AREAS or tags.get("waterway") == WATER_RULES["riverbank"]


def water_kind(tags):
    if tags.get("natural") == "coastline":
        return "sea"
    if tags.get("natural") == "water":
        return tags.get("water") or "water"
    if tags.get("water"):
        return tags.get("water")
    if tags.get("waterway"):
        return tags.get("waterway")
    return None


def waterway_relation_index(dataset):
    """Index waterway relations by member Way once for a river model."""
    index = {}
    for relation in dataset.relations.values():
        if relation.tags.get("type") != "waterway" and "waterway" not in relation.tags:
            continue
        member_ids = {
            int(member["ref"])
            for member in relation.members
            if member.get("type") == "way" and member.get("ref") is not None
        }
        for way_id in member_ids:
            index.setdefault(way_id, []).append(relation)
    return index


def waterway_relation_for_ways(dataset, way_ids, relation_index=None):
    """Find the best waterway relation containing one of the given Ways."""
    candidates = []
    way_wikidata = {
        dataset.ways[way_id].tags.get("wikidata")
        for way_id in way_ids
        if way_id in dataset.ways and dataset.ways[way_id].tags.get("wikidata")
    }
    if relation_index is None:
        relation_index = waterway_relation_index(dataset)
    overlap_by_relation = {}
    for way_id in way_ids:
        for relation in relation_index.get(way_id, ()):
            if relation.osm_id in overlap_by_relation:
                overlap_by_relation[relation.osm_id][1] += 1
            else:
                overlap_by_relation[relation.osm_id] = [relation, 1]
    for relation, overlap_count in overlap_by_relation.values():
        candidates.append(
            (
                0 if relation.tags.get("wikidata") in way_wikidata else 1,
                0 if relation.tags.get("wikidata") else 1,
                -overlap_count,
                0 if relation.tags.get("name") else 1,
                relation.osm_id,
                relation,
            )
        )
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[:5])
    return candidates[0][5]
