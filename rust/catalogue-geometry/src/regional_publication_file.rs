//! Stream the conservative publication view without exposing selection IDs to Python.
use crate::{pbf, regional_records};
use serde::Deserialize;
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::io::{BufWriter, Write};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    schema_version: u32,
    river_way_ids: Vec<i64>,
    river_bounds: Vec<[f64; 4]>,
    files: Value,
    input_limit_bytes: u64,
    output_path: std::path::PathBuf,
    record_limit_bytes: u64,
    #[serde(default)]
    preserve_tag_order: bool,
}

pub(super) fn write(data: &pbf::Imported, value: Value) -> Result<Value, String> {
    let mut r: Request = serde_json::from_value(value).map_err(|e| e.to_string())?;
    if !matches!(r.schema_version, 108 | 110)
        || r.record_limit_bytes == 0
        || r.record_limit_bytes == u64::MAX
    {
        return Err("invalid publication file export request".into());
    }
    let provenance_only = r.schema_version == 110;
    let selection = if provenance_only {
        if r.files != json!([]) {
            return Err("provenance export does not accept model files".into());
        }
        let mut selected = regional_records::publication_selection(
            data,
            std::mem::take(&mut r.river_way_ids),
            std::mem::take(&mut r.river_bounds),
            Vec::new(),
        )?;
        selected.node_ids.clear();
        selected
            .way_ids
            .retain(|id| regional_records::standing(&data.ways[id].tags));
        selected
    } else {
        regional_records::publication_selection_files(
            data,
            std::mem::take(&mut r.river_way_ids),
            std::mem::take(&mut r.river_bounds),
            std::mem::take(&mut r.files),
            r.input_limit_bytes,
        )?
    };
    write_selection(data, r, selection)
}

pub(super) fn write_selected(
    data: &pbf::Imported,
    selection: regional_records::PublicationSelection,
    output_path: std::path::PathBuf,
    record_limit_bytes: u64,
) -> Result<Value, String> {
    if record_limit_bytes == 0 || record_limit_bytes == u64::MAX {
        return Err("invalid publication record byte limit".into());
    }
    write_selection(
        data,
        Request {
            schema_version: 108,
            river_way_ids: Vec::new(),
            river_bounds: Vec::new(),
            files: json!([]),
            input_limit_bytes: 0,
            output_path,
            record_limit_bytes,
            preserve_tag_order: true,
        },
        selection,
    )
}

fn write_selection(
    data: &pbf::Imported,
    r: Request,
    selection: regional_records::PublicationSelection,
) -> Result<Value, String> {
    let provenance_only = r.schema_version == 110;
    if r.preserve_tag_order && data.tag_orders.is_none() {
        return Err("PBF tag-key order unavailable for this dataset".into());
    }
    // Never truncate a caller's file, including model inputs and symlinks.
    let file = std::fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(&r.output_path)
        .map_err(|e| e.to_string())?;
    let result = (|| -> Result<Value, String> {
        let mut writer = BufWriter::new(file);
        let mut digest = Sha256::new();
        let mut bytes = 0u64;
        let mut chunks = 0u64;
        let counts = json!({"node_ids":selection.node_ids.len(),"way_ids":selection.way_ids.len(),"relation_ids":selection.relation_ids.len()});
        for (field, ids) in [
            ("node_ids", selection.node_ids),
            ("way_ids", selection.way_ids),
            ("relation_ids", selection.relation_ids),
        ] {
            for (batch, part) in ids.chunks(4096).enumerate() {
                let nodes = if field == "node_ids" {
                    part.to_vec()
                } else {
                    Vec::new()
                };
                let ways = if field == "way_ids" {
                    part.to_vec()
                } else {
                    Vec::new()
                };
                let relations = if field == "relation_ids" {
                    part.to_vec()
                } else {
                    Vec::new()
                };
                let records = if provenance_only {
                    regional_records::provenance_records(
                        data,
                        ways,
                        relations,
                        r.preserve_tag_order,
                    )?
                } else {
                    regional_records::records(data, nodes, ways, relations, r.preserve_tag_order)?
                };
                let mut encoded = serde_json::to_vec(&json!({"schema_version":r.schema_version,"field":field,"offset":batch*4096,"records":records})).map_err(|e|e.to_string())?;
                encoded.push(b'\n');
                if encoded.len() as u64 > r.record_limit_bytes {
                    return Err("publication record byte limit exceeded".into());
                }
                writer.write_all(&encoded).map_err(|e| e.to_string())?;
                digest.update(&encoded);
                bytes += encoded.len() as u64;
                chunks += 1;
            }
        }
        writer.flush().map_err(|e| e.to_string())?;
        Ok(
            json!({"schema_version":r.schema_version,"output_path":r.output_path,"bytes":bytes,"sha256":format!("{:x}",digest.finalize()),"counts":counts,"chunks":chunks}),
        )
    })();
    if result.is_err() {
        let _ = std::fs::remove_file(&r.output_path);
    }
    result
}
