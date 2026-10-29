"""Shared declarative hydrology rules; no graph or geometry imports."""

MIN_UNDERGROUND_KM = 0.15

WAY_EVENT_RULES = (
    ("waterway", "dam", "dam"), ("waterway", "weir", "weir"),
    ("barrier", "dam", "dam"), ("barrier", "weir", "weir"),
)
STRUCTURE_EVENT_RULES = (
    ("waterway", "dam", "dam"), ("waterway", "weir", "weir"),
    ("waterway", "security_lock", "weir"),
    ("barrier", "dam", "dam"), ("barrier", "weir", "weir"),
)


