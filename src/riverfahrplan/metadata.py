def _object(dataset, object_type, osm_id):
    collection = {
        "node": dataset.nodes,
        "way": dataset.ways,
        "relation": dataset.relations,
    }.get(object_type)
    return collection.get(osm_id) if collection is not None else None


def collect_osm_metadata(dataset, model, main_way_ids, *, backend="python", rust_command=None, retained_model_key=None):
    from .osm_metadata_rust import collect
    return collect(dataset,model,main_way_ids,backend=backend,rust_command=rust_command,
        reference=lambda: collect_osm_metadata_python(dataset,model,main_way_ids),
        retained_model_key=retained_model_key)


def collect_osm_metadata_python(dataset, model, main_way_ids):
    """Return OSM objects referenced by the public river view."""
    objects = {}

    def add(object_type, osm_id, role):
        if osm_id is None:
            return
        osm_object = _object(dataset, object_type, osm_id)
        if osm_object is None:
            return
        key = (object_type, osm_id)
        record = objects.setdefault(
            key,
            {
                "object_type": object_type,
                "osm_id": osm_id,
                "roles": set(),
                "tags": dict(osm_object.tags),
            },
        )
        record["roles"].add(role)

    for way_id in main_way_ids:
        add("way", way_id, "main")
    for relation in dataset.relations.values():
        if relation.tags.get("wikidata") == model.wikidata_id or (
            f"R{relation.osm_id}" == model.wikidata_id
        ):
            add("relation", relation.osm_id, "main")
    add("node", model.mouth_node_id, "main")
    add("node", model.source_node_id, "main")

    for event in model.events:
        add(event.object_type, event.osm_id, "event")
        add("node", event.node_id, "event")
        add(event.boundary_object_type, event.boundary_osm_id, "event_boundary")
    for branch in model.branches:
        for way_id in {branch.way_id, *branch.way_ids}:
            add("way", way_id, "branch")
        add("relation", branch.relation_id, "branch")
        add("node", branch.junction_node_id, "branch_junction")
        for event in branch.side_events:
            add(event.object_type, event.osm_id, "side_event")
    for passage in model.passages:
        add(passage.object_type, passage.osm_id, "passage")
    for role, waterbody in (
        ("mouth_receiver", model.mouth_receiver),
        ("source_waterbody", model.source_waterbody),
        ("source_donor", model.source_donor),
    ):
        if waterbody is not None:
            add(waterbody.object_type, waterbody.osm_id, role)
    for branch in model.source_branches:
        for way_id in {branch.way_id, *branch.way_ids}:
            add("way", way_id, "source_branch")
        add("relation", branch.relation_id, "source_branch")

    return [
        {
            **record,
            "roles": sorted(record["roles"]),
        }
        for _, record in sorted(objects.items())
    ]
