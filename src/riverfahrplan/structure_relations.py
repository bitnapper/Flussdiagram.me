"""Classify water-control structures represented by OSM relations."""


def structure_event_kind(tags):
    """Return the supported event kind, or None for a waterway relation."""
    for key in ("waterway", "barrier"):
        value = tags.get(key)
        if value in {"weir", "dam"}:
            return value
        if key == "waterway" and value == "security_lock":
            return "weir"
    return None


def is_waterway_relation(relation):
    return structure_event_kind(relation.tags) is None and (
        relation.tags.get("type") == "waterway"
        or "waterway" in relation.tags
    )
