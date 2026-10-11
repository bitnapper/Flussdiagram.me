"""Classify water-control structures represented by OSM relations."""


WAY_EVENT_RULES = (
    ("waterway", "dam", "dam"), ("waterway", "weir", "weir"),
    ("barrier", "dam", "dam"), ("barrier", "weir", "weir"),
)
STRUCTURE_EVENT_RULES = (
    ("waterway", "dam", "dam"), ("waterway", "weir", "weir"),
    ("waterway", "security_lock", "weir"),
    ("barrier", "dam", "dam"), ("barrier", "weir", "weir"),
)


def event_kind_from_rules(tags, rules):
    return next((kind for key, value, kind in rules if tags.get(key) == value), None)


def structure_event_kind(tags):
    """Return the supported event kind, or None for a waterway relation."""
    return event_kind_from_rules(tags, STRUCTURE_EVENT_RULES)


def is_waterway_relation(relation):
    return structure_event_kind(relation.tags) is None and (
        relation.tags.get("type") == "waterway"
        or "waterway" in relation.tags
    )
