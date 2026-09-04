from collections import Counter
from dataclasses import dataclass

import networkx as nx

from .graph import is_flowing_waterway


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


def _relation_way_ids(relation):
    return {
        int(member["ref"])
        for member in relation.members
        if member.get("type") == "way" and member.get("ref") is not None
    }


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
                dataset.ways[way_id].tags.get("wikidata")
                for way_id in loaded_way_ids
            ):
                continue
            if len(loaded_way_ids) == 1:
                object_label = f"OSM-Way {loaded_way_ids[0]}"
            else:
                object_label = "OSM-Ways " + ", ".join(map(str, loaded_way_ids))
            findings.append(
                QaFinding(
                    "named_waterway_without_wikidata",
                    f"Benanntes Gewässer '{name}' ({object_label}) besitzt kein "
                    "wikidata=*; möglicher Wikidata-Kandidat",
                )
            )
            continue

        findings.append(
            QaFinding(
                "named_waterway_without_wikidata",
                f"Benanntes Gewässer '{name}' ({object_label}) besitzt {scope} "
                "wikidata=*; möglicher Wikidata-Kandidat",
            )
        )
    return findings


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
        if not is_flowing_waterway(way.tags, is_main=True):
            waterway_type = way.tags.get("waterway", "<fehlt>")
            findings.append(
                QaFinding(
                    "unsupported_main_waterway_type",
                    f"OSM-Way {way_id} ist als Hauptlauf identifiziert, wird mit "
                    f"waterway={waterway_type} aber nicht als hydrologische Linie "
                    "unterstützt; der Hauptlauf kann dadurch vorzeitig enden",
                )
            )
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

    findings.extend(_missing_wikidata_findings(dataset, model))
    return findings
