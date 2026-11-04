"""Progress messages shared by native publication and reference pipelines."""

def report_model_diagnostics(branches, source_waterbody, source_node_id, metadata, progress):
    branch_kind_titles = {
        "tributary": "Zufluss",
        "distributary": "Abfluss",
        "side_stream": "Seitennetz",
        "transfer": "Überleitung",
    }
    for branch in branches:
        if "name_from_relation_missing_way_name" in branch.qa_flags:
            kind = branch_kind_titles.get(branch.kind, branch.kind)
            progress(
                f"QA-Hinweis: {kind} {branch.label!r}: OSM-Way {branch.way_id} "
                f"ohne name=*; Name aus OSM-Relation {branch.relation_id}"
            )
        if "junction_in_way_interior" in branch.qa_flags:
            progress(
                f"QA-Hinweis [junction_in_way_interior]: OSM-Way "
                f"{branch.way_id} berührt den Hauptlauf am inneren Node "
                f"{branch.junction_node_id}; Zu-/Abflussrichtung ist dadurch "
                "nicht eindeutig"
            )
    source_candidates = metadata.get("source_waterbody_candidates", [])
    if source_waterbody is not None and not source_waterbody.name:
        progress(
            "QA-Hinweis: Unbenannte Wasserfläche am Quellknoten "
            f"{source_node_id}: OSM-{source_waterbody.object_type} "
            f"{source_waterbody.osm_id}"
        )
    if len(source_candidates) > 1:
        objects = ", ".join(
            f"OSM-{candidate['object_type']} {candidate['osm_id']}"
            for candidate in source_candidates
        )
        progress(
            f"QA-Hinweis: Mehrere Wasserflächen am Quellknoten "
            f"{source_node_id}; gewählt wurde {objects.split(', ', 1)[0]}; "
            f"Kandidaten: {objects}"
        )
    if metadata.get("source_formation_rejected_reason") == "target_continuation":
        progress(
            "QA-Hinweis: Gewässer mit der Identität des Hauptflusses endet am "
            f"oberen Endpunkt {source_node_id}; keine Entstehung aus "
            "gleichrangigen Quellflüssen angenommen"
        )

