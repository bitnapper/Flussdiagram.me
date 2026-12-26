//! One owned object-index job, with private staged shards and ordered cache.
use crate::object_index::{file_keys, open_file, File, SAFE_ID};
use serde::Deserialize;
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::collections::{BTreeMap, BTreeSet, HashMap};
use std::io::{Read, Seek, SeekFrom, Write};
use std::path::{Path, PathBuf};

const LIMIT: u64 = 512 * 1024 * 1024;
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Record {
    river_id: String,
    stamp: (String, i64, u64),
    path: PathBuf,
    keys: Option<Vec<String>>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    schema_version: u32,
    root: PathBuf,
    staging_root: PathBuf,
    input_limit_bytes: u64,
    output_limit_bytes: u64,
    records: Vec<Record>,
}
fn identity(key: &str) -> Result<(u64, u64), String> {
    let (kind, digits) = key.split_once('/').ok_or("invalid object identity")?;
    let id = digits.parse::<u64>().map_err(|e| e.to_string())?;
    let kind = KINDS
        .iter()
        .position(|&s| s == kind)
        .ok_or("invalid object identity")?;
    if id == 0 || id > SAFE_ID || id.to_string() != digits {
        return Err("invalid object identity".into());
    }
    Ok((kind as u64, id))
}
fn ascii(text: &str) -> String {
    let mut output = String::new();
    for c in text.chars() {
        if (c as u32) < 127 {
            output.push(c);
        } else {
            let mut units = [0; 2];
            for unit in c.encode_utf16(&mut units) {
                output.push_str(&format!("\\u{unit:04x}"));
            }
        }
    }
    output
}
// Keep one small buffer per output shard. Full blocks share one private
// file so the number of open descriptors stays independent of shard count.
const BLOCK: usize = 256;
const KINDS: [&str; 3] = ["node", "way", "relation"];
type Row = [u64; 2];

#[derive(Default)]
struct Shard {
    offsets: Vec<u64>,
    pending: Vec<Row>,
}

impl Shard {
    fn push(&mut self, file: &mut std::fs::File, row: Row) -> std::io::Result<()> {
        self.pending.push(row);
        if self.pending.len() == BLOCK {
            self.offsets.push(file.stream_position()?);
            file.write_all(bytemuck::cast_slice(&self.pending))?;
            self.pending.clear();
        }
        Ok(())
    }

    fn load<'a>(
        self,
        file: &mut std::fs::File,
        rivers: &'a [String],
    ) -> std::io::Result<BTreeMap<String, BTreeSet<&'a str>>> {
        let mut shard = BTreeMap::<String, BTreeSet<&str>>::new();
        let mut add = |[key, index]: Row| {
            let kind = KINDS[(key & 3) as usize];
            shard
                .entry(format!("{kind}/{}", key >> 2))
                .or_default()
                .insert(&rivers[index as usize]);
        };
        let mut rows = [[0u64; 2]; BLOCK];
        for offset in self.offsets {
            file.seek(SeekFrom::Start(offset))?;
            file.read_exact(bytemuck::cast_slice_mut(&mut rows))?;
            rows.into_iter().for_each(&mut add);
        }
        self.pending.into_iter().for_each(add);
        Ok(shard)
    }
}

