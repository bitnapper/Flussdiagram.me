//! One owned object-index job, with private staged shards and ordered cache.
use crate::object_index::{file_keys, open_file, File, SAFE_ID};
use serde::Deserialize;
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::collections::{BTreeMap, BTreeSet, HashMap};
use std::path::PathBuf;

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
fn identity(key: &str) -> Result<u64, String> {
    let (kind, digits) = key.split_once('/').ok_or("invalid object identity")?;
    let id = digits.parse::<u64>().map_err(|e| e.to_string())?;
    if !matches!(kind, "node" | "way" | "relation")
        || id == 0
        || id > SAFE_ID
        || id.to_string() != digits
    {
        return Err("invalid object identity".into());
    }
    Ok(id)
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
fn build(r: Request) -> Result<Value, String> {
    if r.schema_version != 114
        || !r.root.is_absolute()
        || !r.staging_root.is_absolute()
        || r.input_limit_bytes == 0
        || r.input_limit_bytes > LIMIT
        || r.output_limit_bytes == 0
        || r.output_limit_bytes > LIMIT
    {
        return Err("invalid object publication schema/path/limit".into());
    }
    let root = r.root.canonicalize().map_err(|e| e.to_string())?;
    let stage = r.staging_root.canonicalize().map_err(|e| e.to_string())?;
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
    let mut shards: Vec<BTreeMap<String, BTreeSet<String>>> =
        (0..256).map(|_| BTreeMap::new()).collect();
    let mut cache: Vec<(String, String)> = Vec::new();
    let mut cache_positions: HashMap<String, (usize, usize)> = HashMap::new();
    let mut history: BTreeMap<usize, Value> = BTreeMap::new();
    let mut scans = 0;
    for (record_position, record) in r.records.iter().enumerate() {
        if record.river_id.is_empty() {
            return Err("empty object publication river identity".into());
        }
        let file = File {
            path: record.path.clone(),
            bytes: record.stamp.2,
            mtime_ns: record.stamp.1,
        };
        let keys: Vec<String> = if let Some(keys) = &record.keys {
            open_file(&root, &file, r.input_limit_bytes)?;
            if keys.windows(2).any(|pair| pair[0] >= pair[1]) {
                return Err("invalid cached identity order".into());
            }
            keys.clone()
        } else {
            scans += 1;
            file_keys(&root, &file, r.input_limit_bytes)?
                .into_iter()
                .collect()
        };
        for key in &keys {
            let bucket = identity(key)? as usize % 256;
            shards[bucket]
                .entry(key.clone())
                .or_default()
                .insert(record.river_id.clone());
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
        if let Some(&(position, previous_record)) = cache_positions.get(&record.river_id) {
            let old: Value = serde_json::from_str(&cache[position].1).map_err(|e| e.to_string())?;
            history.insert(
                previous_record,
                json!({"position":previous_record,"keys":old["keys"]}),
            );
            cache[position].1 = content;
            cache_positions.insert(record.river_id.clone(), (position, record_position));
        } else {
            cache_positions.insert(record.river_id.clone(), (cache.len(), record_position));
            cache.push((record.river_id.clone(), content));
        }
    }
    let mut files = Vec::new();
    let mut total = 0_u64;
    let mut write = |name: String, text: String| -> Result<(), String> {
        let content = ascii(&text);
        total = total
            .checked_add(content.len() as u64)
            .ok_or("object publication output overflow")?;
        if total > r.output_limit_bytes {
            return Err("object publication output byte limit".into());
        }
        std::fs::write(owned.path().join(&name), &content).map_err(|e| e.to_string())?;
        files.push(json!({"path":name,"bytes":content.len(),"sha256":format!("{:x}",Sha256::digest(content.as_bytes()))}));
        Ok(())
    };
    for (number, shard) in shards.iter().enumerate() {
        write(
            format!("{number:03}.json"),
            format!(
                "{}\n",
                serde_json::to_string(shard).map_err(|e| e.to_string())?
            ),
        )?;
    }
    write(
        "history.json".into(),
        serde_json::to_string(&history.values().collect::<Vec<_>>()).map_err(|e| e.to_string())?,
    )?;
    write(
        "cache.json".into(),
        crate::artifact_json::named_raw(
            cache
                .iter()
                .map(|(key, content)| (key.as_str(), content.clone())),
        ),
    )?;
    std::fs::rename(owned.path(), stage.join("result")).map_err(|e| e.to_string())?;
    Ok(json!({"schema_version":114,"files":files,"records":r.records.len(),"scanned":scans}))
}
pub(crate) fn publish(request: Value) -> Result<Value, String> {
    build(serde_json::from_value(request).map_err(|e| e.to_string())?)
}
pub fn run() -> Result<Value, String> {
    build(crate::worker_protocol::read_request().map_err(|e| e.to_string())?)
}

#[cfg(test)]
mod tests {
    use super::*;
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
        assert_eq!(identity("node/9007199254740991").unwrap(), SAFE_ID);
    }
}
