//! Facts needed by native publication; full model structures stay in the worker.
use serde_json::{json, Value};

pub(crate) fn build(model: &Value, graph: &Value, river_id: &str) -> Result<Value, String> {
    let events = model["events"]
        .as_array()
        .ok_or("invalid publication events")?;
    let branches = model["branches"]
        .as_array()
        .ok_or("invalid publication branches")?;
    let passages = model["passages"]
        .as_array()
        .ok_or("invalid publication passages")?;
    let mut diagnostics = Vec::new();
    for branch in branches {
        let flags = branch["qa_flags"]
            .as_array()
            .ok_or("invalid publication branch flags")?;
        if flags
            .iter()
            .any(|f| f == "name_from_relation_missing_way_name" || f == "junction_in_way_interior")
        {
            let mut row = serde_json::Map::new();
            for field in [
                "qa_flags",
                "kind",
                "label",
                "way_id",
                "relation_id",
                "junction_node_id",
            ] {
                row.insert(
                    field.into(),
                    branch
                        .get(field)
                        .cloned()
                        .ok_or("missing publication diagnostic field")?,
                );
            }
            diagnostics.push(Value::Object(row));
        }
    }
    let waterbody = if model["source_waterbody"].is_null() {
        Value::Null
    } else {
        let source = &model["source_waterbody"];
        json!({"name":source["name"],"object_type":source["object_type"],"osm_id":source["osm_id"]})
    };
    let facts = facts(model)?;
    Ok(
        json!({"schema_version":124,"river_id":river_id,"facts":facts,
        "counts":{"nodes":graph["node_order"].as_array().ok_or("invalid publication nodes")?.len(),
            "edges":graph["edges"].as_array().ok_or("invalid publication edges")?.len(),
            "events":events.len(),"branches":branches.len(),"passages":passages.len()},
        "diagnostic_branches":diagnostics,"source_waterbody":waterbody}),
    )
}

pub(crate) fn facts(model: &Value) -> Result<Value, String> {
    let mut facts = serde_json::Map::new();
    for field in [
        "name",
        "main_length_km",
        "main_path",
        "source_node_id",
        "mouth_node_id",
    ] {
        facts.insert(
            field.into(),
            model
                .get(field)
                .cloned()
                .ok_or("missing publication model fact")?,
        );
    }
    Ok(Value::Object(facts))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn projection_counts_all_objects_but_exports_only_diagnostic_branches() {
        let model = json!({"name":"River","main_length_km":1.,"main_path":[1,2],"source_node_id":2,"mouth_node_id":1,
            "events":[{"private":"event"}],"passages":[{"private":"passage"}],"source_waterbody":null,
            "branches":[{"qa_flags":[],"private":"branch"}, {"qa_flags":["junction_in_way_interior"],
                "kind":"tributary","label":null,"way_id":10,"relation_id":null,"junction_node_id":1,"side_paths":[1,2]}],
            "metadata":{"secret":"source"}});
        let original = model.clone();
        let view = build(&model, &json!({"node_order":[1,2],"edges":[{}]}), "Q1").unwrap();
        assert_eq!(
            view["counts"],
            json!({"nodes":2,"edges":1,"events":1,"branches":2,"passages":1})
        );
        assert_eq!(view["diagnostic_branches"].as_array().unwrap().len(), 1);
        assert_eq!(view["facts"]["main_path"], json!([1, 2]));
        assert!(!view.to_string().contains("private"));
        assert!(!view.to_string().contains("side_paths"));
        assert!(!view.to_string().contains("secret"));
        assert_eq!(model, original);
    }
    #[test]
    fn malformed_source_models_fail_without_projection() {
        assert!(build(&json!({}), &json!({}), "Q1").is_err());
        assert!(build(
            &json!({"events":[],"passages":[],"branches":[{"qa_flags":null}]}),
            &json!({}),
            "Q1"
        )
        .is_err());
    }
}
