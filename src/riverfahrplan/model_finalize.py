"""Versioned native finalization plans, applied to original model objects."""
from dataclasses import asdict
from .graph_rust import _run
from .model import MouthReceiver, RiverSource


def donor_python(branch):
    return MouthReceiver(object_type="relation", osm_id=branch.relation_id,
        name=branch.label, kind=branch.waterway_type or "river", bank=None,
        wikidata_id=branch.wikidata_id,
        flow_direction=branch.side if branch.side in {"left", "right"} else None)


def _backend(backend):
    if backend not in {"python","rust","compare"}:
        raise ValueError(f"unknown model finalization backend: {backend}")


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
