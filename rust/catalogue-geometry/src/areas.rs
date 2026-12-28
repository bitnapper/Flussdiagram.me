//! Boundary polygon assembly and exact GEOS area membership.
use crate::geos::{Context, Geometry, SpatialIndex};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::collections::{HashMap, HashSet};

use crate::Node;
use std::borrow::Cow;
mod archive;
mod prepared;
pub(crate) use archive::Archive;
pub(crate) use prepared::prepare;

struct BoundaryNodes {
    map: memmap2::Mmap,
    // Only unsorted extracts need a separate traversal order for signatures.
    order: Vec<i64>,
}

#[derive(Clone, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Way {
    key: i64,
    id: i64,
    nodes: Vec<i64>,
    tags: HashMap<String, String>,
}
#[derive(Clone, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Member {
    object_type: Option<String>,
    reference: Option<Value>,
    role: Option<String>,
}
#[derive(Clone, Deserialize, Serialize)]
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
    #[serde(skip)]
    mapped_nodes: Option<BoundaryNodes>,
    #[serde(skip)]
    archive: Option<Archive>,
    #[serde(skip)]
    prepared: Option<prepared::Prepared>,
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
impl From<crate::raw::RawWay> for Way {
    fn from(w: crate::raw::RawWay) -> Self {
        Self {
            key: w.id,
            id: w.id,
            nodes: w.nodes.into_vec(),
            tags: w.tags.strings().collect(),
        }
    }
}
impl From<crate::raw::Relation> for Relation {
    fn from(r: crate::raw::Relation) -> Self {
        Self {
            id: r.id,
            tags: r.tags.strings().collect(),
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
    }
}

impl Request {
    fn way_records(&self) -> impl Iterator<Item = Result<Cow<'_, Way>, String>> {
        self.ways
            .iter()
            .map(|way| Ok(Cow::Borrowed(way)))
            .chain(self.archive.iter().flat_map(|archive| {
                archive.way_order.iter().map(move |&id| {
                    archive
                        .way(id)?
                        .map(Cow::Owned)
                        .ok_or_else(|| "missing archived way".into())
                })
            }))
    }

