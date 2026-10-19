//! Schema-1 Python cache signatures, streamed over a selected retained source.
//! No retained digest cache: requests do not add source ownership or accounting.
use crate::{artifact_json::encode, pbf, regional_subset::Selection};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::collections::BTreeMap;

pub(crate) fn signature(
    data: &pbf::Imported,
    selection: &Selection,
    links: &BTreeMap<i64, String>,
    options: &Value,
) -> String {
    // Python sorts integer link keys numerically before spelling JSON strings.
    let selected: std::collections::HashSet<_> = selection.ways.iter().collect();
    let links = links
        .iter()
        .filter(|(id, _)| selected.contains(id))
        .map(|(id, value)| {
            format!(
                "{}:{}",
                encode(&json!(id.to_string())),
                encode(&json!(value))
            )
        })
        .collect::<Vec<_>>()
        .join(",");
    let mut result = Sha256::new();
    result.update(format!("{{\"links\":{{{links}}},\"objects\":["));
    for (position, (kind, ids)) in [
        ("node", &selection.nodes),
        ("way", &selection.ways),
        ("relation", &selection.relations),
    ]
    .into_iter()
    .enumerate()
    {
        if position != 0 {
            result.update(b",");
        }
        result.update(format!("[\"{kind}\",["));
        let mut ids = ids.clone();
        ids.sort_unstable();
        for (index, id) in ids.into_iter().enumerate() {
            if index != 0 {
                result.update(b",");
            }
            let object = match kind {
                "node" => {
                    let n = &data.nodes[&id];
                    let tags = data.node_tags.get(&id).cloned().unwrap_or_default();
                    json!({"tags":tags,"lon":n.lon,"lat":n.lat})
                }
                "way" => {
                    let w = &data.ways[&id];
                    json!({"tags":w.tags,"nodes":w.nodes})
                }
                _ => {
                    let r = &data.relations[&id];
                    json!({"tags":r.tags,"members":r.members})
                }
            };
            let digest = format!("{:x}", Sha256::digest(encode(&object).as_bytes()));
            result.update(format!("[{id},\"{digest}\"]"));
        }
        result.update(b"]]");
    }
    result.update(format!("],\"options\":{},\"schema\":1}}", encode(options)));
    format!("{:x}", result.finalize())
}
