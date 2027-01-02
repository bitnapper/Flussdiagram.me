//! Native connected standing-water geometry, grouping, metrics and directed ports.
use crate::geos::{Context, Geometry};
use crate::main_path::{sum, SumMode};
use crate::proj_geod::{Geod, Runtime};
use serde::Deserialize;
use serde_json::{json, Value};
use std::borrow::Cow;
use std::collections::{BTreeMap, HashMap, HashSet};
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Node {
    id: i64,
    lon: Option<f64>,
    lat: Option<f64>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Way<'a> {
    key: i64,
    id: i64,
    nodes: Cow<'a, [i64]>,
    tags: WayTags<'a>,
}

#[derive(Deserialize)]
#[serde(from = "Value")]
enum WayTags<'a> {
    Inline(Value),
    Regional(&'a crate::raw::Tags),
}
impl From<Value> for WayTags<'_> {
    fn from(tags: Value) -> Self {
        Self::Inline(tags)
    }
}
impl WayTags<'_> {
    fn json(&self) -> Result<Cow<'_, Value>, String> {
        match self {
            Self::Inline(tags) => Ok(Cow::Borrowed(tags)),
            Self::Regional(tags) => serde_json::to_value(tags)
                .map(Cow::Owned)
                .map_err(|e| e.to_string()),
        }
    }
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Member {
    object_type: Option<String>,
    reference: Option<i64>,
    role: Option<String>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Relation {
    id: i64,
    tags: Value,
    members: Vec<Member>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request<'a> {
    schema_version: u32,
    mode: String,
    geos_library: String,
    geos_version: String,
    #[serde(default)]
    geodesic_runtime: Option<Runtime>,
    #[serde(default)]
    sum_mode: Option<SumMode>,
    #[serde(default)]
    nodes: Vec<Node>,
    #[serde(default)]
    ways: Vec<Way<'a>>,
    #[serde(default)]
    relations: Vec<Relation>,
    #[serde(default)]
    catalogue: Value,
    #[serde(default)]
    successful_ids: Vec<String>,
    #[serde(default)]
    model: Value,
    #[serde(default)]
    geometry: Value,
    #[serde(default)]
    rivers: Vec<Value>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct RetainedRequest {
    #[serde(default)]
    diagnostics: bool,
    schema_version: u32,
    mode: String,
    geos_library: String,
    geos_version: String,
    geodesic_runtime: Runtime,
    sum_mode: SumMode,
    catalogue: Value,
    successful_ids: Vec<String>,
}

/// Build the existing preparation input directly from the immutable source.
/// Selection is shared with the publication export; extra model-path nodes
/// cannot affect standing-water preparation and need not be read from files.
pub(super) fn prepare_retained(data: &crate::pbf::Imported, value: Value) -> Result<Value, String> {
    let r: RetainedRequest = serde_json::from_value(value).map_err(|e| e.to_string())?;
    prepare_inputs(data, r, None, None)
}

/// Anonymous scratch file, owned only for the lifetime of the waterbody plan.
/// The index keeps byte ranges, never a region-sized GeoJSON buffer.
pub(crate) struct CompactGeometry {
    file: std::cell::RefCell<std::fs::File>,
    spans: HashMap<String, (u64, usize)>,
    peak_geometry: usize,
}

impl CompactGeometry {
    pub(crate) fn new(staging: &std::path::Path) -> Result<Self, String> {
        let file = tempfile::tempfile_in(staging)
            .map_err(|e| format!("create river geometry file: {e}"))?;
        Ok(Self {
            file: file.into(),
            spans: HashMap::new(),
            peak_geometry: 0,
        })
    }

    fn insert(&mut self, id: String, geometry: &Value) -> Result<(), String> {
        use std::io::{Seek, SeekFrom, Write};
        if self.spans.contains_key(&id) {
            return Err("duplicate native river geometry".into());
        }
        let bytes = serde_json::to_vec(geometry).map_err(|e| e.to_string())?;
        let file = self.file.get_mut();
        let start = file.seek(SeekFrom::End(0)).map_err(|e| e.to_string())?;
        file.write_all(&bytes)
            .map_err(|e| format!("write river geometry {id}: {e}"))?;
        self.spans.insert(id, (start, bytes.len()));
        self.peak_geometry = self.peak_geometry.max(bytes.len());
        Ok(())
    }

    fn connection_bytes(&self, record: &Value) -> Result<usize, String> {
        let connections = record["model"]["connections"]
            .as_array()
            .ok_or("missing waterbody connections")?;
        connections.iter().try_fold(0usize, |total, connection| {
            let id = connection["river_id"]
                .as_str()
                .ok_or("missing connection identity")?;
            total
                .checked_add(self.spans.get(id).map_or(0, |span| span.1))
                .ok_or_else(|| "waterbody geometry size overflow".to_string())
        })
    }

    pub(crate) fn working_bytes(&self) -> Option<usize> {
        // Include spare buckets, key allocations and the largest set of
        // geometries held while resolving one waterbody’s ports.
        // The remaining coordinates live in the scratch file.
        let bucket = std::mem::size_of::<(String, (u64, usize))>() + 1;
        let table = self.spans.capacity().checked_mul(bucket * 2)?;
        let index = self
            .spans
            .keys()
            .try_fold(table, |n, id| n.checked_add(id.capacity()))?;
        index.checked_add(self.peak_geometry.checked_mul(16)?)
    }

    pub(crate) fn get(&self, id: &str) -> Result<Option<Value>, String> {
        use std::io::{Read, Seek, SeekFrom};
        let Some(&(start, len)) = self.spans.get(id) else {
            return Ok(None);
        };
        let mut bytes = vec![0; len];
        let mut file = self.file.borrow_mut();
        file.seek(SeekFrom::Start(start))
            .and_then(|_| file.read_exact(&mut bytes))
            .map_err(|e| format!("read river geometry {id}: {e}"))?;
        serde_json::from_slice(&bytes)
            .map(Some)
            .map_err(|e| format!("decode river geometry {id}: {e}"))
    }
}

// Keep recently used lines for neighboring polygons. The budget measures
// serialized geometry bytes, not GEOS allocation sizes. A single oversized
// line may exceed it until the next miss.
#[derive(Default)]
struct RiverLines<'a> {
    geometries: HashMap<usize, Geometry<'a>>,
    queue: std::collections::VecDeque<(usize, usize)>,
    bytes: usize,
}

impl<'a> RiverLines<'a> {
    fn get(
        &mut self,
        ctx: &'a Context,
        file: &CompactGeometry,
        position: usize,
        id: &str,
    ) -> Result<&Geometry<'a>, String> {
        const LIMIT: usize = 8 * 1024 * 1024;
        if !self.geometries.contains_key(&position) {
            let &(_, size) = file.spans.get(id).ok_or("missing native river geometry")?;
            while self.bytes > LIMIT.saturating_sub(size) {
                let Some((old, n)) = self.queue.pop_front() else {
                    break;
                };
                self.geometries.remove(&old);
                self.bytes -= n;
            }
            let value = file.get(id)?.ok_or("missing native river geometry")?;
            self.geometries.insert(position, ctx.read_geojson(&value)?);
            self.queue.push_back((position, size));
            self.bytes += size;
        }
        Ok(&self.geometries[&position])
    }
}

