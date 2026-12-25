//! Full normalized dataset proof; this file transport is not a production handoff.
use super::*;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct DatasetRequest {
    schema_version: u32,
    paths: Vec<String>,
    osmium_command: String,
    filters: Vec<String>,
}
#[derive(Serialize)]
struct DatasetNode<'a> {
    id: i64,
    lon: f64,
    lat: f64,
    tags: &'a raw::Tags,
}
#[derive(Serialize)]
struct DatasetWay<'a> {
    id: i64,
    nodes: &'a [i64],
    tags: &'a raw::Tags,
}

pub(super) fn export(input: DatasetRequest, path: &Path) -> Result<Value, String> {
    if input.schema_version != 5 {
        return Err("dataset import requires schema_version 5".into());
    }
    let data = pbf::read(input.paths, &input.osmium_command, &input.filters, true)?;
    let order = data
        .order
        .as_ref()
        .ok_or("missing dataset insertion order")?;
    let counts = data.counts();
    let file = OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(path)
        .map_err(|e| e.to_string())?;
    let mut writer = BufWriter::new(file);
    writer
        .write_all(b"{\"schema_version\":1,\"nodes\":[")
        .map_err(|e| e.to_string())?;
    let empty = raw::Tags::new();
    for (index, id) in order.nodes.iter().enumerate() {
        if index != 0 {
            writer.write_all(b",").map_err(|e| e.to_string())?;
        }
        let node = &data.nodes.at(id);
        let record = DatasetNode {
            id: *id,
            lon: node.lon,
            lat: node.lat,
            tags: data.node_tags.get(id).unwrap_or(&empty),
        };
        serde_json::to_writer(&mut writer, &record).map_err(|e| e.to_string())?;
    }
    writer
        .write_all(b"],\"ways\":[")
        .map_err(|e| e.to_string())?;
    for (index, id) in order.ways.iter().enumerate() {
        if index != 0 {
            writer.write_all(b",").map_err(|e| e.to_string())?;
        }
        let way = &data.ways[id];
        let record = DatasetWay {
            id: *id,
            nodes: &way.nodes,
            tags: &way.tags,
        };
        serde_json::to_writer(&mut writer, &record).map_err(|e| e.to_string())?;
    }
    writer
        .write_all(b"],\"relations\":[")
        .map_err(|e| e.to_string())?;
    for (index, id) in order.relations.iter().enumerate() {
        if index != 0 {
            writer.write_all(b",").map_err(|e| e.to_string())?;
        }
        serde_json::to_writer(&mut writer, &data.relations[id]).map_err(|e| e.to_string())?;
    }
    writer.write_all(b"]}\n").map_err(|e| e.to_string())?;
    writer.flush().map_err(|e| e.to_string())?;
    let bytes = std::fs::metadata(path).map_err(|e| e.to_string())?.len();
    Ok(json!({"schema_version":1,"dataset_counts":counts,"bytes":bytes}))
}
