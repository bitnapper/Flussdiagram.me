//! Complete mapped main-stem and diagram-object GeoJSON assembly.
use serde::Deserialize;
use serde_json::{json, Value};
use std::collections::{BTreeSet, HashMap, HashSet};
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Node {
    key: i64,
    lon: Value,
    lat: Value,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Way {
    key: i64,
    nodes: Vec<i64>,
    tags: HashMap<String, Value>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Member {
    kind: Option<String>,
    reference: Option<Value>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Relation {
    key: i64,
    id: i64,
    tags: HashMap<String, Value>,
    members: Vec<Member>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Event {
    object_type: Option<String>,
    osm_id: Option<i64>,
    node_id: Option<i64>,
    kind: String,
    label: Option<String>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Route {
    way_ids: Vec<i64>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Branch {
    way_id: i64,
    way_ids: Vec<i64>,
    relation_id: Option<i64>,
    kind: String,
    label: Option<String>,
    side_paths: Vec<Route>,
    side_tributaries: Vec<Branch>,
    side_events: Vec<Event>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Object {
    object_type: String,
    osm_id: i64,
    kind: Option<String>,
    label: Option<String>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct SourceBranch {
    way_id: i64,
    way_ids: Vec<i64>,
    relation_id: Option<i64>,
    waterway_type: Option<String>,
    name: Option<String>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Model {
    wikidata_id: String,
    name: Option<String>,
    main_path: Vec<i64>,
    source_node_id: i64,
    mouth_node_id: i64,
    main_length_km: Value,
    events: Vec<Event>,
    branches: Vec<Branch>,
    passages: Vec<Object>,
    mouth_receiver: Option<Object>,
    source_waterbody: Option<Object>,
    source_branches: Vec<SourceBranch>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    schema_version: u32,
    nodes: Vec<Node>,
    ways: Vec<Way>,
    relations: Vec<Relation>,
    model: Model,
    #[serde(default)]
    output_path: Option<std::path::PathBuf>,
}
// Append nested coordinate arrays without assembling a string per point.
fn append_coordinates(out: &mut String, value: &Value) {
    if let Some(points) = value.as_array() {
        out.push('[');
        for (i, point) in points.iter().enumerate() {
            if i != 0 {
                out.push(',');
            }
            append_coordinates(out, point);
        }
        out.push(']');
    } else {
        out.push_str(&crate::artifact_json::encode(value));
    }
}

fn append_geometry(out: &mut String, g: &Value) {
    out.push_str(r#"{"type":"#);
    out.push_str(&crate::artifact_json::encode(&g["type"]));
    if g["type"] == "GeometryCollection" {
        out.push_str(r#","geometries":["#);
        for (i, geometry) in g["geometries"].as_array().unwrap().iter().enumerate() {
            if i != 0 {
                out.push(',');
            }
            append_geometry(out, geometry);
        }
        out.push(']');
    } else {
        out.push_str(r#","coordinates":"#);
        append_coordinates(out, &g["coordinates"]);
    }
    out.push('}');
}

fn append_feature(out: &mut String, f: &Value, main: bool) {
    let p = &f["properties"];
    let mut keys = if main {
        vec!["feature_type", "name", "wikidata_id"]
    } else {
        vec![
            "feature_type",
            "diagram_object_type",
            "kind",
            "label",
            "osm_node_ids",
            "osm_way_ids",
            "osm_relation_ids",
        ]
    };
    if main {
        if p.get("river_id").is_some() {
            keys.push("river_id")
        }
        keys.extend([
            "osm_relation_ids",
            "source_node_id",
            "mouth_node_id",
            "length_km",
            "coordinate_order",
        ]);
    }
    let properties = crate::artifact_json::object(keys.into_iter().map(|key| (key, &p[key])));
    if !main {
        out.push(',');
    }
    out.push_str(r#"{"type":"Feature","id":"#);
    out.push_str(&crate::artifact_json::encode(&f["id"]));
    out.push_str(r#","properties":"#);
    out.push_str(&properties);
    out.push_str(r#","geometry":"#);
    append_geometry(out, &f["geometry"]);
    out.push('}');
}

struct View<'a> {
    retained: Option<(&'a crate::node_store::Nodes, &'a HashSet<i64>)>,
    nodes: HashMap<i64, &'a Node>,
    ways: HashMap<i64, &'a Way>,
    relations: HashMap<i64, &'a Relation>,
}
fn ordered_ids(ids: impl IntoIterator<Item = i64>) -> Vec<i64> {
    let mut seen = HashSet::new();
    ids.into_iter().filter(|id| seen.insert(*id)).collect()
}
impl View<'_> {
    fn coordinate(&self, id: &i64) -> Option<Value> {
        if let Some((nodes, selected)) = self.retained {
            if !selected.contains(id) {
                return None;
            }
            let n = nodes.get(id)?;
            return Some(json!([n.lon, n.lat]));
        }
        self.nodes.get(id).map(|n| json!([n.lon, n.lat]))
    }
    fn coordinates(&self, ids: &[i64]) -> Option<Vec<Value>> {
        ids.iter().map(|id| self.coordinate(id)).collect()
    }
    fn way(&self, id: i64, force_line: bool) -> Option<Value> {
        let way = self.ways.get(&id)?;
        let coordinates = self.coordinates(&way.nodes)?;
        if coordinates.len() < 2 {
            return None;
        }
        let area = !force_line
            && coordinates.len() >= 4
            && way.nodes.first() == way.nodes.last()
            && (way.tags.get("area") == Some(&json!("yes"))
                || way.tags.get("natural") == Some(&json!("water"))
                || way.tags.get("water").is_some_and(|v| !v.is_null()));
        Some(if area {
            json!({"type":"Polygon","coordinates":[coordinates]})
        } else {
            json!({"type":"LineString","coordinates":coordinates})
        })
    }
    fn ways(&self, ids: &[i64], force_line: bool) -> Option<Value> {
        let geometries: Vec<_> = ordered_ids(ids.iter().copied())
            .iter()
            .filter_map(|id| self.way(*id, force_line))
            .collect();
        match geometries.len() {
            0 => None,
            1 => geometries.into_iter().next(),
            _ => Some(if geometries.iter().all(|g| g["type"] == "LineString") {
                json!({"type":"MultiLineString","coordinates":geometries.iter().map(|g|g["coordinates"].clone()).collect::<Vec<_>>()})
            } else {
                json!({"type":"GeometryCollection","geometries":geometries})
            }),
        }
    }
    fn object(&self, kind: &str, id: i64) -> Result<Option<Value>, String> {
        match kind {
            "node" => Ok(self
                .coordinate(&id)
                .map(|point| json!({"type":"Point","coordinates":point}))),
            "way" => Ok(self.way(id, false)),
            "relation" => {
                let Some(root) = self.relations.get(&id) else {
                    return Ok(None);
                };
                let mut seen_relations = HashSet::new();
                let mut seen_ways = HashSet::new();
                let mut ways = Vec::new();
                let mut stack = vec![(*root, 0)];
                while let Some((rel, index)) = stack.pop() {
                    if index == 0 && !seen_relations.insert(rel.id) {
                        continue;
                    }
                    let Some(member) = rel.members.get(index) else {
                        continue;
                    };
                    stack.push((rel, index + 1));
                    let Some(reference) = &member.reference else {
                        continue;
                    };
                    let id = reference
                        .as_i64()
                        .ok_or("invalid GeoJSON member reference")?;
                    match member.kind.as_deref() {
                        Some("way") if seen_ways.insert(id) => ways.push(id),
                        Some("relation") => {
                            if let Some(nested) = self.relations.get(&id) {
                                stack.push((*nested, 0))
                            }
                        }
                        _ => {}
                    }
                }
                Ok(self.ways(&ways, false))
            }
            _ => Ok(None),
        }
    }
    fn branch_geometry(
        &self,
        relation_id: Option<i64>,
        ways: &[i64],
    ) -> Result<Option<Value>, String> {
        let geometry = match relation_id {
            Some(id) => self.object("relation", id)?,
            None => None,
        };
        Ok(geometry.or_else(|| self.ways(ways, true)))
    }
}
fn feature(
    id: String,
    role: &str,
    kind: Option<&str>,
    label: Option<&str>,
    geometry: Option<Value>,
    identities: [Vec<i64>; 3],
) -> Option<Value> {
    geometry.map(|geometry|json!({"type":"Feature","id":id,"properties": {
        "feature_type":"diagram_object","diagram_object_type":role,"kind":kind,"label":label,
        "osm_node_ids":identities[0].iter().copied().collect::<BTreeSet<_>>(),
        "osm_way_ids":identities[1].iter().copied().collect::<BTreeSet<_>>(),
        "osm_relation_ids":identities[2].iter().copied().collect::<BTreeSet<_>>()},"geometry":geometry}))
}
fn identity(kind: &str, id: i64) -> Result<[Vec<i64>; 3], String> {
    let mut ids = [Vec::new(), Vec::new(), Vec::new()];
    let index = match kind {
        "node" => 0,
        "way" => 1,
        "relation" => 2,
        _ => return Err("invalid diagram object type".into()),
    };
    ids[index].push(id);
    Ok(ids)
}
fn event(view: &View<'_>, e: &Event) -> Result<Option<Value>, String> {
    let kind = e
        .object_type
        .as_deref()
        .filter(|s| !s.is_empty())
        .unwrap_or("node");
    let Some(id) = e.osm_id.or(e.node_id) else {
        return Ok(None);
    };
    Ok(feature(
        format!("diagram-event-{kind}-{id}"),
        "event",
        Some(&e.kind),
        e.label.as_deref(),
        view.object(kind, id)?,
        identity(kind, id)?,
    ))
}
fn branch(view: &View<'_>, b: &Branch) -> Result<Option<Value>, String> {
    let ways = ordered_ids(std::iter::once(b.way_id).chain(b.way_ids.iter().copied()));
    Ok(feature(
        format!("diagram-branch-way-{}", b.way_id),
        "branch",
        Some(&b.kind),
        b.label.as_deref(),
        view.branch_geometry(b.relation_id, &ways)?,
        [vec![], ways, b.relation_id.into_iter().collect()],
    ))
}
fn build(r: Request) -> Result<Value, String> {
    build_output(r, false)
}
fn build_output(r: Request, file_only: bool) -> Result<Value, String> {
    let path = r.output_path.clone();
    let wid = r.model.wikidata_id.clone();
    let (data, encoded) = build_with_nodes(r, file_only, None)?;
    if let Some(path) = path {
        crate::artifact_json::write(&path, &encoded)?;
        if file_only {
            return Ok(
                json!({"schema_version":92,"river_id":wid,"output_path":path,"bytes":encoded.len()}),
            );
        }
    }
    let mut result = json!({"schema_version":1});
    result["geojson"] = data;
    Ok(result)
}
fn build_with_nodes(
    r: Request,
    file_only: bool,
    retained: Option<(&crate::node_store::Nodes, &HashSet<i64>)>,
) -> Result<(Value, String), String> {
    if !matches!(
        (r.schema_version, r.output_path.is_some()),
        (47, false) | (50, true)
    ) {
        return Err("invalid river GeoJSON schema".into());
    }
    let mut view = View {
        retained,
        nodes: HashMap::new(),
        ways: HashMap::new(),
        relations: HashMap::new(),
    };
    for n in &r.nodes {
        if !n.lon.as_f64().is_some_and(f64::is_finite)
            || !n.lat.as_f64().is_some_and(f64::is_finite)
            || view.nodes.insert(n.key, n).is_some()
        {
            return Err("invalid GeoJSON node".into());
        }
    }
    for w in &r.ways {
        if view.ways.insert(w.key, w).is_some() {
            return Err("duplicate GeoJSON way".into());
        }
    }
    for rel in &r.relations {
        if view.relations.insert(rel.key, rel).is_some() {
            return Err("duplicate GeoJSON relation".into());
        }
    }
    let m = &r.model;
    let wid = &m.wikidata_id;
    if !m.main_length_km.as_f64().is_some_and(f64::is_finite) {
        return Err("invalid GeoJSON main length".into());
    }
    let missing: Vec<_> = m
        .main_path
        .iter()
        .filter(|n| match retained {
            Some((nodes, ids)) => !ids.contains(n) || !nodes.contains_key(n),
            None => !view.nodes.contains_key(n),
        })
        .collect();
    if !missing.is_empty() {
        let text = missing
            .iter()
            .take(10)
            .map(|n| n.to_string())
            .collect::<Vec<_>>()
            .join(", ");
        return Err(format!(
            "GeoJSON kann nicht erzeugt werden; Koordinaten fehlen für Hauptlauf-Nodes: {text}{}",
            if missing.len() > 10 { ", …" } else { "" }
        ));
    }
    let reversed: Vec<_> = m.main_path.iter().rev().copied().collect();
    let coordinates = view
        .coordinates(&reversed)
        .ok_or("missing main coordinates")?;
    if coordinates.len() < 2 {
        return Err("GeoJSON-Hauptlauf benötigt mindestens zwei Nodes".into());
    }
    let mut bbox = [
        coordinates[0][0].clone(),
        coordinates[0][1].clone(),
        coordinates[0][0].clone(),
        coordinates[0][1].clone(),
    ];
    for point in &coordinates {
        for axis in 0..2 {
            if point[axis].as_f64().unwrap() < bbox[axis].as_f64().unwrap() {
                bbox[axis] = point[axis].clone()
            }
            if point[axis].as_f64().unwrap() > bbox[axis + 2].as_f64().unwrap() {
                bbox[axis + 2] = point[axis].clone()
            }
        }
    }
    let mut relation_ids: Vec<_> = r
        .relations
        .iter()
        .filter(|rel| {
            (rel.tags.get("wikidata") == Some(&json!(wid)) || format!("R{}", rel.id) == *wid)
                && (rel.tags.get("type") == Some(&json!("waterway"))
                    || rel.tags.get("waterway").is_some_and(|v| !v.is_null()))
        })
        .map(|rel| rel.id)
        .collect();
    relation_ids.sort();
    let mut properties = json!({"feature_type":"main_stem","name":m.name,"wikidata_id":if wid.starts_with('Q'){Some(wid)}else{None},
        "osm_relation_ids":relation_ids,"source_node_id":m.source_node_id,"mouth_node_id":m.mouth_node_id,"length_km":m.main_length_km,"coordinate_order":"source_to_mouth"});
    if wid.starts_with(['R', 'W']) {
        properties["river_id"] = json!(wid)
    }
    let mut main = json!({"type":"Feature","id":format!("river-{wid}"),"properties":properties,"geometry":{"type":"LineString"}});
    main["geometry"]["coordinates"] = Value::Array(coordinates);
    // File-only callers can release each feature before building the next.
    let mut features = Vec::new();
    let mut encoded = String::new();
    let encode = file_only || r.output_path.is_some();
    if encode {
        encoded.push_str(r#"{"type":"FeatureCollection","schema_version":2,"bbox":"#);
        encoded.push_str(&crate::artifact_json::encode(&json!(bbox)));
        encoded.push_str(r#","features":["#);
    }
    let mut push = |feature: Value, main: bool| {
        if encode {
            append_feature(&mut encoded, &feature, main);
        }
        if !file_only {
            features.push(feature);
        }
    };
    push(main, true);
    for e in &m.events {
        if let Some(f) = event(&view, e)? {
            push(f, false)
        }
    }
    for b in &m.branches {
        if let Some(f) = branch(&view, b)? {
            push(f, false)
        }
        for (index, route) in b.side_paths.iter().enumerate() {
            if let Some(f) = feature(
                format!("diagram-side-route-{}-{index}", b.way_id),
                "branch",
                Some("side_route"),
                b.label.as_deref(),
                view.ways(&route.way_ids, true),
                [vec![], route.way_ids.clone(), vec![]],
            ) {
                push(f, false)
            }
        }
        for child in &b.side_tributaries {
            if let Some(f) = branch(&view, child)? {
                push(f, false)
            }
        }
        for e in &b.side_events {
            if let Some(f) = event(&view, e)? {
                push(f, false)
            }
        }
    }
    for passage in &m.passages {
        if let Some(f) = feature(
            format!("diagram-passage-{}-{}", passage.object_type, passage.osm_id),
            "passage",
            passage.kind.as_deref(),
            passage.label.as_deref(),
            view.object(&passage.object_type, passage.osm_id)?,
            identity(&passage.object_type, passage.osm_id)?,
        ) {
            push(f, false)
        }
    }
    for (role, object) in [
        ("mouth_receiver", &m.mouth_receiver),
        ("source_waterbody", &m.source_waterbody),
    ] {
        if let Some(o) = object {
            if let Some(f) = feature(
                format!(
                    "diagram-{}-{}-{}",
                    role.replace('_', "-"),
                    o.object_type,
                    o.osm_id
                ),
                role,
                o.kind.as_deref(),
                o.label.as_deref(),
                view.object(&o.object_type, o.osm_id)?,
                identity(&o.object_type, o.osm_id)?,
            ) {
                push(f, false)
            }
        }
    }
    for b in &m.source_branches {
        let ways = ordered_ids(std::iter::once(b.way_id).chain(b.way_ids.iter().copied()));
        if let Some(f) = feature(
            format!("diagram-source-branch-way-{}", b.way_id),
            "source_branch",
            b.waterway_type.as_deref(),
            b.name.as_deref(),
            view.branch_geometry(b.relation_id, &ways)?,
            [vec![], ways, b.relation_id.into_iter().collect()],
        ) {
            push(f, false)
        }
    }
    if encode {
        encoded.push_str("]}");
    }
    if file_only {
        return Ok((Value::Null, encoded));
    }
    let mut data = json!({"type":"FeatureCollection","schema_version":2,"bbox":bbox});
    data["features"] = Value::Array(features);
    Ok((data, encoded))
}
// Preserve the publication adapter's exact OSM selection and staged file path.
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct DatasetRequest {
    nodes: Vec<Node>,
    ways: Vec<Way>,
    relations: Vec<Relation>,
    #[serde(default)]
    output_path: Option<std::path::PathBuf>,
}
pub(crate) fn build_retained(
    dataset: Value,
    model: &Value,
    river_id: &str,
) -> Result<Value, String> {
    project_retained(dataset, model, river_id, false)
}
pub(crate) fn build_retained_file(
    dataset: Value,
    model: &Value,
    river_id: &str,
) -> Result<Value, String> {
    project_retained(dataset, model, river_id, true)
}
pub(crate) fn build_native_file(
    data: &crate::pbf::Imported,
    model: &Value,
    river_id: &str,
    output_path: std::path::PathBuf,
    byte_limit: u64,
) -> Result<Value, String> {
    use sha2::{Digest, Sha256};
    use std::io::Write;
    if byte_limit == 0 || byte_limit == u64::MAX {
        return Err("invalid prepared GeoJSON byte limit".into());
    }
    let order = data
        .order
        .as_ref()
        .ok_or("missing native GeoJSON dataset order")?;
    let (node_ids, way_ids) =
        crate::batch_publication_records::geometry_ids(data, model, river_id)?;
    let tags = |source: &crate::raw::Tags, fields: &[&str]| -> HashMap<String, Value> {
        source
            .iter()
            .filter(|(key, _)| fields.contains(&key.as_str()))
            .map(|(key, value)| (key.to_string(), json!(value)))
            .collect()
    };
    for id in &node_ids {
        if data
            .nodes
            .get(id)
            .is_some_and(|n| !n.lon.is_finite() || !n.lat.is_finite())
        {
            return Err("invalid GeoJSON node".into());
        }
    }
    let ways = order
        .ways
        .iter()
        .filter(|id| way_ids.contains(*id))
        .map(|id| {
            let way = &data.ways[id];
            Way {
                key: *id,
                nodes: way.nodes.to_vec(),
                tags: tags(&way.tags, &["area", "natural", "water"]),
            }
        })
        .collect();
    let relations = order
        .relations
        .iter()
        .map(|id| {
            let relation = &data.relations[id];
            Relation {
                key: *id,
                id: relation.id,
                tags: tags(&relation.tags, &["wikidata", "type", "waterway"]),
                members: relation
                    .members
                    .iter()
                    .map(|member| Member {
                        kind: Some(member.kind.clone()),
                        reference: member.r#ref.map(|id| json!(id)),
                    })
                    .collect(),
            }
        })
        .collect();
    let (_, encoded) = build_with_nodes(
        Request {
            schema_version: 47,
            nodes: Vec::new(),
            ways,
            relations,
            model: retained_model(model, river_id)?,
            output_path: None,
        },
        true,
        Some((&data.nodes, &node_ids)),
    )?;
    if encoded.len() as u64 > byte_limit {
        return Err("prepared GeoJSON file byte limit exceeded".into());
    }
    // Never replace an existing caller file or symlink.
    let mut file = std::fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(&output_path)
        .map_err(|e| e.to_string())?;
    if let Err(error) = file
        .write_all(encoded.as_bytes())
        .and_then(|_| file.flush())
    {
        drop(file);
        let _ = std::fs::remove_file(&output_path);
        return Err(error.to_string());
    }
    Ok(
        json!({"file":{"schema_version":92,"river_id":river_id,"output_path":output_path,"bytes":encoded.len()},
        "sha256":format!("{:x}",Sha256::digest(encoded.as_bytes()))}),
    )
}

fn project_retained(
    dataset: Value,
    model: &Value,
    river_id: &str,
    file_only: bool,
) -> Result<Value, String> {
    let dataset: DatasetRequest = serde_json::from_value(dataset).map_err(|e| e.to_string())?;
    if file_only && dataset.output_path.is_none() {
        return Err("retained GeoJSON file requires an output path".into());
    }
    let model = retained_model(model, river_id)?;
    build_output(
        Request {
            schema_version: if dataset.output_path.is_some() {
                50
            } else {
                47
            },
            nodes: dataset.nodes,
            ways: dataset.ways,
            relations: dataset.relations,
            model,
            output_path: dataset.output_path,
        },
        file_only,
    )
}
fn retained_model(model: &Value, river_id: &str) -> Result<Model, String> {
    fn project(value: &Value, fields: &[&str]) -> Value {
        Value::Object(
            fields
                .iter()
                .map(|key| ((*key).into(), value[*key].clone()))
                .collect(),
        )
    }
    fn records(value: &Value, fields: &[&str]) -> Result<Value, String> {
        Ok(Value::Array(
            value
                .as_array()
                .ok_or("invalid retained GeoJSON records")?
                .iter()
                .map(|v| project(v, fields))
                .collect(),
        ))
    }
    const EVENT: &[&str] = &["object_type", "osm_id", "node_id", "kind", "label"];
    fn branches(value: &Value, child: bool) -> Result<Value, String> {
        value
            .as_array()
            .ok_or("invalid retained GeoJSON branches")?
            .iter()
            .map(|v| {
                let mut b = project(v, &["way_id", "way_ids", "relation_id", "kind", "label"]);
                // The public adapter intentionally includes only one child level.
                b["side_paths"] = if child {
                    json!([])
                } else {
                    records(&v["side_paths"], &["way_ids"])?
                };
                b["side_tributaries"] = if child {
                    json!([])
                } else {
                    branches(&v["side_tributaries"], true)?
                };
                b["side_events"] = if child {
                    json!([])
                } else {
                    records(&v["side_events"], EVENT)?
                };
                Ok(b)
            })
            .collect::<Result<Vec<_>, String>>()
            .map(Value::Array)
    }
    let object = |value: &Value, name: &str| {
        if value.is_null() {
            Value::Null
        } else {
            let mut out = project(value, &["object_type", "osm_id", "kind"]);
            out["label"] = value[name].clone();
            out
        }
    };
    let mut projection = project(
        model,
        &[
            "name",
            "main_path",
            "source_node_id",
            "mouth_node_id",
            "main_length_km",
        ],
    );
    projection["wikidata_id"] = json!(river_id);
    projection["events"] = records(&model["events"], EVENT)?;
    projection["branches"] = branches(&model["branches"], false)?;
    projection["passages"] = Value::Array(
        model["passages"]
            .as_array()
            .ok_or("invalid retained GeoJSON passages")?
            .iter()
            .map(|v| object(v, "label"))
            .collect(),
    );
    projection["mouth_receiver"] = object(&model["mouth_receiver"], "name");
    projection["source_waterbody"] = object(&model["source_waterbody"], "name");
    projection["source_branches"] = records(
        &model["source_branches"],
        &["way_id", "way_ids", "relation_id", "waterway_type", "name"],
    )?;
    serde_json::from_value(projection).map_err(|e| e.to_string())
}
pub(crate) fn retained_roots(model: &Value, river_id: &str) -> Result<Value, String> {
    let model = retained_model(model, river_id)?;
    let mut roots = [BTreeSet::new(), BTreeSet::new(), BTreeSet::new()];
    fn object(roots: &mut [BTreeSet<i64>; 3], kind: &str, id: i64) -> Result<(), String> {
        let index = match kind {
            "node" => 0,
            "way" => 1,
            "relation" => 2,
            _ => return Err("invalid diagram object type".into()),
        };
        roots[index].insert(id);
        Ok(())
    }
    fn event(roots: &mut [BTreeSet<i64>; 3], event: &Event) -> Result<(), String> {
        if let Some(id) = event.osm_id.or(event.node_id) {
            object(
                roots,
                event
                    .object_type
                    .as_deref()
                    .filter(|kind| !kind.is_empty())
                    .unwrap_or("node"),
                id,
            )?;
        }
        Ok(())
    }
    fn branch(roots: &mut [BTreeSet<i64>; 3], branch: &Branch) {
        roots[1].insert(branch.way_id);
        roots[1].extend(&branch.way_ids);
        roots[2].extend(branch.relation_id);
    }
    roots[0].extend(&model.main_path);
    for e in &model.events {
        event(&mut roots, e)?;
    }
    for b in &model.branches {
        branch(&mut roots, b);
        for route in &b.side_paths {
            roots[1].extend(&route.way_ids);
        }
        for child in &b.side_tributaries {
            branch(&mut roots, child);
        }
        for e in &b.side_events {
            event(&mut roots, e)?;
        }
    }
    for o in model
        .passages
        .iter()
        .chain(model.mouth_receiver.iter())
        .chain(model.source_waterbody.iter())
    {
        object(&mut roots, &o.object_type, o.osm_id)?;
    }
    for b in &model.source_branches {
        roots[1].insert(b.way_id);
        roots[1].extend(&b.way_ids);
        roots[2].extend(b.relation_id);
    }
    Ok(json!({"schema_version":93,"river_id":river_id,
        "node_ids":roots[0],"way_ids":roots[1],"relation_ids":roots[2]}))
}

pub fn run() -> Result<Value, String> {
    let request = crate::worker_protocol::read_request().map_err(|e| e.to_string())?;
    build(request)
}

#[cfg(test)]
mod roots_tests {
    use super::*;
    #[test]
    fn geometry_roots_include_routes_and_one_child_level_only() {
        let branch = |way| {
            json!({"way_id":way,"way_ids":[],"relation_id":null,
            "kind":"side_stream","label":null,"side_paths":[],"side_tributaries":[],"side_events":[]})
        };
        let mut child = branch(11);
        child["side_paths"] = json!([{"way_ids":[99]}]);
        child["side_tributaries"] = json!([branch(98)]);
        child["side_events"] =
            json!([{"object_type":"node","osm_id":97,"node_id":97,"kind":"weir","label":null}]);
        let mut parent = branch(10);
        parent["relation_id"] = json!(20);
        parent["side_paths"] = json!([{"way_ids":[12,12]}]);
        parent["side_tributaries"] = json!([child]);
        let model = json!({"name":"test","main_path":[3,2,1],"source_node_id":1,"mouth_node_id":3,"main_length_km":2.0,
            "events":[{"object_type":"","osm_id":0,"node_id":7,"kind":"weir","label":null}],
            "branches":[parent],"passages":[{"object_type":"way","osm_id":13,"kind":"lake","label":null}],
            "mouth_receiver":{"object_type":"relation","osm_id":21,"kind":null,"name":null},
            "source_waterbody":null,"source_branches":[{"way_id":14,"way_ids":[14],"relation_id":22,"waterway_type":"stream","name":null}]});
        assert_eq!(
            retained_roots(&model, "R20").unwrap(),
            json!({"schema_version":93,"river_id":"R20",
            "node_ids":[0,1,2,3],"way_ids":[10,11,12,13,14],"relation_ids":[20,21,22]})
        );
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn file_only_matches_value_output_without_retaining_features() {
        let request = || {
            serde_json::from_value(json!({
                "schema_version":47,
                "nodes":[{"key":1,"lon":-0.0,"lat":1.5},{"key":2,"lon":2,"lat":3}],
                "ways":[],"relations":[],
                "model":{"wikidata_id":"R20","name":"Fluss \"Ä\"","main_path":[2,1],
                    "source_node_id":1,"mouth_node_id":2,"main_length_km":1.0,
                    "events":[{"object_type":"node","osm_id":1,"node_id":1,"kind":"weir"}],
                    "branches":[],"passages":[],"source_branches":[]}
            }))
            .unwrap()
        };
        let (data, encoded) = build_with_nodes(request(), false, None).unwrap();
        assert!(encoded.is_empty());
        assert_eq!(data["features"].as_array().unwrap().len(), 2);
        let (empty, encoded) = build_with_nodes(request(), true, None).unwrap();
        assert!(empty.is_null());
        assert_eq!(serde_json::from_str::<Value>(&encoded).unwrap(), data);
        assert!(encoded.starts_with(
            r#"{"type":"FeatureCollection","schema_version":2,"bbox":[-0.0,1.5,2,3],"features":["#
        ));
    }

    #[test]
    fn collection_preserves_geometry_order_and_coordinate_spelling() {
        let mut out = String::new();
        append_geometry(
            &mut out,
            &json!({"type":"GeometryCollection","geometries":[
                {"type":"Point","coordinates":[-0.0,3]},
                {"type":"LineString","coordinates":[[1,2],[3,4]]}
            ]}),
        );
        assert_eq!(
            out,
            r#"{"type":"GeometryCollection","geometries":[{"type":"Point","coordinates":[-0.0,3]},{"type":"LineString","coordinates":[[1,2],[3,4]]}]}"#
        );
    }
}
