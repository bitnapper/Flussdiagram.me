"""Versioned native finalization plans, applied to original model objects."""
from dataclasses import asdict
from .graph_rust import _run
from .model import MouthReceiver, RiverSource


def through_source_indices_python(branches, source_node_id):
    """Require a unique identified, directed waterway through the source node."""
    groups = {}
    for i, b in enumerate(branches):
        if b.junction_node_id != source_node_id or b.relation_id is None or not b.label:
            continue
        if b.kind not in {"tributary", "distributary", "transfer"}:
            continue
        if b.kind == "transfer" and b.transfer_role not in {"source", "destination"}:
            continue
        groups.setdefault(b.relation_id, []).append(i)
    candidates = []
    for group in groups.values():
        incoming = [i for i in group if branches[i].kind == "tributary" or
                    (branches[i].kind == "transfer" and branches[i].transfer_role == "destination")]
        outgoing = [i for i in group if i not in incoming]
        if not incoming or not outgoing or len({branches[i].label for i in group}) != 1:
            continue
        ins, outs = ({branches[i].side for i in part} for part in (incoming, outgoing))
        if len(ins) == len(outs) == 1 and ins | outs == {"left", "right"}:
            candidates.append((outgoing[0], group))
    return candidates[0] if len(candidates) == 1 else (None, [])


def through_source_indices(branches, source_node_id, *, backend="python", rust_command=None):
    _backend(backend)
    if backend == "python":
        return through_source_indices_python(branches, source_node_id)
    request = {"schema_version":35, "mode":"through-source", "source_node_id":source_node_id,
               "branches":[{k:getattr(b,k) for k in
                   ("kind","relation_id","label","junction_node_id","side","transfer_role")} for b in branches]}
    def decode(value):
        if (type(value) is not dict or set(value) != {"schema_version","donor_index","consumed_indices"}
                or type(value["schema_version"]) is not int or value["schema_version"] != 1
                or (value["donor_index"] is not None and type(value["donor_index"]) is not int)
                or type(value["consumed_indices"]) is not list
                or any(type(i) is not int or not 0 <= i < len(branches) for i in value["consumed_indices"])
                or value["consumed_indices"] != sorted(set(value["consumed_indices"]))):
            raise ValueError("invalid through-source selection or topology")
        index, consumed = value["donor_index"], value["consumed_indices"]
        if index is None:
            if consumed:
                raise ValueError("unexpected consumed through-source branches")
            return None, []
        if not 0 <= index < len(branches) or index not in consumed:
            raise ValueError("invalid through-source donor index")
        donor = branches[index]
        if donor.relation_id is None or not donor.label:
            raise ValueError("missing through-source relation or name")
        def member(b):
            return (b.relation_id == donor.relation_id and b.junction_node_id == source_node_id and b.label
                    and (b.kind in {'tributary','distributary'} or
                         (b.kind == 'transfer' and b.transfer_role in {'source','destination'})))
        if consumed != [i for i,b in enumerate(branches) if member(b)]:
            raise ValueError("invalid through-source membership")
        incoming = [i for i in consumed if branches[i].kind == 'tributary' or
                    (branches[i].kind == 'transfer' and branches[i].transfer_role == 'destination')]
        outgoing = [i for i in consumed if i not in incoming]
        ins, outs = ({branches[i].side for i in group} for group in (incoming,outgoing))
        if (not outgoing or index != outgoing[0] or len(ins) != 1 or len(outs) != 1
                or ins | outs != {'left','right'} or any(branches[i].label != donor.label for i in consumed)):
            raise ValueError("invalid through-source directed evidence")
        return index, consumed
    actual = _run(rust_command, "--model-finalize", request, 300, decoder=decode)
    if backend == 'compare' and actual != through_source_indices_python(branches, source_node_id):
        raise ValueError('Rust/Python through-source selection mismatch')
    return actual


def donor_python(branch):
    return MouthReceiver(object_type="relation", osm_id=branch.relation_id,
        name=branch.label, kind=branch.waterway_type or "river", bank=None,
        wikidata_id=branch.wikidata_id,
        flow_direction=branch.side if branch.side in {"left", "right"} else None)


def _backend(backend):
    if backend not in {"python","rust","compare"}:
        raise ValueError(f"unknown model finalization backend: {backend}")


def filter_uncertain_parents_python(branches, diagnostics, path):
    uncertain = {d["relation_id"] for d in diagnostics if "relation_id" in d}
    uncertain.update(rid for d in diagnostics for rid in d.get("relation_ids", []))
    return [b for b in branches if not (
        b.kind == "side_stream" and b.relation_id in uncertain
        and {b.junction_node_id, b.rejoin_node_id} == {path[0], path[-1]}
        and {c.get("node_id") for c in b.connections} <= {path[0], path[-1]})]


