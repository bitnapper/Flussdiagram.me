from collections import Counter
from .qa_finding import QaFinding

import networkx as nx

from .graph import is_flowing_waterway, untyped_waterway_member
from .structure_relations import is_waterway_relation
from .river_identity import relation_river_id
from .waterway_selection import CATALOGUE_WATERWAYS


def _target_waterway_relations(dataset, wikidata_id):
    return [
        relation
        for relation in dataset.relations.values()
        if relation.tags.get("wikidata") == wikidata_id
        and is_waterway_relation(relation)
    ]


def _relation_way_ids(relation):
    return {
        int(member["ref"])
        for member in relation.members
        if member.get("type") == "way" and member.get("ref") is not None
    }


KNOWN_WATERWAY_MEMBER_ROLES = {
    "",
    "main_stream",
    "side_stream",
    "anabranch",
    "tributary",
    "distributary",
    "spring",
    "mouth",
}
RELATION_METADATA_KEYS = ("image", "wikimedia_commons", "wikipedia")
MAIN_STREAM_ROLES = {"", "main_stream"}
SIDE_STREAM_ROLES = {"side_stream", "anabranch", "tributary", "distributary"}


def collect_structural_qa_findings(dataset, wikidata_ids=None, *, backend="python", rust_command=None):
    if wikidata_ids is not None:
        wikidata_ids = tuple(wikidata_ids)
    from .structural_qa_rust import collect
    return collect(dataset, wikidata_ids, backend=backend, rust_command=rust_command,
                   reference=lambda: collect_structural_qa_findings_python(dataset, wikidata_ids))


def _fgkz_codes(tags):
    return {code.strip() for code in tags.get("ref:fgkz", "").split(";") if code.strip()}


def _continuation_ways(dataset, waterway_relations, selected_relations):
    names = {relation.tags.get("name", "").strip() for relation in selected_relations} - {""}
    if not names:
        return {}
    member_way_ids = set()
    from .structural_qa_rust import reference_id

    for relation in waterway_relations:
        member_way_ids.update(
            ref for member in relation.members if member.get("type") == "way"
            and type(ref := reference_id(member.get("ref"))) is int
        )
    by_name_and_node = {}
    for way_id, way in dataset.ways.items():
        if way_id in member_way_ids or way.tags.get("waterway") not in CATALOGUE_WATERWAYS:
            continue
        name = way.tags.get("name", "").strip()
        if name not in names or len(way.node_ids) < 2:
            continue
        start, end = way.node_ids[0], way.node_ids[-1]
        if start != end:
            by_name_and_node.setdefault((name, start), []).append((way_id, True))
            by_name_and_node.setdefault((name, end), []).append((way_id, False))
    return by_name_and_node


def _continuation_findings(dataset, relation, river_id, main_way_ids, by_name_and_node):
    name = relation.tags.get("name", "").strip()
    if not name or not by_name_and_node:
        return
    main_ways = [dataset.ways.get(way_id) for way_id in main_way_ids]
    if any(way is None or len(way.node_ids) < 2 for way in main_ways):
        return
    node_counts = Counter(node_id for way in main_ways for node_id in way.node_ids)
    connections = {}
    for way in main_ways:
        for at_start, node_id in ((True, way.node_ids[0]), (False, way.node_ids[-1])):
            if node_counts[node_id] != 1 or node_id not in dataset.nodes:
                continue
            candidates = [
                way_id for way_id, candidate_at_start in by_name_and_node.get((name, node_id), ())
                if candidate_at_start != at_start
                and (not dataset.ways[way_id].tags.get("wikidata")
                     or dataset.ways[way_id].tags["wikidata"] == river_id)
                and all(other == node_id or other not in node_counts
                        for other in dataset.ways[way_id].node_ids)
            ]
            if len(candidates) == 1:
                connections.setdefault(candidates[0], []).append(node_id)
    for way_id, node_ids in sorted(connections.items()):
        yield QaFinding(
            "same_name_waterway_continuation",
            f"OSM-Way {way_id} ist eine mögliche gleichnamige Fortsetzung "
            f"der Wasserweg-Relation {relation.osm_id}",
            wikidata_id=river_id,
            object_type="way",
            osm_id=way_id,
            details={"relation_id": relation.osm_id, "connection_node_ids": sorted(node_ids)},
        )


