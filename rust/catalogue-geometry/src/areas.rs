//! Boundary polygon assembly and exact GEOS area membership.
use crate::geos::{Context, Geometry};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::collections::{HashMap, HashSet};

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Node {
    id: i64,
    lon: f64,
    lat: f64,
}
#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Way {
    key: i64,
    id: i64,
    nodes: Vec<i64>,
    tags: HashMap<String, String>,
}
#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Member {
    object_type: Option<String>,
    reference: Option<Value>,
    role: Option<String>,
}
#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Relation {
    id: i64,
    tags: HashMap<String, String>,
    members: Vec<Member>,
}
fn member_id(member: &Member) -> Result<i64, String> {
    match member.reference.as_ref() {
        Some(Value::Number(n)) => n
            .as_i64()
            .or_else(|| {
                n.as_f64()
                    .filter(|n| n.is_finite() && *n >= i64::MIN as f64 && *n < 9223372036854775808.)
                    .map(|n| n.trunc() as i64)
            })
            .ok_or_else(|| "invalid area member reference".into()),
        Some(Value::String(s)) => s
            .trim()
            .parse()
            .map_err(|_| "invalid area member reference".into()),
        Some(Value::Bool(b)) => Ok(i64::from(*b)),
        _ => Err("missing area member reference".into()),
    }
}
#[derive(Clone, Copy, Deserialize, Serialize, PartialEq)]
#[serde(rename_all = "snake_case")]
enum Mode {
    Index,
    Intersect,
    Point,
}
#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Request {
    schema_version: u32,
    geos_library: String,
    geos_version: String,
    nodes: Vec<Node>,
    ways: Vec<Way>,
    relations: Vec<Relation>,
    mode: Mode,
    coordinates: Vec<[f64; 2]>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct PbfSource {
    paths: Vec<String>,
    osmium_command: String,
    geos_library: String,
    geos_version: String,
}
impl Request {
    pub(crate) fn from_pbf(value: Value) -> Result<Self, String> {
        let source: PbfSource = serde_json::from_value(value).map_err(|e| e.to_string())?;
        // The same separate boundary selection as the Python CLI. Input order
        // and overlapping-extract merge rules are provided by the PBF importer.
        let mut data = crate::pbf::read(
            source.paths,
            &source.osmium_command,
            &["wr/boundary=administrative,national_park,protected_area".into()],
            true,
        )?;
        let order = data.order.take().ok_or("missing boundary PBF order")?;
        let nodes = order
            .nodes
            .into_iter()
            .map(|id| {
                let n = data.nodes.remove(&id).expect("imported node order");
                Node {
                    id,
                    lon: n.lon,
                    lat: n.lat,
                }
            })
            .collect();
        let ways = order
            .ways
            .into_iter()
            .map(|key| {
                let w = data.ways.remove(&key).expect("imported way order");
                Way {
                    key,
                    id: w.id,
                    nodes: w.nodes,
                    tags: w.tags.into_iter().collect(),
                }
            })
            .collect();
        let relations = order
            .relations
            .into_iter()
            .map(|id| {
                let r = data.relations.remove(&id).expect("imported relation order");
                Relation {
                    id: r.id,
                    tags: r.tags.into_iter().collect(),
                    members: r
                        .members
                        .into_iter()
                        .map(|m| Member {
                            object_type: Some(m.kind),
                            reference: m.r#ref.map(Value::from),
                            role: m.role,
                        })
                        .collect(),
                }
            })
            .collect();
        Ok(Self {
            schema_version: 44,
            geos_library: source.geos_library,
            geos_version: source.geos_version,
            nodes,
            ways,
            relations,
            mode: Mode::Index,
            coordinates: Vec::new(),
        })
    }
}
fn category(tags: &HashMap<String, String>) -> Option<&'static str> {
    match tags.get("boundary").map(String::as_str) {
        Some("administrative")
            if !matches!(
                tags.get("admin_level").map(String::as_str),
                None | Some("2" | "4")
            ) =>
        {
            Some("administrative")
        }
        Some("national_park" | "protected_area") => Some("protected"),
        _ => None,
    }
}
fn rings<'a>(
    context: &'a Context,
    nodes: &HashMap<i64, [f64; 2]>,
    ways: &[Option<&Way>],
) -> Result<Option<Geometry<'a>>, String> {
    let mut lines = Vec::new();
    for way in ways {
        let Some(way) = way else { return Ok(None) };
        if way.nodes.len() < 2 {
            return Ok(None);
        }
        let Some(coords) = way
            .nodes
            .iter()
            .map(|n| nodes.get(n).copied())
            .collect::<Option<Vec<_>>>()
        else {
            return Ok(None);
        };
        lines.push(context.line(&coords)?);
    }
    Ok(Some(context.polygonize(&lines)?))
}
fn record(kind: &str, id: i64, tags: &HashMap<String, String>, category: &str) -> Value {
    json!({"object_type":kind,"osm_id":id,"category":category,"name":tags.get("name"),
        "wikidata_id":tags.get("wikidata"),"admin_level":tags.get("admin_level"),"boundary":tags.get("boundary")})
}
fn with_index<T>(
    r: Request,
    run: impl for<'a> FnOnce(&'a Context, Vec<(Value, Geometry<'a>)>) -> Result<T, String>,
) -> Result<T, String> {
    if r.schema_version != 44 {
        return Err("invalid area schema".into());
    }
    let context = Context::new(&r.geos_library, &r.geos_version)?;
    let mut nodes = HashMap::new();
    for n in &r.nodes {
        if !n.lon.is_finite() || !n.lat.is_finite() || nodes.insert(n.id, [n.lon, n.lat]).is_some()
        {
            return Err("invalid area node".into());
        }
    }
    let mut ways = HashMap::new();
    for w in &r.ways {
        if ways.insert(w.key, w).is_some() {
            return Err("duplicate area way".into());
        }
    }
    let mut relation_ways = HashSet::new();
    let mut areas = Vec::new();
    for rel in &r.relations {
        let Some(cat) = category(&rel.tags) else {
            continue;
        };
        for m in &rel.members {
            if m.object_type.as_deref() == Some("way") {
                relation_ways.insert(member_id(m)?);
            }
        }
        if rel
            .members
            .iter()
            .any(|m| m.object_type.as_deref() != Some("way"))
        {
            continue;
        }
        let mut outer = Vec::new();
        let mut inner = Vec::new();
        for m in &rel.members {
            let role = m
                .role
                .as_deref()
                .filter(|s| !s.is_empty())
                .unwrap_or("outer");
            let group = match role {
                "outer" => &mut outer,
                "inner" => &mut inner,
                _ => continue,
            };
            group.push(ways.get(&member_id(m)?).copied());
        }
        if outer.is_empty() {
            continue;
        }
        let Some(outer) = rings(&context, &nodes, &outer)? else {
            continue;
        };
        if outer.empty()? {
            continue;
        }
        let Some(inner) = rings(&context, &nodes, &inner)? else {
            continue;
        };
        let mut polygon = outer.union()?;
        if !inner.empty()? {
            polygon = polygon.difference(&inner.union()?)?
        }
        if polygon.valid()? && !polygon.empty()? {
            areas.push((record("relation", rel.id, &rel.tags, cat), polygon));
        }
    }
    for way in &r.ways {
        let Some(cat) = category(&way.tags) else {
            continue;
        };
        if relation_ways.contains(&way.id) {
            continue;
        }
        let Some(rings) = rings(&context, &nodes, &[Some(way)])? else {
            continue;
        };
        if rings.empty()? || way.nodes.first() != way.nodes.last() {
            continue;
        }
        let polygon = rings.union()?;
        if polygon.valid()? && !polygon.empty()? {
            areas.push((record("way", way.id, &way.tags, cat), polygon));
        }
    }
    drop(ways);
    drop(nodes);
    drop(r);
    run(&context, areas)
}
fn query(
    context: &Context,
    areas: &[(Value, Geometry<'_>)],
    mode: Mode,
    coordinates: Vec<[f64; 2]>,
) -> Result<Value, String> {
    let mut result = Vec::new();
    let target = match mode {
        Mode::Index => None,
        Mode::Intersect if coordinates.len() < 2 => {
            return Ok(json!({"schema_version":1,"areas":[]}))
        }
        Mode::Intersect => Some(context.line(&coordinates)?),
        Mode::Point if coordinates.is_empty() => return Ok(json!({"schema_version":1,"areas":[]})),
        Mode::Point if coordinates.len() == 1 => Some(context.point(coordinates[0])?),
        Mode::Point => return Err("area point requires one coordinate".into()),
    };
    for (record, polygon) in areas {
        let mut area = record.clone();
        if let Some(target) = &target {
            let a = polygon.bounds()?;
            let b = target.bounds()?;
            if a[0] > b[2] || b[0] > a[2] || a[1] > b[3] || b[1] > a[3] {
                continue;
            }
            if mode == Mode::Intersect {
                if polygon
                    .intersection(target)?
                    .difference(&polygon.boundary()?)?
                    .length()?
                    <= 0.
                {
                    continue;
                }
            } else {
                if !polygon.covers(target)? {
                    continue;
                }
                area["match"] = json!(if polygon.contains(target)? {
                    "interior"
                } else {
                    "boundary"
                });
            }
        }
        result.push(area);
    }
    if mode != Mode::Index {
        result.sort_by(|a, b| {
            for key in ["category", "admin_level", "name", "object_type"] {
                let cmp = a[key]
                    .as_str()
                    .unwrap_or("")
                    .cmp(b[key].as_str().unwrap_or(""));
                if !cmp.is_eq() {
                    return cmp;
                }
            }
            a["osm_id"].as_i64().cmp(&b["osm_id"].as_i64())
        });
    }
    Ok(json!({"schema_version":1,"areas":result}))
}
pub fn run() -> Result<Value, String> {
    let request: Request = crate::worker_protocol::read_request().map_err(|e| e.to_string())?;
    let mode = request.mode;
    let coordinates = request.coordinates.clone();
    with_index(request, |context, areas| {
        query(context, &areas, mode, coordinates)
    })
}

// GEOS objects are created, queried and destroyed on this one thread. The
// context outlives every borrowing polygon without lifetime casts or Send impls.
enum Work {
    Single(Query),
    Batch(Vec<Query>),
}
struct Job {
    work: Work,
    reply: std::sync::mpsc::SyncSender<Result<Value, String>>,
}
pub(crate) struct Index {
    sender: Option<std::sync::mpsc::Sender<Job>>,
    thread: Option<std::thread::JoinHandle<()>>,
    pub bytes: usize,
}
#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Query {
    schema_version: u32,
    mode: Mode,
    coordinates: Vec<[f64; 2]>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Batch {
    schema_version: u32,
    queries: Vec<Query>,
}
impl Index {
    pub fn new(value: Value, bytes: usize) -> Result<(Self, Value), String> {
        let request: Request = serde_json::from_value(value).map_err(|e| e.to_string())?;
        Self::from_request(request, bytes)
    }
    pub(crate) fn from_request(request: Request, bytes: usize) -> Result<(Self, Value), String> {
        if request.mode != Mode::Index || !request.coordinates.is_empty() {
            return Err("area creation requires index mode and no coordinates".into());
        }
        let (sender, receiver) = std::sync::mpsc::channel::<Job>();
        let (ready, started) = std::sync::mpsc::sync_channel(1);
        let thread = std::thread::Builder::new()
            .name("retained-areas".into())
            .spawn(move || {
                let result = with_index(request, |context, areas| {
                    let initial = query(context, &areas, Mode::Index, Vec::new())?;
                    if ready.send(Ok(initial)).is_err() {
                        return Ok(());
                    }
                    while let Ok(job) = receiver.recv() {
                        let result = match job.work {
                            Work::Single(q) => query(context, &areas, q.mode, q.coordinates),
                            Work::Batch(queries) => queries
                                .into_iter()
                                .map(|q| query(context, &areas, q.mode, q.coordinates))
                                .collect::<Result<Vec<_>, _>>()
                                .map(Value::Array),
                        };
                        let _ = job.reply.send(result);
                    }
                    Ok(())
                });
                if let Err(error) = result {
                    let _ = ready.send(Err(error));
                }
            })
            .map_err(|e| e.to_string())?;
        let mut index = Self {
            sender: Some(sender),
            thread: Some(thread),
            bytes,
        };
        match started.recv() {
            Ok(Ok(initial)) => Ok((index, initial)),
            Ok(Err(error)) => {
                index.close();
                Err(error)
            }
            Err(error) => {
                index.close();
                Err(format!("area index initialization failed: {error}"))
            }
        }
    }
    pub fn query(&self, value: Value) -> Result<Value, String> {
        let q: Query = serde_json::from_value(value).map_err(|e| e.to_string())?;
        if q.schema_version != 102 {
            return Err("area query requires schema 102".into());
        }
        self.send(Work::Single(q))
    }
    pub fn query_batch(&self, value: Value) -> Result<Value, String> {
        let batch: Batch = serde_json::from_value(value).map_err(|e| e.to_string())?;
        if batch.schema_version != 104
            || batch.queries.len() > 1024
            || batch
                .queries
                .iter()
                .any(|q| q.schema_version != 102 || q.mode == Mode::Index)
        {
            return Err("area batch requires schema 104 and at most 1024 schema-102 point/intersect queries".into());
        }
        self.send(Work::Batch(batch.queries))
    }
    fn send(&self, work: Work) -> Result<Value, String> {
        let (reply, response) = std::sync::mpsc::sync_channel(1);
        self.sender
            .as_ref()
            .ok_or("closed area index")?
            .send(Job { work, reply })
            .map_err(|e| e.to_string())?;
        response.recv().map_err(|e| e.to_string())?
    }
    fn close(&mut self) {
        self.sender.take();
        if let Some(thread) = self.thread.take() {
            let _ = thread.join();
        }
    }
}
impl Drop for Index {
    fn drop(&mut self) {
        self.close();
    }
}
