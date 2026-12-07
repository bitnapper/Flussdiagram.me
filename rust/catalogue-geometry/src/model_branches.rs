//! Retained branch assembly through direct contacts, underground and side features.
use crate::{pbf, raw, worker_protocol::execute};
use serde::Deserialize;
use serde_json::{json, Value};
use std::collections::{BTreeMap, HashSet};
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Configuration {
    schema_version: u32,
    #[serde(default = "reuse_underground_default")]
    reuse_underground: bool,
    ordering: String,
    pub(crate) sum_mode: String,
    pub(crate) minimum_km: f64,
    pub(crate) whitespace: String,
    pub(crate) geos_library: String,
    pub(crate) geos_version: String,
    pub(crate) feature_specs: Value,
    pub(crate) way_rules: Value,
    pub(crate) relation_rules: Value,
}
fn reuse_underground_default() -> bool {
    true
}
pub(crate) fn array(v: &Value) -> Result<&Vec<Value>, String> {
    v.as_array()
        .ok_or_else(|| "missing branch composition list".into())
}
pub(crate) fn id(v: &Value) -> Result<i64, String> {
    v.as_i64()
        .ok_or_else(|| "invalid branch composition ID".into())
}
pub(crate) fn number(v: &Value) -> Result<f64, String> {
    v.as_f64()
        .filter(|n| n.is_finite())
        .ok_or_else(|| "invalid branch composition number".into())
}
pub(crate) fn complete(mut b: Value) -> Result<Value, String> {
    let object = b
        .as_object_mut()
        .ok_or("invalid branch composition record")?;
    for k in [
        "side",
        "rejoin_node_id",
        "rejoin_km",
        "waterway_type",
        "ref",
        "relation_id",
        "wikidata_id",
        "river_id",
        "path_length_km",
        "name_source",
        "side_distance_km",
        "side_route_index",
        "junction_lon",
        "junction_lat",
        "transfer_role",
    ] {
        object.entry(k).or_insert(Value::Null);
    }
    for k in [
        "way_ids",
        "path_node_ids",
        "connections",
        "qa_flags",
        "side_tributaries",
        "side_events",
        "side_paths",
        "underground_sections",
        "junction_areas",
        "transfer_connections",
    ] {
        object.entry(k).or_insert_with(|| json!([]));
    }
    object.entry("underground").or_insert(json!(false));
    Ok(b)
}
pub(crate) fn memberships(data: &pbf::Imported) -> Result<BTreeMap<i64, Vec<i64>>, String> {
    let order = data.order.as_ref().ok_or("missing native dataset order")?;
    let mut index: BTreeMap<i64, Vec<i64>> = BTreeMap::new();
    for rid in &order.relations {
        let r = &data.relations[rid];
        if raw::tag(&r.tags, "type") != "waterway" && !r.tags.contains_key("waterway") {
            continue;
        }
        let mut seen = HashSet::new();
        for wid in r
            .members
            .iter()
            .filter(|m| m.kind == "way")
            .filter_map(|m| m.r#ref)
        {
            if seen.insert(wid) {
                index.entry(wid).or_default().push(*rid);
            }
        }
    }
    Ok(index)
}
// Preserve the connector between a tributary of a side stream and its
// separately mapped downstream reach at the main stem.
fn retain_culvert_connections(data: &pbf::Imported, branches: &mut [Value]) {
    let contacts: HashSet<_> = branches.iter()
        .filter(|branch| branch["kind"] == "side_stream")
        .filter_map(|branch| branch["side_tributaries"].as_array())
        .flatten()
        .filter(|child| child["kind"] == "tributary")
        .filter_map(|child| Some((child["relation_id"].as_i64()?, child["junction_node_id"].as_i64()?)))
        .collect();
    if contacts.is_empty() {
        return;
    }
    for branch in branches.iter_mut().filter(|branch| branch["kind"] == "tributary") {
        let Some(relation_id) = branch["relation_id"].as_i64() else { continue };
        let Some(relation) = data.relations.get(&relation_id) else { continue };
        let Some(path) = branch["path_node_ids"].as_array() else { continue };
        let Some(mouth) = branch["junction_node_id"].as_i64() else { continue };
        let mut path = path.clone();
        if path.first().and_then(Value::as_i64) == Some(mouth) {
            path.reverse();
        }
        let Some(upstream) = path.first().and_then(Value::as_i64) else { continue };
        if path.last().and_then(Value::as_i64) != Some(mouth) || upstream == mouth {
            continue;
        }
        let candidates: std::collections::BTreeSet<_> = relation.members.iter()
            .filter(|member| member.kind == "way" && matches!(member.role.as_deref().unwrap_or(""), "" | "main_stream"))
            .filter_map(|member| member.r#ref)
            .filter(|id| data.ways.get(id).is_some_and(|way| {
                raw::tag(&way.tags, "tunnel") == "culvert"
                    && way.nodes.first().is_some_and(|node| contacts.contains(&(relation_id, *node)))
                    && way.nodes.last() == Some(&upstream)
            }))
            .collect();
        if let Some(connector) = candidates.first().filter(|_| candidates.len() == 1) {
            let prefix = &data.ways[connector].nodes;
            if prefix[..prefix.len() - 1].iter().any(|node| path.contains(&json!(node))) {
                continue;
            }
            let mut extended: Vec<_> = prefix[..prefix.len() - 1].iter().map(|node| json!(node)).collect();
            extended.extend(path);
            branch["path_node_ids"] = json!(extended);
            if let Some(ways) = branch["way_ids"].as_array_mut() {
                ways.push(json!(connector));
            }
        }
    }
}

pub(crate) enum ModelInput {
    CallerSupplied,
    BuildBatch,
}

pub(crate) fn build(
    data: &pbf::Imported,
    state: &Value,
    c: Configuration,
    input: ModelInput,
) -> Result<Value, String> {
    if c.schema_version != 80
        || c.ordering != "cpython_64_networkx_filtered_v1"
        || !matches!(c.sum_mode.as_str(), "plain" | "compensated")
        || !c.minimum_km.is_finite()
        || c.minimum_km < 0.
        || state["schema_version"] != 1
        || !state.is_object()
    {
        return Err("model branches requires schema_version 80 and native model state".into());
    }
    let path = array(&state["positions"]["path_node_ids"])?;
    let distances = array(&state["positions"]["distances_m"])?;
    if path.is_empty() || path.len() != distances.len() {
        return Err("invalid retained branch positions".into());
    }
    for (node, distance) in path.iter().zip(distances) {
        if !data.nodes.contains_key(&id(node)?) {
            return Err("unknown retained branch node".into());
        }
        number(distance)?;
    }
    array(&state["passages"]).map_err(|_| "branches require feature composition")?;
    array(&state["projected_events"]).map_err(|_| "branches require feature composition")?;
    let source_branches: Vec<_> = array(&state["side_network_branches"])?
        .iter()
        .chain(array(&state["transfer_branches"])?.iter())
        .collect();
    let records:Vec<_>=source_branches.iter().map(|b|json!({"kind":b["kind"],"relation_id":b["relation_id"],"junction_node_id":b["junction_node_id"],"rejoin_node_id":b["rejoin_node_id"],
        "contact_ids":b["connections"].as_array().map(|ports|ports.iter().map(|p|p["node_id"].clone()).collect::<Vec<_>>()).unwrap_or_default()})).collect();
    let mut filter_request = json!({"schema_version":35,"mode":"filter","endpoints":[path[0],path[path.len()-1]],"diagnostics":state["terminal_diagnostics"]});
    filter_request["branches"] = Value::Array(records);
    let keep = execute("--model-finalize", filter_request)?;
    let mut branches = array(&keep["keep_indices"])?
        .iter()
        .map(|i| {
            let index = i
                .as_u64()
                .and_then(|n| usize::try_from(n).ok())
                .ok_or("invalid publication index")?;
            complete(
                (*source_branches
                    .get(index)
                    .ok_or("unknown publication index")?)
                    .clone(),
            )
        })
        .collect::<Result<Vec<_>, String>>()?;
    let prepared = c
        .reuse_underground
        .then(|| crate::underground_runs::Prepared::native(data, &state["graph"], &c.whitespace))
        .transpose()?;
    let underground = |branch: Option<&Value>| {
        if let Some(prepared) = &prepared {
            prepared.run(crate::model_underground::run_request(state, &c, branch)?)
        } else {
            crate::model_underground::runs(data, state, &c, branch)
        }
    };
    for b in &mut branches {
        let mut runs = underground(Some(b))?;
        b["underground_sections"] = runs["sections"].take();
        b["underground"] = runs["full"].take();
    }
    let edges: Vec<_> = array(&state["graph"]["edges"])?
        .iter()
        .map(|e| json!({"a":e["nodes"][0],"b":e["nodes"][1],"way_ids":e["way_ids"]}))
        .collect();
    let context = &state["terminal_context"];
    let parent_ids = if context.is_null() {
        json!([])
    } else {
        context
            .get("all_parent_way_ids")
            .unwrap_or(&context["way_ids"])
            .clone()
    };
    let mut direct_request = json!({"memberships":memberships(data)?,
        "path":path,"main_nodes":path,"main_index":path.iter().enumerate().map(|(index,node)|json!({"node":node,"index":index})).collect::<Vec<_>>(),
        "distances":path.iter().zip(distances).map(|(node,distance_m)|json!({"node":node,"distance_m":distance_m})).collect::<Vec<_>>(),"mouth":path[0],"main_name":state["river_name"],
        "main_way_ids":state["graph"]["main_way_ids"],"parent_way_ids":parent_ids,"side_way_ids":state["side_stream_way_ids"],"transfer_way_ids":state["transfer_way_ids"]});
    direct_request["edges"] = Value::Array(edges);
    let mut direct = crate::direct_branches::retained(data, direct_request)?;
    let mut flagger = crate::model_underground::Flagger::new(data, state, &c)?;
    array(&direct["branches"])?;
    let Value::Array(direct_branches) = direct["branches"].take() else { unreachable!() };
    for raw in direct_branches {
        let mut b = complete(raw)?;
        b["underground"] = json!(flagger.branch(id(&b["way_id"])?, b["relation_id"].as_i64())?);
        branches.push(b);
    }
    // The batch assembles its own model state. The caller-facing operation
    // still validates the full side-feature input, including inactive branches.
    if matches!(input, ModelInput::BuildBatch)
        && !branches.iter().any(|branch| {
            branch["kind"] == "side_stream"
                && branch["path_node_ids"]
                    .as_array()
                    .is_none_or(|path| path.len() >= 3)
        })
    {
        let specs: Vec<crate::path_events::Spec> =
            serde_json::from_value(c.feature_specs.clone()).map_err(|e| e.to_string())?;
        crate::path_events::validate_specs(&specs)?;
    } else {
        crate::model_side_features::attach(data, state, &c, &mut branches, &mut flagger)?;
    }
    retain_culvert_connections(data, &mut branches);
    let mut main_runs = underground(None)?;
    Ok(crate::worker_protocol::model_fields([
        ("branches", Value::Array(branches)),
        (
            "suppressed_mouth_way_ids",
            direct["suppressed_mouth_way_ids"].take(),
        ),
        (
            "incomplete_side_stream_paths",
            direct["incomplete_side_paths"].take(),
        ),
        ("underground_main_sections", main_runs["sections"].take()),
    ]))
}


#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn keeps_only_the_culvert_linking_same_relation_at_side_stream() {
        let data = pbf::Imported {
            nodes: Default::default(),
            ways: [(10, serde_json::from_value(json!({
                "id": 10, "nodes": [1, 2, 3], "tags": {"tunnel": "culvert"}, "name_key": ""
            })).unwrap())].into(),
            relations: [(20, serde_json::from_value(json!({
                "id": 20, "tags": {}, "members": [{"type": "way", "ref": 10, "role": "main_stream"}]
            })).unwrap())].into(),
            node_tags: Default::default(),
            tag_orders: None,
            order: None,
        };
        let mut branches = [
            json!({"kind":"side_stream","side_tributaries":[
                {"kind":"tributary","relation_id":20,"junction_node_id":1}
            ]}),
            json!({"kind":"tributary","relation_id":20,"junction_node_id":4,
                "path_node_ids":[3,4],"way_ids":[11]}),
            json!({"kind":"tributary","relation_id":21,"junction_node_id":4,
                "path_node_ids":[3,4],"way_ids":[12]}),
        ];
        retain_culvert_connections(&data, &mut branches);
        assert_eq!(branches[1]["path_node_ids"], json!([1, 2, 3, 4]));
        assert_eq!(branches[1]["way_ids"], json!([11, 10]));
        assert_eq!(branches[2]["path_node_ids"], json!([3, 4]));
    }
}
