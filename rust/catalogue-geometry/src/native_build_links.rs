//! Keep the regional link table out of per-batch/per-model JSON copies.
use crate::raw::WayLinks;
use serde_json::{json, Value};
use std::collections::{BTreeMap, HashSet};
use std::sync::Arc;

pub(super) struct Links(pub(super) WayLinks);

// Preserve the original JSON object across the import and archive handoffs.
impl serde::Serialize for Links {
    fn serialize<S: serde::Serializer>(&self, serializer: S) -> Result<S::Ok, S::Error> {
        serializer.collect_map(self.0.iter().map(|(id, target)| (id, target)))
    }
}

impl<'de> serde::Deserialize<'de> for Links {
    fn deserialize<D: serde::Deserializer<'de>>(decoder: D) -> Result<Self, D::Error> {
        struct Visitor;
        impl<'de> serde::de::Visitor<'de> for Visitor {
            type Value = Links;
            fn expecting(&self, f: &mut std::fmt::Formatter) -> std::fmt::Result {
                f.write_str("a map of way IDs to river IDs")
            }
            fn visit_map<A: serde::de::MapAccess<'de>>(
                self,
                mut map: A,
            ) -> Result<Links, A::Error> {
                let mut targets = HashSet::<Arc<str>>::new();
                let mut rows = WayLinks::new();
                while let Some((id, value)) = map.next_entry::<i64, String>()? {
                    let target = match targets.get(value.as_str()) {
                        Some(existing) => existing.clone(),
                        None => {
                            let shared = Arc::<str>::from(value);
                            targets.insert(shared.clone());
                            shared
                        }
                    };
                    rows.push((id, target));
                }
                Links::from_rows(rows).map_err(serde::de::Error::custom)
            }
        }
        decoder.deserialize_map(Visitor)
    }
}

impl Links {
    fn from_rows(mut rows: WayLinks) -> Result<Self, String> {
        rows.sort_unstable_by_key(|row| row.0);
        if rows.windows(2).any(|pair| pair[0].0 == pair[1].0) {
            return Err("duplicate native link way ID".into());
        }
        rows.shrink_to_fit();
        Ok(Self(rows))
    }

    #[cfg(test)]
    pub(super) fn take(configuration: &mut Value) -> Result<Self, String> {
        let rows = configuration["finalize"]["way_river_ids"]
            .as_array_mut()
            .ok_or("invalid native link table")?;
        let mut links = WayLinks::new();
        for row in std::mem::take(rows) {
            let id = row["way_id"].as_i64().ok_or("invalid native link way ID")?;
            let target = row["river_id"]
                .as_str()
                .ok_or("invalid native link target")?;
            links.push((id, target.into()));
        }
        Self::from_rows(links)
    }
    pub(super) fn target(&self, id: i64) -> Option<&str> {
        let i = self.0.binary_search_by_key(&id, |row| row.0).ok()?;
        Some(&self.0[i].1)
    }
    pub(super) fn select<'a>(
        &'a self,
        ways: impl IntoIterator<Item = i64> + 'a,
    ) -> impl Iterator<Item = (i64, &'a str)> {
        ways.into_iter()
            .filter_map(|id| self.target(id).map(|target| (id, target)))
    }
}

pub(super) fn configuration(template: &Value, ways: BTreeMap<i64, &str>) -> Value {
    let mut configuration = template.clone();
    configuration["finalize"]["way_river_ids"] = Value::Array(
        ways.into_iter()
            .map(|(id, target)| json!({"way_id":id,"river_id":target}))
            .collect(),
    );
    configuration
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn handoff_shares_targets_and_preserves_numeric_key_order() {
        let links: Links = serde_json::from_str(r#"{"10":"W2","-1":"R1","2":"W2"}"#).unwrap();
        assert_eq!(links.target(-1), Some("R1"));
        assert_eq!(links.target(3), None);
        assert!(Arc::ptr_eq(&links.0[1].1, &links.0[2].1));
        assert_eq!(
            serde_json::to_string(&links).unwrap(),
            r#"{"-1":"R1","2":"W2","10":"W2"}"#
        );
        assert!(serde_json::from_str::<Links>(r#"{"1":"W1","1":"W2"}"#).is_err());
    }

    #[test]
    fn batch_copies_only_present_ways_and_preserves_link_targets() {
        let original = json!({"start":{"river_id":"pending"},"finalize":{
            "schema_version":81,"casefold":{},"way_river_ids":[
                {"way_id":1,"river_id":"Q1"},{"way_id":2,"river_id":"W2"},
                {"way_id":3,"river_id":"R3"}]}});
        let mut template = original.clone();
        let links = Links::take(&mut template).unwrap();
        assert_eq!(template["finalize"]["way_river_ids"], json!([]));
        let scoped = configuration(&template, links.select([3, 1, 3, 99]).collect());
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
            configuration(&template, links.select([2]).collect())["finalize"]["way_river_ids"],
            json!([{"way_id":2,"river_id":"W2"}])
        );
        assert_eq!(template["finalize"]["way_river_ids"], json!([]));
    }

    #[test]
    fn unrelated_regional_links_do_not_grow_batch_configuration() {
        let mut template = json!({"finalize":{"way_river_ids":
            (0..100_000).map(|id| json!({"way_id":id,"river_id":"Q1"})).collect::<Vec<_>>()}});
        let links = Links::take(&mut template).unwrap();
        let scoped = configuration(&template, links.select([42]).collect());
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
