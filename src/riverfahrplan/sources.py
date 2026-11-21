"""Source-waterbody and named-headwater recognition."""

from .model import MouthReceiver, RiverSource, SourceBranch
from .water_features import is_flowing_water_area, water_kind, water_area_event_kind


def _point_on_segment(point, start, end, tolerance=1e-12):
    px, py = point
    ax, ay = start
    bx, by = end
    cross = (px - ax) * (by - ay) - (py - ay) * (bx - ax)
    if abs(cross) > tolerance:
        return False
    return (
        min(ax, bx) - tolerance <= px <= max(ax, bx) + tolerance
        and min(ay, by) - tolerance <= py <= max(ay, by) + tolerance
    )


def _point_in_ring(point, ring):
    """Return whether a lon/lat point lies inside or on a closed ring."""
    if len(ring) < 4 or ring[0] != ring[-1]:
        return False
    inside = False
    px, py = point
    for start, end in zip(ring, ring[1:]):
        if _point_on_segment(point, start, end):
            return True
        ax, ay = start
        bx, by = end
        if (ay > py) != (by > py):
            intersection_x = ax + (py - ay) * (bx - ax) / (by - ay)
            if intersection_x > px:
                inside = not inside
    return inside


def _closed_rings(dataset, way_ids):
    """Join multipolygon member Ways into closed coordinate rings."""
    remaining = [
        list(dataset.ways[way_id].node_ids)
        for way_id in way_ids
        if way_id in dataset.ways and len(dataset.ways[way_id].node_ids) >= 2
    ]
    rings = []
    while remaining:
        node_ids = remaining.pop(0)
        while node_ids[0] != node_ids[-1]:
            match = next(
                (
                    (index, reverse)
                    for index, candidate in enumerate(remaining)
                    for reverse in (False, True)
                    if (candidate[-1] if reverse else candidate[0]) == node_ids[-1]
                ),
                None,
            )
            if match is None:
                break
            index, reverse = match
            candidate = remaining.pop(index)
            if reverse:
                candidate.reverse()
            node_ids.extend(candidate[1:])
        if node_ids[0] != node_ids[-1]:
            continue
        coordinates = [
            (dataset.nodes[node_id].lon, dataset.nodes[node_id].lat)
            for node_id in node_ids
            if node_id in dataset.nodes
        ]
        if len(coordinates) == len(node_ids):
            rings.append(coordinates)
    return rings


def _relation_contains_node(dataset, relation, node_id):
    node = dataset.nodes[node_id]
    point = (node.lon, node.lat)
    outer_ids = []
    inner_ids = []
    for member in relation.members:
        if member.get("type") != "way" or member.get("ref") is None:
            continue
        role = member.get("role") or "outer"
        if role == "outer":
            outer_ids.append(int(member["ref"]))
        elif role == "inner":
            inner_ids.append(int(member["ref"]))
    return (
        any(_point_in_ring(point, ring) for ring in _closed_rings(dataset, outer_ids))
        and not any(
            _point_in_ring(point, ring)
            for ring in _closed_rings(dataset, inner_ids)
        )
    )


