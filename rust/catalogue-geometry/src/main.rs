//! One versioned catalogue-geometry request per process; diagnostics on stderr.
mod area_json;
mod areas;
mod artifact_json;
mod artifact_reuse;
mod batch_publication_metadata;
mod batch_publication_records;
mod branch_geometry;
mod branch_topology;
mod canal_orientation;
mod catalogue_tiles;
mod compressed;
mod connected_waterbodies;
mod crossings;
mod dam_boundaries;
mod dataset;
mod dataset_fingerprint;
mod dataset_input;
mod dataset_transfer;
mod direct_branches;
mod endpoint_connections;
mod geos;
mod graph;
mod id_order;
mod main_path;
mod manifest;
mod metro_render_plan;
mod model_branches;
mod model_canals;
mod model_complete;
mod model_connections;
mod model_features;
mod model_finalize;
mod model_geometry_input;
mod model_qa;
mod model_side_features;
mod model_side_networks;
mod model_start;
mod model_transfers;
mod model_underground;
mod network_projection;
mod node_store;
mod object_index;
mod object_publication;
mod osm_metadata;
mod passage_nodes;
mod passage_polygons;
mod path_events;
mod pbf;
mod pbf_tag_order;
mod proj_geod;
mod publication_view;
mod radial_svg;
mod raw;
mod regional_publication_file;
mod regional_records;
mod regional_source;
mod regional_subset;
mod retained_model_json;
mod river_document;
mod river_geojson;
mod river_render_plan;
mod river_svg;
mod runtime_profile;
mod seo_html;
mod shared_data;
mod side_feature_assembly;
mod side_groups;
mod side_metadata;
mod side_paths;
mod side_routes;
mod sitemap;
mod source_classification;
mod stem;
mod structural_qa;
mod structure_events;
mod svg_reuse;
mod terminal_context;
mod terminal_waterbodies;
mod transfer_donor;
mod transfers;
mod underground_flags;
mod underground_runs;
mod waterbody_publication;
mod way_map;
mod way_metadata;
mod way_nodes;
mod worker_protocol;
use serde::{Deserialize, Serialize};
use serde_json::{json, Map, Value};
use std::collections::{BTreeSet, HashMap, HashSet};
use std::fs::OpenOptions;
use std::io::{self, BufWriter, Write};
use std::path::Path;
use std::time::Instant;

#[derive(Clone, Copy, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
#[repr(C)]
struct Node {
    id: i64,
    lon: f64,
    lat: f64,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Way {
    id: i64,
    nodes: Vec<i64>,
}
#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Group {
    id: String,
    way_ids: Vec<i64>,
    #[serde(default)]
    properties: Option<Map<String, Value>>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    schema_version: u32,
    nodes: Vec<Node>,
    ways: Vec<Way>,
    groups: Vec<Group>,
    #[serde(default)]
    generator: Option<Value>,
    #[serde(default)]
    region_bbox: Option<Value>,
    #[serde(default)]
    measure_phases: bool,
}
#[derive(Serialize, Debug, PartialEq)]
struct Geometry {
    id: String,
    segments: Vec<Vec<[f64; 2]>>,
    missing_way_ids: Vec<i64>,
    missing_node_ids: Vec<i64>,
    bbox: Option<[f64; 4]>,
}
#[derive(Serialize)]
struct Response {
    schema_version: u32,
    groups: Vec<Geometry>,
}

fn build(request: Request) -> Result<Response, String> {
    if request.schema_version != 1 {
        return Err("unsupported schema_version".into());
    }
    let mut nodes = HashMap::new();
    for n in request.nodes {
        if !n.lon.is_finite() || !n.lat.is_finite() {
            return Err("non-finite coordinate".into());
        }
        if nodes.insert(n.id, [n.lon, n.lat]).is_some() {
            return Err("duplicate node ID".into());
        }
    }
    let mut ways = HashMap::new();
    for w in request.ways {
        if ways.insert(w.id, w.nodes).is_some() {
            return Err("duplicate way ID".into());
        }
    }
    let mut seen = HashSet::new();
    let mut groups = Vec::new();
    for group in request.groups {
        if !seen.insert(group.id.clone()) {
            return Err("duplicate group ID".into());
        }
        if group.way_ids.windows(2).any(|pair| pair[0] >= pair[1]) {
            return Err("way IDs must be sorted and unique".into());
        }
        groups.push(group_geometry(
            group,
            |id| nodes.get(id).copied(),
            |id| ways.get(id).map(Vec::as_slice),
        )?);
    }
    Ok(Response {
        schema_version: 1,
        groups,
    })
}

