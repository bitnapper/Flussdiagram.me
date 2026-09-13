"""Recognition of named headwaters that form a main river."""

from .model import SourceBranch


def find_source_formation(dataset, path, river_name, wikidata_id, branches):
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
        if branch.kind == "tributary"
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

