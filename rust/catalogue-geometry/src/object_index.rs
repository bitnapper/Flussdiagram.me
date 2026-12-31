//! Read finished models once, retaining only browser-safe OSM identity keys.
use serde::Deserialize;
use serde_json::{json, value::RawValue, Value};
use std::collections::{BTreeMap, BTreeSet};
use std::io::Read;
use std::path::PathBuf;

pub(super) const SAFE_ID: u64 = 9_007_199_254_740_991;
const INPUT_LIMIT: u64 = 512 * 1024 * 1024;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct File {
    pub(super) path: PathBuf,
    pub(super) bytes: u64,
    pub(super) mtime_ns: i64,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    schema_version: u32,
    root: PathBuf,
    input_limit_bytes: u64,
    files: Vec<File>,
}

fn add(keys: &mut BTreeSet<String>, kind: &str, value: Option<&&RawValue>) {
    if let Some(text) = value.map(|v| v.get()) {
        if !text.is_empty() && text.bytes().all(|b| b.is_ascii_digit()) {
            if let Ok(id) = text.parse::<u64>() {
                if id > 0 && id <= SAFE_ID {
                    keys.insert(format!("{kind}/{id}"));
                }
            }
        }
    }
}
fn identities(raw: &RawValue, keys: &mut BTreeSet<String>) -> Result<(), String> {
    let text = raw.get();
    match text.as_bytes()[0] {
        b'[' => {
            let values: Vec<&RawValue> = serde_json::from_str(text).map_err(|e| e.to_string())?;
            for value in values {
                identities(value, keys)?;
            }
        }
        b'{' => {
            // Last duplicate member wins, as in Python json.loads. Raw numbers
            // preserve integer-vs-float types without overflowing large extensions.
            let values: BTreeMap<String, &RawValue> =
                serde_json::from_str(text).map_err(|e| e.to_string())?;
            if let Some(kind) = values
                .get("object_type")
                .and_then(|v| serde_json::from_str::<String>(v.get()).ok())
            {
                if matches!(kind.as_str(), "node" | "way" | "relation") {
                    add(keys, &kind, values.get("osm_id"));
                }
            }
            for kind in ["node", "way", "relation"] {
                add(keys, kind, values.get(&format!("{kind}_id")));
                if let Some(ids) = values.get(&format!("{kind}_ids")) {
                    let text = ids.get();
                    match text.as_bytes()[0] {
                        b'[' => {
                            let ids: Vec<&RawValue> =
                                serde_json::from_str(text).map_err(|e| e.to_string())?;
                            for id in ids {
                                add(keys, kind, Some(&id));
                            }
                        }
                        b'{' | b'"' => {}
                        _ if text == "null"
                            || text == "false"
                            || text.parse::<f64>() == Ok(0.0) => {}
                        _ => return Err(format!("non-iterable {kind}_ids")),
                    }
                }
            }
            // The bundled geometry has no additional model identities. Avoid
            // walking every coordinate when building the website object index.
            for (field, child) in &values {
                if field == "geojson" {
                    continue;
                }
                identities(child, keys)?;
            }
        }
        b'"' => {
            serde_json::from_str::<String>(text).map_err(|e| e.to_string())?;
        }
        _ if text.contains(['.', 'e', 'E'])
            && !matches!(text, "true" | "false")
            && !text.parse::<f64>().map_err(|e| e.to_string())?.is_finite() =>
        {
            return Err("nonfinite object-index number".into());
        }
        _ => {}
    }
    Ok(())
}
fn stamp(metadata: &std::fs::Metadata) -> Result<i64, String> {
    let time = metadata.modified().map_err(|e| e.to_string())?;
    let nanos = match time.duration_since(std::time::UNIX_EPOCH) {
        Ok(d) => i128::try_from(d.as_nanos()).map_err(|e| e.to_string())?,
        Err(e) => -i128::try_from(e.duration().as_nanos()).map_err(|e| e.to_string())?,
    };
    i64::try_from(nanos).map_err(|e| e.to_string())
}
pub(super) fn open_file(
    root: &std::path::Path,
    input: &File,
    limit: u64,
) -> Result<std::fs::File, String> {
    if !input.path.is_absolute() || input.bytes > limit {
        return Err("invalid object-index input path/limit".into());
    }
    let path = input.path.canonicalize().map_err(|e| e.to_string())?;
    if !path.starts_with(root) {
        return Err("object-index input outside root".into());
    }
    let file = std::fs::File::open(path).map_err(|e| e.to_string())?;
    let metadata = file.metadata().map_err(|e| e.to_string())?;
    if !metadata.is_file() || metadata.len() != input.bytes || stamp(&metadata)? != input.mtime_ns {
        return Err("object-index input stamp mismatch".into());
    }
    Ok(file)
}
pub(super) fn file_keys(
    root: &std::path::Path,
    input: &File,
    limit: u64,
) -> Result<BTreeSet<String>, String> {
    let file = open_file(root, input, limit)?;
    let mut bytes = Vec::new();
    (&file)
        .take(limit + 1)
        .read_to_end(&mut bytes)
        .map_err(|e| e.to_string())?;
    let after = file.metadata().map_err(|e| e.to_string())?;
    if bytes.len() as u64 != input.bytes
        || after.len() != input.bytes
        || stamp(&after)? != input.mtime_ns
    {
        return Err("object-index input changed while reading".into());
    }
    if input.path.extension().is_some_and(|ext| ext == "gz") {
        bytes = crate::compressed::decode(bytes.as_slice(), limit)?;
    }
    let data: &RawValue = serde_json::from_slice(&bytes).map_err(|e| e.to_string())?;
    let mut keys = BTreeSet::new();
    identities(data, &mut keys)?;
    Ok(keys)
}
fn build(request: Request) -> Result<Value, String> {
    if request.schema_version != 113
        || request.files.len() > 32
        || request.input_limit_bytes == 0
        || request.input_limit_bytes > INPUT_LIMIT
        || !request.root.is_absolute()
    {
        return Err("invalid object-index schema/batch/limit/root".into());
    }
    let root = request.root.canonicalize().map_err(|e| e.to_string())?;
    let mut records = Vec::new();
    for input in request.files {
        records.push(json!({"keys": file_keys(&root, &input, request.input_limit_bytes)?}));
    }
    Ok(json!({"schema_version":113,"records":records}))
}
pub fn run() -> Result<Value, String> {
    build(crate::worker_protocol::read_request().map_err(|e| e.to_string())?)
}

