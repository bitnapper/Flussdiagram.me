"""Strict native named-source and source-description proof boundaries."""
from dataclasses import fields

from .catalogue_rust import unicode_name_contract
from .graph_rust import _run
from .model import RiverSource, SourceBranch


def _backend(backend):
    if backend not in {"python", "rust", "compare"}:
        raise ValueError(f"unknown source classification backend: {backend}")


def _ids(value):
    if (type(value) is not list or any(type(v) is not int for v in value)
            or value != sorted(set(value))):
        raise ValueError("invalid sorted source way IDs")
    return value


def _optional_strings(record, names):
    return all(record[k] is None or type(record[k]) is str for k in names)


def formation(dataset, path, river_name, wikidata_id, branches, *, backend, rust_command, reference):
    _backend(backend)
    if backend == "python":
        return reference()
    branch_fields = {"way_id", "kind", "label", "junction_node_id", "rejoin_node_id", "transfer_role",
                     "way_ids", "relation_id", "waterway_type", "side"}
    folds, _ = unicode_name_contract()
    request = {"schema_version":20, "source_node_id":path[-1], "river_name":river_name,
               "wikidata_id":wikidata_id, "casefold":folds,
               "ways":[{"id":w.osm_id, "tags":w.tags} for w in dataset.ways.values()],
               "relations":[{"id":r.osm_id, "tags":r.tags} for r in dataset.relations.values()],
               "branches":[{k:getattr(b, k, None) for k in branch_fields} for b in branches]}
    row_fields = {"name", "way_ids", "relation_id", "wikidata_id", "destination"}
    source_fields = {f.name for f in fields(SourceBranch)}
    incoming = [b for b in branches if (b.kind == "tributary" or (b.kind == "transfer" and b.transfer_role == "destination"))
                and b.junction_node_id == path[-1] and b.rejoin_node_id is None]
    names = {b.label for b in incoming if b.label}
    way_ids = {w for b in incoming for w in (b.way_ids or [b.way_id])}
    relation_ids = {b.relation_id for b in incoming}

    def metadata(b):
        relation = dataset.relations.get(b.relation_id)
        tags = relation.tags if relation is not None else {}
        way_wikidata = next((dataset.ways[w].tags.get("wikidata") for w in sorted(set(b.way_ids or [b.way_id]))
                             if w in dataset.ways and dataset.ways[w].tags.get("wikidata")), None)
        return {"wikidata_id":tags.get("wikidata") or way_wikidata, "destination":tags.get("destination"),
                "waterway_type":tags.get("waterway") or b.waterway_type, "side":b.side}

    def identity(record):
        return ("relation", record["relation_id"]) if record["relation_id"] is not None else ("name", record["name"].casefold())

    def decode(value):
        if (type(value) is not dict or set(value) != {"schema_version", "source_branches", "consumed_way_ids", "candidates", "rejected_reason"}
                or type(value["schema_version"]) is not int or value["schema_version"] != 1
                or type(value["candidates"]) is not list or type(value["source_branches"]) is not list
                or (value["rejected_reason"] is not None and
                    (type(value["rejected_reason"]) is not str or value["rejected_reason"] != "target_continuation"))):
            raise ValueError("invalid source formation schema")
        consumed = _ids(value["consumed_way_ids"])
        rows, seen = value["candidates"], set()
        for row in rows:
            if (type(row) is not dict or set(row) != row_fields or type(row["name"]) is not str or row["name"] not in names
                    or not _optional_strings(row, ("wikidata_id", "destination"))
                    or (row["relation_id"] is not None and type(row["relation_id"]) is not int)
                    or row["relation_id"] not in relation_ids or not _ids(row["way_ids"])
                    or not set(row["way_ids"]).issubset(way_ids)):
                raise ValueError("invalid source formation candidate identity or fields")
            key = identity(row)
            if key in seen:
                raise ValueError("duplicate source formation group")
            seen.add(key)
            if not any(raw.label == row["name"] and raw.relation_id == row["relation_id"]
                       and all(row[k] == metadata(raw)[k] for k in ("wikidata_id", "destination")) for raw in incoming):
                raise ValueError("invalid source candidate metadata provenance")
        selected = []
        for b in value["source_branches"]:
            if (type(b) is not dict or set(b) != source_fields
                    or type(b["way_id"]) is not int or b["way_id"] not in {raw.way_id for raw in incoming}
                    or type(b["name"]) is not str or not _ids(b["way_ids"])
                    or (b["relation_id"] is not None and type(b["relation_id"]) is not int)
                    or not _optional_strings(b, ("wikidata_id", "destination", "waterway_type", "side"))
                    or {k:b[k] for k in row_fields} not in rows):
                raise ValueError("invalid source branch provenance or candidate membership")
            if not any(raw.way_id == b["way_id"] and raw.label == b["name"] and raw.relation_id == b["relation_id"]
                       and all(b[k] == metadata(raw)[k] for k in ("wikidata_id", "destination", "waterway_type", "side")) for raw in incoming):
                raise ValueError("invalid source branch metadata provenance")
            # Identity fields have already passed the candidate schema checks.
            selected.append(SourceBranch(**b))
        if selected:
            if (value["rejected_reason"] is not None or len(selected) < 2 or len(selected) != len(rows)
                    or len({b.name.casefold() for b in selected}) < 2
                    or len({identity(vars(b)) for b in selected}) != len(selected)
                    or selected != sorted(selected, key=lambda b: ({"left":0, "right":2}.get(b.side,1), b.name.casefold(), b.way_id))):
                raise ValueError("invalid source formation selection or order")
            expected_consumed = sorted({b.way_id for b in incoming if b.label and
                (("relation", b.relation_id) if b.relation_id is not None else ("name", b.label.casefold())) in seen})
            if consumed != expected_consumed:
                raise ValueError("invalid consumed source branch IDs")
        elif consumed:
            raise ValueError("consumed source branches without a formation")
        rows = [{key: row[key] for key in ("name", "way_ids", "relation_id", "wikidata_id", "destination")}
                for row in rows]
        return selected, set(consumed), rows, value["rejected_reason"]

    actual = _run(rust_command, "--source-formation", request, 300, decoder=decode)
    if backend == "compare":
        expected = reference()
        if actual != expected:
            raise ValueError("Rust/Python source formation mismatch: grouping, metadata, consumed IDs or order")
        return expected
    return actual


