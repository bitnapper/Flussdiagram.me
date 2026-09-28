"""Stable internal identities for waterways with or without Wikidata IDs."""

import re


OSM_RIVER_ID = re.compile(r"^R([1-9][0-9]*)$")


def relation_river_id(relation):
    return relation.tags.get("wikidata") or f"R{relation.osm_id}"


def matching_relation(relation, river_id):
    return relation_river_id(relation) == river_id


def actual_wikidata_id(river_id):
    return None if OSM_RIVER_ID.fullmatch(river_id) else river_id
