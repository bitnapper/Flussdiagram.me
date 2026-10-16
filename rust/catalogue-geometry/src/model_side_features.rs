//! Compose side passages, projected structures and the existing feature assembly.
use crate::model_branches::{array, complete, id, memberships, number, Configuration};
use crate::{id_order::IdSet, pbf, raw, worker_protocol::execute};
use serde_json::{json, Value};
use std::collections::{BTreeSet, HashMap};
type Bounds = [f64; 4];
fn water(tags: &raw::Tags) -> bool {
    (raw::tag(tags, "natural") == "water" || !raw::tag(tags, "water").is_empty())
        && raw::tag(tags, "water") != "river"
        && raw::tag(tags, "waterway") != "riverbank"
}
fn bounds(data: &pbf::Imported, ids: impl Iterator<Item = i64>) -> Option<Bounds> {
    let mut b: Option<Bounds> = None;
    for id in ids {
        if let Some(n) = data.nodes.get(&id) {
            b = Some(match b {
                None => [n.lon, n.lat, n.lon, n.lat],
                Some(b) => [
                    b[0].min(n.lon),
                    b[1].min(n.lat),
                    b[2].max(n.lon),
                    b[3].max(n.lat),
                ],
            });
        }
    }
    b
}
fn overlaps(a: Option<Bounds>, b: Option<Bounds>) -> bool {
    match (a, b) {
        (Some(a), Some(b)) => a[0] <= b[2] && a[2] >= b[0] && a[1] <= b[3] && a[3] >= b[1],
        _ => true,
    }
}
struct Geometry<'a> {
    data: &'a pbf::Imported,
    c: &'a Configuration,
    runtime: Value,
    nodes: Vec<Value>,
    ways: Vec<Value>,
    plain_ways: Vec<Value>,
    relations: Vec<Value>,
    structures: Vec<Value>,
    crossing_ways: Vec<Value>,
    member_ids: BTreeSet<i64>,
    area_relations: Vec<(i64, Option<Bounds>)>,
    area_ways: Vec<(i64, Option<Bounds>)>,
}
impl<'a> Geometry<'a> {
    fn new(data: &'a pbf::Imported, state: &Value, c: &'a Configuration) -> Result<Self, String> {
        let order = data.order.as_ref().ok_or("missing native dataset order")?;
        let nodes: Vec<_> = order
            .nodes
            .iter()
            .map(|id| {
                let n = &data.nodes[id];
                json!({"id":id,"lon":n.lon,"lat":n.lat})
            })
            .collect();
        let ways: Vec<_> = order
            .ways
            .iter()
            .map(|id| {
                let w = &data.ways[id];
                json!({"id":id,"nodes":w.nodes,"tags":w.tags})
            })
            .collect();
        let plain_ways = ways
            .iter()
            .map(|w| json!({"id":w["id"],"nodes":w["nodes"]}))
            .collect();
        let relations=order.relations.iter().map(|id|{let r=&data.relations[id];json!({"id":id,"tags":r.tags,
            "outer_way_ids":r.members.iter().filter(|m|m.kind=="way"&&m.role.as_deref()!=Some("inner")).filter_map(|m|m.r#ref).collect::<Vec<_>>(),
            "inner_way_ids":r.members.iter().filter(|m|m.kind=="way"&&m.role.as_deref()==Some("inner")).filter_map(|m|m.r#ref).collect::<Vec<_>>()})}).collect();
        let structures=order.relations.iter().map(|id|{let r=&data.relations[id];json!({"id":id,"tags":r.tags,
            "way_ids":r.members.iter().filter(|m|m.kind=="way").filter_map(|m|m.r#ref).collect::<Vec<_>>(),
            "node_ids":r.members.iter().filter(|m|m.kind=="node").filter_map(|m|m.r#ref).collect::<Vec<_>>()})}).collect();
        let crossing_ways = ways
            .iter()
            .map(|w| {
                let mut w = w.clone();
                let tunnel = w["tags"]["tunnel"].as_str().unwrap_or("");
                let normalized = if tunnel
                    .trim_matches(|ch| c.whitespace.contains(ch))
                    .eq_ignore_ascii_case("culvert")
                {
                    "culvert"
                } else {
                    ""
                };
                w["tunnel_normalized"] = json!(normalized);
                w
            })
            .collect();
        let mut member_ids = BTreeSet::new();
        let mut area_relations = Vec::new();
        for rid in &order.relations {
            let r = &data.relations[rid];
            if raw::tag(&r.tags, "type") != "multipolygon" || !water(&r.tags) {
                continue;
            }
            let ids: BTreeSet<_> = r
                .members
                .iter()
                .filter(|m| m.kind == "way")
                .filter_map(|m| m.r#ref)
                .collect();
            member_ids.extend(&ids);
            let b = bounds(
                data,
                ids.iter()
                    .filter_map(|id| data.ways.get(id))
                    .flat_map(|w| w.nodes.iter().copied()),
            );
            area_relations.push((*rid, b));
        }
        let mut area_ways = Vec::new();
        for wid in &order.ways {
            let w = &data.ways[wid];
            if raw::tag(&w.tags, "waterway") == "rapids"
                || (!member_ids.contains(wid)
                    && w.nodes.len() >= 4
                    && w.nodes.first() == w.nodes.last()
                    && water(&w.tags))
            {
                area_ways.push((*wid, bounds(data, w.nodes.iter().copied())));
            }
        }
        Ok(Self {
            data,
            c,
            runtime: state["geodesic_runtime"].clone(),
            nodes,
            ways,
            plain_ways,
            relations,
            structures,
            crossing_ways,
            member_ids,
            area_relations,
            area_ways,
        })
    }
    fn path(
        &self,
        nodes: impl Iterator<Item = i64>,
        distances: &[Value],
    ) -> Result<Vec<Value>, String> {
        let distances: HashMap<_, _> = distances
            .iter()
            .map(|r| Ok((id(&r["node"])?, r["distance_m"].clone())))
            .collect::<Result<_, String>>()?;
        nodes.map(|node|Ok(json!({"id":node,"distance_m":distances.get(&node).ok_or("missing side geometry position")?}))).collect()
    }
    fn passages(&self, nodes: &[i64], distances: &[Value]) -> Result<Vec<Value>, String> {
        let path = self.path(nodes.iter().rev().copied(), distances)?;
        let bbox = bounds(self.data, nodes.iter().copied());
        let relation_ids: Vec<_> = self
            .area_relations
            .iter()
            .filter(|(_, b)| overlaps(bbox, *b))
            .map(|(id, _)| *id)
            .collect();
        let way_ids: Vec<_> = self
            .area_ways
            .iter()
            .filter(|(_, b)| overlaps(bbox, *b))
            .map(|(id, _)| *id)
            .collect();
        let plans = execute(
            "--passage-nodes",
            json!({"schema_version":17,"nodes":self.nodes,"ways":self.ways,"relations":self.relations,
            "path":path,"relation_ids":relation_ids,"way_ids":way_ids,"member_way_ids":self.member_ids}),
        )?;
        let mut passages = Vec::new();
        for plan in array(&plans["plans"])? {
            let mut passage = plan["passage"].clone();
            if plan["needs_polygon"] == true {
                let oid = id(&plan["osm_id"])?;
                let target = if plan["object_type"] == "way" {
                    let w = self.data.ways.get(&oid).ok_or("unknown side polygon Way")?;
                    json!({"object_type":"way","osm_id":oid,"tags":w.tags,"node_ids":w.nodes,"members":[]})
                } else {
                    let r = self
                        .data
                        .relations
                        .get(&oid)
                        .ok_or("unknown side polygon relation")?;
                    json!({"object_type":"relation","osm_id":oid,"tags":r.tags,"node_ids":[],"members":r.members.iter().map(|m|json!({"object_type":m.kind,"reference":m.r#ref,"role":m.role})).collect::<Vec<_>>()})
                };
                passage=execute("--polygon-passages",json!({"schema_version":18,"geos_library":self.c.geos_library,"geos_version":self.c.geos_version,
                    "nodes":self.nodes,"ways":self.plain_ways,"path":path,"target":target}))?["passage"].clone();
            }
            if passage.is_null() {
                continue;
            }
            number(&passage["downstream_km"])?;
            number(&passage["upstream_km"])?;
            passages.push(passage);
        }
        passages.sort_by(|a, b| {
            a["downstream_km"]
                .as_f64()
                .unwrap()
                .partial_cmp(&b["downstream_km"].as_f64().unwrap())
                .unwrap()
                .then_with(|| {
                    b["upstream_km"]
                        .as_f64()
                        .unwrap()
                        .partial_cmp(&a["upstream_km"].as_f64().unwrap())
                        .unwrap()
                })
                .then_with(|| a["object_type"].as_str().cmp(&b["object_type"].as_str()))
                .then_with(|| a["osm_id"].as_i64().cmp(&b["osm_id"].as_i64()))
        });
        Ok(passages)
    }
    fn projected(
        &self,
        nodes: &[i64],
        distances: &[Value],
        events: &[Value],
        way_ids: &Value,
    ) -> Result<Vec<Value>, String> {
        let path = self.path(nodes.iter().copied(), distances)?;
        let segments: Vec<_> = nodes
            .windows(2)
            .zip(&path)
            .map(|(pair, p)| json!({"nodes":pair,"start_distance_m":p["distance_m"]}))
            .collect();
        let structures = crate::structure_events::retained(
            json!({"schema_version":38,"geodesic_runtime":self.runtime,"relations_only":false,
            "nodes":self.nodes,"ways":self.ways,"relations":self.structures,"path":path,"segments":segments,
            "node_events":events.iter().map(|e|json!({"id":e["node_id"],"kind":e["kind"]})).collect::<Vec<_>>(),"passages":[],
            "way_rules":self.c.way_rules,"relation_rules":self.c.relation_rules}),
        )?;
        let mut result = Vec::new();
        for e in array(&structures["events"])? {
            result.push(event(
                e,
                e["object_type"].clone(),
                e["match_method"].clone(),
            ));
        }
        let crossings = execute(
            "--crossings",
            json!({"schema_version":37,"geodesic_runtime":self.runtime,"main_way_ids":way_ids,
            "segments":segments,"nodes":self.nodes,"ways":self.crossing_ways}),
        )?;
        for e in array(&crossings["events"])? {
            result.push(event(e, json!("way"), json!("geometric_intersection")));
        }
        Ok(result)
    }
}
fn event(raw: &Value, object_type: Value, method: Value) -> Value {
    let mut e = json!({"node_id":null,"km":raw["km"],"kind":raw["kind"],"label":raw["label"],"object_type":object_type,"osm_id":raw["osm_id"],"match_method":method,
        "matched_node_ids":[],"matched_km_range":[],"boundary_object_type":null,"boundary_osm_id":null,"side_distance_km":null,"side_route_index":null});
    for key in [
        "matched_node_ids",
        "matched_km_range",
        "boundary_object_type",
        "boundary_osm_id",
    ] {
        if let Some(v) = raw.get(key) {
            e[key] = v.clone();
        }
    }
    e
}
fn position(v: &Value) -> Result<usize, String> {
    v.as_u64()
        .and_then(|n| usize::try_from(n).ok())
        .ok_or_else(|| "invalid side assembly position".into())
}
pub(crate) fn attach(
    data: &pbf::Imported,
    state: &Value,
    c: &Configuration,
    branches: &mut [Value],
    flagger: &mut crate::model_underground::Flagger<'_>,
) -> Result<(), String> {
    let order = data.order.as_ref().ok_or("missing native dataset order")?;
    let empty = raw::Tags::new();
    let nodes: Vec<_> = order
        .nodes
        .iter()
        .map(|id| {
            let n = &data.nodes[id];
            json!({"id":id,"lon":n.lon,"lat":n.lat,"tags":data.node_tags.get(id).unwrap_or(&empty)})
        })
        .collect();
    let ways: Vec<_> = order
        .ways
        .iter()
        .map(|id| {
            let w = &data.ways[id];
            json!({"id":id,"nodes":w.nodes,"tags":w.tags})
        })
        .collect();
    let relations: Vec<_> = order
        .relations
        .iter()
        .map(|id| json!({"id":id,"tags":data.relations[id].tags}))
        .collect();
    let edges: Vec<_> = array(&state["graph"]["edges"])?
        .iter()
        .map(|e| json!({"a":e["nodes"][0],"b":e["nodes"][1],"length_m":e["length_m"]}))
        .collect();
    let mut assigned = BTreeSet::new();
    for e in array(&state["events"])?
        .iter()
        .chain(array(&state["projected_events"])?)
    {
        assigned.insert((
            e.get("object_type")
                .map(|v| v.as_str().ok_or("invalid event object type"))
                .transpose()?
                .unwrap_or("node")
                .to_string(),
            e["osm_id"].as_i64().or_else(|| e["node_id"].as_i64()),
        ));
    }
    for p in array(&state["passages"])? {
        assigned.insert((
            p["object_type"]
                .as_str()
                .ok_or("missing passage object type")?
                .to_string(),
            Some(id(&p["osm_id"])?),
        ));
    }
    let identities: Vec<_> = assigned
        .iter()
        .map(|(object_type, osm_id)| json!({"object_type":object_type,"osm_id":osm_id}))
        .collect();
    let mut orders = Vec::new();
    let mut parents = Vec::new();
    for b in branches.iter() {
        let path = array(&b["path_node_ids"])?;
        let mut nodes = IdSet::from_iter(
            path.iter()
                .skip(1)
                .take(path.len().saturating_sub(2))
                .map(id)
                .collect::<Result<Vec<_>, _>>()?,
        );
        let mut side_paths = Vec::new();
        for r in array(&b["side_paths"])? {
            let path = array(&r["node_ids"])?;
            for n in path.iter().skip(1).take(path.len().saturating_sub(2)) {
                nodes.insert(id(n)?);
            }
            side_paths.push(json!({"node_ids":r["node_ids"],"start_distance_km":r["start_distance_km"],"end_distance_km":r["end_distance_km"]}));
        }
        orders.push(nodes.iter().collect::<Vec<_>>());
        parents.push(json!({"kind":b["kind"],"way_ids":b["way_ids"],"relation_id":b["relation_id"],"path":b["path_node_ids"],
            "side_paths":side_paths,"connections":b["connections"],"existing_event_kms":array(&b["side_events"] )?.iter().map(|e|&e["km"]).collect::<Vec<_>>(),
            "existing_child_kms":array(&b["side_tributaries"] )?.iter().map(|e|&e["junction_km"]).collect::<Vec<_>>()}));
    }
    let owners: Vec<_> = (0..branches.len()).collect();
    let prepared = execute(
        "--side-feature-assembly",
        json!({"schema_version":41,"mode":"prepare","nodes":nodes,"ways":ways,"relations":relations,
        "memberships":memberships(data)?,"edges":edges,"main_nodes":state["positions"]["path_node_ids"],"main_way_ids":state["graph"]["main_way_ids"],
        "side_node_orders":orders,"event_owners":owners,"child_owners":owners,"parents":parents,"assigned_events":identities,
        "feature_specs":c.feature_specs,"sum_mode":c.sum_mode}),
    )?;
    let geometry = Geometry::new(data, state, c)?;
    let frames = array(&prepared["frames"])?;
    let mut external = Vec::new();
    let mut children = HashMap::new();
    for f in frames {
        let index = position(&f["parent_index"])?;
        let parent = branches.get(index).ok_or("unknown side parent")?;
        let mut waters = Vec::new();
        let mut projected = Vec::new();
        for route in array(&f["routes"])? {
            let nodes = array(&route["node_ids"])?
                .iter()
                .map(id)
                .collect::<Result<Vec<_>, _>>()?;
            waters.push(geometry.passages(&nodes, array(&route["from_mouth"])?)?);
            projected.extend(geometry.projected(
                &nodes,
                array(&f["distances"])?,
                array(&f["point_events"])?,
                &parent["way_ids"],
            )?);
        }
        external.push(json!({"parent_index":index,"passages":waters,"projected_events":projected}));
        let mut tagged = Vec::new();
        for raw in array(&f["children"])? {
            let mut child = complete(raw.clone())?;
            child["underground"] =
                json!(flagger.branch(id(&child["way_id"])?, child["relation_id"].as_i64())?);
            tagged.push(child);
        }
        children.insert(index, tagged);
    }
    let plans = execute(
        "--side-feature-assembly",
        json!({"schema_version":41,"mode":"finish","frames":frames,"external":external,"assigned_events":identities}),
    )?;
    for plan in array(&plans["plans"])? {
        let index = position(&plan["parent_index"])?;
        let b = branches.get_mut(index).ok_or("unknown side parent")?;
        let mut events = array(&b["side_events"])?.clone();
        events.extend(array(&plan["events"])?.iter().cloned());
        let mut tribs = array(&b["side_tributaries"])?.clone();
        tribs.extend(children.remove(&index).ok_or("missing side children")?);
        let ordered_events = array(&plan["event_order"])?
            .iter()
            .map(|i| {
                events
                    .get(position(i)?)
                    .cloned()
                    .ok_or_else(|| "invalid side event order".to_string())
            })
            .collect::<Result<Vec<_>, String>>()?;
        let ordered_children = array(&plan["child_order"])?
            .iter()
            .map(|i| {
                tribs
                    .get(position(i)?)
                    .cloned()
                    .ok_or_else(|| "invalid side child order".to_string())
            })
            .collect::<Result<Vec<_>, String>>()?;
        b["side_events"] = json!(ordered_events);
        b["side_tributaries"] = json!(ordered_children);
    }
    Ok(())
}
