"""Intersect rendered river paths with OSM boundary polygons from PBF extracts."""

from shapely.geometry import LineString, Point
from shapely.ops import polygonize, unary_union
from shapely.strtree import STRtree


def _category(tags):
    boundary = tags.get("boundary")
    if boundary == "administrative":
        if tags.get("admin_level") in {None, "2", "4"}:
            return None
        return "administrative"
    if boundary in {"national_park", "protected_area"}:
        return "protected"
    return None


def _rings(dataset, ways):
    lines = []
    for way in ways:
        if way is None or len(way.node_ids) < 2:
            return None
        if any(node_id not in dataset.nodes for node_id in way.node_ids):
            return None
        coords = [(dataset.nodes[n].lon, dataset.nodes[n].lat) for n in way.node_ids]
        lines.append(LineString(coords))
    return list(polygonize(lines))


def _relation_polygon(dataset, relation):
    groups = {"outer": [], "inner": []}
    for member in relation.members:
        if member.get("type") != "way":
            # Nested relations cannot be reliably assembled by this adapter.
            return None
        role = member.get("role") or "outer"
        if role in groups:
            groups[role].append(dataset.ways.get(int(member["ref"])))
    if not groups["outer"]:
        return None
    outer = _rings(dataset, groups["outer"])
    inner = _rings(dataset, groups["inner"])
    if not outer or inner is None:
        return None
    geometry = unary_union(outer)
    if inner:
        geometry = geometry.difference(unary_union(inner))
    return geometry if geometry.is_valid and not geometry.is_empty else None


class PythonAreaIndex:
    def __init__(self, dataset):
        self.areas = []
        self.geometries = []
        relation_ways = set()
        for relation in dataset.relations.values():
            category = _category(relation.tags)
            if not category:
                continue
            relation_ways.update(int(m["ref"]) for m in relation.members
                                 if m.get("type") == "way")
            geometry = _relation_polygon(dataset, relation)
            if geometry is not None:
                self._add("relation", relation.osm_id, relation.tags,
                          category, geometry)
        for way in dataset.ways.values():
            category = _category(way.tags)
            if not category or way.osm_id in relation_ways:
                continue
            rings = _rings(dataset, [way])
            if rings and way.node_ids[0] == way.node_ids[-1]:
                self._add("way", way.osm_id, way.tags, category,
                          unary_union(rings))
        self.tree = STRtree(self.geometries) if self.geometries else None

    def _add(self, object_type, osm_id, tags, category, geometry):
        if geometry.is_empty or not geometry.is_valid:
            return
        self.areas.append({"object_type": object_type, "osm_id": osm_id,
                           "category": category, "name": tags.get("name"),
                           "wikidata_id": tags.get("wikidata"),
                           "admin_level": tags.get("admin_level"),
                           "boundary": tags.get("boundary")})
        self.geometries.append(geometry)

    def intersect(self, path, nodes):
        if any(n not in nodes for n in path):
            return []
        coordinates = [(nodes[n].lon, nodes[n].lat) for n in path]
        if len(coordinates) < 2 or self.tree is None:
            return []
        line = LineString(coordinates)
        matches = []
        for index in self.tree.query(line):
            polygon = self.geometries[int(index)]
            # A crossing with positive interior length qualifies; a touch or
            # a line that only follows the boundary does not.
            interior = polygon.intersection(line).difference(polygon.boundary)
            if interior.length > 0:
                matches.append(self.areas[int(index)])
        return sorted(matches, key=lambda area: (
            area["category"], area["admin_level"] or "", area["name"] or "",
            area["object_type"], area["osm_id"]))
    def containing_point(self, lon, lat):
        """Return areas covering a point, retaining boundary-only matches."""
        if self.tree is None or lon is None or lat is None:
            return []
        point = Point(lon, lat)
        matches = []
        for index in self.tree.query(point):
            polygon = self.geometries[int(index)]
            if not polygon.covers(point):
                continue
            matches.append({
                **self.areas[int(index)],
                "match": "interior" if polygon.contains(point) else "boundary",
            })
        return sorted(matches, key=lambda area: (
            area["category"], area["admin_level"] or "", area["name"] or "",
            area["object_type"], area["osm_id"]))


class AreaIndex(PythonAreaIndex):
    def __new__(cls, dataset, *, backend="python", rust_command=None):
        if backend not in {"python", "rust", "compare"}:
            raise ValueError("unknown area backend")
        if backend != "python":
            from .areas_rust import NativeAreaIndex
            return NativeAreaIndex(dataset, backend=backend, rust_command=rust_command)
        return super().__new__(cls)

    def __init__(self, dataset, *, backend="python", rust_command=None):
        super().__init__(dataset)
