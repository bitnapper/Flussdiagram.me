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
fn geometry_json(g: &Value) -> String {
    if g["type"] == "GeometryCollection" {
        crate::artifact_json::named_raw([
            ("type", crate::artifact_json::encode(&g["type"])),
            (
                "geometries",
                format!(
                    "[{}]",
                    g["geometries"]
                        .as_array()
                        .unwrap()
                        .iter()
                        .map(geometry_json)
                        .collect::<Vec<_>>()
                        .join(",")
                ),
            ),
        ])
    } else {
        crate::artifact_json::object([("type", &g["type"]), ("coordinates", &g["coordinates"])])
    }
}
fn artifact_json(data: &Value) -> String {
    let features = data["features"]
        .as_array()
        .unwrap()
        .iter()
        .enumerate()
        .map(|(index, f)| {
            let p = &f["properties"];
            let mut keys = if index == 0 {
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
            if index == 0 {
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
            let properties =
                crate::artifact_json::object(keys.into_iter().map(|key| (key, &p[key])));
            crate::artifact_json::named_raw([
                ("type", crate::artifact_json::encode(&f["type"])),
                ("id", crate::artifact_json::encode(&f["id"])),
                ("properties", properties),
                ("geometry", geometry_json(&f["geometry"])),
            ])
        })
        .collect::<Vec<_>>()
        .join(",");
    crate::artifact_json::named_raw([
        ("type", crate::artifact_json::encode(&data["type"])),
        (
            "schema_version",
            crate::artifact_json::encode(&data["schema_version"]),
        ),
        ("bbox", crate::artifact_json::encode(&data["bbox"])),
        ("features", format!("[{features}]")),
    ])
}
struct View<'a> {
    nodes: HashMap<i64, &'a Node>,
    ways: HashMap<i64, &'a Way>,
    relations: HashMap<i64, &'a Relation>,
}
fn ordered_ids(ids: impl IntoIterator<Item = i64>) -> Vec<i64> {
    let mut seen = HashSet::new();
    ids.into_iter().filter(|id| seen.insert(*id)).collect()
}
impl View<'_> {
    fn coordinates(&self, ids: &[i64]) -> Option<Vec<Value>> {
        ids.iter()
            .map(|id| self.nodes.get(id).map(|n| json!([n.lon, n.lat])))
            .collect()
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
                .nodes
                .get(&id)
                .map(|n| json!({"type":"Point","coordinates":[n.lon,n.lat]}))),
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
    if !matches!(
        (r.schema_version, r.output_path.is_some()),
        (47, false) | (50, true)
    ) {
        return Err("invalid river GeoJSON schema".into());
    }
    let mut view = View {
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
        .filter(|n| !view.nodes.contains_key(n))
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
    let mut features = vec![
        json!({"type":"Feature","id":format!("river-{wid}"),"properties":properties,"geometry":{"type":"LineString","coordinates":coordinates}}),
    ];
    for e in &m.events {
        if let Some(f) = event(&view, e)? {
            features.push(f)
        }
    }
    for b in &m.branches {
        if let Some(f) = branch(&view, b)? {
            features.push(f)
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
                features.push(f)
            }
        }
        for child in &b.side_tributaries {
            if let Some(f) = branch(&view, child)? {
                features.push(f)
            }
        }
        for e in &b.side_events {
            if let Some(f) = event(&view, e)? {
                features.push(f)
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
            features.push(f)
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
                features.push(f)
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
            features.push(f)
        }
    }
    let data =
        json!({"type":"FeatureCollection","schema_version":2,"bbox":bbox,"features":features});
    if let Some(path) = &r.output_path {
        let encoded = artifact_json(&data);
        crate::artifact_json::write(path, &encoded)?;
        if file_only {
            return Ok(
                json!({"schema_version":92,"river_id":wid,"output_path":path,"bytes":encoded.len()}),
            );
        }
    }
    Ok(json!({"schema_version":1,"geojson":data}))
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
            model: serde_json::from_value(projection).map_err(|e| e.to_string())?,
            output_path: dataset.output_path,
        },
        file_only,
    )
}
pub fn run() -> Result<Value, String> {
    let request = crate::worker_protocol::read_request().map_err(|e| e.to_string())?;
    build(request)
}