// Keep only the fields used for connectivity. Native geometry lives in
// CompactGeometry, so its envelope is sufficient until a polygon hits it.
struct ConnectedRiver {
    id: String,
    name: Value,
    ways: Vec<i64>,
    geometry: Value,
}

impl ConnectedRiver {
    fn from_feature(
        mut f: Value,
        id: String,
        bounds: Option<&mut Vec<[f64; 4]>>,
    ) -> Result<Self, String> {
        let props = &f["properties"];
        let name = props["name"].clone();
        let ids = props["osm_way_ids"].as_array().into_iter().flatten();
        let ways = if let Some(bounds) = bounds {
            bounds.push(serde_json::from_value(f["bbox"].clone()).map_err(|e| e.to_string())?);
            ids.map(|id| id.as_i64().ok_or("invalid connected river way ID"))
                .collect::<Result<_, _>>()?
        } else {
            // Schema 54 accepts unbounded features and ignores non-integer IDs.
            ids.filter_map(Value::as_i64).collect()
        };
        Ok(Self {
            id,
            name,
            ways,
            geometry: f["geometry"].take(),
        })
    }
}

fn selected_rivers(
    mut catalogue: Value,
    successful: &[String],
    mut bounds: Option<&mut Vec<[f64; 4]>>,
) -> Result<Vec<ConnectedRiver>, String> {
    let selected: HashSet<_> = successful.iter().map(String::as_str).collect();
    let Value::Array(features) = catalogue
        .get_mut("features")
        .ok_or("invalid connected catalogue")?
        .take()
    else {
        return Err("invalid connected catalogue".into());
    };
    let mut rivers = Vec::new();
    for f in features {
        if let Ok(id) = identity(&f["properties"]) {
            if selected.contains(id) && truth(&f["geometry"]) {
                let id = id.to_owned();
                rivers.push(ConnectedRiver::from_feature(f, id, bounds.as_deref_mut())?);
            }
        }
    }
    Ok(rivers)
}

pub(super) fn prepare_native(
    data: &crate::pbf::Imported,
    groups: Option<&crate::raw::SavedGroups>,
    value: Value,
    fallback: &mut CompactGeometry,
    emit: &mut dyn FnMut(&Value) -> Result<(), String>,
) -> Result<Value, String> {
    let r: RetainedRequest = serde_json::from_value(value).map_err(|e| e.to_string())?;
    let phase = crate::worker_protocol::FinalizationPhase::start("waterbody_catalogue");
    let selected: HashSet<_> = r.successful_ids.iter().map(String::as_str).collect();
    let mut rivers = Vec::new();
    let mut bounds = Vec::new();
    crate::raw::visit_publication(
        data,
        groups,
        |id| selected.contains(id),
        |_| true,
        |mut f| {
            if truth(&f["geometry"]) {
                let id = identity(&f["properties"])?.to_owned();
                fallback.insert(id.clone(), &f["geometry"].take())?;
                rivers.push(ConnectedRiver::from_feature(f, id, Some(&mut bounds))?);
            }
            Ok(())
        },
    )?;
    phase.complete();
    drop(selected);
    // Unresolved connections can retain several fallback geometries until
    // the last river of the current waterbody has been inspected.
    let mut peak = fallback.peak_geometry;
    let prepared = prepare_inputs(
        data,
        r,
        Some((fallback, rivers, bounds)),
        Some(&mut |record| {
            peak = peak.max(fallback.connection_bytes(record)?);
            emit(record)
        }),
    )?;
    fallback.peak_geometry = peak;
    Ok(prepared)
}

type NativeRivers<'a> = (&'a CompactGeometry, Vec<ConnectedRiver>, Vec<[f64; 4]>);

type RecordEmitter<'a> = dyn FnMut(&Value) -> Result<(), String> + 'a;

