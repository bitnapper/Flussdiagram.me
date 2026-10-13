"""Native side identity/filter plan retaining original selected path objects."""
from .graph_rust import _run


def select_metadata(dataset, graph, paths, river_name, relation_index, *, backend, rust_command, reference):
    if backend not in {"python", "rust", "compare"}:
        raise ValueError(f"unknown side metadata backend: {backend}")
    if backend == "python":
        return reference()

    def member(m):
        raw = m.get("ref")
        index_ref = int(raw) if m.get("type") == "way" and relation_index is None and raw is not None else None
        direct = None
        if m.get("type") == "way":
            raw = m["ref"]
            if type(raw) in (int, float, bool):
                n = int(raw)
                if raw == n and -(2**63) <= n < 2**63:
                    direct = n
        return {"object_type": m.get("type"), "index_reference": index_ref, "direct_reference": direct}

    request = {"schema_version": 28, "river_name": river_name,
               "paths": [{"nodes": c["nodes"], "alternatives": [a["nodes"] for a in c.get("alternatives", [])]} for c in paths],
               "edges": [{"a": a, "b": b, "way_ids": sorted(d["way_ids"])} for a, b, d in graph.edges(data=True)],
               "ways": [{"id": w.osm_id, "tags": w.tags} for w in dataset.ways.values()],
               "relations": [{"id": r.osm_id, "tags": r.tags, "members": [member(m) for m in r.members]} for r in dataset.relations.values()],
               "relation_index": None if relation_index is None else [{"way_id": wid, "relation_ids": [r.osm_id for r in rels]} for wid, rels in relation_index.items()]}

    def decode(v):
        keys = {"schema_version", "relation_id", "path_indices", "alternative_indices", "way_ids", "outlet_way_ids", "published", "metadata"}
        if type(v) is not dict or set(v) != keys or type(v["schema_version"]) is not int or v["schema_version"] != 1:
            raise ValueError("invalid side metadata schema")
        rid = v["relation_id"]
        if (rid is not None and (type(rid) is not int or rid not in dataset.relations)) or type(v["published"]) is not bool:
            raise ValueError("invalid side metadata identity")
        indices, alt_indices = v["path_indices"], v["alternative_indices"]
        if (type(indices) is not list or any(type(i) is not int or i < 0 or i >= len(paths) for i in indices)
                or indices != sorted(set(indices)) or type(alt_indices) is not list):
            raise ValueError("invalid side path positions")
        selected = [paths[i] for i in indices]
        alternatives = []
        previous = (-1, -1)
        for pair in alt_indices:
            if (type(pair) is not list or len(pair) != 2 or any(type(i) is not int for i in pair)
                    or pair[0] not in indices or pair[1] < 0 or pair[1] >= len(paths[pair[0]].get("alternatives", []))
                    or tuple(pair) <= previous):
                raise ValueError("invalid alternate positions")
            alternatives.append(paths[pair[0]]["alternatives"][pair[1]])
            previous = tuple(pair)
        def ways_for(c):
            return set().union(*(graph[a][b]["way_ids"] for a, b in zip(c["nodes"], c["nodes"][1:])))
        used = set().union(*(ways_for(c) for c in [*selected, *alternatives]))
        outlets = set().union(*(graph[c["nodes"][0]][c["nodes"][1]]["way_ids"] for c in selected))
        for key, ids in [("way_ids", used), ("outlet_way_ids", outlets)]:
            if type(v[key]) is not list or any(type(i) is not int for i in v[key]) or v[key] != sorted(ids):
                raise ValueError("invalid side metadata Way evidence")
        relation = dataset.relations[rid] if rid is not None else None
        rel_ways = {m["ref"] for m in relation.members if m.get("type") == "way"} if relation else set()
        primary = set().union(*(ways_for(c) for c in selected))
        if (rel_ways and any(not ways_for(c) <= rel_ways for c in [*selected, *alternatives])) or (not rel_ways and any(not ways_for(c) <= primary for c in alternatives)):
            raise ValueError("invalid side route membership evidence")
        published = bool(selected) and (relation is not None or any(dataset.ways[i].tags.get("name") or dataset.ways[i].tags.get("wikidata") for i in outlets) or len(used) <= 1)
        if v["published"] != published:
            raise ValueError("invalid side metadata publication veto")
        result = {"paths": selected, "alternatives": alternatives, "way_ids": used,
                  "outlet_way_ids": outlets, "relation": relation, "published": published}
        if published:
            metadata = v["metadata"]
            if (type(metadata) is not dict or set(metadata) != {"label", "name_source", "waterway_type", "ref", "wikidata_id"}
                    or any(x is not None and type(x) is not str for x in metadata.values())
                    or metadata["name_source"] not in {None, "way", "relation"}):
                raise ValueError("invalid side metadata fields")
            tags = relation.tags if relation else {}
            ordered = [dataset.ways[i].tags for i in sorted(used)]
            way_name = next((dataset.ways[i].tags.get("name") for i in sorted(outlets) if dataset.ways[i].tags.get("name")), None)
            raw_name = tags.get("name") or way_name
            evidence = {"label": raw_name if raw_name and raw_name != river_name else None,
                        "name_source": "relation" if tags.get("name") else "way" if way_name else None,
                        "waterway_type": next((t.get("waterway") for t in ordered if t.get("waterway") == "fish_pass"), None)
                            or tags.get("waterway") or next((t.get("waterway") for t in ordered if t.get("waterway")), None),
                        "ref": tags.get("ref") or next((t.get("ref") for t in ordered if t.get("ref")), None),
                        "wikidata_id": tags.get("wikidata") or next((t.get("wikidata") for t in ordered if t.get("wikidata")), None)}
            if metadata != evidence:
                raise ValueError("invalid side metadata tag provenance")
            result.update(metadata)
        elif v["metadata"] is not None:
            raise ValueError("unexpected rejected side metadata")
        return result

    actual = _run(rust_command, "--side-metadata", request, 300, decoder=decode)
    if backend == "compare":
        expected = reference()
        if actual != expected or actual["relation"] is not expected["relation"]:
            raise ValueError("Rust/Python side metadata mismatch")
        for key in ("paths", "alternatives"):
            if any(a is not b for a, b in zip(actual[key], expected[key])):
                raise ValueError("Rust/Python side metadata path identity mismatch")
        return expected
    return actual
