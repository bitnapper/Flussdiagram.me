//! Read-only projection of completed batch results for publication adapters.
use super::*;
impl Store {
    pub(super) fn model_json_file(
        &self,
        key: &str,
        river_id: &str,
        schema_version: u32,
        request: Value,
    ) -> Result<Value, String> {
        if ![97, 126].contains(&schema_version) || river_id.is_empty() || river_id.len() > 256 {
            return Err("retained model JSON requires schema 97 or 126 and a river ID".into());
        }
        let (model, _) = self.publication_source(key, river_id)?;
        if request["schema_version"] != schema_version {
            return Err("retained model JSON schema mismatch".into());
        }
        if schema_version == 126 {
            crate::retained_model_json::write_prepared(model, key, river_id, request)
        } else {
            crate::retained_model_json::write(model, river_id, request)
        }
    }
    pub(super) fn model_svg_file(
        &self,
        key: &str,
        river_id: &str,
        schema_version: u32,
        request: Value,
    ) -> Result<Value, String> {
        if ![96, 121, 122, 125].contains(&schema_version)
            || river_id.is_empty()
            || river_id.len() > 256
        {
            return Err(
                "retained SVG file requires schema 96, 121, 122 or 125 and a river ID".into(),
            );
        }
        if request["schema_version"] != schema_version {
            return Err("retained SVG schema mismatch".into());
        }
        let (model, _) = self.publication_source(key, river_id)?;
        let mut result = crate::river_document::retained_file(model, river_id, request)?;
        if schema_version == 122 || schema_version == 125 {
            result["key"] = json!(key);
        }
        Ok(result)
    }
    pub(super) fn model_publication(
        &self,
        key: &str,
        river_id: &str,
        schema_version: u32,
    ) -> Result<Value, String> {
        if ![87, 124].contains(&schema_version) || river_id.is_empty() || river_id.len() > 256 {
            return Err("model publication requires schema 87 or 124 and a river ID".into());
        }
        let (model, graph) = self.publication_source(key, river_id)?;
        if schema_version == 124 {
            let mut view = crate::publication_view::build(model, graph, river_id)?;
            view["key"] = json!(key);
            return Ok(view);
        }
        let parts = &graph["main_way_parts"];
        // No graph clone/deserialization and no retained temporary handle. The
        // model still crosses the boundary for existing Python output adapters.
        Ok(
            json!({"schema_version":87,"river_id":river_id,"model":model,
            "graph":{"node_count":graph["node_order"].as_array().unwrap().len(),
                "edge_count":graph["edges"].as_array().unwrap().len(),
                "main_way_ids":graph["main_way_ids"],"main_way_parts":parts,
                "main_edge_order":graph["main_edge_order"]}}),
        )
    }
    fn publication_source(&self, key: &str, river_id: &str) -> Result<(&Value, &Value), String> {
        let (value, _) = self.values.get(key).ok_or("unknown retained value")?;
        let object = value
            .as_object()
            .ok_or("publication requires graph and model")?;
        if !object.contains_key("model") || !object.contains_key("graph") {
            return Err("publication requires graph and model".into());
        }
        // Batch results contain only graph/model. A completed single-river
        // state also retains intermediate fields and its source binding.
        if object.len() != 2 {
            if object.get("schema_version") != Some(&json!(1))
                || object.get("river_id").and_then(Value::as_str) != Some(river_id)
            {
                return Err("invalid staged publication state".into());
            }
            let snapshot = object
                .get("dataset_snapshot")
                .and_then(Value::as_object)
                .ok_or("staged publication requires a dataset snapshot")?;
            let dataset_key = snapshot
                .get("key")
                .and_then(Value::as_str)
                .ok_or("invalid staged publication dataset key")?;
            let (_, _, revision) = self
                .datasets
                .get(dataset_key)
                .ok_or("staged publication source dataset is no longer retained")?;
            if snapshot.len() != 2 || snapshot.get("revision") != Some(&json!(revision)) {
                return Err("staged publication source dataset changed".into());
            }
        }
        let model = &object["model"];
        let identity = model
            .get("wikidata_id")
            .and_then(Value::as_str)
            .filter(|id| !id.is_empty())
            .or_else(|| model.get("river_id").and_then(Value::as_str));
        if identity != Some(river_id) {
            return Err("retained model belongs to a different river".into());
        }
        let graph = &object["graph"];
        let repairs = graph.get("main_course_repairs");
        if graph.get("schema_version") != Some(&json!(1))
            || graph.as_object().map_or(0, |g| g.len()) != 8 + usize::from(repairs.is_some())
            || repairs.is_some_and(|value| !value.is_array())
        {
            return Err("invalid publication graph schema".into());
        }
        for field in [
            "node_order",
            "edges",
            "directed_votes",
            "main_way_ids",
            "main_edge_keys",
            "main_edge_order",
        ] {
            if !graph.get(field).is_some_and(Value::is_array) {
                return Err(format!("invalid publication graph {field}"));
            }
        }
        let parts = graph
            .get("main_way_parts")
            .ok_or("missing main way set history")?;
        if !parts.is_null() && !parts.is_object() {
            return Err("invalid main way set history".into());
        }
        Ok((model, graph))
    }

