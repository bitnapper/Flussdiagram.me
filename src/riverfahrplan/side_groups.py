"""Native overlap decisions with original candidates and Python set history."""
from .graph_rust import _run


def group_paths(candidates, *, backend, rust_command, reference):
    if backend not in {"python", "rust", "compare"}:
        raise ValueError(f"unknown side grouping backend: {backend}")
    if backend == "python":
        return reference()
    request = {"schema_version": 27, "candidate_nodes": [c["nodes"] for c in candidates]}

    def decode(value):
        if (type(value) is not dict or set(value) != {"schema_version", "steps", "groups"}
                or type(value["schema_version"]) is not int or value["schema_version"] != 1
                or type(value["steps"]) is not list or len(value["steps"]) != len(candidates)
                or type(value["groups"]) is not list):
            raise ValueError("invalid side grouping schema")
        groups, positions = [], []
        for position, (candidate, step) in enumerate(zip(candidates, value["steps"])):
            nodes = set(candidate["nodes"])
            if (type(step) is not dict or set(step) != {"target", "merged"}
                    or (step["target"] is not None and type(step["target"]) is not int)
                    or type(step["merged"]) is not list or any(type(i) is not int for i in step["merged"])):
                raise ValueError("invalid side grouping merge step")
            target, merged = step["target"], step["merged"]
            # Audit the worker's decisions against current group node evidence.
            hits = [i for i, g in enumerate(groups) if not nodes.isdisjoint(g["nodes"])]
            if target != (hits[0] if hits else None) or merged != list(reversed(hits[1:])):
                raise ValueError("invalid side grouping merge evidence or order")
            if target is None:
                groups.append({"paths": [candidate], "nodes": nodes})
                positions.append([position])
            else:
                groups[target]["paths"].append(candidate)
                groups[target]["nodes"].update(nodes)
                positions[target].append(position)
                for index in merged:
                    groups[target]["paths"].extend(groups[index]["paths"])
                    groups[target]["nodes"].update(groups[index]["nodes"])
                    positions[target].extend(positions[index])
                    del groups[index]
                    del positions[index]
        if len(value["groups"]) != len(groups):
            raise ValueError("invalid side grouping group count")
        for record, group, indices in zip(value["groups"], groups, positions):
            if (type(record) is not dict or set(record) != {"candidate_indices", "node_ids"}
                    or type(record["candidate_indices"]) is not list or type(record["node_ids"]) is not list
                    or any(type(i) is not int for i in record["candidate_indices"] + record["node_ids"])
                    or record["candidate_indices"] != indices or record["node_ids"] != sorted(group["nodes"])):
                raise ValueError("invalid side grouping result provenance")
        return groups

    actual = _run(rust_command, "--side-groups", request, 300, decoder=decode)
    if backend == "compare":
        expected = reference()
        if len(actual) != len(expected):
            raise ValueError("Rust/Python side grouping mismatch: group count")
        for a, e in zip(actual, expected):
            if (a["nodes"] != e["nodes"] or list(a["nodes"]) != list(e["nodes"])
                    or len(a["paths"]) != len(e["paths"])
                    or any(x is not y for x, y in zip(a["paths"], e["paths"]))):
                raise ValueError("Rust/Python side grouping mismatch: order, node history or path identity")
        return expected
    return actual
