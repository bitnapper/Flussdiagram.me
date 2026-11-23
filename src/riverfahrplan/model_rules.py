"""Shared declarative hydrology rules; no graph or geometry imports."""

from .shared_data import WATER_RULES

MIN_UNDERGROUND_KM = 0.15

WAY_EVENT_RULES = tuple(map(tuple, WATER_RULES['way_events']))
STRUCTURE_EVENT_RULES = tuple(map(tuple, WATER_RULES['structure_events']))