def find_mouth_waterbody_python(dataset, mouth_node_id):
    """Prefer a mapped standing-water area containing the mouth node.

    Require complete closed geometry, including all multipolygon holes. A
    downstream centreline inside a lake does not make it the receiving river.
    Only the mouth is tested; upstream lake passages do not affect this choice.
    """
    node = dataset.nodes[mouth_node_id]
    point = (node.lon, node.lat)
    candidates = []
    relation_way_ids = set()

    def is_standing_water(tags):
        return (
            (tags.get("natural") == "water" or bool(tags.get("water")))
            and not is_flowing_water_area(tags)
            and not water_area_event_kind(tags.get('water'))
            and tags.get("waterway") not in {"river", "stream", "canal", "ditch", "drain"}
        )

    for relation in dataset.relations.values():
        if relation.tags.get("type") != "multipolygon" or not is_standing_water(relation.tags):
            continue
        members = [m for m in relation.members if m.get("type") == "way"
                   and (m.get("role") or "outer") in {"outer", "inner"}]
        ids = [int(m["ref"]) for m in members if m.get("ref") is not None]
        # Tagged outer Ways must not bypass a relation's holes or missing data.
        relation_way_ids.update(ids)
        if not ids or len(ids) != len(members) or any(
            way_id not in dataset.ways or len(dataset.ways[way_id].node_ids) < 2
            or any(n not in dataset.nodes for n in dataset.ways[way_id].node_ids)
            for way_id in ids
        ):
            continue
        complete = True
        for role in ("outer", "inner"):
            role_ids = [int(m["ref"]) for m in members if (m.get("role") or "outer") == role]
            rings = _closed_rings(dataset, role_ids)
            if (sum(len(ring) - 1 for ring in rings)
                    != sum(len(dataset.ways[i].node_ids) - 1 for i in role_ids)):
                complete = False
        if complete and _relation_contains_node(dataset, relation, mouth_node_id):
            candidates.append(MouthReceiver(
                object_type="relation", osm_id=relation.osm_id,
                name=relation.tags.get("name"), kind=water_kind(relation.tags),
                wikidata_id=relation.tags.get("wikidata"),
            ))

    for way in dataset.ways.values():
        if way.osm_id in relation_way_ids or not is_standing_water(way.tags):
            continue
        if (len(way.node_ids) < 4 or way.node_ids[0] != way.node_ids[-1]
                or any(n not in dataset.nodes for n in way.node_ids)):
            continue
        ring = [(dataset.nodes[n].lon, dataset.nodes[n].lat) for n in way.node_ids]
        if _point_in_ring(point, ring):
            candidates.append(MouthReceiver(
                object_type="way", osm_id=way.osm_id,
                name=way.tags.get("name"), kind=water_kind(way.tags),
                wikidata_id=way.tags.get("wikidata"),
            ))

    return min(candidates, key=lambda c: (
        c.object_type != "relation", not bool(c.name), c.osm_id,
    ), default=None)


def find_source_formation_python(dataset, path, river_name, wikidata_id, branches):
    """Recognize equally ranked named headwaters at the main stem's start.

    A formation requires at least two directed tributaries ending at the source
    node. Relation identity groups fragmented Ways. Any candidate carrying the
    target river's own name or Wikidata identity makes the situation an
    incomplete main-stem continuation instead of a confluence.
    """
    source = path[-1]
    incoming = [
        branch
        for branch in branches
        if (
            branch.kind == "tributary"
            or (branch.kind == "transfer" and branch.transfer_role == "destination")
        )
        and branch.junction_node_id == source
        and branch.rejoin_node_id is None
    ]
    groups = {}
    target_continuation = False

    for branch in incoming:
        relation = (
            dataset.relations.get(branch.relation_id)
            if branch.relation_id is not None
            else None
        )
        relation_tags = relation.tags if relation else {}
        way_ids = set(branch.way_ids or [branch.way_id])
        way_wikidata = next(
            (
                dataset.ways[way_id].tags.get("wikidata")
                for way_id in sorted(way_ids)
                if way_id in dataset.ways
                and dataset.ways[way_id].tags.get("wikidata")
            ),
            None,
        )
        branch_wikidata = relation_tags.get("wikidata") or way_wikidata
        branch_name = branch.label
        if branch_wikidata == wikidata_id or (
            branch_name and branch_name.casefold() == river_name.casefold()
        ):
            target_continuation = True
            continue
        if not branch_name:
            continue

        identity = (
            ("relation", branch.relation_id)
            if branch.relation_id is not None
            else ("name", branch_name.casefold())
        )
        group = groups.setdefault(
            identity,
            {
                "name": branch_name,
                "way_id": branch.way_id,
                "way_ids": set(),
                "relation_id": branch.relation_id,
                "wikidata_id": branch_wikidata,
                "destination": relation_tags.get("destination"),
                "waterway_type": (
                    relation_tags.get("waterway") or branch.waterway_type
                ),
                "side": branch.side,
                "branch_way_ids": set(),
            },
        )
        group["way_ids"].update(way_ids)
        group["branch_way_ids"].add(branch.way_id)

    candidate_rows = [
        {
            "name": group["name"],
            "way_ids": sorted(group["way_ids"]),
            "relation_id": group["relation_id"],
            "wikidata_id": group["wikidata_id"],
            "destination": group["destination"],
        }
        for group in groups.values()
    ]
    distinct_names = {group["name"].casefold() for group in groups.values()}
    if target_continuation or len(groups) < 2 or len(distinct_names) < 2:
        reason = "target_continuation" if target_continuation else None
        return [], set(), candidate_rows, reason

    ordered_groups = sorted(
        groups.values(),
        key=lambda group: (
            {"left": 0, "right": 2}.get(group["side"], 1),
            group["name"].casefold(),
            group["way_id"],
        ),
    )
    source_branches = [
        SourceBranch(
            name=group["name"],
            way_id=group["way_id"],
            way_ids=sorted(group["way_ids"]),
            relation_id=group["relation_id"],
            wikidata_id=group["wikidata_id"],
            destination=group["destination"],
            waterway_type=group["waterway_type"],
            side=group["side"],
        )
        for group in ordered_groups
    ]
    consumed_branch_way_ids = set().union(
        *(group["branch_way_ids"] for group in ordered_groups)
    )
    return source_branches, consumed_branch_way_ids, candidate_rows, None