fn group_geometry<'a>(
    group: Group,
    node_point: impl Fn(&i64) -> Option<[f64; 2]>,
    way_nodes: impl Fn(&i64) -> Option<&'a [i64]>,
) -> Result<Geometry, String> {
    let mut segments = Vec::new();
    let mut missing_way_ids = Vec::new();
    let mut missing_node_ids = BTreeSet::new();
    for way_id in group.way_ids {
        let Some(node_ids) = way_nodes(&way_id) else {
            missing_way_ids.push(way_id);
            continue;
        };
        let mut current = Vec::new();
        for node_id in node_ids {
            if let Some(point) = node_point(node_id) {
                if !point.iter().all(|v| v.is_finite()) {
                    return Err("non-finite coordinate".into());
                }
                current.push(point);
            } else {
                missing_node_ids.insert(*node_id);
                if current.len() >= 2 {
                    segments.push(std::mem::take(&mut current));
                }
                current.clear();
            }
        }
        if current.len() >= 2 {
            segments.push(current);
        }
    }
    let mut bbox: Option<[f64; 4]> = None;
    for p in segments.iter().flatten() {
        match &mut bbox {
            None => bbox = Some([p[0], p[1], p[0], p[1]]),
            Some(b) => {
                // Strict comparisons preserve the first occurrence on ties,
                // including signed zero, as Python min/max do.
                if p[0] < b[0] {
                    b[0] = p[0];
                }
                if p[1] < b[1] {
                    b[1] = p[1];
                }
                if p[0] > b[2] {
                    b[2] = p[0];
                }
                if p[1] > b[3] {
                    b[3] = p[1];
                }
            }
        }
    }
    Ok(Geometry {
        id: group.id,
        segments,
        missing_way_ids,
        missing_node_ids: missing_node_ids.into_iter().collect(),
        bbox,
    })
}

fn point_in_bbox(p: [f64; 2], b: [f64; 4]) -> bool {
    b[0] <= p[0] && p[0] <= b[2] && b[1] <= p[1] && p[1] <= b[3]
}

fn segment_intersects(a: [f64; 2], z: [f64; 2], b: [f64; 4]) -> bool {
    if point_in_bbox(a, b) || point_in_bbox(z, b) {
        return true;
    }
    let dx = z[0] - a[0];
    let dy = z[1] - a[1];
    let (mut lower, mut upper): (f64, f64) = (0.0, 1.0);
    for (denominator, numerator) in [
        (-dx, a[0] - b[0]),
        (dx, b[2] - a[0]),
        (-dy, a[1] - b[1]),
        (dy, b[3] - a[1]),
    ] {
        if denominator == 0.0 {
            if numerator < 0.0 {
                return false;
            }
            continue;
        }
        let ratio = numerator / denominator;
        if denominator < 0.0 {
            lower = lower.max(ratio);
        } else {
            upper = upper.min(ratio);
        }
        if lower > upper {
            return false;
        }
    }
    true
}