fn prepare_inputs(
    data: &crate::pbf::Imported,
    mut r: RetainedRequest,
    native: Option<NativeRivers<'_>>,
    emit: Option<&mut RecordEmitter<'_>>,
) -> Result<Value, String> {
    if r.schema_version != 109 || r.mode != "prepare" {
        return Err("retained standing-water preparation requires schema 109".into());
    }
    let phase = r
        .diagnostics
        .then(|| crate::worker_protocol::FinalizationPhase::start("waterbody_inputs"));
    let (compact, rivers, bounds) = match native {
        Some((file, rivers, bounds)) => (Some(file), rivers, bounds),
        None => {
            let mut bounds = Vec::new();
            let rivers = selected_rivers(r.catalogue.take(), &r.successful_ids, Some(&mut bounds))?;
            (None, rivers, bounds)
        }
    };
    let river_ways = rivers
        .iter()
        .flat_map(|river| river.ways.iter().copied())
        .collect();
    let nodes = Vec::new();
    let mut ways = Vec::new();
    let mut relations = Vec::new();
    if !rivers.is_empty() {
        let selection = crate::regional_records::waterbody_selection(data, river_ways, &bounds)?;
        // River connectivity reads the original ways. Only polygon members
        // and closed area candidates need geometry preparation records.
        let members: HashSet<_> = selection
            .relation_ids
            .iter()
            .flat_map(|id| &data.relations[id].members)
            .filter(|m| m.kind == "way")
            .filter_map(|m| m.r#ref)
            .collect();
        for id in selection.way_ids {
            let w = &data.ways[&id];
            if !members.contains(&id)
                && (w.nodes.len() < 4
                    || w.nodes.first() != w.nodes.last()
                    || (crate::raw::tag(&w.tags, "natural") != "water"
                        && crate::raw::tag(&w.tags, "landuse") != "reservoir"))
            {
                continue;
            }
            ways.push(Way {
                key: id,
                id: w.id,
                nodes: Cow::Borrowed(&w.nodes),
                tags: WayTags::Regional(&w.tags),
            });
        }
        for id in selection.relation_ids {
            let rel = &data.relations[&id];
            relations.push(Relation {
                id: rel.id,
                tags: serde_json::to_value(&rel.tags).map_err(|e| e.to_string())?,
                members: rel
                    .members
                    .iter()
                    .map(|m| Member {
                        object_type: Some(m.kind.clone()),
                        reference: m.r#ref,
                        role: m.role.clone(),
                    })
                    .collect(),
            });
        }
    }
    let request = Request {
        schema_version: 54,
        mode: "prepare".into(),
        geos_library: r.geos_library,
        geos_version: r.geos_version,
        geodesic_runtime: Some(r.geodesic_runtime),
        sum_mode: Some(r.sum_mode),
        nodes,
        ways,
        relations,
        catalogue: Value::Null,
        successful_ids: r.successful_ids,
        model: Value::Null,
        geometry: Value::Null,
        rivers: Vec::new(),
    };
    let ctx = Context::new(&request.geos_library, &request.geos_version)?;
    if let Some(phase) = phase {
        phase.complete();
    }
    prepare(
        request,
        &ctx,
        r.diagnostics,
        Some(data),
        rivers,
        compact.map(|file| (file, bounds)),
        emit,
    )
}
fn truth(v: &Value) -> bool {
    match v {
        Value::Null => false,
        Value::Bool(v) => *v,
        Value::String(v) => !v.is_empty(),
        Value::Array(v) => !v.is_empty(),
        Value::Object(v) => !v.is_empty(),
        Value::Number(v) => v.as_f64() != Some(0.),
    }
}
pub(super) fn standing_kind(
    natural: &str,
    landuse: &str,
    water: &str,
    waterway: &str,
) -> Option<&'static str> {
    if waterway == "riverbank" || natural != "water" && landuse != "reservoir" {
        return None;
    }
    match water {
        "" if landuse == "reservoir" => Some("reservoir"),
        "" | "water" => Some("water"),
        "lake" => Some("lake"),
        "pond" => Some("pond"),
        "reservoir" => Some("reservoir"),
        "basin" => Some("basin"),
        _ => None,
    }
}

fn kind(tags: &Value) -> Option<&'static str> {
    standing_kind(
        tags["natural"].as_str().unwrap_or_default(),
        tags["landuse"].as_str().unwrap_or_default(),
        if truth(&tags["water"]) {
            tags["water"].as_str()?
        } else {
            ""
        },
        tags["waterway"].as_str().unwrap_or_default(),
    )
}
fn identity(props: &Value) -> Result<&str, String> {
    (if truth(&props["river_id"]) {
        &props["river_id"]
    } else {
        &props["wikidata_id"]
    })
    .as_str()
    .ok_or("missing connected river identity".into())
}
fn qid(value: &Value) -> Result<Option<&str>, String> {
    let s = value
        .as_str()
        .ok_or("waterbody wikidata must be a string")?;
    Ok(s.strip_prefix('Q')
        .filter(|n| {
            n.starts_with(['1', '2', '3', '4', '5', '6', '7', '8', '9'])
                && n.bytes().all(|b| b.is_ascii_digit())
        })
        .map(|_| s))
}
fn rings<'a>(
    ctx: &'a Context,
    nodes: &HashMap<i64, [f64; 2]>,
    ways: &[&Way],
) -> Result<Option<Geometry<'a>>, String> {
    let mut lines = Vec::new();
    for way in ways {
        if way.nodes.len() < 2 {
            return Ok(None);
        }
        let Some(coords) = way
            .nodes
            .iter()
            .map(|id| nodes.get(id).copied())
            .collect::<Option<Vec<_>>>()
        else {
            return Ok(None);
        };
        lines.push(ctx.line(&coords)?);
    }
    Ok(Some(ctx.polygonize(&lines)?))
}
fn relation_polygon<'a>(
    ctx: &'a Context,
    nodes: &HashMap<i64, [f64; 2]>,
    ways: &HashMap<i64, &Way>,
    rel: &Relation,
) -> Result<Option<Geometry<'a>>, String> {
    let (mut outer, mut inner) = (Vec::new(), Vec::new());
    for m in &rel.members {
        if m.object_type.as_deref() != Some("way") {
            return Ok(None);
        }
        let role = m
            .role
            .as_deref()
            .filter(|s| !s.is_empty())
            .unwrap_or("outer");
        if role != "outer" && role != "inner" {
            continue;
        }
        let Some(way) = m.reference.and_then(|id| ways.get(&id)) else {
            return Ok(None);
        };
        if role == "outer" {
            outer.push(*way)
        } else {
            inner.push(*way)
        }
    }
    if outer.is_empty() {
        return Ok(None);
    }
    let Some(outer) = rings(ctx, nodes, &outer)? else {
        return Ok(None);
    };
    let Some(inner) = rings(ctx, nodes, &inner)? else {
        return Ok(None);
    };
    if outer.empty()? {
        return Ok(None);
    }
    let mut polygon = outer.union()?;
    if !inner.empty()? {
        polygon = polygon.difference(&inner.union()?)?;
    }
    Ok((polygon.valid()? && !polygon.empty()?).then_some(polygon))
}
fn area(polygon: &Geometry<'_>, geod: &Geod, mode: &SumMode) -> Result<f64, String> {
    let parts = if polygon.kind()? == 6 {
        polygon.parts()?
    } else {
        vec![polygon.clone_owned()?]
    };
    let mut areas = Vec::new();
    for part in parts {
        let mut a = 0.;
        for ring in part.oriented()?.polygon_rings()? {
            a += geod.area(&ring)?;
        }
        areas.push(a.abs());
    }
    Ok(sum(areas.into_iter(), mode))
}
fn geo_length(g: &Geometry<'_>, geod: &Geod) -> Result<f64, String> {
    let mut length = 0.;
    if matches!(g.kind()?, 1 | 2) {
        for p in g.coordinates()?.windows(2) {
            length += geod.distance(p[0][0], p[0][1], p[1][0], p[1][1])?;
        }
    } else {
        for p in g.parts()? {
            length += geo_length(&p, geod)?;
        }
    }
    Ok(length)
}
type PolygonData<'a> = (Geometry<'a>, Value, BTreeMap<String, Value>);