def collect_structural_qa_findings_python(dataset, wikidata_ids=None):
    """Return cheap relation findings that do not require a rendered model."""
    selected_ids = set(wikidata_ids) if wikidata_ids is not None else None
    waterway_relations = [relation for relation in dataset.relations.values()
                          if is_waterway_relation(relation)]
    relations = [relation for relation in waterway_relations
                 if selected_ids is None or relation_river_id(relation) in selected_ids]
    continuations = _continuation_ways(dataset, waterway_relations, relations)
    findings = []
    available_by_type = {
        "node": dataset.nodes,
        "way": dataset.ways,
        "relation": dataset.relations,
    }
    relations_by_qid = {}
    for relation in relations:
        relations_by_qid.setdefault(relation_river_id(relation), []).append(relation)

    for wikidata_id, matching in sorted(relations_by_qid.items()):
        if len(matching) > 1:
            relation_ids = sorted(relation.osm_id for relation in matching)
            findings.append(
                QaFinding(
                    "multiple_main_relations",
                    f"Mehrere Wasserweg-Relationen tragen {wikidata_id}: "
                    f"{', '.join(map(str, relation_ids))}; bitte auf doppelte "
                    "oder aufgeteilte Relation prüfen",
                    wikidata_id=wikidata_id,
                    details={"relation_ids": relation_ids},
                )
            )

    for relation in sorted(relations, key=lambda item: item.osm_id):
        wikidata_id = relation_river_id(relation)
        members = [
            member for member in relation.members if member.get("ref") is not None
        ]
        way_members = [member for member in members if member.get("type") == "way"]
        main_way_members = [
            member
            for member in way_members
            if (member.get("role") or "") in MAIN_STREAM_ROLES
        ]
        side_way_members = [
            member
            for member in way_members
            if (member.get("role") or "") in SIDE_STREAM_ROLES
        ]
        nested_main_members = [
            member
            for member in members
            if member.get("type") == "relation"
            and (member.get("role") or "") in MAIN_STREAM_ROLES
        ]

        if not main_way_members and not nested_main_members:
            role_counts = Counter((member.get("role") or "") for member in way_members)
            role_summary = ", ".join(
                f"{count} {role or '<leer>'}"
                for role, count in sorted(role_counts.items())
            )
            if side_way_members:
                message = (
                    f"OSM-Relation {relation.osm_id} besitzt "
                    f"{len(side_way_members)} Nebenlauf-Way-Mitglieder "
                    f"({role_summary}), aber keinen Hauptlauf mit leerer Rolle "
                    "oder role=main_stream"
                )
            else:
                message = (
                    f"OSM-Relation {relation.osm_id} besitzt keine "
                    "Hauptlauf-Way-Mitglieder mit leerer Rolle oder "
                    "role=main_stream"
                )
            findings.append(
                QaFinding(
                    "waterway_relation_without_main_stream",
                    message,
                    severity="error",
                    wikidata_id=wikidata_id,
                    object_type="relation",
                    osm_id=relation.osm_id,
                    details={
                        "main_way_members": 0,
                        "side_way_members": len(side_way_members),
                        "member_roles": dict(sorted(role_counts.items())),
                    },
                )
            )
        elif not main_way_members and nested_main_members:
            nested_ids = sorted(int(member["ref"]) for member in nested_main_members)
            findings.append(
                QaFinding(
                    "nested_main_relation_unsupported",
                    f"OSM-Relation {relation.osm_id} verwendet ausschließlich "
                    "verschachtelte Relationen als Hauptlauf; dieser Aufbau wird "
                    "noch nicht als Hauptgraph unterstützt",
                    severity="error",
                    wikidata_id=wikidata_id,
                    object_type="relation",
                    osm_id=relation.osm_id,
                    details={"nested_relation_ids": nested_ids},
                )
            )

        unknown_roles = sorted(
            {
                member.get("role") or ""
                for member in members
                if (member.get("role") or "") not in KNOWN_WATERWAY_MEMBER_ROLES
            }
        )
        if unknown_roles:
            findings.append(
                QaFinding(
                    "unknown_waterway_member_role",
                    f"OSM-Relation {relation.osm_id} verwendet unbekannte "
                    f"Member-Rollen: {', '.join(unknown_roles)}",
                    wikidata_id=wikidata_id,
                    object_type="relation",
                    osm_id=relation.osm_id,
                    details={"roles": unknown_roles},
                )
            )

        tributary_ids = set()
        for member in members:
            if member.get("type") != "relation" or member.get("role") != "tributary":
                continue
            member_id = int(member["ref"])
            target = dataset.relations.get(member_id)
            if target is not None and is_waterway_relation(target):
                tributary_ids.add(member_id)
        if tributary_ids:
            relation_ids = sorted(tributary_ids)
            findings.append(
                QaFinding(
                    "deprecated_waterway_tributary_relation",
                    f"OSM-Relation {relation.osm_id} enthält Wasserweg-Relationen "
                    "mit der veralteten Rolle tributary: "
                    + ", ".join(map(str, relation_ids)),
                    wikidata_id=wikidata_id,
                    object_type="relation",
                    osm_id=relation.osm_id,
                    details={"relation_ids": relation_ids},
                )
            )

        identities = [
            (member.get("type"), int(member["ref"])) for member in members
        ]
        duplicates = sorted(
            identity
            for identity, count in Counter(identities).items()
            if count > 1
        )
        if duplicates:
            findings.append(
                QaFinding(
                    "duplicate_main_relation_members",
                    f"OSM-Relation {relation.osm_id} enthält Mitglieder mehrfach: "
                    + ", ".join(f"{kind} {osm_id}" for kind, osm_id in duplicates),
                    wikidata_id=wikidata_id,
                    object_type="relation",
                    osm_id=relation.osm_id,
                    details={
                        "members": [
                            {"object_type": kind, "osm_id": osm_id}
                            for kind, osm_id in duplicates
                        ]
                    },
                )
            )

        missing = sorted(
            {
                (kind, osm_id)
                for kind, osm_id in identities
                if kind in available_by_type
                and osm_id not in available_by_type[kind]
            }
        )
        if missing:
            findings.append(
                QaFinding(
                    "missing_main_relation_members",
                    f"OSM-Relation {relation.osm_id} verweist auf nicht geladene "
                    "Mitglieder: "
                    + ", ".join(f"{kind} {osm_id}" for kind, osm_id in missing),
                    severity="error",
                    wikidata_id=wikidata_id,
                    object_type="relation",
                    osm_id=relation.osm_id,
                    details={
                        "members": [
                            {"object_type": kind, "osm_id": osm_id}
                            for kind, osm_id in missing
                        ]
                    },
                )
            )

        main_way_ids = sorted({int(member["ref"]) for member in main_way_members})
        if not nested_main_members:
            findings.extend(_continuation_findings(
                dataset, relation, wikidata_id, main_way_ids, continuations,
            ))
        relation_codes = _fgkz_codes(relation.tags)
        if not relation_codes and main_way_ids and not nested_main_members:
            first_way = dataset.ways.get(main_way_ids[0])
            common_codes = _fgkz_codes(first_way.tags) if first_way is not None else set()
            if len(common_codes) == 1 and all(
                way_id in dataset.ways and _fgkz_codes(dataset.ways[way_id].tags) == common_codes
                for way_id in main_way_ids
            ):
                code, = common_codes
                findings.append(
                    QaFinding(
                        "move_main_way_fgkz_to_relation",
                        f"Alle Hauptlauf-Ways von OSM-Relation {relation.osm_id} tragen "
                        f"ref:fgkz={code}; Kennzahl an der Relation eintragen",
                        wikidata_id=wikidata_id,
                        object_type="relation",
                        osm_id=relation.osm_id,
                        details={"way_ids": main_way_ids, "fgkz": code},
                    )
                )

        for way_id in main_way_ids:
            way = dataset.ways.get(way_id)
            if way is None:
                continue
            way_codes = _fgkz_codes(way.tags) if relation_codes else set()
            if way_codes and way_codes == relation_codes:
                codes = sorted(way_codes)
                findings.append(
                    QaFinding(
                        "redundant_main_way_fgkz",
                        f"OSM-Way {way_id} wiederholt ref:fgkz={';'.join(codes)} "
                        f"aus der Wasserweg-Relation {relation.osm_id}",
                        wikidata_id=wikidata_id,
                        object_type="way",
                        osm_id=way_id,
                        details={"relation_id": relation.osm_id, "fgkz_codes": codes},
                    )
                )
            metadata = {
                key: value
                for key in RELATION_METADATA_KEYS
                if (value := way.tags.get(key, "").strip())
                and relation.tags.get(key, "").strip() in {"", value}
            }
            if metadata:
                findings.append(
                    QaFinding(
                        "main_way_relation_metadata",
                        f"OSM-Way {way_id} trägt allgemeine Metadaten "
                        f"({', '.join(metadata)}); Pflege an Wasserweg-Relation "
                        f"{relation.osm_id} prüfen",
                        wikidata_id=wikidata_id,
                        object_type="way",
                        osm_id=way_id,
                        details={"relation_id": relation.osm_id, "tags": metadata},
                    )
                )
            inherited_type = (
                untyped_waterway_member(way.tags)
                and is_flowing_waterway(relation.tags, is_main=True)
            )
            if not is_flowing_waterway(way.tags, is_main=True) and not inherited_type:
                waterway_type = way.tags.get("waterway")
                findings.append(
                    QaFinding(
                        "unsupported_main_waterway_type",
                        f"OSM-Way {way_id} ist Hauptlauf-Mitglied von Relation "
                        f"{relation.osm_id}, wird mit waterway="
                        f"{waterway_type or '<fehlt>'} aber nicht als "
                        "hydrologische Linie unterstützt",
                        severity="error",
                        wikidata_id=wikidata_id,
                        object_type="way",
                        osm_id=way_id,
                        details={
                            "relation_id": relation.osm_id,
                            "waterway": waterway_type,
                        },
                    )
                )
            missing_nodes = sorted(
                {node_id for node_id in way.node_ids if node_id not in dataset.nodes}
            )
            if missing_nodes:
                findings.append(
                    QaFinding(
                        "missing_main_way_nodes",
                        f"OSM-Way {way_id} des Hauptflusses enthält nicht "
                        f"geladene Nodes: {', '.join(map(str, missing_nodes))}",
                        severity="error",
                        wikidata_id=wikidata_id,
                        object_type="way",
                        osm_id=way_id,
                        details={
                            "relation_id": relation.osm_id,
                            "node_ids": missing_nodes,
                        },
                    )
                )

    return findings