fn export(mut request: Request, path: &Path, receive_seconds: f64) -> Result<Value, String> {
    let started = Instant::now();
    let measure_phases = request.measure_phases;
    if request.schema_version != 2 {
        return Err("file export requires schema_version 2".into());
    }
    let generator = request.generator.clone().ok_or("missing generator")?;
    let region_json = request.region_bbox.clone();
    let region: Option<[f64; 4]> = region_json
        .clone()
        .map(serde_json::from_value)
        .transpose()
        .map_err(|e| format!("invalid region_bbox: {e}"))?;
    if let Some(b) = region {
        if !b.iter().all(|v| v.is_finite()) || b[0] >= b[2] || b[1] >= b[3] {
            return Err("invalid region_bbox".into());
        }
    }
    let properties: Vec<_> = request
        .groups
        .iter()
        .map(|g| {
            g.properties
                .clone()
                .ok_or_else(|| format!("missing properties: {}", g.id))
        })
        .collect::<Result<_, _>>()?;
    request.schema_version = 1;
    let response = build(request)?;
    let geometry_seconds = started.elapsed().as_secs_f64();
    let started = Instant::now();
    let file = OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(path)
        .map_err(|e| e.to_string())?;
    let mut writer = BufWriter::new(file);
    writer
        .write_all(b"{\"type\":\"FeatureCollection\",\"schema_version\":1,\"generator\":")
        .map_err(|e| e.to_string())?;
    serde_json::to_writer(&mut writer, &generator).map_err(|e| e.to_string())?;
    if let Some(region_json) = region_json {
        writer
            .write_all(b",\"region_bbox\":")
            .map_err(|e| e.to_string())?;
        serde_json::to_writer(&mut writer, &region_json).map_err(|e| e.to_string())?;
    }
    writer
        .write_all(b",\"features\":[")
        .map_err(|e| e.to_string())?;
    let mut count = 0;
    let mut overall: Option<[f64; 4]> = None;
    for (geometry, mut properties) in response.groups.into_iter().zip(properties) {
        if let Some(region) = region {
            let intersects = geometry.bbox.is_some_and(|b| {
                !(b[2] < region[0] || b[0] > region[2] || b[3] < region[1] || b[1] > region[3])
            }) && geometry
                .segments
                .iter()
                .any(|s| s.windows(2).any(|p| segment_intersects(p[0], p[1], region)));
            if !intersects {
                continue;
            }
        }
        let complete = properties
            .get("geometry_complete")
            .and_then(Value::as_bool)
            .ok_or("invalid geometry_complete")?
            && geometry.missing_way_ids.is_empty()
            && geometry.missing_node_ids.is_empty();
        properties.insert("geometry_complete".into(), Value::Bool(complete));
        let line = match geometry.segments.len() {
            0 => Value::Null,
            1 => json!({"type":"LineString", "coordinates":geometry.segments[0]}),
            _ => json!({"type":"MultiLineString", "coordinates":geometry.segments}),
        };
        let mut feature = json!({"type":"Feature", "id":format!("waterway-{}",geometry.id),
                                 "properties":properties, "geometry":line});
        if let Some(b) = geometry.bbox {
            feature["bbox"] = json!(b);
            if let Some(current) = &mut overall {
                if b[0] < current[0] {
                    current[0] = b[0];
                }
                if b[1] < current[1] {
                    current[1] = b[1];
                }
                if b[2] > current[2] {
                    current[2] = b[2];
                }
                if b[3] > current[3] {
                    current[3] = b[3];
                }
            } else {
                overall = Some(b);
            }
        }
        if count > 0 {
            writer.write_all(b",").map_err(|e| e.to_string())?;
        }
        serde_json::to_writer(&mut writer, &feature).map_err(|e| e.to_string())?;
        count += 1;
    }
    writer.write_all(b"]").map_err(|e| e.to_string())?;
    if let Some(b) = overall {
        writer.write_all(b",\"bbox\":").map_err(|e| e.to_string())?;
        serde_json::to_writer(&mut writer, &b).map_err(|e| e.to_string())?;
    }
    writer.write_all(b"}\n").map_err(|e| e.to_string())?;
    writer.flush().map_err(|e| e.to_string())?;
    let bytes = std::fs::metadata(path).map_err(|e| e.to_string())?.len();
    let file_seconds = started.elapsed().as_secs_f64();
    let mut result = json!({"schema_version":2, "features":count, "bytes":bytes});
    if measure_phases {
        result["phase_seconds"] = json!({"rust_receive_seconds":receive_seconds,
            "rust_geometry_seconds":geometry_seconds, "rust_file_seconds":file_seconds});
    }
    Ok(result)
}