// The native build visits polygons in source order but emits groups in ID
// order. Keep only the file ranges between the two passes.
enum PolygonPart<'a> {
    Inline(Box<PolygonData<'a>>),
    Stored {
        offset: u64,
        wkb_len: usize,
        json_len: usize,
    },
}

impl<'a> PolygonPart<'a> {
    fn save(file: Option<&mut std::fs::File>, data: PolygonData<'a>) -> Result<Self, String> {
        use std::io::{Seek, Write};
        let Some(file) = file else {
            return Ok(Self::Inline(Box::new(data)));
        };
        let (polygon, object, connections) = data;
        let offset = file.stream_position().map_err(|e| e.to_string())?;
        let wkb_len = polygon.write_wkb(file)?;
        let metadata = serde_json::to_vec(&(object, connections)).map_err(|e| e.to_string())?;
        file.write_all(&metadata).map_err(|e| e.to_string())?;
        Ok(Self::Stored {
            offset,
            wkb_len,
            json_len: metadata.len(),
        })
    }

    fn load(
        self,
        file: Option<&mut std::fs::File>,
        ctx: &'a Context,
    ) -> Result<PolygonData<'a>, String> {
        use std::io::{Read, Seek, SeekFrom};
        match self {
            Self::Inline(data) => Ok(*data),
            Self::Stored {
                offset,
                wkb_len,
                json_len,
            } => {
                let file = file.ok_or("missing waterbody polygon file")?;
                let mut bytes = vec![
                    0;
                    wkb_len
                        .checked_add(json_len)
                        .ok_or("waterbody part size overflow")?
                ];
                file.seek(SeekFrom::Start(offset))
                    .and_then(|_| file.read_exact(&mut bytes))
                    .map_err(|e| format!("reading waterbody polygon: {e}"))?;
                let (wkb, metadata) = bytes.split_at(wkb_len);
                let (object, connections) =
                    serde_json::from_slice(metadata).map_err(|e| e.to_string())?;
                Ok((ctx.read(wkb)?, object, connections))
            }
        }
    }
}

