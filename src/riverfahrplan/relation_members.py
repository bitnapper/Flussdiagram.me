def relation_way_ids(dataset, relation, include_member=None):
    """Return ordered Way IDs and missing nested Relation IDs.

    Traversal is cycle-safe. Consumers may supply ``include_member`` to retain
    their own role semantics without duplicating the relation walk.
    """
    way_ids = []
    seen_way_ids = set()
    seen_relation_ids = set()
    missing_relation_ids = set()

    def visit(current_relation):
        if current_relation.osm_id in seen_relation_ids:
            return
        seen_relation_ids.add(current_relation.osm_id)

        for member in current_relation.members:
            if include_member is not None and not include_member(member):
                continue
            member_type = member.get("type")
            member_id = member.get("ref")
            if member_id is None:
                continue
            member_id = int(member_id)
            if member_type == "way":
                if member_id not in seen_way_ids:
                    seen_way_ids.add(member_id)
                    way_ids.append(member_id)
            elif member_type == "relation":
                nested = dataset.relations.get(member_id)
                if nested is None:
                    missing_relation_ids.add(member_id)
                else:
                    visit(nested)

    visit(relation)
    return way_ids, missing_relation_ids