def _named_waterway_candidates(model):
    """Yield rendered hydrologic objects that can reasonably have Wikidata."""
    for branch in model.branches:
        if branch.label and branch.waterway_type != "fish_pass":
            yield branch.label, branch.relation_id, set(
                branch.way_ids or [branch.way_id]
            )

    for branch in model.source_branches:
        if branch.name and branch.waterway_type != "fish_pass":
            yield branch.name, branch.relation_id, set(
                branch.way_ids or [branch.way_id]
            )

    for passage in model.passages:
        if passage.label:
            if passage.object_type == "relation":
                yield passage.label, passage.osm_id, set()
            elif passage.object_type == "way":
                yield passage.label, None, {passage.osm_id}

    for waterbody in (model.source_waterbody, model.mouth_receiver):
        if waterbody is None or not waterbody.name:
            continue
        if waterbody.object_type == "relation":
            yield waterbody.name, waterbody.osm_id, set()
        elif waterbody.object_type == "way":
            yield waterbody.name, None, {waterbody.osm_id}


def _missing_wikidata_findings(dataset, model):
    findings = []
    seen = set()
    # A main/side stream is identified by its waterway relation. Tributary and
    # distributary memberships describe connections to a different waterway.
    identified_members = {
        int(member["ref"])
        for relation in dataset.relations.values()
        if relation.tags.get("wikidata") and is_waterway_relation(relation)
        for member in relation.members
        if member.get("type") == "way" and member.get("ref") is not None
        and (member.get("role") or "") in {"", "main_stream", "side_stream", "anabranch"}
    }
    for name, relation_id, way_ids in _named_waterway_candidates(model):
        relation = (
            dataset.relations.get(relation_id)
            if relation_id is not None
            else None
        )
        if relation is not None:
            identity = ("relation", relation.osm_id)
            if identity in seen:
                continue
            seen.add(identity)
            member_way_ids = _relation_way_ids(relation)
            all_way_ids = way_ids | member_way_ids
            # A partial relation download cannot prove that no member Way has
            # wikidata=* and therefore must not create a candidate warning.
            if member_way_ids - set(dataset.ways):
                continue
            tags = [relation.tags] + [
                dataset.ways[way_id].tags
                for way_id in sorted(all_way_ids)
                if way_id in dataset.ways
            ]
            if any(item.get("wikidata") for item in tags):
                continue
            object_label = f"OSM-Relation {relation.osm_id}"
            scope = "weder an der Relation noch an ihren Way-Mitgliedern"
        else:
            loaded_way_ids = sorted(way_ids & set(dataset.ways))
            if not loaded_way_ids:
                continue
            identity = ("ways", tuple(loaded_way_ids))
            if identity in seen:
                continue
            seen.add(identity)
            if any(
                dataset.ways[way_id].tags.get("wikidata") or way_id in identified_members
                for way_id in loaded_way_ids
            ):
                continue
            if len(loaded_way_ids) == 1:
                object_label = f"OSM-Way {loaded_way_ids[0]}"
                object_type = "way"
                osm_id = loaded_way_ids[0]
                details = None
            else:
                object_label = "OSM-Ways " + ", ".join(map(str, loaded_way_ids))
                object_type = None
                osm_id = None
                details = {"way_ids": loaded_way_ids}
            findings.append(
                QaFinding(
                    "named_waterway_without_wikidata",
                    f"Benanntes Gewässer '{name}' ({object_label}) besitzt kein "
                    "wikidata=*; möglicher Wikidata-Kandidat",
                    wikidata_id=model.wikidata_id,
                    object_type=object_type,
                    osm_id=osm_id,
                    details=details,
                )
            )
            continue

        findings.append(
            QaFinding(
                "named_waterway_without_wikidata",
                f"Benanntes Gewässer '{name}' ({object_label}) besitzt {scope} "
                "wikidata=*; möglicher Wikidata-Kandidat",
                wikidata_id=model.wikidata_id,
                object_type="relation",
                osm_id=relation.osm_id,
            )
        )
    return findings