struct Group<'a> {
    qid: Option<String>,
    kind: String,
    name: Value,
    parts: Vec<PolygonPart<'a>>,
}
fn prepare(
    r: Request,
    ctx: &Context,
    diagnostics: bool,
    source: Option<&crate::pbf::Imported>,
    rivers: Vec<ConnectedRiver>,
    compact: Option<(&CompactGeometry, Vec<[f64; 4]>)>,
    emit: Option<&mut RecordEmitter<'_>>,
) -> Result<Value, String> {
    let selected: HashSet<_> = r.successful_ids.iter().map(String::as_str).collect();
    if rivers.is_empty() {
        return Ok(json!({"records":[],"findings":[],"fallback":{}}));
    }
    let phase = diagnostics
        .then(|| crate::worker_protocol::FinalizationPhase::start("waterbody_geometry_index"));
    // GEOS indexes the envelope only. Native catalogue bounds are computed
    // from the same segments stored in CompactGeometry, including flat bounds.
    let lines = if let Some((_, bounds)) = &compact {
        bounds
            .iter()
            .map(|&[x0, y0, x1, y1]| ctx.line(&[[x0, y0], [x1, y1]]))
            .collect::<Result<Vec<_>, _>>()?
    } else {
        rivers
            .iter()
            .map(|river| ctx.read_geojson(&river.geometry))
            .collect::<Result<Vec<_>, _>>()?
    };
    let compact = compact.map(|(file, _)| file);
    let mut loaded = RiverLines::default();
    let index = ctx.spatial_index(&lines)?;
    let ways = r.ways.iter().map(|w| (w.key, w)).collect::<HashMap<_, _>>();
    if ways.len() != r.ways.len() {
        return Err("duplicate connected way keys".into());
    }
    let mut known = HashSet::new();
    let mut nodes = HashMap::new();
    for n in &r.nodes {
        if !known.insert(n.id) {
            return Err("duplicate connected node keys".into());
        }
        if let (Some(lon), Some(lat)) = (n.lon, n.lat) {
            nodes.insert(n.id, [lon, lat]);
        }
    }
    let mut members: HashSet<i64> = HashSet::new();
    let mut candidates = Vec::new();
    for (position, rel) in r.relations.iter().enumerate() {
        if let Some(k) = kind(&rel.tags).filter(|_| rel.tags["type"] == "multipolygon") {
            let ids = rel
                .members
                .iter()
                .filter(|m| m.object_type.as_deref() == Some("way"))
                .map(|m| m.reference.ok_or("invalid area reference"))
                .collect::<Result<HashSet<_>, _>>()?;
            members.extend(&ids);
            candidates.push((true, position, ids, k));
        }
    }
    for (position, way) in r.ways.iter().enumerate() {
        if members.contains(&way.id) || way.nodes.len() < 4 || way.nodes.first() != way.nodes.last()
        {
            continue;
        }
        if let Some(k) = kind(way.tags.json()?.as_ref()) {
            candidates.push((false, position, HashSet::from([way.id]), k));
        }
    }
    if let Some(phase) = phase {
        phase.complete();
    }
    let phase =
        diagnostics.then(|| crate::worker_protocol::FinalizationPhase::start("waterbody_polygons"));
    let mut archive = compact
        .map(|_| tempfile::tempfile())
        .transpose()
        .map_err(|e| format!("creating waterbody polygon file: {e}"))?;
    let mut groups: BTreeMap<String, Group<'_>> = BTreeMap::new();
    let mut findings = Vec::new();
    for (relation, position, ids, k) in candidates {
        if ids.is_empty() || ids.iter().any(|id| !ways.contains_key(id)) {
            continue;
        }
        let node_ids = ids
            .iter()
            .flat_map(|id| ways[id].nodes.iter().copied())
            .collect::<HashSet<_>>();
        let mut local = HashMap::new();
        let nodes = if let Some(data) = source {
            if node_ids.is_empty() {
                continue;
            }
            let mut missing = false;
            for id in &node_ids {
                let Some(n) = data.nodes.get(id) else {
                    missing = true;
                    break;
                };
                if n.lon.is_finite() && n.lat.is_finite() {
                    local.insert(*id, [n.lon, n.lat]);
                }
            }
            if missing {
                continue;
            }
            &local
        } else {
            &nodes
        };
        if node_ids.is_empty() || (source.is_none() && !node_ids.is_subset(&known)) {
            continue;
        }
        let way_tags;
        let (object_type, id, tags) = if relation {
            let obj = &r.relations[position];
            ("relation", obj.id, &obj.tags)
        } else {
            let obj = &r.ways[position];
            way_tags = obj.tags.json()?;
            ("way", obj.id, way_tags.as_ref())
        };
        let note = |code: &str, detail: &str| json!({"code":code,"object_type":object_type,"osm_id":id,"name":tags["name"],"detail":detail});
        if node_ids.iter().any(|n| !nodes.contains_key(n)) {
            findings.push(note(
                "nonfinite_waterbody_coordinates",
                "Wasserfläche übersprungen: nicht endliche Knotenkoordinaten",
            ));
            continue;
        }
        let coords = node_ids.iter().map(|n| nodes[n]).collect::<Vec<_>>();
        let bbox = [
            coords.iter().map(|p| p[0]).fold(f64::INFINITY, f64::min),
            coords.iter().map(|p| p[1]).fold(f64::INFINITY, f64::min),
            coords
                .iter()
                .map(|p| p[0])
                .fold(f64::NEG_INFINITY, f64::max),
            coords
                .iter()
                .map(|p| p[1])
                .fold(f64::NEG_INFINITY, f64::max),
        ];
        let cell = ctx.polygon(&[
            [bbox[2], bbox[1]],
            [bbox[2], bbox[3]],
            [bbox[0], bbox[3]],
            [bbox[0], bbox[1]],
            [bbox[2], bbox[1]],
        ])?;
        let nearby = index.query(&cell)?;
        if nearby.is_empty() {
            continue;
        }
        let polygon = if relation {
            relation_polygon(ctx, nodes, &ways, &r.relations[position])
        } else {
            let way = &r.ways[position];
            let coords = way
                .nodes
                .iter()
                .map(|n| {
                    nodes
                        .get(n)
                        .copied()
                        .ok_or("missing waterbody point".into())
                })
                .collect::<Result<Vec<_>, String>>()?;
            ctx.polygon(&coords).map(Some)
        };
        let polygon = match polygon {
            Ok(Some(p)) => p,
            Ok(None) => continue,
            Err(e) => {
                let detail = ctx.error_detail();
                findings.push(note(
                    "waterbody_geometry_error",
                    if detail.is_empty() { &e } else { &detail },
                ));
                continue;
            }
        };
        if polygon.empty()? || !polygon.valid()? || !matches!(polygon.kind()?, 3 | 6) {
            continue;
        }
        let mut connections = BTreeMap::new();
        for position in nearby {
            let line = match compact {
                Some(file) => loaded.get(ctx, file, position, &rivers[position].id)?,
                None => &lines[position],
            };
            let intersection = polygon.intersection(line)?;
            if intersection.empty()? {
                continue;
            }
            let river = &rivers[position];
            if intersection.length()? <= 0.
                && !river
                    .ways
                    .iter()
                    .copied()
                    .filter_map(|id| match source {
                        Some(data) => data.ways.get(&id).map(|w| w.nodes.as_slice()),
                        None => ways.get(&id).map(|w| w.nodes.as_ref()),
                    })
                    .flatten()
                    .any(|id| node_ids.contains(id))
            {
                continue;
            }
            let rid = river.id.as_str();
            let name = if truth(&river.name) {
                river.name.clone()
            } else {
                json!(rid)
            };
            connections.insert(rid.to_owned(), json!({"river_id":rid,"name":name}));
        }
        if connections.is_empty() {
            continue;
        }
        let q = qid(tags.get("wikidata").unwrap_or(&json!("")))?.map(str::to_owned);
        let identity = q
            .as_deref()
            .filter(|q| !selected.contains(q))
            .map(str::to_owned)
            .unwrap_or_else(|| format!("{}{id}", if relation { "R" } else { "W" }));
        // The OSM fallback may itself be the ID of a rendered waterway.
        // Keep its diagram and never publish a second page under the same ID.
        if selected.contains(identity.as_str()) {
            continue;
        }
        let group = groups.entry(identity).or_insert_with(|| Group {
            qid: q,
            kind: k.to_owned(),
            name: if truth(&tags["name"]) {
                tags["name"].clone()
            } else if truth(&tags["name:de"]) {
                tags["name:de"].clone()
            } else {
                json!(format!("{k} ({object_type}/{id})"))
            },
            parts: Vec::new(),
        });
        let object = json!({"object_type":object_type,"osm_id":id,"tags":tags,"roles":["main"]});
        group.parts.push(PolygonPart::save(
            archive.as_mut(),
            (polygon, object, connections),
        )?);
    }
    if let Some(phase) = phase {
        phase.complete();
    }
    drop(index);
    drop(lines);
    drop(loaded);
    drop(ways);
    drop(members);
    drop(r.ways);
    drop(r.relations);
    drop(selected);
    drop(r.successful_ids);
    let mut fallback = serde_json::Map::new();
    if compact.is_some() {
        drop(rivers);
    } else {
        fallback.extend(rivers.into_iter().map(|river| (river.id, river.geometry)));
    }
    let phase = diagnostics
        .then(|| crate::worker_protocol::FinalizationPhase::start("waterbody_union_metrics"));
    let geod = r
        .geodesic_runtime
        .ok_or("missing standing-water geodesic runtime")?
        .open()?;
    let mode = r.sum_mode.as_ref().ok_or("missing sum mode")?;
    let mut emit = emit;
    let mut records = Vec::new();
    for (id, group) in groups {
        let mut polygons = Vec::with_capacity(group.parts.len());
        let mut objects = Vec::with_capacity(group.parts.len());
        let mut links = BTreeMap::new();
        for part in group.parts {
            let (polygon, object, connections) = part.load(archive.as_mut(), ctx)?;
            polygons.push(polygon);
            objects.push(object);
            links.extend(connections);
        }
        let polygon = ctx.collection(7, &polygons)?.union()?;
        drop(polygons);
        let connections = links.into_values().collect::<Vec<_>>();
        let bbox = polygon.bounds()?;
        let geometry = polygon.geojson()?;
        let model = json!({"entity_kind":"waterbody","river_id":id,"wikidata_id":group.qid,"name":group.name,"waterbody_kind":group.kind,"area_m2":area(&polygon,&geod,mode)?,"perimeter_m":geo_length(&polygon.boundary()?,&geod)?,"connections":connections,"metadata":{"osm_objects":objects},"events":[],"branches":[],"passages":[],"source_branches":[]});
        let mut relations = objects
            .iter()
            .filter(|o| o["object_type"] == "relation")
            .map(|o| o["osm_id"].as_i64().unwrap())
            .collect::<Vec<_>>();
        relations.sort();
        let mut ways = objects
            .iter()
            .filter(|o| o["object_type"] == "way")
            .map(|o| o["osm_id"].as_i64().unwrap())
            .collect::<Vec<_>>();
        ways.sort();
        let props = json!({"entity_kind":"waterbody","feature_type":"waterbody","river_id":id,"wikidata_id":group.qid,"name":group.name,"diagram_available":true,"detail_available":true,"geometry_complete":true,"waterway_types":[group.kind],"osm_relation_ids":relations,"osm_way_ids":ways});
        let feature =
            json!({"type":"Feature","id":id,"bbox":bbox,"geometry":geometry,"properties":props});
        let record = json!({"model":model,"feature":feature,"geojson":{"type":"FeatureCollection","schema_version":2,"bbox":bbox,"features":[feature]}});
        if let Some(send) = emit.as_mut() {
            send(&record)?;
        } else {
            records.push(record);
        }
    }
    if let Some(phase) = phase {
        phase.complete();
    }
    let mut result = json!({"records":null,"findings":null,"fallback":null});
    result["records"] = Value::Array(records);
    result["findings"] = Value::Array(findings);
    result["fallback"] = Value::Object(fallback);
    Ok(result)
}
fn contacts<'a>(g: &Geometry<'a>) -> Result<Vec<(Geometry<'a>, bool)>, String> {
    if g.empty()? {
        return Ok(vec![]);
    }
    match g.kind()? {
        0 => Ok(vec![(g.clone_owned()?, false)]),
        1 => Ok(vec![(g.interpolate(g.length()? * 0.5)?, true)]),
        _ => {
            let mut points = Vec::new();
            for p in g.parts()? {
                points.extend(contacts(&p)?);
            }
            Ok(points)
        }
    }
}
fn same_body(value: &Value, objects: &HashSet<(String, i64)>) -> bool {
    truth(value)
        && value["object_type"]
            .as_str()
            .zip(value["osm_id"].as_i64())
            .is_some_and(|(kind, id)| objects.contains(&(kind.into(), id)))
}
fn rank_shore_ports(
    ctx: &Context,
    polygon: &Geometry<'_>,
    ports: &mut [Value],
) -> Result<(), String> {
    if ports.is_empty() {
        return Ok(());
    }
    let parts = if polygon.kind()? == 3 {
        vec![polygon.clone_owned()?]
    } else {
        polygon.parts()?
    };
    let mut rings = Vec::new();
    for part in parts {
        let Some(mut points) = part.polygon_rings()?.into_iter().next() else {
            continue;
        };
        points.pop();
        let Some((start, origin)) = points
            .iter()
            .copied()
            .enumerate()
            .min_by(|(_, a), (_, b)| a[0].total_cmp(&b[0]).then_with(|| a[1].total_cmp(&b[1])))
        else {
            continue;
        };
        points.rotate_left(start);
        points.push(origin);
        let area: f64 = points
            .windows(2)
            .map(|p| {
                (p[0][0] - origin[0]) * (p[1][1] - origin[1])
                    - (p[1][0] - origin[0]) * (p[0][1] - origin[1])
            })
            .sum();
        if area > 0. {
            points.reverse();
        }
        rings.push(ctx.line(&points)?);
    }
    let mut stations = Vec::new();
    let mut components = HashSet::new();
    for (index, port) in ports.iter_mut().enumerate() {
        port["shore_order"] = Value::Null;
        if port["evidence"] == "boundary_overlap" {
            continue;
        }
        let xy = [port["lon"].as_f64().unwrap(), port["lat"].as_f64().unwrap()];
        let point = ctx.point(xy)?;
        let mut matches = Vec::new();
        for (component, ring) in rings.iter().enumerate() {
            let near = ring.nearest(&point)?;
            if (near[0] - xy[0]).hypot(near[1] - xy[1]) <= 1e-9 {
                matches.push((component, ring));
            }
        }
        if let [(component, ring)] = matches.as_slice() {
            components.insert(*component);
            stations.push((ring.project(&point)?, index));
        }
    }
    if components.len() == 1 {
        stations.sort_by(|a, b| a.0.total_cmp(&b.0));
        let mut group = 0;
        let mut previous = None;
        for (rank, (position, index)) in stations.into_iter().enumerate() {
            if previous != Some(position) {
                group = rank;
            }
            ports[index]["shore_order"] = json!(group);
            previous = Some(position);
        }
    }
    Ok(())
}
pub(super) fn publication_ports(
    waterbody: Value,
    geometry: Value,
    rivers: impl Iterator<Item = Result<Value, String>>,
    ctx: &Context,
) -> Result<Value, String> {
    let polygon = ctx.read_geojson(&geometry)?;
    let boundary = polygon.boundary()?;
    let center = polygon.centroid()?.coordinates()?[0];
    let mut ports = Vec::<Value>::new();
    let objects = waterbody["metadata"]["osm_objects"]
        .as_array()
        .ok_or("missing waterbody objects")?
        .iter()
        .map(|o| {
            Ok((
                o["object_type"]
                    .as_str()
                    .ok_or("invalid object type")?
                    .to_owned(),
                o["osm_id"].as_i64().ok_or("invalid object id")?,
            ))
        })
        .collect::<Result<HashSet<_>, String>>()?;
    let mut unresolved = Vec::new();
    for river in rivers {
        let mut river = river?;
        let connection = &river["connection"];
        let model = &river["model"];
        for f in river["geojson"]["features"]
            .as_array()
            .ok_or("invalid river features")?
        {
            if f["properties"]["feature_type"] != "main_stem" {
                continue;
            }
            let line = ctx.read_geojson(&f["geometry"])?;
            if line.kind()? != 1 || line.empty()? {
                continue;
            }
            let directed = f["properties"]["coordinate_order"] == "source_to_mouth"
                && !model["metadata"]["qa_findings"]
                    .as_array()
                    .is_some_and(|fs| {
                        fs.iter().any(|f| {
                            f["severity"] == "error"
                                || f["code"] == "reversed_main_way"
                                || f["code"] == "mixed_main_way_direction"
                        })
                    });
            let source = same_body(&model["source_waterbody"], &objects);
            let mouth = same_body(&model["mouth_receiver"], &objects);
            let mut points = contacts(&line.intersection(&boundary)?)?;
            if points.is_empty() && (source || mouth) {
                let endpoints = line.endpoints()?;
                let terminal = ctx.point(endpoints[if source { 0 } else { 1 }])?;
                points.push((ctx.point(boundary.nearest(&terminal)?)?, false));
            }
            let mut ranked = points
                .iter()
                .map(|(point, overlap)| Ok((line.project(point)?, point, *overlap)))
                .collect::<Result<Vec<_>, String>>()?;
            ranked.sort_by(|a, b| a.0.total_cmp(&b.0));
            let length = line.length()?;
            let step = (length / 1000.).min(1e-6);
            for (station, p, overlap) in ranked {
                let before = polygon.contains(&line.interpolate((station - step).max(0.))?)?;
                let after = polygon.contains(&line.interpolate((station + step).min(length))?)?;
                let (mut direction, mut evidence) = ("unknown", "boundary_contact");
                if overlap {
                    evidence = "boundary_overlap";
                } else if directed && station > step && station < length - step && before != after {
                    direction = if before { "outflow" } else { "inflow" };
                    evidence = "directed_boundary_crossing";
                } else if directed && station <= step && source {
                    direction = "outflow";
                    evidence = "source_waterbody";
                } else if directed && station >= length - step && mouth {
                    direction = "inflow";
                    evidence = "mouth_receiver";
                }
                let point = p.coordinates()?[0];
                if !ports.iter().any(|p| {
                    p["river_id"] == connection["river_id"]
                        && p["direction"] == direction
                        && (p["lon"].as_f64().unwrap() - point[0]).abs() < 1e-8
                        && (p["lat"].as_f64().unwrap() - point[1]).abs() < 1e-8
                }) {
                    ports.push(json!({"river_id":connection["river_id"],"name":connection["name"],"direction":direction,"evidence":evidence,"lon":point[0],"lat":point[1]}));
                }
            }
        }
        // A later connection can still supply a directed port for the same
        // river. Preserve fallback order, retaining only main-stem geometry.
        if !ports
            .iter()
            .any(|p| p["river_id"] == connection["river_id"])
        {
            let lines = river["geojson"]["features"]
                .as_array_mut()
                .unwrap()
                .iter_mut()
                .filter(|f| f["properties"]["feature_type"] == "main_stem" && truth(&f["geometry"]))
                .map(|f| f["geometry"].take())
                .collect::<Vec<_>>();
            let fallback = river
                .get_mut("fallback")
                .map(Value::take)
                .unwrap_or_default();
            unresolved.push((river["connection"].take(), lines, fallback));
        }
    }
    rank_shore_ports(ctx, &polygon, &mut ports)?;
    for (c, lines, fallback) in unresolved {
        if ports.iter().any(|p| p["river_id"] == c["river_id"]) {
            continue;
        }
        let mut geometries = Vec::new();
        for line in lines {
            geometries.push(ctx.read_geojson(&line)?);
        }
        if truth(&fallback) {
            geometries.push(ctx.read_geojson(&fallback)?);
        }
        let point = if geometries.is_empty() {
            boundary.interpolate(0.)?.coordinates()?[0]
        } else {
            boundary.nearest(&ctx.collection(7, &geometries)?.union()?)?
        };
        ports.push(json!({"river_id":c["river_id"],"name":c["name"],"direction":"unknown","evidence":"connected_catalogue_without_directed_port","lon":point[0],"lat":point[1],"shore_order":null}));
    }
    let outlets = ports
        .iter()
        .filter(|p| p["direction"] == "outflow")
        .collect::<Vec<_>>();
    let inlets = ports
        .iter()
        .filter(|p| p["direction"] == "inflow")
        .map(|p| p["river_id"].as_str().unwrap())
        .collect::<HashSet<_>>();
    let through = outlets
        .iter()
        .filter(|p| inlets.contains(p["river_id"].as_str().unwrap()))
        .collect::<Vec<_>>();
    let (primary, reason) = if outlets.len() == 1 {
        (outlets[0]["river_id"].clone(), "single_outflow")
    } else if through.len() == 1 {
        (through[0]["river_id"].clone(), "unique_through_watercourse")
    } else {
        (
            Value::Null,
            if outlets.is_empty() {
                "no_proven_outflow"
            } else {
                "ambiguous_outflows"
            },
        )
    };
    Ok(
        json!({"data":{"name":waterbody["name"],"river_id":waterbody["river_id"],"area_m2":waterbody["area_m2"],"waterbody_kind":waterbody["waterbody_kind"],"center":center,"ports":ports},"primary":primary,"reason":reason}),
    )
}
pub fn run() -> Result<Value, String> {
    let mut r: Request = crate::worker_protocol::read_request().map_err(|e| e.to_string())?;
    if r.schema_version != 54 {
        return Err("invalid standing-water schema".into());
    }
    let ctx = Context::new(&r.geos_library, &r.geos_version)?;
    let result = match r.mode.as_str() {
        "prepare" => {
            let rivers = selected_rivers(r.catalogue.take(), &r.successful_ids, None)?;
            prepare(r, &ctx, false, None, rivers, None, None)?
        }
        "ports" => publication_ports(r.model, r.geometry, r.rivers.into_iter().map(Ok), &ctx)?,
        "measure" => {
            let polygon = ctx.read_geojson(&r.geometry)?.union()?;
            let geod = r
                .geodesic_runtime
                .ok_or("missing measurement runtime")?
                .open()?;
            json!({"geometry":polygon.geojson()?,"perimeter_m":geo_length(&polygon.boundary()?,&geod)?})
        }
        _ => return Err("invalid standing-water mode".into()),
    };
    Ok(json!({"schema_version":1,"result":result}))
}

