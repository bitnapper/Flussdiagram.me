//! Schema-1 Python cache signatures, streamed over a selected retained source.
//! No retained digest cache: requests do not add source ownership or accounting.
use crate::{artifact_json::encode, pbf, regional_subset::Selection};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::io::{BufWriter, Write};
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
struct RecordDigest(Sha256);

impl Write for RecordDigest {
    fn write(&mut self, bytes: &[u8]) -> std::io::Result<usize> {
        self.0.update(bytes);
        Ok(bytes.len())
    }

    fn flush(&mut self) -> std::io::Result<()> {
        Ok(())
    }
}

// serde_json writes punctuation, numbers and escaped strings in many small
// chunks. Batch those writes before updating SHA-256, with bounded memory and
// without changing the serialized record stream or retaining object digests.
pub(crate) struct Records(BufWriter<RecordDigest>);

impl Default for Records {
    fn default() -> Self {
        Self(BufWriter::with_capacity(8192, RecordDigest::default()))
    }
}

impl Records {
    pub(crate) fn add(&mut self, value: impl serde::Serialize) -> Result<(), String> {
        serde_json::to_writer(&mut self.0, &value).map_err(|e| e.to_string())?;
        self.0.write_all(b"\n").map_err(|e| e.to_string())?;
        Ok(())
    }

    pub(crate) fn finish(self) -> String {
        let digest = match self.0.into_inner() {
            Ok(digest) => digest,
            Err(_) => unreachable!("the in-memory record digest writer cannot fail"),
        };
        format!("{:x}", digest.0.finalize())
    }
}

pub(crate) fn native_river<'a>(
    data: &pbf::Imported,
    selection: &Selection,
    id: &str,
    context: &str,
    link: impl Fn(i64) -> Option<&'a str>,
) -> Result<String, String> {
    let mut hash = Records::default();
    hash.add(("native-river-v3", id, context))?;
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

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn buffered_records_match_the_original_byte_stream() {
        for size in [0, 1, 8191, 8192, 8193, 32768] {
            let values = [
                json!(["native-river-v3", "QTEST", "context"]),
                json!({"text": "Söse 🦦\n\t\"\\", "payload": "x".repeat(size),
                    "float": -0.0, "nodes": [1, -2, i64::MAX]}),
                Value::Null,
            ];
            let mut expected = Sha256::new();
            let mut actual = Records::default();
            for value in values {
                expected.update(serde_json::to_vec(&value).unwrap());
                expected.update(b"\n");
                actual.add(value).unwrap();
            }
            assert_eq!(actual.finish(), format!("{:x}", expected.finalize()));
        }
    }

    #[test]
    fn empty_and_many_small_records_flush_the_final_partial_buffer() {
        assert_eq!(
            Records::default().finish(),
            format!("{:x}", Sha256::digest(b""))
        );
        let mut actual = Records::default();
        let mut expected = Sha256::new();
        for id in 0..10000 {
            let value = ("node", id, [0_u64, u64::MAX]);
            expected.update(serde_json::to_vec(&value).unwrap());
            expected.update(b"\n");
            actual.add(value).unwrap();
        }
        assert_eq!(actual.finish(), format!("{:x}", expected.finalize()));
    }

    // Run explicitly in release mode; timing has no flaky CI threshold.
    #[test]
    #[ignore = "manual buffered/unbuffered fingerprint timing comparison"]
    fn compare_buffered_and_unbuffered_records() {
        let count = 100_000;
        let mut direct = RecordDigest::default();
        let started = std::time::Instant::now();
        for id in 0..count {
            let value = ("node", id, 1.25_f64.to_bits(), 52.0_f64.to_bits());
            serde_json::to_writer(&mut direct, &value).unwrap();
            direct.write_all(b"\n").unwrap();
        }
        let direct_seconds = started.elapsed().as_secs_f64();
        let mut buffered = Records::default();
        let started = std::time::Instant::now();
        for id in 0..count {
            let value = ("node", id, 1.25_f64.to_bits(), 52.0_f64.to_bits());
            buffered.add(value).unwrap();
        }
        let actual = buffered.finish();
        let buffered_seconds = started.elapsed().as_secs_f64();
        assert_eq!(actual, format!("{:x}", direct.0.finalize()));
        eprintln!("records={count} direct={direct_seconds:.6}s buffered={buffered_seconds:.6}s");
    }

}