fn main() {
    let result = (|| -> Result<(), String> {
        let args: Vec<_> = std::env::args_os().skip(1).collect();
        if args.first().is_some_and(|s| s == "--native-build") {
            if runtime_profile::run(&args[1..])?.print()? {
                std::process::exit(2);
            }
            return Ok(());
        }
        if args.len() == 2 && args[0] == "--native-build-stage" {
            return worker_protocol::native_build_stage(
                args[1].to_str().ok_or("invalid native build stage")?,
            );
        }
        if args.len() == 1 && args[0] == "--build-rivers" {
            if worker_protocol::build_rivers()?.print()? {
                std::process::exit(2);
            }
            return Ok(());
        }
        if (args.len() == 1 || args.len() == 2) && args[0] == "--serve" {
            let limit = if args.len() == 2 {
                args[1]
                    .to_str()
                    .ok_or("invalid cache limit")?
                    .parse::<usize>()
                    .map_err(|e| e.to_string())?
            } else {
                256 * 1024 * 1024
            };
            return worker_protocol::serve(limit);
        }
        if args.len() == 1 && args[0] == "--river-svg-document" {
            println!("{}", river_document::run()?);
            return Ok(());
        }
        if args.len() == 1 && args[0] == "--river-render-plan" {
            println!("{}", river_render_plan::run()?);
            return Ok(());
        }
        if args.len() == 1 && args[0] == "--radial-svg" {
            println!("{}", radial_svg::run()?);
            return Ok(());
        }
        if args.len() == 1 && args[0] == "--connected-waterbodies" {
            println!("{}", connected_waterbodies::run()?);
            return Ok(());
        }
        if args.len() == 1 && args[0] == "--waterbody-publication" {
            println!("{}", waterbody_publication::run()?);
            return Ok(());
        }
        if args.len() == 1 && args[0] == "--web-catalogue" {
            println!("{}", catalogue_tiles::run()?);
            return Ok(());
        }
        if args.len() == 1 && args[0] == "--object-index" {
            println!("{}", object_index::run()?);
            return Ok(());
        }
        if args.len() == 1 && args[0] == "--refresh-website" {
            println!("{}", worker_protocol::refresh_website()?);
            return Ok(());
        }
        if args.len() == 1 && args[0] == "--seo-html" {
            println!("{}", seo_html::run()?);
            return Ok(());
        }
        if args.len() == 1 && args[0] == "--sitemap" {
            println!("{}", sitemap::run()?);
            return Ok(());
        }
        if args.len() == 1 && args[0] == "--object-publication" {
            println!("{}", object_publication::run()?);
            return Ok(());
        }
        if args.len() == 1 && args[0] == "--ordered-json" {
            println!("{}", artifact_json::run_ordered()?);
            return Ok(());
        }
        if args.len() == 1 && args[0] == "--river-area-view" {
            println!("{}", area_json::run_view()?);
            return Ok(());
        }
        if args.len() == 1 && args[0] == "--river-area-update" {
            println!("{}", area_json::run_update()?);
            return Ok(());
        }
        if args.len() == 1 && args[0] == "--river-area-json" {
            println!("{}", area_json::run()?);
            return Ok(());
        }
        if args.len() == 1 && args[0] == "--raw-ordered-json" {
            println!("{}", artifact_json::run_raw_ordered()?);
            return Ok(());
        }
        if args.len() == 1 && args[0] == "--compact-ordered-json" {
            println!("{}", artifact_json::run_compact_ordered()?);
            return Ok(());
        }
        if args.len() == 1 && args[0] == "--artifact-json" {
            println!("{}", artifact_json::run()?);
            return Ok(());
        }
        if args.len() == 1 && args[0] == "--manifest" {
            println!("{}", manifest::run()?);
            return Ok(());
        }
        if args.len() == 1 && args[0] == "--river-geojson" {
            println!("{}", river_geojson::run()?);
            return Ok(());
        }
        if args.len() == 1 && args[0] == "--model-qa" {
            println!("{}", model_qa::run()?);
            return Ok(());
        }
        if args.len() == 1 && args[0] == "--structural-qa" {
            println!("{}", structural_qa::run()?);
            return Ok(());
        }
        if args.len() == 1 && args[0] == "--areas" {
            println!("{}", areas::run()?);
            return Ok(());
        }
        if args.len() == 1 && args[0] == "--osm-metadata" {
            println!("{}", osm_metadata::run()?);
            return Ok(());
        }
        if args.len() == 1 && args[0] == "--direct-branches" {
            println!("{}", direct_branches::run()?);
            return Ok(());
        }
        if args.len() == 1 && args[0] == "--side-feature-assembly" {
            println!("{}", side_feature_assembly::run()?);
            return Ok(());
        }
        if args.len() == 1 && args[0] == "--canal-orientation" {
            println!("{}", canal_orientation::run()?);
            return Ok(());
        }
        if args.len() == 1 && args[0] == "--branch-topology" {
            let result = branch_topology::run()?;
            println!(
                "{}",
                serde_json::to_string(&result).map_err(|e| e.to_string())?
            );
            return Ok(());
        }
        if args.len() == 1 && args[0] == "--model-finalize" {
            println!("{}", model_finalize::run()?);
            return Ok(());
        }
        if args.len() == 1 && args[0] == "--transfers" {
            let result = transfers::run()?;
            println!(
                "{}",
                serde_json::to_string(&result).map_err(|e| e.to_string())?
            );
            return Ok(());
        }
        if args.len() == 1 && args[0] == "--underground-flags" {
            let result = underground_flags::run()?;
            println!(
                "{}",
                serde_json::to_string(&result).map_err(|e| e.to_string())?
            );
            return Ok(());
        }
        if args.len() == 1 && args[0] == "--underground-runs" {
            let result = underground_runs::run()?;
            println!(
                "{}",
                serde_json::to_string(&result).map_err(|e| e.to_string())?
            );
            return Ok(());
        }
        if args.len() == 1 && args[0] == "--side-routes" {
            let result = side_routes::run()?;
            println!(
                "{}",
                serde_json::to_string(&result).map_err(|e| e.to_string())?
            );
            return Ok(());
        }
        if args.len() == 1 && args[0] == "--side-metadata" {
            let result = side_metadata::run()?;
            println!(
                "{}",
                serde_json::to_string(&result).map_err(|e| e.to_string())?
            );
            return Ok(());
        }
        if args.len() == 1 && args[0] == "--side-groups" {
            let result = side_groups::run()?;
            println!(
                "{}",
                serde_json::to_string(&result).map_err(|e| e.to_string())?
            );
            return Ok(());
        }
        if args.len() == 1 && args[0] == "--side-paths" {
            let result = side_paths::run()?;
            println!(
                "{}",
                serde_json::to_string(&result).map_err(|e| e.to_string())?
            );
            return Ok(());
        }
        if args.len() == 1 && args[0] == "--terminal-assignment" {
            let result = terminal_context::run()?;
            println!(
                "{}",
                serde_json::to_string(&result).map_err(|e| e.to_string())?
            );
            return Ok(());
        }
        if args.len() == 1 && args[0] == "--transfer-donor" {
            let result = transfer_donor::run()?;
            let mut output = BufWriter::new(io::stdout().lock());
            serde_json::to_writer(&mut output, &result).map_err(|e| e.to_string())?;
            output.write_all(b"\n").map_err(|e| e.to_string())?;
            return output.flush().map_err(|e| e.to_string());
        }
        if args.len() == 1 && args[0] == "--endpoint-connections" {
            let result = endpoint_connections::run()?;
            let mut output = BufWriter::new(io::stdout().lock());
            serde_json::to_writer(&mut output, &result).map_err(|e| e.to_string())?;
            output.write_all(b"\n").map_err(|e| e.to_string())?;
            return output.flush().map_err(|e| e.to_string());
        }
        if args.len() == 1 && (args[0] == "--source-formation" || args[0] == "--source-description")
        {
            let result = if args[0] == "--source-formation" {
                source_classification::run_formation()?
            } else {
                source_classification::run_description()?
            };
            let mut output = BufWriter::new(io::stdout().lock());
            serde_json::to_writer(&mut output, &result).map_err(|e| e.to_string())?;
            output.write_all(b"\n").map_err(|e| e.to_string())?;
            return output.flush().map_err(|e| e.to_string());
        }
        if args.len() == 1 && args[0] == "--terminal-waterbodies" {
            let result = terminal_waterbodies::run()?;
            let mut output = BufWriter::new(io::stdout().lock());
            serde_json::to_writer(&mut output, &result).map_err(|e| e.to_string())?;
            output.write_all(b"\n").map_err(|e| e.to_string())?;
            return output.flush().map_err(|e| e.to_string());
        }
        if args.len() == 1 && args[0] == "--polygon-passages" {
            let result = passage_polygons::run()?;
            let mut output = BufWriter::new(io::stdout().lock());
            serde_json::to_writer(&mut output, &result).map_err(|e| e.to_string())?;
            output.write_all(b"\n").map_err(|e| e.to_string())?;
            return output.flush().map_err(|e| e.to_string());
        }
        if args.len() == 1 && args[0] == "--passage-nodes" {
            let result = passage_nodes::run()?;
            let mut output = BufWriter::new(io::stdout().lock());
            serde_json::to_writer(&mut output, &result).map_err(|e| e.to_string())?;
            output.write_all(b"\n").map_err(|e| e.to_string())?;
            return output.flush().map_err(|e| e.to_string());
        }
        if args.len() == 1 && args[0] == "--dam-boundaries" {
            let result = dam_boundaries::run()?;
            let mut output = BufWriter::new(io::stdout().lock());
            serde_json::to_writer(&mut output, &result).map_err(|e| e.to_string())?;
            output.write_all(b"\n").map_err(|e| e.to_string())?;
            return output.flush().map_err(|e| e.to_string());
        }
        if args.len() == 1 && args[0] == "--structure-events" {
            let result = structure_events::run()?;
            let mut output = BufWriter::new(io::stdout().lock());
            serde_json::to_writer(&mut output, &result).map_err(|e| e.to_string())?;
            output.write_all(b"\n").map_err(|e| e.to_string())?;
            return output.flush().map_err(|e| e.to_string());
        }
        if args.len() == 1 && args[0] == "--crossings" {
            let result = crossings::run()?;
            let mut output = BufWriter::new(io::stdout().lock());
            serde_json::to_writer(&mut output, &result).map_err(|e| e.to_string())?;
            output.write_all(b"\n").map_err(|e| e.to_string())?;
            return output.flush().map_err(|e| e.to_string());
        }
        if args.len() == 1 && args[0] == "--network-projection" {
            let result = network_projection::run()?;
            let mut output = BufWriter::new(io::stdout().lock());
            serde_json::to_writer(&mut output, &result).map_err(|e| e.to_string())?;
            output.write_all(b"\n").map_err(|e| e.to_string())?;
            return output.flush().map_err(|e| e.to_string());
        }
        if args.len() == 1 && args[0] == "--path-events" {
            let result = path_events::run()?;
            let mut output = BufWriter::new(io::stdout().lock());
            serde_json::to_writer(&mut output, &result).map_err(|e| e.to_string())?;
            output.write_all(b"\n").map_err(|e| e.to_string())?;
            return output.flush().map_err(|e| e.to_string());
        }
        if args.len() == 1 && (args[0] == "--terminal-context" || args[0] == "--stem-positions") {
            let result = stem::run(args[0] == "--terminal-context")?;
            let mut output = BufWriter::new(io::stdout().lock());
            serde_json::to_writer(&mut output, &result).map_err(|e| e.to_string())?;
            output.write_all(b"\n").map_err(|e| e.to_string())?;
            return output.flush().map_err(|e| e.to_string());
        }
        if args.len() == 1 && args[0] == "--graph-main-path" {
            let result = main_path::run_graph()?;
            serde_json::to_writer(io::stdout().lock(), &result).map_err(|e| e.to_string())?;
            return Ok(());
        }
        if args.len() == 1 && (args[0] == "--main-components" || args[0] == "--main-path") {
            let result = main_path::run(args[0] == "--main-components")?;
            let mut output = BufWriter::new(io::stdout().lock());
            serde_json::to_writer(&mut output, &result).map_err(|e| e.to_string())?;
            output.write_all(b"\n").map_err(|e| e.to_string())?;
            return output.flush().map_err(|e| e.to_string());
        }
        if args.len() == 1 && (args[0] == "--graph" || args[0] == "--pbf-graph") {
            let result = graph::run(args[0] == "--pbf-graph")?;
            let mut output = BufWriter::new(io::stdout().lock());
            serde_json::to_writer(&mut output, &result).map_err(|e| e.to_string())?;
            output.write_all(b"\n").map_err(|e| e.to_string())?;
            return output.flush().map_err(|e| e.to_string());
        }
        if args.len() == 2 && args[0] == "--pbf-dataset-output" {
            let request = crate::worker_protocol::read_request()
                .map_err(|e| format!("invalid dataset request: {e}"))?;
            let result = dataset::export(request, Path::new(&args[1]))?;
            let mut output = BufWriter::new(io::stdout().lock());
            serde_json::to_writer(&mut output, &result).map_err(|e| e.to_string())?;
            output.write_all(b"\n").map_err(|e| e.to_string())?;
            return output.flush().map_err(|e| e.to_string());
        }

        let pbf_mode = args.len() == 2 && args[0] == "--pbf-output";
        let mut import_result = None;
        let raw_mode = args.len() == 2 && args[0] == "--raw-output";
        let started = Instant::now();
        let (request, receive_seconds, grouping_seconds) = if pbf_mode {
            let input = crate::worker_protocol::read_request()
                .map_err(|e| format!("invalid PBF request: {e}"))?;
            let receive = started.elapsed().as_secs_f64();
            let (raw, counts, seconds) = pbf::load(input)?;
            import_result = Some((counts, seconds));
            let started = Instant::now();
            let request = raw::prepare(raw)?;
            (request, receive, Some(started.elapsed().as_secs_f64()))
        } else if raw_mode {
            let raw = crate::worker_protocol::read_request()
                .map_err(|e| format!("invalid raw request: {e}"))?;
            let receive = started.elapsed().as_secs_f64();
            let started = Instant::now();
            let request = raw::prepare(raw)?;
            (request, receive, Some(started.elapsed().as_secs_f64()))
        } else {
            let request = crate::worker_protocol::read_request()
                .map_err(|e| format!("invalid request: {e}"))?;
            (request, started.elapsed().as_secs_f64(), None)
        };
        let mut output = BufWriter::new(io::stdout().lock());
        if args.is_empty() {
            serde_json::to_writer(&mut output, &build(request)?).map_err(|e| e.to_string())?;
        } else if args.len() == 2 && (args[0] == "--output" || raw_mode || pbf_mode) {
            let measured = request.measure_phases;
            let mut result = export(request, Path::new(&args[1]), receive_seconds)?;
            if measured {
                if let Some(seconds) = grouping_seconds {
                    result["phase_seconds"]["rust_grouping_seconds"] = json!(seconds);
                }
            }
            if let Some((counts, seconds)) = import_result {
                result["dataset_counts"] = counts;
                if measured {
                    result["phase_seconds"]["rust_pbf_import_seconds"] = json!(seconds);
                }
            }
            serde_json::to_writer(&mut output, &result).map_err(|e| e.to_string())?;
        } else {
            return Err(
                "usage: worker [--graph|--pbf-graph|--main-components|--main-path|--terminal-context|--stem-positions|--path-events|--network-projection] or [--output|--raw-output|--pbf-output|--pbf-dataset-output new-file]"
                    .into(),
            );
        }
        output.write_all(b"\n").map_err(|e| e.to_string())?;
        output.flush().map_err(|e| e.to_string())
    })();
    if let Err(error) = result {
        eprintln!("catalogue geometry: {error}");
        std::process::exit(1);
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn gaps_order_and_large_ids_are_preserved() {
        let request: Request = serde_json::from_str(
            r#"{"schema_version":1,"nodes":[
            {"id":9007199254740993,"lon":-0.0,"lat":2.0},
            {"id":2,"lon":1.0,"lat":3.0}],"ways":[
            {"id":10,"nodes":[9007199254740993,2,999,2,9007199254740993]},
            {"id":11,"nodes":[2,2]}],"groups":[{"id":"R1","way_ids":[10,11,12]}]}"#,
        )
        .unwrap();
        let output = build(request).unwrap();
        let g = &output.groups[0];
        assert_eq!(g.segments.len(), 3);
        assert_eq!(g.segments[0], vec![[-0.0, 2.0], [1.0, 3.0]]);
        assert_eq!(g.segments[1], vec![[1.0, 3.0], [-0.0, 2.0]]);
        assert_eq!(g.missing_way_ids, vec![12]);
        assert_eq!(g.missing_node_ids, vec![999]);
        assert_eq!(g.bbox.unwrap(), [-0.0, 2.0, 1.0, 3.0]);
        assert!(g.bbox.unwrap()[0].is_sign_negative());
    }
    #[test]
    fn rejects_wrong_version_duplicates_and_unsorted_ways() {
        for text in [
            r#"{"schema_version":2,"nodes":[],"ways":[],"groups":[]}"#,
            r#"{"schema_version":1,"nodes":[{"id":1,"lon":0,"lat":0},{"id":1,"lon":0,"lat":0}],"ways":[],"groups":[]}"#,
            r#"{"schema_version":1,"nodes":[],"ways":[],"groups":[{"id":"R1","way_ids":[2,1]}]}"#,
        ] {
            assert!(build(serde_json::from_str(text).unwrap()).is_err());
        }
    }
}
