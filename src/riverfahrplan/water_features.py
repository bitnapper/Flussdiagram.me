"""Shared classification of OSM water feature tags."""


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

