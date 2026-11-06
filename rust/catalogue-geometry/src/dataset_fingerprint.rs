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

// Stream one JSON record at a time; do not materialize a second dataset to
// fingerprint it. The newline separates records and cannot occur unescaped.
#[derive(Default)]
pub(crate) struct Records(Sha256);

impl std::io::Write for Records {
    fn write(&mut self, bytes: &[u8]) -> std::io::Result<usize> {
        self.0.update(bytes);
        Ok(bytes.len())
    }

    fn flush(&mut self) -> std::io::Result<()> {
        Ok(())
    }
}

impl Records {
    pub(crate) fn add(&mut self, value: impl serde::Serialize) -> Result<(), String> {
        serde_json::to_writer(&mut *self, &value).map_err(|e| e.to_string())?;
        self.0.update(b"\n");
        Ok(())
    }

    pub(crate) fn finish(self) -> String {
        format!("{:x}", self.0.finalize())
    }
}

pub(crate) fn native_river<'a>(
    data: &pbf::Imported,
    selection: &Selection,
    id: &str,
    context: &str,
    areas: Option<&str>,
    link: impl Fn(i64) -> Option<&'a str>,
) -> Result<String, String> {
    let mut hash = Records::default();
    hash.add(("native-river-v2", id, context, areas))?;
    let orders = data.tag_orders.as_ref();
    // Selection order becomes the model's DatasetOrder. It can affect
    // traversal and serialization, so do not sort these IDs.
    for id in &selection.nodes {
        let node = &data.nodes[id];
        hash.add((
            "node",
            id,
            node.lon.to_bits(),
            node.lat.to_bits(),
            data.node_tags.get(id),
            orders.and_then(|o| o.nodes.get(id)),
        ))?;
    }
    for id in &selection.ways {
        hash.add((
            "way",
            &data.ways[id],
            orders.and_then(|o| o.ways.get(id)),
            link(*id),
        ))?;
    }
    for id in &selection.relations {
        hash.add((
            "relation",
            &data.relations[id],
            orders.and_then(|o| o.relations.get(id)),
        ))?;
    }
    Ok(hash.finish())
}