def collect_osm_qa_findings(dataset, result, model, *, backend="python", rust_command=None, retained_model_key=None, prepared_qa=None):
    from .model_qa_rust import collect
    return collect(dataset, result, model, backend=backend, rust_command=rust_command,
                   reference=lambda: collect_osm_qa_findings_python(dataset, result, model),
                   retained_model_key=retained_model_key, prepared_qa=prepared_qa)


def _passage_leaves_water(dataset, passage, segment):
    from math import isfinite

    from shapely.errors import GEOSException
    from shapely.geometry import LineString, Polygon
    from .areas import _relation_polygon

    def coordinates(ids):
        points = [(dataset.nodes[n].lon, dataset.nodes[n].lat) for n in ids if n in dataset.nodes]
        if len(points) == len(ids) and all(isfinite(c) for point in points for c in point):
            return points
        return None

    route = coordinates(segment)
    if route is None:
        return False
    try:
        if passage.object_type == "way":
            ids = dataset.ways[passage.osm_id].node_ids
            if len(ids) < 4 or ids[0] != ids[-1] or (ring := coordinates(ids)) is None:
                return False
            area = Polygon(ring)
        else:
            relation = dataset.relations[passage.osm_id]
            ends = {"outer": Counter(), "inner": Counter()}
            for member in relation.members:
                role = member.get("role") or "outer"
                if member.get("type") != "way":
                    return False
                if role not in ends:
                    continue
                try:
                    ref = int(member.get("ref"))
                except (TypeError, ValueError, OverflowError):
                    return False
                way = dataset.ways.get(ref) if type(ref) is int else None
                if way is None or len(way.node_ids) < 2 or coordinates(way.node_ids) is None:
                    return False
                ends[role].update((way.node_ids[0], way.node_ids[-1]))
            if any(count % 2 for group in ends.values() for count in group.values()):
                return False
            area = _relation_polygon(dataset, relation)
        return bool(area is not None and not area.is_empty and area.is_valid
                    and LineString(route).difference(area).length > 0)
    except GEOSException:
        return False


