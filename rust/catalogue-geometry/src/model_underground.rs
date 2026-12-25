//! Retained underground sections and exact native Way/Relation flag composition.
use crate::model_branches::{array, id, number, Configuration};
use crate::{id_order::IdSet, pbf, worker_protocol::execute};
use serde_json::{json, Value};
use std::collections::{HashMap, HashSet};
pub(crate) struct Flagger<'a> {
    data: &'a pbf::Imported,
    request: Value,
    way_flags: HashMap<i64, bool>,
    relation_flags: HashMap<i64, bool>,
}
impl<'a> Flagger<'a> {
    pub(crate) fn new(
        data: &'a pbf::Imported,
        state: &Value,
        c: &Configuration,
    ) -> Result<Self, String> {
        data.order.as_ref().ok_or("missing native dataset order")?;
        let runtime = &state["geodesic_runtime"];
        Ok(Self {
            data,
            request: json!({"schema_version":31,"mode":"prepare","kind":"branch","way_id":null,"relation_id":null,
            "nodes":[],"ways":[],"relations":[],"minimum_km":c.minimum_km,"whitespace":c.whitespace,
            "sum_mode":c.sum_mode,"proj_library":runtime["library"],"proj_version":runtime["version"],"a":runtime["a"],"f":runtime["f"]}),
            way_flags: HashMap::new(),
            relation_flags: HashMap::new(),
        })
    }
    fn select(&self, way: Option<i64>, relation: Option<i64>) -> Result<bool, String> {
        let mut r = self.request.clone();
        r["kind"] = json!(if way.is_some() { "way" } else { "relation" });
        r["way_id"] = json!(way);
        r["relation_id"] = json!(relation);
        let mut selected = std::collections::BTreeSet::new();
        if let Some(w) = way {
            selected.insert(w);
        }
        let mut relations = Vec::new();
        if let Some(rid) = relation {
            let rel = self
                .data
                .relations
                .get(&rid)
                .ok_or("unknown underground relation")?;
            selected.extend(
                rel.members
                    .iter()
                    .filter(|m| m.kind == "way")
                    .filter_map(|m| m.r#ref)
                    .filter(|id| self.data.ways.contains_key(id)),
            );
            relations.push(json!({"id":rid,"members":rel.members.iter().map(|m|json!({"object_type":m.kind,"role":m.role,"reference":m.r#ref,"valid":true})).collect::<Vec<_>>()}));
        }
        let mut nodes = std::collections::BTreeSet::new();
        let mut ways = Vec::new();
        for id in selected {
            let w = self.data.ways.get(&id).ok_or("unknown underground Way")?;
            nodes.extend(
                w.nodes
                    .iter()
                    .filter(|n| self.data.nodes.contains_key(n))
                    .copied(),
            );
            ways.push(json!({"id":id,"nodes":w.nodes,"tags":w.tags}));
        }
        r["nodes"] = json!(nodes
            .iter()
            .map(|id| {
                let n = &self.data.nodes.at(id);
                json!({"id":id,"lon":n.lon,"lat":n.lat})
            })
            .collect::<Vec<_>>());
        r["ways"] = json!(ways);
        r["relations"] = json!(relations);
        let prepared = execute("--underground-flags", r)?;
        if prepared["way_flag"] == true {
            return Ok(true);
        }
        if array(&prepared["edges"])?.is_empty() {
            return Ok(false);
        }
        let lengths = component_lengths(&prepared["edges"])?;
        execute(
            "--underground-flags",
            json!({"schema_version":31,"mode":"classify","component_lengths":lengths,
            "minimum_km":self.request["minimum_km"],"sum_mode":self.request["sum_mode"]}),
        )?["flag"]
            .as_bool()
            .ok_or_else(|| "missing underground flag".into())
    }
    pub(crate) fn branch(&mut self, way: i64, relation: Option<i64>) -> Result<bool, String> {
        let way_flag = if let Some(v) = self.way_flags.get(&way) {
            *v
        } else {
            let v = self.select(Some(way), None)?;
            self.way_flags.insert(way, v);
            v
        };
        if way_flag {
            return Ok(true);
        }
        if let Some(rid) = relation {
            if let Some(v) = self.relation_flags.get(&rid) {
                return Ok(*v);
            }
            let v = self.select(None, Some(rid))?;
            self.relation_flags.insert(rid, v);
            Ok(v)
        } else {
            Ok(false)
        }
    }
}
fn component_lengths(edges: &Value) -> Result<Vec<Vec<f64>>, String> {
    let mut order = Vec::new();
    let mut adjacency: HashMap<i64, Vec<(i64, f64)>> = HashMap::new();
    for edge in array(edges)? {
        let a = id(&edge["nodes"][0])?;
        let b = id(&edge["nodes"][1])?;
        let length = number(&edge["length_m"])?;
        for n in [a, b] {
            if let std::collections::hash_map::Entry::Vacant(e) = adjacency.entry(n) {
                e.insert(Vec::new());
                order.push(n);
            }
        }
        adjacency.get_mut(&a).unwrap().push((b, length));
        adjacency.get_mut(&b).unwrap().push((a, length));
    }
    let mut seen = HashSet::new();
    let mut ordered = Vec::new();
    for a in &order {
        for (b, length) in &adjacency[a] {
            if !seen.contains(b) {
                ordered.push(json!({"nodes":[a,b],"length_m":length}));
            }
        }
        seen.insert(*a);
    }
    let components = execute(
        "--main-components",
        json!({"schema_version":8,"edges":ordered}),
    )?;
    let mut lengths = Vec::new();
    for component in array(&components["components"])? {
        let members = IdSet::from_iter(
            array(component)?
                .iter()
                .map(id)
                .collect::<Result<Vec<_>, _>>()?,
        );
        let filter = IdSet::from_iter(members.iter());
        let allowed: HashSet<_> = filter.iter().collect();
        let nodes: Vec<_> = if allowed.len() * 2 < order.len() {
            filter.iter().collect()
        } else {
            order
                .iter()
                .filter(|n| allowed.contains(n))
                .copied()
                .collect()
        };
        let mut seen = HashSet::new();
        let mut values = Vec::new();
        for a in nodes {
            for (b, length) in &adjacency[&a] {
                if allowed.contains(b) && !seen.contains(b) {
                    values.push(*length);
                }
            }
            seen.insert(a);
        }
        lengths.push(values);
    }
    Ok(lengths)
}
pub(crate) fn runs(
    data: &pbf::Imported,
    state: &Value,
    c: &Configuration,
    branch: Option<&Value>,
    native: Option<&crate::graph::GraphResponse>,
) -> Result<Value, String> {
    if native.is_some() {
        return crate::underground_runs::Prepared::native(
            data,
            &state["graph"],
            &c.whitespace,
            native,
        )?
        .run(run_request(state, c, branch)?);
    }
    let order = data.order.as_ref().ok_or("missing native dataset order")?;
    let ways: Vec<_> = order
        .ways
        .iter()
        .map(|id| json!({"id":id,"tags":data.ways[id].tags}))
        .collect();
    let edges:Vec<_>=array(&state["graph"]["edges"])?.iter().map(|e|json!({"a":e["nodes"][0],"b":e["nodes"][1],"length_m":e["length_m"],"way_ids":e["way_ids"]})).collect();
    let mut request = run_request(state, c, branch)?;
    request["ways"] = json!(ways);
    request["edges"] = json!(edges);
    execute("--underground-runs", request)
}
pub(crate) fn run_request(
    state: &Value,
    c: &Configuration,
    branch: Option<&Value>,
) -> Result<Value, String> {
    let (mode, path, selected, path_length, connections, distances) = if let Some(b) = branch {
        (
            "side",
            b["path_node_ids"].clone(),
            b["way_ids"].clone(),
            b["path_length_km"].clone(),
            b["connections"].clone(),
            json!([]),
        )
    } else {
        (
            "main",
            state["positions"]["path_node_ids"].clone(),
            state["graph"]["main_way_ids"].clone(),
            Value::Null,
            json!([]),
            json!(array(&state["positions"]["path_node_ids"])?
                .iter()
                .zip(array(&state["positions"]["distances_m"])?)
                .map(|(node, distance_m)| json!({"node":node,"distance_m":distance_m}))
                .collect::<Vec<_>>()),
        )
    };
    Ok(
        json!({"schema_version":30,"mode":mode,"path":path,"selected_way_ids":selected,
        "ways":[],"edges":[],"distances":distances,"path_length_km":path_length,"connections":connections,
        "minimum_km":c.minimum_km,"whitespace":c.whitespace}),
    )
}
