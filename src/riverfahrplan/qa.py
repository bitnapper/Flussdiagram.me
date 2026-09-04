from collections import Counter
from dataclasses import dataclass

import networkx as nx


@dataclass(frozen=True)
class QaFinding:
    code: str
    message: str


def _target_waterway_relations(dataset, wikidata_id):
    return [
        relation
        for relation in dataset.relations.values()
        if relation.tags.get("wikidata") == wikidata_id
        and (
            relation.tags.get("type") == "waterway"
            or "waterway" in relation.tags
        )
    ]


def collect_osm_qa_findings(dataset, result, model):
    """Return high-confidence OSM topology findings for console reporting."""
    findings = []
    relations = _target_waterway_relations(dataset, model.wikidata_id)

    if len(relations) > 1:
        relation_ids = ", ".join(str(item.osm_id) for item in relations)
        findings.append(
            QaFinding(
                "multiple_main_relations",
                f"Mehrere Wasserweg-Relationen tragen {model.wikidata_id}: "
                f"{relation_ids}; bitte auf doppelte oder aufgeteilte Relation prüfen",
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
                )
            )

    for way_id in sorted(result.main_way_ids):
        way = dataset.ways.get(way_id)
        if way is None:
            continue
        missing_nodes = sorted(set(way.node_ids) - set(dataset.nodes))
        if missing_nodes:
            findings.append(
                QaFinding(
                    "missing_main_way_nodes",
                    f"OSM-Way {way_id} des Hauptflusses enthält nicht geladene "
                    f"Nodes: {', '.join(map(str, missing_nodes))}",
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
            )
        )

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
                )
            )
        elif upstream_pairs and downstream_pairs:
            findings.append(
                QaFinding(
                    "mixed_main_way_direction",
                    f"OSM-Way {way_id} wechselt innerhalb des erkannten "
                    "Hauptlaufs seine Richtung",
                )
            )

    return findings