#[cfg(test)]
mod retained_tests {
    use super::*;

    #[test]
    fn scratch_geometry_random_access_and_working_set() {
        let dir = tempfile::tempdir().unwrap();
        let mut store = CompactGeometry::new(dir.path()).unwrap();
        assert_eq!(store.working_bytes(), Some(0));
        let a = json!({"type":"LineString","coordinates":[[0.1234567890123456,2],[3,4]]});
        let b = json!({"type":"MultiLineString","coordinates":[[[4,5],[6,7]]]});
        let id = "Q\"ä";
        store.insert(id.into(), &a).unwrap();
        store.insert("W2".into(), &b).unwrap();
        assert_eq!(store.get("W2").unwrap(), Some(b.clone()));
        assert_eq!(store.get(id).unwrap(), Some(a.clone()));
        assert_eq!(store.get("missing").unwrap(), None);
        assert!(store.insert(id.into(), &b).is_err());
        assert_eq!(store.get(id).unwrap(), Some(a.clone()));
        let large = json!({"coordinates":vec![12345; 10000]});
        store.insert("W3".into(), &large).unwrap();
        let before = store.working_bytes().unwrap();
        assert!(before >= 16 * serde_json::to_vec(&large).unwrap().len());
        store.insert("W4".into(), &large).unwrap();
        let after = store.working_bytes().unwrap();
        assert!(after > before && after - before < 4096);
        let record = json!({"model":{"connections":[{"river_id":"W3"},{"river_id":"W4"}]}});
        assert_eq!(
            store.connection_bytes(&record).unwrap(),
            2 * serde_json::to_vec(&large).unwrap().len()
        );
        drop(store);
        assert_eq!(std::fs::read_dir(dir.path()).unwrap().count(), 0);
    }