def _keep_indices(value, count):
    if (type(value) is not dict or set(value) != {"schema_version", "keep_indices"}
            or type(value["schema_version"]) is not int or value["schema_version"] != 1
            or type(value["keep_indices"]) is not list
            or any(type(i) is not int or not 0 <= i < count for i in value["keep_indices"])
            or value["keep_indices"] != sorted(set(value["keep_indices"]))):
        raise ValueError("invalid model publication indices")
    return value["keep_indices"]


def filter_uncertain_parents(branches, diagnostics, path, *, backend="python", rust_command=None):
    _backend(backend)
    if backend == "python":
        return filter_uncertain_parents_python(branches, diagnostics, path)
    request = {"schema_version": 35, "mode": "filter", "endpoints": [path[0], path[-1]],
               "diagnostics": diagnostics, "branches": [
                   {**{k: getattr(b, k) for k in ("kind", "relation_id", "junction_node_id", "rejoin_node_id")},
                    "contact_ids": [c.get("node_id") for c in b.connections]} for b in branches]}
    indices = _run(rust_command, "--model-finalize", request, 300,
                   decoder=lambda value: _keep_indices(value, len(branches)))
    actual = [branches[i] for i in indices]
    if backend == "compare":
        expected = filter_uncertain_parents_python(branches, diagnostics, path)
        if [id(b) for b in actual] != [id(b) for b in expected]:
            raise ValueError("Rust/Python uncertain parent publication mismatch")
        return expected
    return actual


def prune_branches_python(branches, consumed, donor):
    return [b for b in branches if b.way_id not in consumed and b is not donor]


def prune_branches(branches, consumed=(), donor=None, *, backend="python", rust_command=None):
    _backend(backend)
    consumed = tuple(consumed)
    if backend == "python":
        return prune_branches_python(branches, consumed, donor)
    owners = {}
    records = [{"way_id": b.way_id, "owner": owners.setdefault(id(b), i)} for i, b in enumerate(branches)]
    request = {"schema_version": 35, "mode": "prune", "branches": records,
               "consumed_way_ids": list(consumed), "donor_owner": owners.get(id(donor)) if donor is not None else None}
    indices = _run(rust_command, "--model-finalize", request, 300,
                   decoder=lambda value: _keep_indices(value, len(branches)))
    actual = [branches[i] for i in indices]
    if backend == "compare":
        expected = prune_branches_python(branches, consumed, donor)
        if [id(b) for b in actual] != [id(b) for b in expected]:
            raise ValueError("Rust/Python consumed branch mismatch")
        return expected
    return actual


def donor_receiver(branch, *, backend="python", rust_command=None):
    _backend(backend)
    if backend=="python":return donor_python(branch)
    request={"schema_version":35,"mode":"donor","branch":{
        k:getattr(branch,k) for k in ("relation_id","label","waterway_type","wikidata_id","side")}}
    def decode(v):
        if type(v) is not dict or set(v)!={"schema_version","receiver"} or type(v['schema_version']) is not int or v['schema_version']!=1:
            raise ValueError("invalid model donor response")
        fields=v['receiver']
        if type(fields) is not dict or set(fields)!=set(MouthReceiver.__dataclass_fields__):raise ValueError("invalid donor receiver")
        if fields['object_type']!='relation' or fields['osm_id']!=branch.relation_id or fields['name']!=branch.label or fields['wikidata_id']!=branch.wikidata_id:
            raise ValueError("invalid donor provenance")
        if fields['bank'] is not None or fields['river_id'] is not None or fields['connection_kind'] is not None or fields['flow_direction'] not in {None,'left','right'} or not isinstance(fields['kind'],str) or not fields['kind']:
            raise ValueError("invalid donor fields")
        return MouthReceiver(**fields)
    actual=_run(rust_command,"--model-finalize",request,300,decoder=decode)
    if backend=="compare":
        expected=donor_python(branch)
        if actual!=expected:raise ValueError("Rust/Python donor assembly mismatch")
        return expected
    return actual