#[cfg(test)]
mod tests {
    use super::*;
    fn identities(value: &Value, keys: &mut BTreeSet<String>) -> Result<(), String> {
        let encoded = serde_json::to_string(value).unwrap();
        super::identities(serde_json::from_str(&encoded).unwrap(), keys)
    }
    #[test]
    fn raw_huge_integers_and_duplicate_fields_match_python() {
        let text = format!(
            r#"{{"node_id":3,"node_id":2,"way_id":{},"relation_ids":[1e0,4]}}"#,
            "9".repeat(400)
        );
        let mut keys = BTreeSet::new();
        super::identities(serde_json::from_str(&text).unwrap(), &mut keys).unwrap();
        assert_eq!(
            keys.into_iter().collect::<Vec<_>>(),
            ["node/2", "relation/4"]
        );
    }
    #[test]
    fn typed_safe_ids_only_with_recursive_deduplication() {
        let mut keys = BTreeSet::new();
        identities(
            &json!({"node_ids":[true,0,-1,1.0,2,9007199254740991_u64,9007199254740992_u64],
            "nested":[{"object_type":"way","osm_id":7},{"relation_id":8,"node_id":2}]}),
            &mut keys,
        )
        .unwrap();
        assert_eq!(
            keys.into_iter().collect::<Vec<_>>(),
            ["node/2", "node/9007199254740991", "relation/8", "way/7"]
        );
    }
    #[test]
    fn invalid_plural_scalars_fail_but_false_empty_values_match_python() {
        for value in [json!(true), json!(3), json!(1.2)] {
            assert!(identities(&json!({"way_ids":value}), &mut BTreeSet::new()).is_err());
        }
        for value in [
            json!(false),
            json!(null),
            json!(0),
            json!(-0.0),
            json!("text"),
            json!({"x":1}),
        ] {
            identities(&json!({"way_ids":value}), &mut BTreeSet::new()).unwrap();
        }
    }
}