    fn relation_records(&self) -> impl Iterator<Item = Result<Cow<'_, Relation>, String>> {
        self.relations
            .iter()
            .map(|rel| Ok(Cow::Borrowed(rel)))
            .chain(self.archive.iter().flat_map(|archive| {
                archive
                    .relation_order
                    .iter()
                    .map(move |&id| archive.relation(id).map(Cow::Owned))
            }))
    }

    fn lookup_way<'a>(
        &'a self,
        ways: &HashMap<i64, &'a Way>,
        id: i64,
    ) -> Result<Option<Cow<'a, Way>>, String> {
        match &self.archive {
            Some(archive) => Ok(archive.way(id)?.map(Cow::Owned)),
            None => Ok(ways.get(&id).copied().map(Cow::Borrowed)),
        }
    }

    // Estimate the retained polygons and compact records, not the transient
    // serialized boundary input. GEOS has no portable allocator-size API: allow
    // 128 bytes per contributing coordinate, 1024 per ring and 2048 per area,
    // plus 256 bytes per area for the spatial tree, and 16 times the compact record JSON. Count repeated Way membership each
    // time. Invalid/incomplete candidate polygons may conservatively count too.
    pub(crate) fn estimated_retained_bytes(&self) -> Result<usize, String> {
        let ways: HashMap<_, _> = self.ways.iter().map(|w| (w.key, w)).collect();
        let mut relation_ways = HashSet::new();
        let mut bytes = 2 * 1024 * 1024usize;
        for rel in self.relation_records() {
            let rel = rel?;
            let Some(cat) = category(&rel.tags) else {
                continue;
            };
            let mut members = Vec::new();
            for member in &rel.members {
                if member.object_type.as_deref() == Some("way") {
                    let id = member_id(member)?;
                    relation_ways.insert(id);
                    if let Some(way) = self.lookup_way(&ways, id)? {
                        members.push(way.nodes.len());
                    }
                }
            }
            if rel
                .members
                .iter()
                .any(|m| m.object_type.as_deref() != Some("way"))
            {
                continue;
            }
            add_retained_area_estimate(
                &mut bytes,
                members.into_iter(),
                &record("relation", rel.id, &rel.tags, cat),
            )?;
        }
        for way in self.way_records() {
            let way = way?;
            let Some(cat) = category(&way.tags) else {
                continue;
            };
            if !relation_ways.contains(&way.id) {
                add_retained_area_estimate(
                    &mut bytes,
                    std::iter::once(way.nodes.len()),
                    &record("way", way.id, &way.tags, cat),
                )?;
            }
        }
        Ok(bytes)
    }
    // Boundary requests built from PBF contain only numeric member references.
    pub(crate) fn pbf_source_bytes(&self) -> usize {
        fn vec_bytes<T>(values: &Vec<T>) -> usize {
            values.capacity().saturating_mul(std::mem::size_of::<T>())
        }
        fn tags_bytes(tags: &HashMap<String, String>) -> usize {
            // Allow for unused buckets and the control bytes as well as the strings.
            let buckets = tags
                .capacity()
                .saturating_mul(2 * (std::mem::size_of::<(String, String)>() + 1));
            tags.iter().fold(buckets, |bytes, (key, value)| {
                bytes
                    .saturating_add(key.capacity())
                    .saturating_add(value.capacity())
            })
        }
        let mut bytes = vec_bytes(&self.nodes)
            .saturating_add(self.archive.as_ref().map_or(0, Archive::estimated_bytes))
            .saturating_add(
                self.mapped_nodes
                    .as_ref()
                    .map_or(0, |m| m.map.len().saturating_add(vec_bytes(&m.order))),
            )
            .saturating_add(vec_bytes(&self.ways))
            .saturating_add(vec_bytes(&self.relations))
            .saturating_add(self.geos_library.capacity())
            .saturating_add(self.geos_version.capacity());
        for way in &self.ways {
            bytes = bytes
                .saturating_add(vec_bytes(&way.nodes))
                .saturating_add(tags_bytes(&way.tags));
        }
        for relation in &self.relations {
            bytes = bytes
                .saturating_add(vec_bytes(&relation.members))
                .saturating_add(tags_bytes(&relation.tags));
            for member in &relation.members {
                bytes = bytes
                    .saturating_add(member.object_type.as_ref().map_or(0, String::capacity))
                    .saturating_add(member.role.as_ref().map_or(0, String::capacity));
            }
        }
        bytes
    }

    pub(crate) fn source_signature(&self) -> Result<String, String> {
        let mut hash = crate::dataset_fingerprint::Records::default();
        hash.add("native-area-source-v1")?;
        // The constructor uses source order. Canonicalize only HashMap keys,
        // not nodes, ways, relation members or their containing arrays.
        let mut add_node =
            |node: &Node| hash.add(("node", node.id, node.lon.to_bits(), node.lat.to_bits()));
        if let Some(mapped) = &self.mapped_nodes {
            let rows = crate::node_store::records(&mapped.map);
            if mapped.order.is_empty() {
                for node in rows {
                    add_node(node)?;
                }
            } else {
                for id in &mapped.order {
                    let i = rows
                        .binary_search_by_key(id, |n| n.id)
                        .map_err(|_| "missing boundary node")?;
                    add_node(&rows[i])?;
                }
            }
        } else {
            for node in &self.nodes {
                add_node(node)?;
            }
        }
        for way in self.way_records() {
            let way = way?;
            let tags: std::collections::BTreeMap<_, _> = way.tags.iter().collect();
            hash.add(("way", way.key, way.id, &way.nodes, tags))?;
        }
        for relation in self.relation_records() {
            let relation = relation?;
            let tags: std::collections::BTreeMap<_, _> = relation.tags.iter().collect();
            hash.add(("relation", relation.id, &relation.members, tags))?;
        }
        Ok(hash.finish())
    }

    pub(crate) fn from_pbf(value: Value) -> Result<Self, String> {
        let source: PbfSource = serde_json::from_value(value).map_err(|e| e.to_string())?;
        // The same separate boundary selection as the Python CLI. Input order
        // and overlapping-extract merge rules are provided by the PBF importer.
        let dir = (crate::runtime_profile::memory_option("FLUSSDIAGRAMME_AREA_ARCHIVE"))
            .then(std::env::temp_dir);
        let mut archive = dir.as_ref().map(|_| Archive::new()).transpose()?;
        let mut data = crate::pbf::read_boundaries(
            source.paths,
            &source.osmium_command,
            dir.as_deref(),
            archive.as_mut(),
        )?;
        if let Some(out) = &mut archive {
            out.finish()?;
        }
        let order = data.order.take().ok_or("missing boundary PBF order")?;
        let (nodes, mapped_nodes) = match data.nodes {
            crate::node_store::Nodes::Packed(_) | crate::node_store::Nodes::Deltas(_) => {
                return Err("unexpected compact boundary dataset".into())
            }
            crate::node_store::Nodes::Mapped(map, _) => {
                let order = if order.nodes.is_sorted() {
                    Vec::new()
                } else {
                    order.nodes
                };
                eprintln!("Rust: mapped boundary nodes: {} bytes", map.len());
                (Vec::new(), Some(BoundaryNodes { map, order }))
            }
            crate::node_store::Nodes::Heap(mut table) => {
                let nodes = order
                    .nodes
                    .into_iter()
                    .map(|id| table.remove(&id).expect("imported node order"))
                    .collect();
                (nodes, None)
            }
        };
        let ways = order
            .ways
            .into_iter()
            .map(|id| Way::from(data.ways.remove(&id).expect("imported way order")))
            .collect();
        let relations = order
            .relations
            .into_iter()
            .map(|id| Relation::from(data.relations.remove(&id).expect("imported relation order")))
            .collect();
        Ok(Self {
            schema_version: 44,
            geos_library: source.geos_library,
            geos_version: source.geos_version,
            nodes,
            mapped_nodes,
            prepared: None,
            archive,
            ways,
            relations,
            mode: Mode::Index,
            coordinates: Vec::new(),
        })
    }
}
fn add_retained_area_estimate(
    bytes: &mut usize,
    ways: impl Iterator<Item = usize>,
    record: &impl Serialize,
) -> Result<(), String> {
    let overflow = "area index estimate overflow";
    let metadata = serde_json::to_vec(record).map_err(|e| e.to_string())?.len();
    *bytes = metadata
        .checked_mul(16)
        .and_then(|n| n.checked_add(2048 + 256))
        .and_then(|n| bytes.checked_add(n))
        .ok_or(overflow)?;
    for count in ways {
        *bytes = count
            .checked_mul(128)
            .and_then(|n| n.checked_add(1024))
            .and_then(|n| bytes.checked_add(n))
            .ok_or(overflow)?;
    }
    Ok(())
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
// Polygonize can emit a shell with intersecting holes. Only repair the
// offending ring group, keeping outer and inner roles independent.
fn union_rings<'a>(
    rings: &Geometry<'a>,
    kind: &str,
    id: i64,
    role: &str,
) -> Result<Geometry<'a>, String> {
    let original = match rings.union() {
        Ok(area) => return Ok(area),
        Err(error) if error.contains("TopologyException") => error,
        Err(error) => return Err(format!("OSM {kind}/{id} ({role}): {error}")),
    };
    let label = format!("OSM {kind}/{id} ({role}): {original}");
    let repaired = rings
        .make_valid()
        .and_then(|fixed| fixed.union())
        .map_err(|error| format!("{label}; repair failed: {error}"))?;
    // MakeValid may return collapsed lines. Never index those as areas.
    if !matches!(repaired.kind()?, 3 | 6) || repaired.empty()? || !repaired.valid()? {
        return Err(format!(
            "{label}; repair did not yield a valid polygonal area"
        ));
    }
    eprintln!("catalogue geometry: repaired {label}");
    Ok(repaired)
}

