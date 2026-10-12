"""Native donor selection returns the original branch by its input position."""
from .graph_rust import _run


def select_donor(branches, source_node_id, mouth_node_id, mouth_receiver, river_name, *, backend, rust_command, reference):
    if backend not in {"python","rust","compare"}:
        raise ValueError(f"unknown transfer donor backend: {backend}")
    if backend == "python":
        return reference()
    def connection(c):
        node = c.get("node_id")
        # Such integers cannot equal a signed-64-bit endpoint. Avoid a JSON
        # parser rounding an oversized negative integer onto i64::MIN.
        if type(node) is int and not -(2**63) <= node < 2**63:
            node = str(node)
        return {"node_id":node,"role":c.get("role")}
    branch_fields = ("kind","relation_id","label","junction_node_id","rejoin_node_id","way_ids","path_node_ids")
    request = {"schema_version":23,"source_node_id":source_node_id,"mouth_node_id":mouth_node_id,"river_name":river_name,
               "mouth_receiver":None if mouth_receiver is None else
                   {k:getattr(mouth_receiver,k) for k in ("object_type","osm_id","name")},
               "branches":[dict({k:getattr(b,k) for k in branch_fields},
                                connections=[connection(c) for c in b.connections]) for b in branches]}

    def eligible(b):
        return (mouth_receiver is not None and mouth_receiver.object_type=="way" and bool(mouth_receiver.name)
                and source_node_id!=mouth_node_id and b.kind=="side_stream" and b.relation_id is not None
                and bool(b.label) and b.label not in {river_name,mouth_receiver.name}
                and b.junction_node_id==mouth_node_id and b.rejoin_node_id==source_node_id
                and mouth_receiver.osm_id in b.way_ids and bool(b.path_node_ids)
                and {b.path_node_ids[0],b.path_node_ids[-1]}=={source_node_id,mouth_node_id}
                and any(c.get("node_id")==source_node_id and c.get("role")=="outlet" for c in b.connections)
                and any(c.get("node_id")==mouth_node_id and c.get("role")=="inlet" for c in b.connections))

    def decode(value):
        if (type(value) is not dict or set(value)!={"schema_version","candidate_indices","donor_index"}
                or type(value["schema_version"]) is not int or value["schema_version"]!=1
                or type(value["candidate_indices"]) is not list):
            raise ValueError("invalid transfer donor schema")
        indices=value["candidate_indices"]
        if (any(type(i) is not int or i<0 or i>=len(branches) for i in indices)
                or indices!=sorted(set(indices)) or any(not eligible(branches[i]) for i in indices)):
            raise ValueError("invalid transfer donor candidate positions or evidence")
        index=value["donor_index"]
        if ((index is not None and type(index) is not int)
                or index!=(indices[0] if len(indices)==1 else None)):
            raise ValueError("invalid transfer donor selection or ambiguity")
        return branches[index] if index is not None else None

    actual=_run(rust_command,"--transfer-donor",request,300,decoder=decode)
    if backend=="compare":
        expected=reference()
        if actual is not expected:
            raise ValueError("Rust/Python transfer donor mismatch: branch identity or ambiguity")
        return expected
    return actual
