//! Source decisions and neutral RiverModel assembly from retained branches.
use crate::{
    model_branches::{array, id, number},
    pbf,
    worker_protocol::execute,
};
use serde::Deserialize;
use serde_json::{json, Value};
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Configuration {
    schema_version: u32,
    casefold: Value,
    way_river_ids: Value,
}
fn fields(value: &Value, names: &[&str]) -> Value {
    Value::Object(
        names
            .iter()
            .map(|k| ((*k).to_string(), value[*k].clone()))
            .collect(),
    )
}
fn receiver(mut value: Value) -> Value {
    if !value.is_null() {
        for key in ["bank", "flow_direction", "connection_kind", "river_id"] {
            if value.get(key).is_none() {
                value[key] = Value::Null;
            }
        }
    }
    value
}
fn ordered(values: &[Value], order: &Value) -> Result<Vec<Value>, String> {
    array(order)?
        .iter()
        .map(|i| {
            values
                .get(
                    i.as_u64()
                        .and_then(|n| usize::try_from(n).ok())
                        .ok_or("invalid model permutation")?,
                )
                .cloned()
                .ok_or_else(|| "unknown model permutation index".into())
        })
        .collect()
}
fn prune(branches: &mut Vec<Value>, consumed: Value, donor: Option<usize>) -> Result<(), String> {
    let plan = execute(
        "--model-finalize",
        json!({"schema_version":35,"mode":"prune","consumed_way_ids":consumed,"donor_owner":donor,
        "branches":branches.iter().enumerate().map(|(i,b)|json!({"way_id":b["way_id"],"owner":i})).collect::<Vec<_>>()}),
    )?;
    *branches = ordered(branches, &plan["keep_indices"])?;
    Ok(())
}
fn mouth_way_id(graph: &Value, path: &[Value]) -> Option<i64> {
    let [mouth, upstream, ..] = path else {
        return None;
    };
    let main_ways = graph["main_way_ids"].as_array()?;
    let edge = graph["edges"].as_array()?.iter().find(|edge| {
        edge["nodes"].as_array().is_some_and(|nodes| {
            nodes.len() == 2
                && ((&nodes[0] == mouth && &nodes[1] == upstream)
                    || (&nodes[1] == mouth && &nodes[0] == upstream))
        })
    })?;
    let mut ways = edge["way_ids"]
        .as_array()?
        .iter()
        .filter(|way| main_ways.contains(way));
    let way = ways.next()?.as_i64()?;
    ways.next().is_none().then_some(way)
}
pub(crate) fn build(
    data: &pbf::Imported,
    state: &Value,
    c: Configuration,
    native: Option<crate::graph::GraphResponse>,
) -> Result<Value, String> {
    if c.schema_version != 81 || state["schema_version"] != 1 {
        return Err("model finalization requires schema_version 81 and native model state".into());
    }
    // Require the complete prefix before recomputing endpoint candidates with
    // the final identity mapping. This also prevents stale mapping candidates.
    let mut branches = array(&state["branches"])?.clone();
    array(&state["underground_main_sections"])?;
    array(&state["passages"])?;
    let path = array(&state["positions"]["path_node_ids"])?;
    let mouth = path.first().ok_or("empty final model path")?;
    let source = path.last().ok_or("empty final model path")?;
    let (mouth, source) = (id(mouth)?, id(source)?);
    let (node_count, edge_count) = if let Some(g) = &native {
        (g.node_order.len(), g.edges.len())
    } else {
        (
            array(&state["graph"]["node_order"])?.len(),
            array(&state["graph"]["edges"])?.len(),
        )
    };
    let identity = state["river_id"]
        .as_str()
        .ok_or("missing final river identity")?;
    let mouth_way = if identity.starts_with('W') {
        match &native {
            Some(g) => path.windows(2).next().and_then(|pair| {
                let a = pair[0].as_i64()?;
                let b = pair[1].as_i64()?;
                let edge = g
                    .edges
                    .iter()
                    .find(|e| e.nodes == [a, b] || e.nodes == [b, a])?;
                let mut ways = edge
                    .way_ids
                    .iter()
                    .copied()
                    .filter(|id| g.main_way_ids.contains(id));
                let first = ways.next()?;
                ways.next().is_none().then_some(first)
            }),
            None => mouth_way_id(&state["graph"], path),
        }
    } else {
        None
    };
    // The full edge provenance is no longer needed after resolving the
    // terminal way. Keep only the counts and ID during model assembly.
    drop(native);
    crate::worker_protocol::graph_checkpoint("finalize_graph_released", state);
    let connections = crate::model_connections::build(
        data,
        state,
        serde_json::from_value(json!({"schema_version":77,"way_river_ids":c.way_river_ids}))
            .map_err(|e| e.to_string())?,
    )?;
    crate::worker_protocol::graph_checkpoint("finalize_connections_ready", state);
    let mut events = array(&state["events"])?.clone();
    for e in &mut events {
        let node_id = id(&e["node_id"])?;
        let object = e.as_object_mut().ok_or("invalid final point event")?;
        object.insert("object_type".into(), json!("node"));
        object.insert("osm_id".into(), json!(node_id));
        for key in [
            "osm_id",
            "match_method",
            "boundary_object_type",
            "boundary_osm_id",
            "side_distance_km",
            "side_route_index",
        ] {
            object.entry(key).or_insert(Value::Null);
        }
        for key in ["matched_node_ids", "matched_km_range"] {
            object.entry(key).or_insert_with(|| json!([]));
        }
    }
    let waterbody = receiver(state["source_waterbody"].clone());
    let context = &state["terminal_context"];
    let mut formation = json!({"source_branches":[],"candidates":[],"rejected_reason":null});
    if waterbody.is_null() && context.is_null() {
        formation = crate::source_classification::retained_formation(
            data,
            json!({"schema_version":20,"source_node_id":source,"river_name":state["river_name"],"wikidata_id":state["river_id"],"casefold":c.casefold,
            "ways":[],"relations":[],
            "branches":branches.iter().map(|b|fields(b,&["way_id","kind","label","junction_node_id","rejoin_node_id","transfer_role","way_ids","relation_id","waterway_type","side"])).collect::<Vec<_>>()}),
        )?;
        if !array(&formation["source_branches"])?.is_empty() {
            prune(&mut branches, formation["consumed_way_ids"].clone(), None)?;
            events
                .iter_mut()
                .find(|e| e["node_id"] == source)
                .ok_or("missing final source event")?["kind"] = json!("formation");
        }
    }
    crate::worker_protocol::graph_checkpoint("finalize_formation_ready", state);
    let has_formation = !array(&formation["source_branches"])?.is_empty();
    let mut donor = if !context.is_null() && waterbody.is_null() {
        connections["terminal_source_donor"].clone()
    } else {
        Value::Null
    };
    if !has_formation && context.is_null() {
        let through = execute(
            "--model-finalize",
            json!({"schema_version":35,"mode":"through-source",
            "source_node_id":source,"branches":branches.iter().map(|b|fields(b,
                &["kind","relation_id","label","junction_node_id","side","transfer_role"])).collect::<Vec<_>>()}),
        )?;
        if let Some(index) = through["donor_index"].as_u64() {
            let b = branches
                .get(index as usize)
                .ok_or("invalid through-source donor index")?;
            donor = execute(
                "--model-finalize",
                json!({"schema_version":35,"mode":"donor",
                "branch":fields(b,&["relation_id","label","waterway_type","wikidata_id","side"])}),
            )?["receiver"]
                .clone();
            let consumed = array(&through["consumed_indices"])?;
            branches = branches
                .into_iter()
                .enumerate()
                .filter_map(|(i, b)| (!consumed.contains(&json!(i))).then_some(b))
                .collect();
        }
    }
    if donor.is_null() && waterbody.is_null() && !has_formation && context.is_null() {
        let donor_branches = branches
            .iter()
            .map(|b| {
                let mut packet = fields(
                    b,
                    &[
                        "kind",
                        "relation_id",
                        "label",
                        "junction_node_id",
                        "rejoin_node_id",
                        "way_ids",
                        "path_node_ids",
                    ],
                );
                packet["connections"] = json!(array(&b["connections"])?
                    .iter()
                    .map(|p| fields(p, &["node_id", "role"]))
                    .collect::<Vec<_>>());
                Ok(packet)
            })
            .collect::<Result<Vec<_>, String>>()?;
        let selection = execute(
            "--transfer-donor",
            json!({"schema_version":23,"source_node_id":source,"mouth_node_id":mouth,"river_name":state["river_name"],
            "mouth_receiver":if connections["mouth_receiver"].is_null(){Value::Null}else{fields(&connections["mouth_receiver"],&["object_type","osm_id","name"])},
            "branches":donor_branches}),
        )?;
        if let Some(index) = selection["donor_index"].as_u64() {
            let index = usize::try_from(index).map_err(|e| e.to_string())?;
            let b = branches.get(index).ok_or("unknown terminal donor index")?;
            donor=execute("--model-finalize",json!({"schema_version":35,"mode":"donor","branch":fields(b,&["relation_id","label","waterway_type","wikidata_id","side"])}))?["receiver"].clone();
            prune(&mut branches, json!([]), Some(index))?;
        }
    }
    if waterbody.is_null() && !has_formation && donor.is_null() {
        donor = connections["source_continuation_candidate"].clone();
    }
    let empty = crate::raw::Tags::new();
    let mut description=execute("--source-description",json!({"schema_version":21,"source_node_id":source,
        "node_tags":data.node_tags.get(&source).unwrap_or(&empty),"source_waterbody":if waterbody.is_null(){Value::Null}else{fields(&waterbody,&["object_type","osm_id","name","kind","wikidata_id"])},"has_source_branches":has_formation}))?["source"].clone();
    events.extend(array(&state["projected_events"])?.iter().cloned());
    let mut identities = serde_json::Map::new();
    for row in array(&c.way_river_ids)? {
        identities.insert(id(&row["way_id"])?.to_string(), row["river_id"].clone());
    }
    let mut mouth_receiver = connections["mouth_receiver"].clone();
    let compact_receiver = |v: &Value| {
        if v.is_null() {
            Value::Null
        } else {
            fields(
                v,
                &[
                    "object_type",
                    "osm_id",
                    "name",
                    "wikidata_id",
                    "river_id",
                    "connection_kind",
                ],
            )
        }
    };
    let plan = execute(
        "--model-finalize",
        json!({"schema_version":35,"mode":"finalize","donor":compact_receiver(&donor),"mouth":compact_receiver(&mouth_receiver),
        "has_waterbody":!waterbody.is_null(),"has_formation":has_formation,"identities":identities,
        "events":events.iter().map(|e|fields(e,&["km","object_type","osm_id"])).collect::<Vec<_>>(),
        "branches":branches.iter().map(|b|fields(b,&["way_id","way_ids","relation_id","river_id","wikidata_id","junction_km"])).collect::<Vec<_>>()}),
    )?;
    if !plan["mouth_update"].is_null() {
        mouth_receiver["river_id"] = plan["mouth_update"]["river_id"].clone();
    }
    for update in array(&plan["branch_updates"])? {
        let index = update["index"]
            .as_u64()
            .and_then(|i| usize::try_from(i).ok())
            .ok_or("invalid branch update index")?;
        branches
            .get_mut(index)
            .ok_or("unknown branch update index")?["river_id"] = update["river_id"].clone();
    }
    if !plan["source_override"].is_null() {
        description = plan["source_override"].clone();
    }
    let mut terminal = context.clone();
    if let Some(object) = terminal.as_object_mut() {
        for key in ["way_ids", "all_parent_way_ids", "route"] {
            object.remove(key);
        }
    }
    let mut metadata = json!({"main_way_count":array(&state["graph"]["main_way_ids"])?.len(),"terminal_parent_connection":terminal,
        "terminal_connection_diagnostics":state["terminal_diagnostics"],"underground_main_sections":state["underground_main_sections"],
        "node_count":node_count,"edge_count":edge_count,
        "suppressed_mouth_way_ids":state["suppressed_mouth_way_ids"],"unresolved_side_stream_components":state["unresolved_side_stream_components"],
        "source_waterbody_candidates":array(&state["source_waterbody_candidates"])?.iter().map(|v|fields(v,&["object_type","osm_id","name","kind"])).collect::<Vec<_>>(),
        "source_formation_candidates":formation["candidates"],"source_formation_rejected_reason":formation["rejected_reason"]});
    if !array(&state["incomplete_side_stream_paths"])?.is_empty() {
        metadata["incomplete_side_stream_paths"] = state["incomplete_side_stream_paths"].clone();
    }
    let distances = array(&state["positions"]["distances_m"])?;
    if let Some(way) = mouth_way {
        metadata["mouth_way_id"] = json!(way);
    }
    let mut model = json!({"wikidata_id":identity,"name":state["river_name"],"mouth_node_id":mouth,"source_node_id":source,
        "main_length_km":number(distances.last().ok_or("empty final distances")?)?/1000.,"main_path":path,
        "events":ordered(&events,&plan["event_order"] )?,"branches":ordered(&branches,&plan["branch_order"] )?,
        "mouth_receiver":mouth_receiver,"source_waterbody":waterbody,"source_donor":donor,"source_kind":plan["source_kind"],
        "source_branches":formation["source_branches"],"passages":state["passages"],"metadata":metadata,"source":description});
    if identity.starts_with(['R', 'W']) {
        model["river_id"] = json!(identity);
        model["wikidata_id"] = Value::Null;
    }
    let mut updates = connections;
    updates["model"] = model;
    Ok(updates)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn mouth_way_uses_the_terminal_main_edge() {
        let mut graph = json!({
            "main_way_ids": [10, 20],
            "edges": [
                {"nodes": [2, 3], "way_ids": [10]},
                {"nodes": [1, 2], "way_ids": [20, 30]},
            ],
        });
        let path = [json!(1), json!(2), json!(3)];
        assert_eq!(mouth_way_id(&graph, &path), Some(20));
        assert_eq!(mouth_way_id(&graph, &path[..1]), None);

        graph["main_way_ids"] = json!([10, 20, 30]);
        assert_eq!(mouth_way_id(&graph, &path), None);
    }
}