fn rings<'a>(
    context: &'a Context,
    nodes: &[Node],
    ways: &[Option<Cow<'_, Way>>],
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
            .map(|n| {
                nodes
                    .binary_search_by_key(n, |node| node.id)
                    .ok()
                    .map(|i| [nodes[i].lon, nodes[i].lat])
            })
            .collect::<Option<Vec<_>>>()
        else {
            return Ok(None);
        };
        lines.push(context.line(&coords)?);
    }
    Ok(Some(context.polygonize(&lines)?))
}
// Keep compact metadata in the spatial index. Only matches and the final
// inventory need JSON objects with individually allocated field names.
#[derive(Serialize, Deserialize)]
struct AreaRecord {
    admin_level: Option<String>,
    boundary: Option<String>,
    category: String,
    name: Option<String>,
    object_type: String,
    osm_id: i64,
    wikidata_id: Option<String>,
}

fn record(kind: &str, id: i64, tags: &HashMap<String, String>, category: &str) -> AreaRecord {
    AreaRecord {
        admin_level: tags.get("admin_level").cloned(),
        boundary: tags.get("boundary").cloned(),
        category: category.into(),
        name: tags.get("name").cloned(),
        object_type: kind.into(),
        osm_id: id,
        wikidata_id: tags.get("wikidata").cloned(),
    }
}
// Keep only envelopes in the STRtree when streaming. Exact geometry lives
// in an anonymous file and the decoded cache lasts for one query batch.
struct Polygons<'a> {
    shapes: Vec<Geometry<'a>>,
    archive: Option<std::fs::File>,
    offsets: Vec<u64>,
}
impl<'a> Polygons<'a> {
    fn new(stream: bool) -> Result<Self, String> {
        Ok(Self {
            shapes: Vec::new(),
            archive: stream
                .then(tempfile::tempfile)
                .transpose()
                .map_err(|e| e.to_string())?,
            offsets: vec![0],
        })
    }
    fn push(&mut self, context: &'a Context, polygon: Geometry<'a>) -> Result<(), String> {
        if let Some(file) = &mut self.archive {
            let size = polygon.write_wkb(file)?;
            self.offsets
                .push(self.offsets.last().unwrap() + size as u64);
            let [x, y, u, v] = polygon.bounds()?;
            self.shapes.push(context.line(&[[x, y], [u, v]])?);
        } else {
            self.shapes.push(polygon);
        }
        Ok(())
    }
    fn get<'b>(
        &'b self,
        context: &'a Context,
        id: usize,
        cache: &'b mut HashMap<usize, Geometry<'a>>,
    ) -> Result<&'b Geometry<'a>, String> {
        use std::io::{Read, Seek, SeekFrom};
        let Some(mut file) = self.archive.as_ref() else {
            return Ok(&self.shapes[id]);
        };
        if let std::collections::hash_map::Entry::Vacant(slot) = cache.entry(id) {
            let start = self.offsets[id];
            let mut bytes = vec![0; (self.offsets[id + 1] - start) as usize];
            file.seek(SeekFrom::Start(start))
                .and_then(|_| file.read_exact(&mut bytes))
                .map_err(|e| e.to_string())?;
            slot.insert(context.read(&bytes)?);
        }
        Ok(&cache[&id])
    }
}
fn with_index<T>(
    mut r: Request,
    run: impl for<'a> FnOnce(&'a Context, Vec<AreaRecord>, Polygons<'a>) -> Result<T, String>,
) -> Result<T, String> {
    if r.schema_version != 44 {
        return Err("invalid area schema".into());
    }
    let context = Context::new(&r.geos_library, &r.geos_version)?;
    if let Some(prepared) = r.prepared.take() {
        let (records, polygons) = prepared.restore(&context)?;
        return run(&context, records, polygons);
    }
    r.nodes.sort_unstable_by_key(|n| n.id);
    let nodes = match &r.mapped_nodes {
        Some(mapped) => crate::node_store::records(&mapped.map),
        None => &r.nodes[..],
    };
    if nodes
        .iter()
        .any(|n| !n.lon.is_finite() || !n.lat.is_finite())
        || nodes.windows(2).any(|p| p[0].id == p[1].id)
    {
        return Err("invalid area node".into());
    }
    let mut polygons = Polygons::new(crate::runtime_profile::memory_option(
        "FLUSSDIAGRAMME_AREA_ARCHIVE",
    ))?;
    let mut ways = HashMap::new();
    for w in &r.ways {
        if ways.insert(w.key, w).is_some() {
            return Err("duplicate area way".into());
        }
    }
    let mut relation_ways = HashSet::new();
    let mut areas = Vec::new();
    for rel in r.relation_records() {
        let rel = rel?;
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
            group.push(r.lookup_way(&ways, member_id(m)?)?);
        }
        if outer.is_empty() {
            continue;
        }
        let Some(outer) = rings(&context, nodes, &outer)? else {
            continue;
        };
        if outer.empty()? {
            continue;
        }
        let Some(inner) = rings(&context, nodes, &inner)? else {
            continue;
        };
        let mut polygon = union_rings(&outer, "relation", rel.id, "outer")?;
        if !inner.empty()? {
            polygon = polygon.difference(&union_rings(&inner, "relation", rel.id, "inner")?)?
        }
        if polygon.valid()? && !polygon.empty()? {
            polygons.push(&context, polygon)?;
            areas.push(record("relation", rel.id, &rel.tags, cat));
        }
    }
    for way in r.way_records() {
        let way = way?;
        let Some(cat) = category(&way.tags) else {
            continue;
        };
        if relation_ways.contains(&way.id) {
            continue;
        }
        let Some(rings) = rings(&context, nodes, &[Some(Cow::Borrowed(&way))])? else {
            continue;
        };
        if rings.empty()? || way.nodes.first() != way.nodes.last() {
            continue;
        }
        let polygon = union_rings(&rings, "way", way.id, "outer")?;
        if polygon.valid()? && !polygon.empty()? {
            polygons.push(&context, polygon)?;
            areas.push(record("way", way.id, &way.tags, cat));
        }
    }
    drop(ways);
    drop(r);
    run(&context, areas, polygons)
}
fn query<'a>(
    context: &'a Context,
    records: &[AreaRecord],
    polygons: &Polygons<'a>,
    cache: &mut HashMap<usize, Geometry<'a>>,
    index: &SpatialIndex<'_>,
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
    // STRtree filters by inclusive envelopes only. Exact predicates below still
    // decide holes, boundary-only contact and positive-length interior overlap.
    let candidates = match &target {
        Some(target) => {
            let mut ids = index.query(target)?;
            // Preserve input order for ties in the stable public record sort.
            ids.sort_unstable();
            ids
        }
        None => (0..records.len()).collect(),
    };
    for id in candidates {
        let mut point_match = None;
        if let Some(target) = &target {
            let polygon = polygons.get(context, id, cache)?;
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
                point_match = Some(if polygon.contains(target)? {
                    "interior"
                } else {
                    "boundary"
                });
            }
        }
        // Copy metadata only for actual matches, never for rejected candidates.
        let mut area = serde_json::to_value(&records[id]).map_err(|e| e.to_string())?;
        if let Some(point_match) = point_match {
            area["match"] = json!(point_match);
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
    let mut reply = json!({"schema_version":1,"areas":null});
    reply["areas"] = Value::Array(result);
    Ok(reply)
}
pub fn run() -> Result<Value, String> {
    let request: Request = crate::worker_protocol::read_request().map_err(|e| e.to_string())?;
    let mode = request.mode;
    let coordinates = request.coordinates.clone();
    with_index(request, |context, records, polygons| {
        let index = context.spatial_index(&polygons.shapes)?;
        query(
            context,
            &records,
            &polygons,
            &mut HashMap::new(),
            &index,
            mode,
            coordinates,
        )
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
    pub(crate) fn report(&self, key: &str, schema: u32) -> Result<Value, String> {
        let mut report =
            json!({"schema_version":schema,"key":key,"estimated_bytes":self.bytes,"result":null});
        report["result"] = self.send(Work::Single(Query {
            schema_version: 102,
            mode: Mode::Index,
            coordinates: Vec::new(),
        }))?;
        Ok(report)
    }

    pub(crate) fn start(request: Request, bytes: usize) -> Result<Self, String> {
        if request.mode != Mode::Index || !request.coordinates.is_empty() {
            return Err("area creation requires index mode and no coordinates".into());
        }
        let (sender, receiver) = std::sync::mpsc::channel::<Job>();
        let (ready, started) = std::sync::mpsc::sync_channel(1);
        let thread = std::thread::Builder::new()
            .name("retained-areas".into())
            .spawn(move || {
                let result = with_index(request, |context, records, polygons| {
                    let index = context.spatial_index(&polygons.shapes)?;
                    if ready.send(Ok(())).is_err() {
                        return Ok(());
                    }
                    while let Ok(job) = receiver.recv() {
                        let mut cache = HashMap::new();
                        let result = match job.work {
                            Work::Single(q) => query(
                                context,
                                &records,
                                &polygons,
                                &mut cache,
                                &index,
                                q.mode,
                                q.coordinates,
                            ),
                            Work::Batch(queries) => queries
                                .into_iter()
                                .map(|q| {
                                    query(
                                        context,
                                        &records,
                                        &polygons,
                                        &mut cache,
                                        &index,
                                        q.mode,
                                        q.coordinates,
                                    )
                                })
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
            Ok(Ok(())) => Ok(index),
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

#[cfg(test)]
mod estimate_tests {
    use super::*;

    fn request() -> Request {
        serde_json::from_value(json!({"schema_version":44,"geos_library":"unused",
            "geos_version":"unused","mode":"index","coordinates":[],
            "nodes":[],"relations":[],
            "ways":[{"key":1,"id":1,"nodes":[1,2,3,4,1],
                "tags":{"boundary":"protected_area","name":"Park"}}]}))
        .unwrap()
    }

    #[test]
    fn mapped_boundaries_preserve_source_order_and_last_coordinates() {
        let dir = tempfile::tempdir().unwrap();
        let mut import = crate::node_store::Import::new(Some(dir.path())).unwrap();
        let mut order = Vec::new();
        for (id, lon) in [(7, 0.1), (2, 0.2), (7, 0.3)] {
            if import.push(Node { id, lon, lat: -0.0 }).unwrap() {
                order.push(id);
            }
        }
        let crate::node_store::Nodes::Mapped(map, _) = import.finish().unwrap() else {
            panic!("expected mapped coordinates")
        };
        let mut mapped = request();
        mapped.mapped_nodes = Some(BoundaryNodes { map, order });
        let mut original = request();
        original.nodes = vec![
            Node {
                id: 7,
                lon: 0.3,
                lat: -0.0,
            },
            Node {
                id: 2,
                lon: 0.2,
                lat: -0.0,
            },
        ];
        assert_eq!(
            mapped.source_signature().unwrap(),
            original.source_signature().unwrap()
        );
        original.nodes.reverse();
        assert_ne!(
            mapped.source_signature().unwrap(),
            original.source_signature().unwrap()
        );
        mapped.mapped_nodes.as_mut().unwrap().order.clear();
        assert_eq!(
            mapped.source_signature().unwrap(),
            original.source_signature().unwrap()
        );
    }

    #[test]
    fn unused_source_data_does_not_reserve_retained_polygon_memory() {
        let mut r = request();
        let expected = r.estimated_retained_bytes().unwrap();
        r.nodes = (0..10_000)
            .map(|id| Node {
                id,
                lon: 0.0,
                lat: 0.0,
            })
            .collect();
        r.ways[0].tags.insert("source".into(), "x".repeat(100_000));
        r.ways.push(Way {
            key: 2,
            id: 2,
            nodes: vec![1; 10_000],
            tags: HashMap::new(),
        });
        assert_eq!(r.estimated_retained_bytes().unwrap(), expected);
        let old_input_estimate = serde_json::to_vec(&r).unwrap().len() * 16 + 2 * 1024 * 1024;
        assert!(old_input_estimate > expected * 2);
    }

    #[test]
    fn coordinates_and_published_metadata_increase_reservation() {
        let mut r = request();
        let initial = r.estimated_retained_bytes().unwrap();
        r.ways[0].nodes.extend([5, 6]);
        assert_eq!(r.estimated_retained_bytes().unwrap(), initial + 256);
        r.ways[0]
            .tags
            .insert("name".into(), "longer park name".into());
        assert!(r.estimated_retained_bytes().unwrap() > initial + 256);
    }

    #[test]
    fn shared_relation_ways_are_counted_for_each_polygon() {
        let mut r = request();
        r.relations = serde_json::from_value(json!([
            {"id":10,"tags":{"boundary":"protected_area"},
             "members":[{"object_type":"way","reference":1,"role":"outer"}]},
            {"id":11,"tags":{"boundary":"protected_area"},
             "members":[{"object_type":"way","reference":1,"role":"outer"}]}
        ]))
        .unwrap();
        let two = r.estimated_retained_bytes().unwrap();
        r.relations.pop();
        let one = r.estimated_retained_bytes().unwrap();
        assert_eq!(two - 2 * 1024 * 1024, 2 * (one - 2 * 1024 * 1024));
    }

    #[test]
    fn excluded_admin_levels_only_reserve_base_overhead() {
        let mut r = request();
        for level in ["2", "4"] {
            r.ways[0].tags = HashMap::from([
                ("boundary".into(), "administrative".into()),
                ("admin_level".into(), level.into()),
            ]);
            assert_eq!(r.estimated_retained_bytes().unwrap(), 2 * 1024 * 1024);
        }
    }

    #[test]
    fn area_record_preserves_report_keys_and_missing_tags() {
        let tags = HashMap::from([
            ("name".into(), "Wien".into()),
            ("wikidata".into(), "Q1741".into()),
        ]);
        let area = record("relation", 42, &tags, "city");
        assert_eq!(
            serde_json::to_value(area).unwrap(),
            json!({"object_type":"relation","osm_id":42,"category":"city","name":"Wien",
                   "wikidata_id":"Q1741","admin_level":null,"boundary":null})
        );
    }

    #[test]
    fn estimate_overflow_is_rejected() {
        let mut bytes = usize::MAX;
        assert!(add_retained_area_estimate(&mut bytes, std::iter::empty(), &json!({})).is_err());
    }
}
