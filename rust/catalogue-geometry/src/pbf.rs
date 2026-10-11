//! Preserve osmium selection, import its PBF stream natively, merge in argument order.
use super::*;
use osmpbfreader::{OsmId, OsmObj, OsmPbfReader};
use std::fs::File;
use std::io::{Read, Seek, SeekFrom};
use std::process::{Command, Stdio};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct PbfRequest {
    schema_version: u32,
    paths: Vec<String>,
    osmium_command: String,
    filters: Vec<String>,
    generator: Value,
    region_bbox: Option<Value>,
    diagram_ids: Option<HashSet<String>>,
    casefold: HashMap<char, String>,
    whitespace: String,
    #[serde(default)]
    measure_phases: bool,
}
fn normalize(name: &str, folds: &HashMap<char, String>, spaces: &HashSet<char>) -> String {
    let mut result = String::new();
    for c in name.trim_matches(|c| spaces.contains(&c)).chars() {
        if let Some(value) = folds.get(&c) {
            result.push_str(value);
        } else {
            result.push(c);
        }
    }
    result
}
fn tags(tags: osmpbfreader::Tags) -> raw::Tags {
    tags.iter()
        .map(|(k, v)| (k.to_string(), v.to_string()))
        .collect()
}
pub(super) fn load(input: PbfRequest) -> Result<(raw::RawRequest, Value, f64), String> {
    if input.schema_version != 4 || input.paths.is_empty() || input.filters.is_empty() {
        return Err("PBF import requires schema_version 4, paths and filters".into());
    }
    let started = Instant::now();
    let (mut nodes, mut ways, mut relations) = (
        HashMap::new(),
        HashMap::<i64, raw::RawWay>::new(),
        HashMap::new(),
    );
    for path in input.paths {
        File::open(&path).map_err(|e| format!("PBF {path}: {e}"))?;
        let mut errors = tempfile::tempfile().map_err(|e| e.to_string())?;
        let mut child = Command::new(&input.osmium_command)
            .args([
                "tags-filter",
                "--no-progress",
                "-f",
                "pbf",
                "-o",
                "-",
                &path,
            ])
            .args(&input.filters)
            .stdin(Stdio::null())
            .stdout(Stdio::piped())
            .stderr(errors.try_clone().map_err(|e| e.to_string())?)
            .spawn()
            .map_err(|e| format!("osmium: {e}"))?;
        let mut seen_ways = HashSet::new();
        let result = (|| -> Result<(), String> {
            let source = child.stdout.take().ok_or("missing osmium stdout")?;
            let mut reader = OsmPbfReader::new(source);
            for object in reader.iter() {
                match object.map_err(|e| format!("PBF decode: {e}"))? {
                    OsmObj::Node(n) => {
                        nodes.insert(
                            n.id.0,
                            Node {
                                id: n.id.0,
                                // Division yields the same closest f64 as Python parsing osmium's decimal XML.
                                lon: f64::from(n.decimicro_lon) / 10_000_000.0,
                                lat: f64::from(n.decimicro_lat) / 10_000_000.0,
                            },
                        );
                    }
                    OsmObj::Way(w) => {
                        let id = w.id.0;
                        let mut record = raw::RawWay {
                            id,
                            nodes: w.nodes.into_iter().map(|n| n.0).collect(),
                            tags: tags(w.tags),
                            name_key: String::new(),
                        };
                        if !seen_ways.insert(id) {
                            if let Some(previous) = ways.remove(&id) {
                                if record.nodes.is_empty() {
                                    record.nodes = previous.nodes;
                                }
                                let mut merged = previous.tags;
                                merged.extend(record.tags);
                                record.tags = merged;
                            }
                        }
                        ways.insert(id, record);
                    }
                    OsmObj::Relation(r) => {
                        let members = r
                            .refs
                            .into_iter()
                            .map(|m| {
                                let (kind, id) = match m.member {
                                    OsmId::Node(n) => ("node", n.0),
                                    OsmId::Way(w) => ("way", w.0),
                                    OsmId::Relation(r) => ("relation", r.0),
                                };
                                raw::Member {
                                    kind: kind.into(),
                                    r#ref: Some(id),
                                    role: Some(m.role.to_string()),
                                }
                            })
                            .collect();
                        relations.insert(
                            r.id.0,
                            raw::Relation {
                                id: r.id.0,
                                tags: tags(r.tags),
                                members,
                            },
                        );
                    }
                }
            }
            Ok(())
        })();
        if result.is_err() {
            let _ = child.kill();
        }
        let status = child.wait().map_err(|e| e.to_string())?;
        if !status.success() {
            errors.seek(SeekFrom::Start(0)).map_err(|e| e.to_string())?;
            let mut message = String::new();
            errors
                .take(1000)
                .read_to_string(&mut message)
                .map_err(|e| e.to_string())?;
            return Err(format!("osmium tags-filter failed ({status}): {message}"));
        }
        result?;
    }
    let spaces: HashSet<_> = input.whitespace.chars().collect();
    for way in ways.values_mut() {
        way.name_key = normalize(
            way.tags.get("name").map(String::as_str).unwrap_or(""),
            &input.casefold,
            &spaces,
        );
    }
    let counts = json!({"nodes":nodes.len(),"ways":ways.len(),"relations":relations.len()});
    Ok((
        raw::RawRequest {
            schema_version: 3,
            nodes: nodes.into_values().collect(),
            ways: ways.into_values().collect(),
            relations: relations.into_values().collect(),
            generator: input.generator,
            region_bbox: input.region_bbox,
            diagram_ids: input.diagram_ids,
            measure_phases: input.measure_phases,
        },
        counts,
        started.elapsed().as_secs_f64(),
    ))
}