    pub(super) fn model_geojson_roots(
        &self,
        key: &str,
        river_id: &str,
        schema_version: u32,
    ) -> Result<Value, String> {
        if schema_version != 93 || river_id.is_empty() || river_id.len() > 256 {
            return Err("retained GeoJSON roots require schema 93 and a river ID".into());
        }
        let (model, _) = self.publication_source(key, river_id)?;
        crate::river_geojson::retained_roots(model, river_id)
    }

    pub(super) fn model_geojson_file(
        &self,
        key: &str,
        river_id: &str,
        schema_version: u32,
        dataset: Value,
    ) -> Result<Value, String> {
        if schema_version != 92 || river_id.is_empty() || river_id.len() > 256 {
            return Err("retained GeoJSON file requires schema 92 and a river ID".into());
        }
        let (model, _) = self.publication_source(key, river_id)?;
        crate::river_geojson::build_retained_file(dataset, model, river_id)
    }

    pub(super) fn model_geojson(
        &self,
        key: &str,
        river_id: &str,
        schema_version: u32,
        dataset: Value,
    ) -> Result<Value, String> {
        if schema_version != 91 || river_id.is_empty() || river_id.len() > 256 {
            return Err("retained model GeoJSON requires schema 91 and a river ID".into());
        }
        let (model, _) = self.publication_source(key, river_id)?;
        crate::river_geojson::build_retained(dataset, model, river_id)
    }

    pub(super) fn model_metadata_plan(
        &self,
        key: &str,
        river_id: &str,
        schema_version: u32,
        dataset: Value,
    ) -> Result<Value, String> {
        if schema_version != 90 || river_id.is_empty() || river_id.len() > 256 {
            return Err("retained metadata plan requires schema 90 and a river ID".into());
        }
        let (model, graph) = self.publication_source(key, river_id)?;
        crate::osm_metadata::build_retained_plan(dataset, graph, model, river_id)
    }

    pub(super) fn model_metadata(
        &self,
        key: &str,
        river_id: &str,
        schema_version: u32,
        dataset: Value,
    ) -> Result<Value, String> {
        if schema_version != 89 || river_id.is_empty() || river_id.len() > 256 {
            return Err("retained model metadata requires schema 89 and a river ID".into());
        }
        let (model, graph) = self.publication_source(key, river_id)?;
        crate::osm_metadata::build_retained(dataset, graph, model, river_id)
    }

