//! Schema-1 Python cache signatures, streamed over a selected retained source.
//! No retained digest cache: requests do not add source ownership or accounting.
use crate::{artifact_json::encode, pbf, regional_subset::Selection};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::collections::BTreeMap;

#[cfg(test)]
#[path = "dataset_fingerprint_tests.rs"]
mod tests;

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
                    let n = &data.nodes.at(&id);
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
    fn untagged_node(&mut self, id: i64, lon: u64, lat: u64) -> std::io::Result<()> {
        use serde_json::ser::{CompactFormatter, Formatter};
        use std::io::Write;
        // At most 82 bytes: fixed JSON, one signed i64 and two u64s.
        // Reuse serde_json's integer spelling, but hash this common shape once.
        let mut bytes = [0_u8; 82];
        let remaining = {
            let mut out = bytes.as_mut_slice();
            out.write_all(b"[\"node\",")?;
            CompactFormatter.write_i64(&mut out, id)?;
            out.write_all(b",")?;
            CompactFormatter.write_u64(&mut out, lon)?;
            out.write_all(b",")?;
            CompactFormatter.write_u64(&mut out, lat)?;
            out.write_all(b",null,null]\n")?;
            out.len()
        };
        self.0.update(&bytes[..bytes.len() - remaining]);
        Ok(())
    }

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
    link: impl Fn(i64) -> Option<&'a str>,
) -> Result<String, String> {
    native_river_source(data, selection, id, context, link, None)
}

pub(crate) fn native_river_source<'a>(
    data: &pbf::Imported,
    selection: &Selection,
    id: &str,
    context: &str,
    link: impl Fn(i64) -> Option<&'a str>,
    source: Option<&crate::regional_source::Source>,
) -> Result<String, String> {
    let mut hash = Records::default();
    hash.add(("native-river-v3", id, context))?;
    let orders = data.tag_orders.as_ref();
    // Selection order becomes the model's DatasetOrder. It can affect
    // traversal and serialization, so do not sort these IDs.
    let mut write_node = |id: &i64, lon: u64, lat: u64| -> Result<(), String> {
        let tags = data.node_tags.get(id);
        let order = orders.and_then(|o| o.nodes.get(id));
        if let Some(raw) = source.and_then(|s| s.node_tags.get(id)) {
            return hash.add(("node", id, lon, lat, raw, order));
        }
        if tags.is_none() && order.is_none() {
            hash.untagged_node(*id, lon, lat).map_err(|e| e.to_string())
        } else {
            hash.add(("node", id, lon, lat, tags, order))
        }
    };
    const NODE_BATCH: usize = 4;
    let mut chunks = selection.nodes.chunks_exact(NODE_BATCH);
    for ids in &mut chunks {
        // Gather coordinates before hashing so independent lookups can overlap.
        let coordinates: [_; NODE_BATCH] = std::array::from_fn(|i| {
            let node = &data.nodes.at(&ids[i]);
            (node.lon.to_bits(), node.lat.to_bits())
        });
        for (id, (lon, lat)) in ids.iter().zip(coordinates) {
            write_node(id, lon, lat)?;
        }
    }
    for id in chunks.remainder() {
        let node = &data.nodes.at(id);
        write_node(id, node.lon.to_bits(), node.lat.to_bits())?;
    }
    let mut scratch = Vec::new();
    for id in &selection.ways {
        let order = orders.and_then(|o| o.ways.get(id));
        if let Some(record) = source
            .map(|s| s.ways.json(*id, &mut scratch))
            .transpose()?
            .flatten()
        {
            hash.add(("way", record, order, link(*id)))?;
        } else {
            hash.add(("way", &data.ways[id], order, link(*id)))?;
        }
    }
    for id in &selection.relations {
        let order = orders.and_then(|o| o.relations.get(id));
        if let Some(record) = source
            .map(|s| s.relations.json(*id, &mut scratch))
            .transpose()?
            .flatten()
        {
            hash.add(("relation", record, order))?;
        } else {
            hash.add(("relation", &data.relations[id], order))?;
        }
    }
    Ok(hash.finish())
}
