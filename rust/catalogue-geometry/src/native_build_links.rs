//! Keep the regional link table out of per-batch/per-model JSON copies.
use serde_json::{json, Value};
use std::collections::{BTreeMap, BTreeSet};

pub(super) struct Links(BTreeMap<i64, String>);
impl Links {
    // Call only after the cache signature has bound the full regional mapping.
    pub(super) fn take(configuration: &mut Value) -> Result<Self, String> {
        let rows = configuration["finalize"]["way_river_ids"]
            .as_array_mut()
            .ok_or("invalid native link table")?;
        let mut links = BTreeMap::new();
        for row in std::mem::take(rows) {
            let id = row["way_id"].as_i64().ok_or("invalid native link way ID")?;
            let target = row["river_id"]
                .as_str()
                .ok_or("invalid native link target")?;
            if links.insert(id, target.to_owned()).is_some() {
                return Err("duplicate native link way ID".into());
            }
        }
        Ok(Self(links))
    }
    pub(super) fn target(&self, id: i64) -> Option<&str> {
        self.0.get(&id).map(String::as_str)
    }
    pub(super) fn configuration(&self, template: &Value, ways: BTreeSet<i64>) -> Value {
        let mut configuration = template.clone();
        configuration["finalize"]["way_river_ids"] = Value::Array(
            ways.into_iter()
                .filter_map(|id| {
                    self.0
                        .get(&id)
                        .map(|target| json!({"way_id":id,"river_id":target}))
                })
                .collect(),
        );
        configuration
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn batch_copies_only_present_ways_and_preserves_link_targets() {
        let original = json!({"start":{"river_id":"pending"},"finalize":{
            "schema_version":81,"casefold":{},"way_river_ids":[
                {"way_id":1,"river_id":"Q1"},{"way_id":2,"river_id":"W2"},
                {"way_id":3,"river_id":"R3"}]}});
        let mut template = original.clone();
        let links = Links::take(&mut template).unwrap();
        assert_eq!(template["finalize"]["way_river_ids"], json!([]));
        let scoped = links.configuration(&template, [3, 1, 3, 99].into());
        assert_eq!(
            scoped["finalize"]["way_river_ids"],
            json!([
            {"way_id":1,"river_id":"Q1"},{"way_id":3,"river_id":"R3"}])
        );
        assert_eq!(scoped["start"], original["start"]);
        assert_eq!(
            scoped["finalize"]["casefold"],
            original["finalize"]["casefold"]
        );
        assert_eq!(
            links.configuration(&template, [2].into())["finalize"]["way_river_ids"],
            json!([{"way_id":2,"river_id":"W2"}])
        );
        assert_eq!(template["finalize"]["way_river_ids"], json!([]));
    }

    #[test]
    fn unrelated_regional_links_do_not_grow_batch_configuration() {
        let mut template = json!({"finalize":{"way_river_ids":
            (0..100_000).map(|id| json!({"way_id":id,"river_id":"Q1"})).collect::<Vec<_>>()}});
        let links = Links::take(&mut template).unwrap();
        let scoped = links.configuration(&template, [42].into());
        assert_eq!(
            scoped["finalize"]["way_river_ids"]
                .as_array()
                .unwrap()
                .len(),
            1
        );
        assert!(serde_json::to_vec(&scoped).unwrap().len() < 128);
    }

    #[test]
    fn malformed_or_duplicate_generated_links_are_rejected() {
        for rows in [
            json!([{"way_id":1,"river_id":null}]),
            json!([{"way_id":1,"river_id":"Q1"},{"way_id":1,"river_id":"Q2"}]),
        ] {
            let mut template = json!({"finalize":{"way_river_ids":rows}});
            assert!(Links::take(&mut template).is_err());
        }
    }
}