def _flowline_findings(dataset, result, model, main_index):
    """Check the OSM topology of modeled through-passages."""
    for passage in model.passages:
        if getattr(passage, "kind", None) not in {"lake", "pond", "reservoir", "basin", "water"}:
            continue
        if passage.upstream_km <= passage.downstream_km:
            continue
        endpoints = [passage.downstream_node_id, passage.upstream_node_id]
        start, end = (main_index.get(node_id) for node_id in endpoints)
        if start is None or end is None or start >= end:
            continue
        if passage.object_type == "way":
            boundary_ways = [dataset.ways.get(passage.osm_id)]
        elif passage.object_type == "relation" and passage.osm_id in dataset.relations:
            from .structural_qa_rust import reference_id

            boundary_ways = [
                dataset.ways.get(ref) if type(ref := reference_id(member.get("ref"))) is int else None
                for member in dataset.relations[passage.osm_id].members
                if member.get("type") == "way" and (member.get("role") or "outer") == "outer"
            ]
        else:
            continue
        if not boundary_ways or any(way is None for way in boundary_ways):
            continue
        boundary_nodes = {node_id for way in boundary_ways for node_id in way.node_ids}
        # A route ending inside the water is not a through-passage.
        if ((start == 0 and endpoints[0] not in boundary_nodes)
                or (end == len(model.main_path) - 1 and endpoints[1] not in boundary_nodes)):
            continue
        if any(node_id not in dataset.nodes for node_id in endpoints):
            continue
        if any(
            terminal is not None
            and (terminal.object_type, terminal.osm_id) == (passage.object_type, passage.osm_id)
            for terminal in (model.source_waterbody, model.mouth_receiver)
        ):
            continue
        segment = model.main_path[start:end + 1]
        missing = [node_id for node_id in endpoints if node_id not in boundary_nodes]
        has_flowline = not missing and any(
            (way := dataset.ways.get(way_id)) is not None
            and way.tags.get("waterway") == "flowline"
            and (way.node_ids == segment or way.node_ids == segment[::-1])
            for way_id in result.main_way_ids
        )
        if not missing and _passage_leaves_water(dataset, passage, segment):
            yield QaFinding(
                "standing_water_passage_leaves_water",
                f"Durchfluss durch OSM-{passage.object_type} {passage.osm_id} "
                "verlässt zwischen Ein- und Auslauf die Wasserfläche",
                wikidata_id=model.wikidata_id,
                object_type=passage.object_type,
                osm_id=passage.osm_id,
                details={"endpoint_node_ids": endpoints},
            )
        if has_flowline:
            continue
        message = ("Uferknoten an Ein- und Auslauf prüfen" if missing else
                   "eigenen waterway=flowline-Way zwischen den Uferknoten prüfen")
        yield QaFinding(
            "standing_water_passage_flowline",
            f"Durchfluss durch OSM-{passage.object_type} {passage.osm_id}: {message}",
            wikidata_id=model.wikidata_id,
            object_type=passage.object_type,
            osm_id=passage.osm_id,
            details={"endpoint_node_ids": endpoints, "missing_boundary_node_ids": missing},
        )