    #[test]
    fn scratch_geometry_rejects_truncated_record() {
        let dir = tempfile::tempdir().unwrap();
        let mut store = CompactGeometry::new(dir.path()).unwrap();
        store
            .insert("W1".into(), &json!({"coordinates":[]}))
            .unwrap();
        store.file.get_mut().set_len(1).unwrap();
        assert!(store
            .get("W1")
            .unwrap_err()
            .contains("read river geometry W1"));
    }

    fn source() -> crate::pbf::Imported {
        serde_json::from_value::<crate::dataset_input::Input>(json!({
            "schema_version":82,"nodes":[],"ways":[],"relations":[],
            "casefold":{},"whitespace":" "
        }))
        .unwrap()
        .read()
        .unwrap()
    }

    fn request() -> Value {
        json!({"schema_version":109,"mode":"prepare","geos_library":"missing",
        "geos_version":"missing","geodesic_runtime":{"library":"missing","version":"missing","a":6378137.,"f":0.},
        "sum_mode":"plain","successful_ids":["Q1"],"catalogue":{"features":[{
            "properties":{"river_id":"Q1","osm_way_ids":[]},"bbox":[0,0,1,1],
            "geometry":{"type":"LineString","coordinates":[[0,0],[1,1]]}
        }]}})
    }