    pub(super) fn model_qa(
        &self,
        key: &str,
        river_id: &str,
        schema_version: u32,
        dataset: Value,
    ) -> Result<Value, String> {
        if schema_version != 88 || river_id.is_empty() || river_id.len() > 256 {
            return Err("retained model QA requires schema 88 and a river ID".into());
        }
        let (model, graph) = self.publication_source(key, river_id)?;
        crate::model_qa::build_retained(dataset, graph, model, river_id)
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    fn example() -> Value {
        json!({"graph":{"schema_version":1,"node_order":[1,2],
            "edges":[{"nodes":[1,2],"length_m":10,"way_ids":[100],"is_main":true}],
            "directed_votes":[{"nodes":[1,2],"votes":1}],"main_way_ids":[100],
            "main_edge_keys":[[1,2]],"main_edge_order":[[1,2]],"main_way_parts":null},
            "model":{"wikidata_id":"QTEST"}})
    }
    #[test]
    fn projection_omits_full_graph_and_preserves_owner() {
        let mut store = Store::empty(100000);
        let original = example();
        store.put("model".into(), original.clone()).unwrap();
        let before = store.bytes;
        let view = store.model_publication("model", "QTEST", 87).unwrap();
        assert_eq!(view["graph"]["node_count"], 2);
        assert_eq!(view["graph"]["edge_count"], 1);
        assert_eq!(view["model"], original["model"]);
        assert!(view["graph"].get("edges").is_none());
        assert_eq!(store.bytes, before);
        assert_eq!(store.values["model"].0, original);
        assert!(store.model_publication("model", "QOTHER", 87).is_err());
        assert!(store.model_publication("model", "QTEST", 86).is_err());
        assert!(store.model_publication("missing", "QTEST", 87).is_err());
    }
    #[test]
    fn repaired_graph_remains_publishable_without_changing_the_projection() {
        let mut store = Store::empty(100000);
        let original = example();
        let mut repaired = original.clone();
        repaired["graph"]["main_course_repairs"] =
            json!([{"way_id":100,"relation_id":null,"unnamed":true}]);
        store.put("original".into(), original).unwrap();
        store.put("repaired".into(), repaired.clone()).unwrap();
        assert_eq!(
            store.model_publication("repaired", "QTEST", 87).unwrap(),
            store.model_publication("original", "QTEST", 87).unwrap()
        );
        repaired["graph"]["main_course_repairs"] = json!({});
        store.put("invalid".into(), repaired).unwrap();
        assert!(store.model_publication("invalid", "QTEST", 87).is_err());
    }
    fn retain_source(store: &mut Store) {
        store
            .retain_dataset(
                "data".into(),
                crate::pbf::Imported {
                    nodes: Default::default(),
                    ways: Default::default(),
                    relations: HashMap::new(),
                    node_tags: HashMap::new(),
                    tag_orders: None,
                    order: None,
                },
            )
            .unwrap();
    }
    fn staged_example() -> Value {
        let mut value = example();
        value["schema_version"] = json!(1);
        value["river_id"] = json!("QTEST");
        value["dataset_snapshot"] = json!({"key":"data","revision":1});
        value["intermediate"] = json!({"kept":"unchanged"});
        value
    }
    #[test]
    fn completed_staged_projection_matches_batch_without_mutation() {
        let mut store = Store::empty(100000);
        retain_source(&mut store);
        let staged = staged_example();
        store.put("staged".into(), staged.clone()).unwrap();
        store.put("batch".into(), example()).unwrap();
        let before = (
            store.bytes,
            store.dataset_bytes,
            store.values.len(),
            store.datasets.len(),
        );
        assert_eq!(
            store.model_publication("staged", "QTEST", 87).unwrap(),
            store.model_publication("batch", "QTEST", 87).unwrap()
        );
        assert_eq!(
            (
                store.bytes,
                store.dataset_bytes,
                store.values.len(),
                store.datasets.len()
            ),
            before
        );
        assert_eq!(store.values["staged"].0, staged);
        assert!(store.model_publication("staged", "QOTHER", 87).is_err());
        // Replacing the same source key must invalidate the old revision.
        retain_source(&mut store);
        assert!(store.model_publication("staged", "QTEST", 87).is_err());
        // Batch projections remain independent of the original source handle.
        assert!(store.model_publication("batch", "QTEST", 87).is_ok());
    }
    #[test]
    fn invalid_or_incomplete_staged_sources_are_rejected() {
        for (field, value) in [
            ("schema_version", json!(2)),
            ("river_id", json!("QOTHER")),
            ("dataset_snapshot", json!(null)),
            ("dataset_snapshot", json!({"key":"missing","revision":1})),
            ("dataset_snapshot", json!({"key":"data","revision":2})),
            (
                "dataset_snapshot",
                json!({"key":"data","revision":1,"extra":true}),
            ),
            ("model", json!({"wikidata_id":"QOTHER"})),
            ("graph", json!({})),
        ] {
            let mut store = Store::empty(100000);
            retain_source(&mut store);
            let mut staged = staged_example();
            staged[field] = value;
            store.put("staged".into(), staged.clone()).unwrap();
            let before = (
                store.bytes,
                store.dataset_bytes,
                store.values.len(),
                store.datasets.len(),
            );
            assert!(store.model_publication("staged", "QTEST", 87).is_err());
            assert_eq!(
                (
                    store.bytes,
                    store.dataset_bytes,
                    store.values.len(),
                    store.datasets.len()
                ),
                before
            );
            assert_eq!(store.values["staged"].0, staged);
        }
        let mut store = Store::empty(100000);
        let mut staged = staged_example();
        staged.as_object_mut().unwrap().remove("model");
        store.put("unfinished".into(), staged).unwrap();
        assert!(store.model_publication("unfinished", "QTEST", 87).is_err());
    }
    #[test]
    fn non_wikidata_identity_uses_public_river_id() {
        let mut store = Store::empty(100000);
        let mut value = example();
        value["model"]["wikidata_id"] = Value::Null;
        value["model"]["river_id"] = json!("R100");
        store.put("model".into(), value).unwrap();
        assert!(store.model_publication("model", "R100", 87).is_ok());
        assert!(store.model_publication("model", "QTEST", 87).is_err());
    }
    #[test]
    fn malformed_retained_values_are_errors_without_mutation() {
        for value in [
            json!(null),
            json!({"model":{}}),
            json!({"model":{"wikidata_id":"QTEST"},"graph":{}}),
        ] {
            let mut store = Store::empty(100000);
            store.put("bad".into(), value.clone()).unwrap();
            let before = store.bytes;
            assert!(store.model_publication("bad", "QTEST", 87).is_err());
            assert_eq!(store.bytes, before);
            assert_eq!(store.values["bad"].0, value);
        }
    }
}
