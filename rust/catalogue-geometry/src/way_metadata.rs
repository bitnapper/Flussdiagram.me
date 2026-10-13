//! Shared single-Way relation ranking and exact empty-tag fallbacks.
use serde::Deserialize;
use std::cmp::Reverse;
use std::collections::HashMap;
pub(crate) type Tags = HashMap<String, String>;
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Relation {
    pub id: i64,
    pub tags: Tags,
}
pub(crate) fn for_way<'a>(
    id: i64,
    tags: &Tags,
    index: &HashMap<i64, Vec<i64>>,
    relations: &'a HashMap<i64, Relation>,
) -> Option<&'a Relation> {
    let mut counts = HashMap::new();
    for rid in index.get(&id).into_iter().flatten() {
        *counts.entry(*rid).or_insert(0usize) += 1;
    }
    counts
        .keys()
        .min_by_key(|rid| {
            let r = &relations[rid];
            let q = tags.get("wikidata").filter(|s| !s.is_empty());
            (
                u8::from(q.is_none() || r.tags.get("wikidata") != q),
                u8::from(r.tags.get("wikidata").is_none_or(String::is_empty)),
                Reverse(counts[rid]),
                u8::from(r.tags.get("name").is_none_or(String::is_empty)),
                **rid,
            )
        })
        .map(|id| &relations[id])
}
pub(crate) fn wikidata(tags: &Tags, relation: Option<&Relation>) -> Option<String> {
    relation
        .and_then(|r| r.tags.get("wikidata"))
        .filter(|s| !s.is_empty())
        .cloned()
        .or_else(|| tags.get("wikidata").cloned())
}
pub(crate) fn river_id(tags: &Tags, relation: Option<&Relation>) -> Option<String> {
    if let Some(r) = relation {
        Some(
            r.tags
                .get("wikidata")
                .filter(|s| !s.is_empty())
                .or_else(|| tags.get("wikidata").filter(|s| !s.is_empty()))
                .cloned()
                .unwrap_or_else(|| format!("R{}", r.id)),
        )
    } else {
        tags.get("wikidata").cloned()
    }
}