    #[test]
    fn schema_and_payload_errors_precede_runtime_loading() {
        for (field, value) in [
            ("schema_version", json!(108)),
            ("mode", json!("ports")),
            ("nodes", json!([])),
        ] {
            let mut r = request();
            r[field] = value;
            let error = prepare_retained(&source(), r).unwrap_err();
            assert!(!error.contains("cannot open"), "{error}");
            assert!(
                error.contains("schema 109") || error.contains("unknown field"),
                "{error}"
            );
        }
    }

    #[test]
    fn standalone_selection_keeps_geometry_and_skips_invalid_way_ids() {
        let geometry = json!({"type":"LineString","coordinates":[[0,0],[1,1]]});
        let catalogue = json!({"features":[
            {"properties":{"river_id":"W2"},"geometry":null},
            {"properties":{"wikidata_id":"Q1","name":"Fluss","osm_way_ids":[7,true,9,7]},
             "geometry":geometry},
            {"properties":{"river_id":"W3"},"geometry":geometry}
        ]});
        let rivers = selected_rivers(catalogue, &["Q1".into(), "W2".into()], None).unwrap();
        assert_eq!(rivers.len(), 1);
        assert_eq!(rivers[0].id, "Q1");
        assert_eq!(rivers[0].ways, [7, 9, 7]);
        assert_eq!(rivers[0].name, "Fluss");
        assert_eq!(rivers[0].geometry, geometry);
    }

    #[test]
    fn retained_bounds_follow_selected_feature_order() {
        let catalogue = json!({"features":[
            {"properties":{"river_id":"W2"},"geometry":true,"bbox":[3,4,5,6]},
            {"properties":{"river_id":"W3"},"geometry":true},
            {"properties":{"wikidata_id":"Q1"},"geometry":true,"bbox":[0,1,1,2]}
        ]});
        let mut bounds = Vec::new();
        let rivers =
            selected_rivers(catalogue, &["Q1".into(), "W2".into()], Some(&mut bounds)).unwrap();
        assert_eq!(rivers[0].id, "W2");
        assert_eq!(rivers[1].id, "Q1");
        assert_eq!(bounds, [[3., 4., 5., 6.], [0., 1., 1., 2.]]);
    }

    #[test]
    fn invalid_selection_is_rejected_before_geometry_loading() {
        let mut r = request();
        r["catalogue"]["features"][0]["bbox"] = json!([2, 0, 1, 1]);
        assert!(prepare_retained(&source(), r)
            .unwrap_err()
            .contains("bounds"));
        let mut r = request();
        r["catalogue"]["features"][0]["properties"]["osm_way_ids"] = json!([true]);
        assert!(prepare_retained(&source(), r)
            .unwrap_err()
            .contains("way ID"));
    }
}
