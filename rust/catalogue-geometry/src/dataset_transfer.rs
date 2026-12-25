//! Ephemeral ordered subsets transferred directly between native workers.
use crate::{pbf, raw, Node};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::collections::HashMap;
use std::fs::File;
use std::io::{BufReader, BufWriter, Write};
use std::path::Path;

const MAX_BYTES: u64 = 512 * 1024 * 1024;
const FORMAT: &str = "flussdiagramme-native-subset";

#[derive(Serialize)]
struct NodeView<'a> {
    id: i64,
    lon: f64,
    lat: f64,
    tags: &'a raw::Tags,
}
#[derive(Serialize)]
struct View<'a> {
    format: &'static str,
    schema_version: u32,
    nodes: Vec<NodeView<'a>>,
    ways: Vec<&'a raw::RawWay>,
    relations: Vec<&'a raw::Relation>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct InputNode {
    id: i64,
    lon: f64,
    lat: f64,
    tags: raw::Tags,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Packet {
    format: String,
    schema_version: u32,
    nodes: Vec<InputNode>,
    ways: Vec<raw::RawWay>,
    relations: Vec<raw::Relation>,
}
struct LimitedWriter<W> {
    inner: W,
    remaining: u64,
}
impl<W: Write> Write for LimitedWriter<W> {
    fn write(&mut self, bytes: &[u8]) -> std::io::Result<usize> {
        if bytes.len() as u64 > self.remaining {
            return Err(std::io::Error::other(
                "native subset transfer byte limit exceeded",
            ));
        }
        let n = self.inner.write(bytes)?;
        self.remaining -= n as u64;
        Ok(n)
    }
    fn flush(&mut self) -> std::io::Result<()> {
        self.inner.flush()
    }
}

pub(crate) fn export(
    data: &pbf::Imported,
    selection: crate::regional_subset::Selection,
    path: &Path,
) -> Result<Value, String> {
    let empty = raw::Tags::new();
    let mut seen = std::collections::HashSet::new();
    let nodes = selection
        .nodes
        .iter()
        .map(|id| {
            if !seen.insert(*id) {
                return Err("duplicate transfer node".to_string());
            }
            let n = data.nodes.get(id).ok_or("unknown transfer node")?;
            Ok(NodeView {
                id: *id,
                lon: n.lon,
                lat: n.lat,
                tags: data.node_tags.get(id).unwrap_or(&empty),
            })
        })
        .collect::<Result<Vec<_>, String>>()?;
    seen.clear();
    let ways = selection
        .ways
        .iter()
        .map(|id| {
            if !seen.insert(*id) {
                return Err("duplicate transfer way".to_string());
            }
            data.ways
                .get(id)
                .ok_or_else(|| "unknown transfer way".to_string())
        })
        .collect::<Result<Vec<_>, _>>()?;
    seen.clear();
    let relations = selection
        .relations
        .iter()
        .map(|id| {
            if !seen.insert(*id) {
                return Err("duplicate transfer relation".to_string());
            }
            data.relations
                .get(id)
                .ok_or_else(|| "unknown transfer relation".to_string())
        })
        .collect::<Result<Vec<_>, _>>()?;
    let counts = json!({"nodes":nodes.len(),"ways":ways.len(),"relations":relations.len()});
    let parent = path
        .parent()
        .filter(|p| !p.as_os_str().is_empty())
        .unwrap_or(Path::new("."));
    let mut temporary = tempfile::NamedTempFile::new_in(parent).map_err(|e| e.to_string())?;
    {
        let mut writer = BufWriter::new(LimitedWriter {
            inner: temporary.as_file_mut(),
            remaining: MAX_BYTES,
        });
        serde_json::to_writer(
            &mut writer,
            &View {
                format: FORMAT,
                schema_version: 1,
                nodes,
                ways,
                relations,
            },
        )
        .map_err(|e| e.to_string())?;
        writer.flush().map_err(|e| e.to_string())?;
    }
    let bytes = temporary
        .as_file()
        .metadata()
        .map_err(|e| e.to_string())?
        .len();
    temporary
        .persist_noclobber(path)
        .map_err(|e| e.to_string())?;
    Ok(json!({"schema_version":1,"bytes":bytes,"dataset_counts":counts}))
}

pub(crate) fn import(path: &Path, limit: usize) -> Result<pbf::Imported, String> {
    if !std::fs::symlink_metadata(path)
        .map_err(|e| e.to_string())?
        .file_type()
        .is_file()
    {
        return Err("native subset transfer requires a regular file".into());
    }
    let file = File::open(path).map_err(|e| e.to_string())?;
    let size = file.metadata().map_err(|e| e.to_string())?.len();
    let bound = (limit as u64).clamp(16 * 1024 * 1024, MAX_BYTES);
    if size == 0 || size > bound {
        return Err("native subset transfer byte limit exceeded".into());
    }
    let packet: Packet =
        serde_json::from_reader(BufReader::new(file)).map_err(|e| e.to_string())?;
    if packet.format != FORMAT || packet.schema_version != 1 {
        return Err("unsupported native subset transfer format".into());
    }
    let mut data = pbf::Imported {
        nodes: Default::default(),
        ways: Default::default(),
        relations: HashMap::new(),
        node_tags: HashMap::new(),
        tag_orders: None,
        order: Some(pbf::DatasetOrder::default()),
    };
    let order = data.order.as_mut().unwrap();
    for n in packet.nodes {
        if !n.lon.is_finite() || !n.lat.is_finite() || data.nodes.contains_key(&n.id) {
            return Err("invalid or duplicate transfer node".into());
        }
        order.nodes.push(n.id);
        if !n.tags.is_empty() {
            data.node_tags.insert(n.id, n.tags);
        }
        data.nodes.insert(
            n.id,
            Node {
                id: n.id,
                lon: n.lon,
                lat: n.lat,
            },
        );
    }
    for w in packet.ways {
        if data.ways.contains_key(&w.id) {
            return Err("duplicate transfer way".into());
        }
        order.ways.push(w.id);
        data.ways.insert(w.id, w);
    }
    for r in packet.relations {
        if data.relations.contains_key(&r.id) {
            return Err("duplicate transfer relation".into());
        }
        order.relations.push(r.id);
        data.relations.insert(r.id, r);
    }
    Ok(data)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn writer_limit_rejects_without_partial_extra_output() {
        let mut writer = LimitedWriter {
            inner: Vec::new(),
            remaining: 3,
        };
        writer.write_all(b"a").unwrap();
        writer.write_all(b"bc").unwrap();
        assert!(writer.write_all(b"d").is_err());
        assert_eq!(writer.inner, b"abc");
        assert_eq!(writer.remaining, 0);
    }
}