def collect_osm_qa_findings_python(dataset, result, model):
    """Return high-confidence OSM topology findings for console reporting."""
    findings = []
    mouth_id = getattr(model, "mouth_node_id", None)
    if (mouth_id is not None and model.mouth_receiver is None
            and model.main_path and model.main_path[0] == mouth_id
            and mouth_id in dataset.nodes):
        findings.append(QaFinding(
            "missing_mouth_receiver",
            f"Am Endknoten {mouth_id} wurde im OSM-Extrakt kein Anschluss an ein "
            "Fließgewässer, ein stehendes Gewässer oder das Meer erkannt.",
            severity="error", wikidata_id=model.wikidata_id,
            object_type="node", osm_id=mouth_id,
        ))
    relations = _target_waterway_relations(dataset, model.wikidata_id)

    if len(relations) > 1:
        relation_ids = sorted(item.osm_id for item in relations)
        findings.append(
            QaFinding(
                "multiple_main_relations",
                f"Mehrere Wasserweg-Relationen tragen {model.wikidata_id}: "
                f"{', '.join(map(str, relation_ids))}; bitte auf doppelte oder "
                "aufgeteilte Relation prüfen",
                wikidata_id=model.wikidata_id,
                details={"relation_ids": relation_ids},
            )
        )

    role_relations = relations
    if not relations and model.wikidata_id.startswith("R"):
        role_relations = [
            relation for relation in dataset.relations.values()
            if relation_river_id(relation) == model.wikidata_id and is_waterway_relation(relation)
        ]
    if len(role_relations) == 1:
        from .structural_qa_rust import reference_id

        relation = role_relations[0]
        mouth_id = getattr(model, "mouth_node_id", None)
        if mouth_id in dataset.nodes:
            if not any(
                member.get("type") == "node"
                and member.get("role") == "mouth"
                and member.get("ref") is not None
                and reference_id(member["ref"]) == mouth_id
                for member in relation.members
            ):
                findings.append(
                    QaFinding(
                        "missing_mouth_relation_member",
                        f"OSM-Relation {relation.osm_id} führt den erkannten "
                        f"Mündungsknoten {mouth_id} nicht als Mitglied mit role=mouth",
                        wikidata_id=model.wikidata_id,
                        object_type="relation",
                        osm_id=relation.osm_id,
                        details={"mouth_node_id": mouth_id},
                    )
                )

        spring_members = {
            node_id for member in relation.members
            if member.get("type") == "node" and member.get("role") == "spring"
            and type(node_id := reference_id(member.get("ref"))) is int
        }
        missing_springs = sorted({
            node_id for node_id in model.main_path
            if node_id in dataset.nodes and dataset.nodes[node_id].tags.get("natural") == "spring"
            and node_id not in spring_members
        })
        if missing_springs:
            findings.append(
                QaFinding(
                    "missing_spring_relation_members",
                    f"OSM-Relation {relation.osm_id} führt Quellknoten am Hauptlauf "
                    "nicht als Mitglieder mit role=spring: "
                    + ", ".join(map(str, missing_springs)),
                    wikidata_id=model.wikidata_id,
                    object_type="relation",
                    osm_id=relation.osm_id,
                    details={"spring_node_ids": missing_springs},
                )
            )

    for relation in relations:
        member_way_ids = [
            int(member["ref"])
            for member in relation.members
            if member.get("type") == "way" and member.get("ref") is not None
        ]
        missing = sorted(set(member_way_ids) - set(dataset.ways))
        if missing:
            findings.append(
                QaFinding(
                    "missing_main_relation_members",
                    f"OSM-Relation {relation.osm_id} verweist auf nicht geladene "
                    f"Way-Mitglieder: {', '.join(map(str, missing))}",
                    severity="error",
                    wikidata_id=model.wikidata_id,
                    object_type="relation",
                    osm_id=relation.osm_id,
                    details={"way_ids": missing},
                )
            )
        duplicates = sorted(
            way_id
            for way_id, count in Counter(member_way_ids).items()
            if count > 1
        )
        if duplicates:
            findings.append(
                QaFinding(
                    "duplicate_main_relation_members",
                    f"OSM-Relation {relation.osm_id} enthält Way-Mitglieder "
                    f"mehrfach: {', '.join(map(str, duplicates))}",
                    wikidata_id=model.wikidata_id,
                    object_type="relation",
                    osm_id=relation.osm_id,
                    details={"way_ids": duplicates},
                )
            )

    for way_id in sorted(result.main_way_ids):
        way = dataset.ways.get(way_id)
        if way is None:
            continue
        if not is_flowing_waterway(way.tags, is_main=True):
            waterway_type = way.tags.get("waterway", "<fehlt>")
            findings.append(
                QaFinding(
                    "unsupported_main_waterway_type",
                    f"OSM-Way {way_id} ist als Hauptlauf identifiziert, wird mit "
                    f"waterway={waterway_type} aber nicht als hydrologische Linie "
                    "unterstützt; der Hauptlauf kann dadurch vorzeitig enden",
                    severity="error",
                    wikidata_id=model.wikidata_id,
                    object_type="way",
                    osm_id=way_id,
                )
            )
        missing_nodes = sorted(set(way.node_ids) - set(dataset.nodes))
        if missing_nodes:
            findings.append(
                QaFinding(
                    "missing_main_way_nodes",
                    f"OSM-Way {way_id} des Hauptflusses enthält nicht geladene "
                    f"Nodes: {', '.join(map(str, missing_nodes))}",
                    severity="error",
                    wikidata_id=model.wikidata_id,
                    object_type="way",
                    osm_id=way_id,
                    details={"node_ids": missing_nodes},
                )
            )

    main_graph = nx.Graph()
    main_graph.add_edges_from(result.main_edge_keys)
    component_count = nx.number_connected_components(main_graph) if main_graph else 0
    if component_count > 1:
        findings.append(
            QaFinding(
                "disconnected_main_relation",
                f"Der Hauptfluss zerfällt in {component_count} unverbundene "
                "Komponenten; nur die längste kann als Hauptlauf verwendet werden",
                severity="error",
                wikidata_id=model.wikidata_id,
            )
        )

    side_network_messages = {
        "reversed_canal_way": "OSM-Way {way_id} des rückmündenden Kanals {canal_id} widerspricht der durch das Anschlussgewässer belegten Fließrichtung; beide Kanalanschlüsse werden dargestellt, OSM-Richtung prüfen.",
        "cycle": (
            "Das innere Seitennetz zwischen den Nodes {outlet_node_id} und "
            "{inlet_node_id} enthält einen gerichteten Zyklus; zusätzliche "
            "Pfade werden nicht dargestellt"
        ),
        "too_large": (
            "Das innere Seitennetz zwischen den Nodes {outlet_node_id} und "
            "{inlet_node_id} umfasst {node_count} Knoten und überschreitet "
            "das Prüflimit von {limit}; zusätzliche Pfade werden nicht dargestellt"
        ),
        "path_limit": (
            "Das innere Seitennetz zwischen den Nodes {outlet_node_id} und "
            "{inlet_node_id} besitzt mehr als {limit} alternative Pfade; "
            "weitere Pfade werden nicht dargestellt"
        ),
    }
    for diagnostic in model.metadata.get("unresolved_side_stream_components", []):
        reason = diagnostic.get("reason")
        message = side_network_messages.get(reason)
        if message is None:
            continue
        details = {
            key: diagnostic[key]
            for key in ("node_ids", "way_ids", "node_count", "limit", "canal_id", "parent_relation_id")
            if key in diagnostic
        }
        findings.append(
            QaFinding(
                f"side_network_{reason}",
                message.format(**diagnostic),
                severity="error" if reason == "reversed_canal_way" else "warning",
                object_type="way" if reason == "reversed_canal_way" else None,
                osm_id=diagnostic.get("way_id") if reason == "reversed_canal_way" else None,
                wikidata_id=model.wikidata_id,
                details=details,
            )
        )

    terminal_messages = {
        "overlapping_identity": "Die Anschlussrelation enthält auch Ways des Kanals; Gewässerzuordnung prüfen.",
        "additional_contacts": "Das Anschlussgewässer berührt den Kanal zusätzlich zwischen Quelle und Mündung; Kontakte prüfen.",
        "uncertain_parent_direction": "Zwischen den Kanalenden ist keine eindeutige gerichtete Verbindung nachgewiesen; OSM-Way-Richtungen prüfen.",
        "incomplete_parent_continuation": "Die Fortsetzung des Anschlussgewässers vor der Ausleitung oder hinter der Rückmündung fehlt im Datensatz.",
        "multiple_parent_rivers": "Mehrere Anschlussrelationen passen zu beiden Kanalenden; Gewässeridentität prüfen.",
    }
    for diagnostic in model.metadata.get("terminal_connection_diagnostics", []):
        findings.append(QaFinding(
            "uncertain_terminal_parent_connection",
            terminal_messages.get(diagnostic["reason"], "Gemeinsames Anschlussgewässer des Kanals nicht eindeutig bestimmbar."),
            severity="error", wikidata_id=model.wikidata_id,
            object_type="relation" if diagnostic.get("relation_id") else None,
            osm_id=diagnostic.get("relation_id"),
            details={**diagnostic, "relation_ids": diagnostic.get("relation_ids") or [diagnostic["relation_id"]]},
        ))
    for diagnostic in model.metadata.get("incomplete_side_stream_paths", []):
        way_id = diagnostic["way_id"]
        segments = ", ".join(f"{a}–{b}" for a, b in diagnostic["missing_segments"])
        findings.append(QaFinding(
            "incomplete_side_stream_path",
            f"OSM-Way {way_id} hat keine durchgängige Seitenlaufroute: "
            f"Die Segmente {segments} fehlen im Gewässergraphen. "
            "Fehlende Nodes oder unvollständigen Extrakt prüfen; "
            "eine Rückmündung wird nicht angenommen.",
            severity="error", wikidata_id=model.wikidata_id,
            object_type="way", osm_id=way_id, details=diagnostic,
        ))
    main_index = {node_id: index for index, node_id in enumerate(model.main_path)}
    for way_id in sorted(result.main_way_ids):
        way = dataset.ways.get(way_id)
        if way is None:
            continue
        upstream_pairs = 0
        downstream_pairs = 0
        for first, second in zip(way.node_ids, way.node_ids[1:]):
            if first not in main_index or second not in main_index:
                continue
            if abs(main_index[first] - main_index[second]) != 1:
                continue
            if main_index[second] > main_index[first]:
                upstream_pairs += 1
            else:
                downstream_pairs += 1
        if upstream_pairs and not downstream_pairs:
            findings.append(
                QaFinding(
                    "reversed_main_way",
                    f"OSM-Way {way_id} verläuft auf dem erkannten Hauptlauf "
                    "vollständig entgegen der Fließrichtung",
                    severity="error",
                    details={"node_ids": [n for n in way.node_ids if n in main_index]},
                    wikidata_id=model.wikidata_id,
                    object_type="way",
                    osm_id=way_id,
                )
            )
        elif upstream_pairs and downstream_pairs:
            findings.append(
                QaFinding(
                    "mixed_main_way_direction",
                    f"OSM-Way {way_id} wechselt innerhalb des erkannten "
                    "Hauptlaufs seine Richtung",
                    severity="error",
                    details={"node_ids": [n for n in way.node_ids if n in main_index]},
                    wikidata_id=model.wikidata_id,
                    object_type="way",
                    osm_id=way_id,
                )
            )

    findings.extend(_flowline_findings(dataset, result, model, main_index))
    findings.extend(_missing_wikidata_findings(dataset, model))
    return findings