fn build(
    root: &Path,
    stage: &Path,
    input_limit: u64,
    output_limit: u64,
    visit: impl FnOnce(&mut dyn FnMut(Record) -> Result<(), String>) -> Result<(), String>,
    include_cache: bool,
) -> Result<Value, String> {
    if !root.is_absolute()
        || !stage.is_absolute()
        || input_limit == 0
        || input_limit > LIMIT
        || output_limit == 0
        || output_limit > LIMIT
    {
        return Err("invalid object publication schema/path/limit".into());
    }
    let root = root.canonicalize().map_err(|e| e.to_string())?;
    let stage = stage.canonicalize().map_err(|e| e.to_string())?;
    if !stage.starts_with(&root)
        || stage
            .read_dir()
            .map_err(|e| e.to_string())?
            .next()
            .is_some()
    {
        return Err("object publication staging must be private and empty below root".into());
    }
    let owned = tempfile::tempdir_in(&stage).map_err(|e| e.to_string())?;
    let mut spool = tempfile::tempfile_in(&stage).map_err(|e| e.to_string())?;
    let mut shards: Vec<Shard> = (0..256).map(|_| Shard::default()).collect();
    let mut rivers = Vec::new();
    let mut cache: Vec<(String, String)> = Vec::new();
    let mut cache_positions: HashMap<String, (usize, usize)> = HashMap::new();
    let mut history: BTreeMap<usize, Value> = BTreeMap::new();
    let mut scans = 0;
    visit(&mut |record| {
        let record_position = rivers.len();
        if record.river_id.is_empty() {
            return Err("empty object publication river identity".into());
        }
        let file = File {
            path: record.path,
            bytes: record.stamp.2,
            mtime_ns: record.stamp.1,
        };
        let keys: Vec<String> = if let Some(keys) = record.keys {
            open_file(&root, &file, input_limit)?;
            if keys.windows(2).any(|pair| pair[0] >= pair[1]) {
                return Err("invalid cached identity order".into());
            }
            keys
        } else {
            scans += 1;
            file_keys(&root, &file, input_limit)?.into_iter().collect()
        };
        let mut add_keys = |keys: Vec<String>| -> Result<(), String> {
            for key in keys {
                let (kind, id) = identity(&key)?;
                // Browser-safe IDs have at most 53 bits, leaving two bits for the type.
                shards[id as usize % 256]
                    .push(&mut spool, [(id << 2) | kind, record_position as u64])
                    .map_err(|e| e.to_string())?;
            }
            Ok(())
        };
        rivers.push(record.river_id);
        let river_id = &rivers[record_position];
        if !include_cache {
            return add_keys(keys);
        }
        let content = crate::artifact_json::named_raw([
            (
                "stamp",
                serde_json::to_string(&record.stamp).map_err(|e| e.to_string())?,
            ),
            (
                "keys",
                serde_json::to_string(&keys).map_err(|e| e.to_string())?,
            ),
        ]);
        add_keys(keys)?;
        if let Some(&(position, previous_record)) = cache_positions.get(river_id) {
            let old: Value = serde_json::from_str(&cache[position].1).map_err(|e| e.to_string())?;
            history.insert(
                previous_record,
                json!({"position":previous_record,"keys":old["keys"]}),
            );
            cache[position].1 = content;
            cache_positions.insert(river_id.clone(), (position, record_position));
        } else {
            cache_positions.insert(river_id.clone(), (cache.len(), record_position));
            cache.push((river_id.clone(), content));
        }
        Ok(())
    })?;
    let mut files = Vec::new();
    let mut total = 0_u64;
    let mut write = |name: String, text: String| -> Result<(), String> {
        let content = ascii(&text);
        total = total
            .checked_add(content.len() as u64)
            .ok_or("object publication output overflow")?;
        if total > output_limit {
            return Err("object publication output byte limit".into());
        }
        std::fs::write(owned.path().join(&name), &content).map_err(|e| e.to_string())?;
        files.push(json!({"path":name,"bytes":content.len(),"sha256":format!("{:x}",Sha256::digest(content.as_bytes()))}));
        Ok(())
    };
    for (number, bucket) in shards.into_iter().enumerate() {
        let shard = bucket
            .load(&mut spool, &rivers)
            .map_err(|e| e.to_string())?;
        write(
            format!("{number:03}.json"),
            format!(
                "{}\n",
                serde_json::to_string(&shard).map_err(|e| e.to_string())?
            ),
        )?;
    }
    if include_cache {
        write(
            "history.json".into(),
            serde_json::to_string(&history.values().collect::<Vec<_>>())
                .map_err(|e| e.to_string())?,
        )?;
        write(
            "cache.json".into(),
            crate::artifact_json::named_raw(
                cache
                    .iter()
                    .map(|(key, content)| (key.as_str(), content.clone())),
            ),
        )?;
    }
    std::fs::rename(owned.path(), stage.join("result")).map_err(|e| e.to_string())?;
    Ok(json!({"schema_version":114,"files":files,"records":rivers.len(),"scanned":scans}))
}
pub(crate) fn publish(
    root: &Path,
    stage: &Path,
    limit: u64,
    visit: impl FnOnce(&mut dyn FnMut(&str, File) -> Result<(), String>) -> Result<(), String>,
) -> Result<Value, String> {
    build(
        root,
        stage,
        limit.min(LIMIT),
        LIMIT,
        |emit| {
            visit(&mut |id, file| {
                emit(Record {
                    river_id: id.to_owned(),
                    stamp: (String::new(), file.mtime_ns, file.bytes),
                    path: file.path,
                    keys: None,
                })
            })
        },
        false,
    )
}
pub fn run() -> Result<Value, String> {
    let r: Request = crate::worker_protocol::read_request().map_err(|e| e.to_string())?;
    if r.schema_version != 114 {
        return Err("invalid object publication schema/path/limit".into());
    }
    build(
        &r.root,
        &r.staging_root,
        r.input_limit_bytes,
        r.output_limit_bytes,
        |emit| r.records.into_iter().try_for_each(emit),
        true,
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn native_website_only_stages_public_shards() {
        let root = tempfile::tempdir().unwrap();
        let stage = tempfile::tempdir_in(root.path()).unwrap();
        let result = publish(root.path(), stage.path(), LIMIT, |_| Ok(())).unwrap();
        assert_eq!(result["files"].as_array().unwrap().len(), 256);
        let output = stage.path().join("result");
        assert!(output.join("255.json").is_file());
        assert!(!output.join("history.json").exists());
        assert!(!output.join("cache.json").exists());
    }

    #[test]
    fn interleaved_blocks_keep_tail_and_deduplicate_rivers() {
        let mut file = tempfile::tempfile().unwrap();
        let mut first = Shard::default();
        let mut other = Shard::default();
        for i in 0..BLOCK * 2 {
            first
                .push(&mut file, [(SAFE_ID << 2) | 2, (i % 2) as u64])
                .unwrap();
            other.push(&mut file, [4, 0]).unwrap();
        }
        first
            .push(&mut file, [((SAFE_ID - 256) << 2) | 1, 0])
            .unwrap();
        let rivers = ["W2".to_string(), "Q1".to_string()];
        let shard = first.load(&mut file, &rivers).unwrap();
        assert_eq!(shard.len(), 2);
        assert_eq!(
            shard[&format!("relation/{SAFE_ID}")],
            BTreeSet::from(["Q1", "W2"])
        );
        assert_eq!(
            shard[&format!("way/{}", SAFE_ID - 256)],
            BTreeSet::from(["W2"])
        );
        assert_eq!(
            other.load(&mut file, &rivers).unwrap()["node/1"],
            BTreeSet::from(["W2"])
        );
    }

    #[test]
    fn ascii_matches_python_control_bmp_and_surrogate_spelling() {
        assert_eq!(ascii("\"Ä🦖\u{7f}\""), "\"\\u00c4\\ud83e\\udd96\\u007f\"");
    }
    #[test]
    fn identity_requires_canonical_browser_safe_values() {
        for key in [
            "node/0",
            "node/01",
            "way/-1",
            "foo/2",
            "relation/9007199254740992",
        ] {
            assert!(identity(key).is_err());
        }
        assert_eq!(identity("node/9007199254740991").unwrap(), (0, SAFE_ID));
    }
}