def find_source_waterbody_python(dataset, result, path):
    """Find a mapped water or wetland area at the main stem's source.

    A source area may share the source node or contain it. Only actual areas
    are considered. Linear waterways, dams and other nearby objects must not
    replace the source with a guessed upstream waterway. If a water or wetland
    multipolygon contains the source, its relation is used instead of a
    separately tagged member Way. Relation membership roles are deliberately
    not interpreted as evidence that an area is the river's source.
    """
    source = path[-1]
    candidates = []
    relation_member_way_ids = set()

    def source_area_kind(tags):
        if tags.get("natural") == "wetland":
            return tags.get("wetland") or "wetland"
        return water_kind(tags)

    def is_source_area(tags):
        is_water_area = tags.get("natural") == "water" or bool(tags.get("water"))
        is_wetland_area = tags.get("natural") == "wetland"
        is_river_area = is_flowing_water_area(tags)
        return (is_water_area or is_wetland_area) and not is_river_area and not water_area_event_kind(tags.get('water'))

    for relation in dataset.relations.values():
        tags = relation.tags
        if tags.get("type") != "multipolygon" or not is_source_area(tags):
            continue
        member_way_ids = {
            int(member["ref"])
            for member in relation.members
            if member.get("type") == "way" and member.get("ref") is not None
        }
        touches_source = any(
            way_id in dataset.ways and source in dataset.ways[way_id].node_ids
            for way_id in member_way_ids
        )
        if not touches_source and not _relation_contains_node(
            dataset, relation, source
        ):
            continue
        relation_member_way_ids.update(member_way_ids)
        candidates.append(
            (
                tags,
                MouthReceiver(
                    object_type="relation",
                    osm_id=relation.osm_id,
                    name=tags.get("name"),
                    kind=source_area_kind(tags),
                    bank=None,
                    wikidata_id=tags.get("wikidata"),
                ),
            )
        )

    for way in dataset.ways.values():
        if (
            way.osm_id in result.main_way_ids
            or way.osm_id in relation_member_way_ids
            or len(way.node_ids) < 4
            or way.node_ids[0] != way.node_ids[-1]
        ):
            continue
        tags = way.tags
        if not is_source_area(tags):
            continue
        coordinates = [
            (dataset.nodes[node_id].lon, dataset.nodes[node_id].lat)
            for node_id in way.node_ids
            if node_id in dataset.nodes
        ]
        source_node = dataset.nodes[source]
        if source not in way.node_ids and not _point_in_ring(
            (source_node.lon, source_node.lat), coordinates
        ):
            continue
        candidates.append(
            (
                tags,
                MouthReceiver(
                    object_type="way",
                    osm_id=way.osm_id,
                    name=tags.get("name"),
                    kind=source_area_kind(tags),
                    bank=None,
                    wikidata_id=tags.get("wikidata"),
                ),
            )
        )

    candidates.sort(
        key=lambda item: (
            0 if item[1].name else 1,
            0 if item[0].get("wikidata") else 1,
            0 if item[1].object_type == "relation" else 1,
            item[1].osm_id,
        )
    )
    return (
        candidates[0][1] if candidates else None,
        [candidate for _tags, candidate in candidates],
    )