def plan_python(events, branches, mouth, donor, waterbody, formation, identities):
    source_kind=(("continuation" if donor.connection_kind=="continuation" else "diversion") if donor is not None
                 else "waterbody" if waterbody is not None else "confluence" if formation else "point")
    override=None if donor is None else asdict(RiverSource(kind=source_kind,object_type=donor.object_type,
        osm_id=donor.osm_id,name=donor.name,wikidata_id=donor.wikidata_id))
    updates=[];mouth_update=None
    if identities:
        if mouth and mouth.object_type=="way" and not (mouth.river_id or mouth.wikidata_id):
            mouth_update={"river_id":identities.get(mouth.osm_id)}
        for i,b in enumerate(branches):
            if b.river_id or b.wikidata_id or b.relation_id is not None:continue
            ids={identities.get(w) for w in (b.way_ids or [b.way_id])}
            if len(ids)==1 and None not in ids:updates.append({"index":i,"river_id":ids.pop()})
    return {"schema_version":1,"source_kind":source_kind,"source_override":override,
        "event_order":sorted(range(len(events)),key=lambda i:(events[i].km,events[i].object_type,events[i].osm_id or 0)),
        "branch_order":sorted(range(len(branches)),key=lambda i:branches[i].junction_km),
        "mouth_update":mouth_update,"branch_updates":updates}


def finalize(events, branches, mouth, donor, waterbody, formation, identities, source, *, backend="python", rust_command=None):
    _backend(backend)
    identities=identities or {}
    args=(events,branches,mouth,donor,waterbody,formation,identities)
    if backend=="python":plan=plan_python(*args)
    else:
        def receiver(r):
            return None if r is None else {k:getattr(r,k) for k in ("object_type","osm_id","name","wikidata_id","river_id","connection_kind")}
        request={"schema_version":35,"mode":"finalize","donor":receiver(donor),"mouth":receiver(mouth),
            "has_waterbody":waterbody is not None,"has_formation":bool(formation),"identities":identities,
            "events":[{k:getattr(e,k) for k in ("km","object_type","osm_id")} for e in events],
            "branches":[{k:getattr(b,k) for k in ("way_id","way_ids","relation_id","river_id","wikidata_id","junction_km")} for b in branches]}
        def decode(v):
            keys={"schema_version","source_kind","source_override","event_order","branch_order","mouth_update","branch_updates"}
            if type(v) is not dict or set(v)!=keys or type(v['schema_version']) is not int or v['schema_version']!=1:raise ValueError("invalid finalization response")
            if v['source_kind'] not in {'point','confluence','waterbody','continuation','diversion'}:raise ValueError("invalid source kind")
            override=v['source_override']
            if donor is None:
                if override is not None:raise ValueError("unexpected source override")
            elif type(override) is not dict or set(override)!=set(RiverSource.__dataclass_fields__) or override['kind']!=v['source_kind'] or override['object_type']!=donor.object_type or override['osm_id']!=donor.osm_id or override['name']!=donor.name or override['wikidata_id']!=donor.wikidata_id or override['subtype'] is not None:
                raise ValueError("invalid source override")
            for key,objects,sortkey in [('event_order',events,lambda e:(e.km,e.object_type,e.osm_id or 0)),('branch_order',branches,lambda b:(b.junction_km,))]:
                order=v[key]
                if type(order) is not list or any(type(i) is not int for i in order) or sorted(order)!=list(range(len(objects))):raise ValueError("invalid model permutation")
                keys=[sortkey(objects[i])+(i,) for i in order]
                if any(a>b for a,b in zip(keys,keys[1:])):raise ValueError("invalid stable model order")
            m=v['mouth_update']
            if m is not None and (not identities or mouth is None or mouth.object_type!='way' or mouth.river_id or mouth.wikidata_id or type(m) is not dict or set(m)!={'river_id'} or m['river_id']!=identities.get(mouth.osm_id)):raise ValueError("invalid mouth identity")
            updates=v['branch_updates']
            if type(updates) is not list:raise ValueError("invalid branch updates")
            seen=set()
            for u in updates:
                if type(u) is not dict or set(u)!={'index','river_id'} or type(u['index']) is not int or not 0<=u['index']<len(branches) or u['index'] in seen or type(u['river_id']) is not str:raise ValueError("invalid branch update")
                seen.add(u['index']);b=branches[u['index']]
                if b.river_id or b.wikidata_id or b.relation_id is not None or any(identities.get(w)!=u['river_id'] for w in (b.way_ids or [b.way_id])):raise ValueError("invalid branch identity evidence")
            return v
        plan=_run(rust_command,"--model-finalize",request,300,decoder=decode)
        if backend=="compare" and plan!=plan_python(*args):raise ValueError("Rust/Python model finalization mismatch")
    if plan['mouth_update'] is not None:mouth.river_id=plan['mouth_update']['river_id']
    for u in plan['branch_updates']:branches[u['index']].river_id=u['river_id']
    if plan['source_override'] is not None:source=RiverSource(**plan['source_override'])
    return ([events[i] for i in plan['event_order']],[branches[i] for i in plan['branch_order']],source,plan['source_kind'])