def description(dataset, path, source_waterbody, source_branches, *, backend, rust_command, reference):
    _backend(backend)
    if backend == "python":
        return reference()
    node_id = path[-1]
    tags = dataset.nodes[node_id].tags
    area = (None if source_waterbody is None else
            {k:getattr(source_waterbody, k) for k in ("object_type", "osm_id", "name", "kind", "wikidata_id")})
    request = {"schema_version":21, "source_node_id":node_id, "node_tags":tags,
               "source_waterbody":area, "has_source_branches":bool(source_branches)}
    source_fields = {f.name for f in fields(RiverSource)}

    def decode(value):
        if (type(value) is not dict or set(value) != {"schema_version", "source"}
                or type(value["schema_version"]) is not int or value["schema_version"] != 1):
            raise ValueError("invalid source description schema")
        s = value["source"]
        if (type(s) is not dict or set(s) != source_fields or type(s["kind"]) is not str
                or type(s["object_type"]) is not str or type(s["osm_id"]) is not int
                or not _optional_strings(s, ("name", "subtype", "wikidata_id"))):
            raise ValueError("invalid source description fields")
        if source_branches:
            valid = (s["kind"] == "confluence" and s["object_type"] == "node" and s["osm_id"] == node_id
                     and s["name"] is None and s["subtype"] is None and s["wikidata_id"] is None)
        elif area is not None:
            valid = (s["kind"] == "source_area" and s["object_type"] == area["object_type"] and s["osm_id"] == area["osm_id"]
                     and s["name"] == area["name"] and s["subtype"] == area["kind"] and s["wikidata_id"] == area["wikidata_id"])
        else:
            natural = tags.get("natural")
            valid_kind = ((s["kind"] == "spring" and natural in {"spring", "hot_spring"}
                           and s["subtype"] == (tags.get("spring:type") or natural))
                          or (s["kind"] == "named_source" and natural not in {"spring", "hot_spring"}
                              and bool(tags.get("name")) and s["subtype"] is None)
                          or (s["kind"] == "point" and natural not in {"spring", "hot_spring"}
                              and not tags.get("name") and s["subtype"] is None))
            valid = (valid_kind and s["object_type"] == "node" and s["osm_id"] == node_id
                     and s["name"] == tags.get("name") and s["wikidata_id"] == tags.get("wikidata"))
        if not valid:
            raise ValueError("invalid source description origin or classification")
        return RiverSource(**s)

    actual = _run(rust_command, "--source-description", request, 300, decoder=decode)
    if backend == "compare":
        expected = reference()
        if actual != expected:
            raise ValueError("Rust/Python source description mismatch")
        return expected
    return actual
