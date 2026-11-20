"""Strict native directed endpoint selection and audited relation provenance."""
from dataclasses import fields

from .graph import is_flowing_waterway
from .graph_rust import _run
from .model import MouthReceiver
from .water_features import water_kind


def select_connection(dataset, result, path, relation_index, way_river_ids, mode, *, backend, rust_command, reference):
    if backend not in {"python", "rust", "compare"}:
        raise ValueError(f"unknown endpoint connections backend: {backend}")
    if mode not in {"source", "mouth"}:
        raise ValueError("invalid endpoint connections mode")
    if backend == "python":
        return reference()

    def member(m):
        raw = m.get("ref")
        normalized = int(raw) if raw is not None else None
        return {"object_type":m.get("type"), "reference":normalized,
                "direct_reference":normalized if raw == normalized else None}

    request = {"schema_version":22, "mode":mode, "path":path, "main_way_ids":sorted(result.main_way_ids),
               "nodes":[{"id":n.osm_id,"lon":n.lon,"lat":n.lat} for n in dataset.nodes.values()],
               "ways":[{"id":w.osm_id,"nodes":w.node_ids,"tags":w.tags} for w in dataset.ways.values()],
               "relations":[{"id":r.osm_id,"tags":r.tags,"members":[member(m) for m in r.members]} for r in dataset.relations.values()],
               "relation_index":None if relation_index is None else
                    [{"way_id":wid,"relation_ids":[r.osm_id for r in rels]} for wid,rels in relation_index.items()],
               "way_river_ids":[{"way_id":wid,"river_id":rid} for wid,rid in (way_river_ids or {}).items()]}
    receiver_fields = {f.name for f in fields(MouthReceiver)}

    def decode(value):
        if (type(value) is not dict or set(value) != {"schema_version","receiver"}
                or type(value["schema_version"]) is not int or value["schema_version"] != 1):
            raise ValueError("invalid endpoint connections schema")
        c = value["receiver"]
        if c is None:
            return None
        if (type(c) is not dict or set(c) != receiver_fields | {"metadata_relation_id"}
                or type(c["object_type"]) is not str or c["object_type"] not in {"way","relation"}
                or type(c["osm_id"]) is not int
                or any(c[k] is not None and type(c[k]) is not str for k in receiver_fields - {"object_type","osm_id"})
                or c["bank"] not in {None,"left","right"} or c["connection_kind"] not in {None,"continuation"}
                or c["flow_direction"] is not None
                or (c["metadata_relation_id"] is not None and type(c["metadata_relation_id"]) is not int)):
            raise ValueError("invalid endpoint receiver fields")
        rid = c["metadata_relation_id"]
        rel = dataset.relations.get(rid) if rid is not None else None
        if rid is not None and rel is None:
            raise ValueError("unknown endpoint metadata relation")
        if c["object_type"] == "relation":
            if mode != "mouth" or rel is None or c["osm_id"] != rid:
                raise ValueError("invalid endpoint relation identity")
            if (not (rel.tags.get("natural")=="water" or rel.tags.get("water"))
                    or not any(m.get("type")=="way" and m.get("ref") in dataset.ways
                               and path[0] in dataset.ways[m["ref"]].node_ids for m in rel.members)):
                raise ValueError("invalid endpoint water relation contact")
            expected = {"name":rel.tags.get("name"),"kind":water_kind(rel.tags),"wikidata_id":rel.tags.get("wikidata"),
                        "bank":None,"connection_kind":None,"river_id":None}
        else:
            way = dataset.ways.get(c["osm_id"])
            endpoint = path[0] if mode == "mouth" else path[-1]
            if way is None or way.osm_id in result.main_way_ids or endpoint not in way.node_ids:
                raise ValueError("invalid endpoint way identity or contact")
            if rel is not None:
                if relation_index is not None:
                    associated = rid in [r.osm_id for r in relation_index.get(way.osm_id,())]
                else:
                    associated = ((rel.tags.get("type") == "waterway" or "waterway" in rel.tags)
                                  and any(m.get("type") == "way" and m.get("ref") is not None
                                          and int(m["ref"]) == way.osm_id for m in rel.members))
                if not associated:
                    raise ValueError("unassociated endpoint metadata relation")
            tags = rel.tags if rel is not None else {}
            qid = tags.get("wikidata") or way.tags.get("wikidata")
            expected = {"name":way.tags.get("name") or tags.get("name"),
                        "kind":water_kind(way.tags) or water_kind(tags), "wikidata_id":qid}
            if mode == "source":
                external = [w for w in dataset.ways.values() if w.osm_id not in result.main_way_ids
                            and endpoint in w.node_ids and is_flowing_waterway(w.tags,is_main=True)]
                if (len(way.node_ids)<2 or way.node_ids[-1]!=endpoint or way.node_ids.count(endpoint)!=1
                        or not is_flowing_waterway(way.tags,is_main=True) or len(external)!=1):
                    raise ValueError("invalid directed source continuation")
                expected.update(bank=None,connection_kind="continuation",
                                river_id=qid or (f"R{rid}" if rel is not None else (way_river_ids or {}).get(way.osm_id)))
            else:
                index = way.node_ids.index(endpoint)
                downstream = is_flowing_waterway(way.tags) and index+1<len(way.node_ids)
                if not (downstream or way.tags.get("natural")=="water" or way.tags.get("water") or way.tags.get("natural")=="coastline"):
                    raise ValueError("invalid directed mouth receiver")
                if c["bank"] is not None and (not downstream or len(path)<2):
                    raise ValueError("bank without directed receiver")
                external = [w for w in dataset.ways.values() if w.osm_id not in result.main_way_ids
                            and endpoint in w.node_ids and is_flowing_waterway(w.tags,is_main=True)]
                continuation = (downstream and index == 0
                    and any(w.osm_id == way.osm_id for w in external)
                    and all(len(w.node_ids) >= 2 and w.node_ids[0] == endpoint
                            and w.node_ids.count(endpoint) == 1 for w in external))
                expected.update(connection_kind="continuation" if continuation else None,
                                river_id=(qid or f"R{rid}") if rel is not None else way.tags.get("wikidata"))
        if any(c[k] != v for k,v in expected.items()):
            raise ValueError("invalid endpoint receiver metadata provenance")
        return MouthReceiver(**{k:c[k] for k in receiver_fields})

    actual = _run(rust_command,"--endpoint-connections",request,300,decoder=decode)
    if backend == "compare":
        expected = reference()
        if actual != expected:
            raise ValueError("Rust/Python endpoint connections mismatch: selection, direction, bank or metadata")
        return expected
    return actual