def find_mouth_waterbody(dataset, mouth_node_id, *, backend="python", rust_command=None):
    """Select the containing standing area with an explicit migration backend."""
    from .terminal_waterbodies import select_waterbody
    return select_waterbody(dataset, mouth_node_id, (), "mouth", backend=backend,
                            rust_command=rust_command,
                            reference=lambda: find_mouth_waterbody_python(dataset, mouth_node_id))


def find_source_waterbody(dataset, result, path, *, backend="python", rust_command=None):
    """Select source areas and ordered candidates with an explicit backend."""
    if backend == "python":
        return find_source_waterbody_python(dataset, result, path)
    from .terminal_waterbodies import select_waterbody
    return select_waterbody(dataset, path[-1], result.main_way_ids, "source", backend=backend,
                            rust_command=rust_command,
                            reference=lambda: find_source_waterbody_python(dataset, result, path))


def describe_source_python(dataset, path, source_waterbody, source_branches):
    """Build a self-contained source description from explicit topology.

    Source areas have already passed :func:`find_source_waterbody`: their
    boundary touches the source node or their polygon contains it.  This helper
    deliberately performs no distance/nearest-object matching.
    """
    source_node_id = path[-1]
    node_tags = dataset.nodes[source_node_id].tags
    if source_branches:
        return RiverSource(
            kind="confluence",
            object_type="node",
            osm_id=source_node_id,
        )
    if source_waterbody is not None:
        return RiverSource(
            kind="source_area",
            object_type=source_waterbody.object_type,
            osm_id=source_waterbody.osm_id,
            name=source_waterbody.name,
            subtype=source_waterbody.kind,
            wikidata_id=source_waterbody.wikidata_id,
        )

    natural = node_tags.get("natural")
    if natural in {"spring", "hot_spring"}:
        kind = "spring"
        subtype = node_tags.get("spring:type") or natural
    elif node_tags.get("name"):
        kind = "named_source"
        subtype = None
    else:
        kind = "point"
        subtype = None
    return RiverSource(
        kind=kind,
        object_type="node",
        osm_id=source_node_id,
        name=node_tags.get("name"),
        subtype=subtype,
        wikidata_id=node_tags.get("wikidata"),
    )


def find_source_formation(dataset, path, river_name, wikidata_id, branches, *, backend="python", rust_command=None):
    from .source_classification import formation
    return formation(dataset, path, river_name, wikidata_id, branches, backend=backend, rust_command=rust_command,
                     reference=lambda: find_source_formation_python(dataset, path, river_name, wikidata_id, branches))


def describe_source(dataset, path, source_waterbody, source_branches, *, backend="python", rust_command=None):
    from .source_classification import description
    return description(dataset, path, source_waterbody, source_branches, backend=backend, rust_command=rust_command,
                       reference=lambda: describe_source_python(dataset, path, source_waterbody, source_branches))
