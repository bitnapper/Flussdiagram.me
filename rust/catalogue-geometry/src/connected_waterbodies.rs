//! Native connected standing-water geometry, grouping, metrics and directed ports.
use crate::geos::{Context, Geometry};
use crate::main_path::{sum, SumMode};
use crate::proj_geod::{Geod, Runtime};
use serde::Deserialize;
use serde_json::{json, Value};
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
struct Way {
    key: i64,
    id: i64,
    nodes: Vec<i64>,
    tags: Value,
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
struct Request {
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
    ways: Vec<Way>,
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
    if r.schema_version != 109 || r.mode != "prepare" {
        return Err("retained standing-water preparation requires schema 109".into());
    }
    let phase = r
        .diagnostics
        .then(|| crate::worker_protocol::FinalizationPhase::start("waterbody_inputs"));
    let selected: HashSet<_> = r.successful_ids.iter().map(String::as_str).collect();
    let rivers = r.catalogue["features"]
        .as_array()
        .ok_or("invalid connected catalogue")?
        .iter()
        .filter(|f| {
            identity(&f["properties"]).is_ok_and(|id| selected.contains(id))
                && truth(&f["geometry"])
        })
        .collect::<Vec<_>>();
    let mut river_ways = Vec::new();
    let mut bounds = Vec::new();
    for river in &rivers {
        bounds.push(
            serde_json::from_value::<[f64; 4]>(river["bbox"].clone()).map_err(|e| e.to_string())?,
        );
        if let Some(ids) = river["properties"]["osm_way_ids"].as_array() {
            for id in ids {
                river_ways.push(id.as_i64().ok_or("invalid connected river way ID")?);
            }
        }
    }
    let mut nodes = Vec::new();
    let mut ways = Vec::new();
    let mut relations = Vec::new();
    if !rivers.is_empty() {
        let selection =
            crate::regional_records::publication_selection(data, river_ways, bounds, Vec::new())?;
        for id in selection.node_ids {
            let n = &data.nodes[&id];
            nodes.push(Node {
                id,
                lon: n.lon.is_finite().then_some(n.lon),
                lat: n.lat.is_finite().then_some(n.lat),
            });
        }
        for id in selection.way_ids {
            let w = &data.ways[&id];
            ways.push(Way {
                key: id,
                id: w.id,
                nodes: w.nodes.clone(),
                tags: serde_json::to_value(&w.tags).map_err(|e| e.to_string())?,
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
        catalogue: r.catalogue,
        successful_ids: r.successful_ids,
        model: Value::Null,
        geometry: Value::Null,
        rivers: Vec::new(),
    };
    let ctx = Context::new(&request.geos_library, &request.geos_version)?;
    if let Some(phase) = phase {
        phase.complete();
    }
    prepare(request, &ctx, r.diagnostics)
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
fn kind(tags: &Value) -> Option<&str> {
    if tags["waterway"] == "riverbank"
        || tags["natural"] != "water" && tags["landuse"] != "reservoir"
    {
        return None;
    }
    let k = if truth(&tags["water"]) {
        tags["water"].as_str()?
    } else if tags["landuse"] == "reservoir" {
        "reservoir"
    } else {
        "water"
    };
    ["lake", "pond", "reservoir", "basin", "water"]
        .contains(&k)
        .then_some(k)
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
struct Group<'a> {
    qid: Option<String>,
    kind: String,
    name: Value,
    polygons: Vec<Geometry<'a>>,
    objects: Vec<Value>,
    connections: BTreeMap<String, Value>,
}
fn prepare(mut r: Request, ctx: &Context, diagnostics: bool) -> Result<Value, String> {
    let selected: HashSet<_> = r.successful_ids.iter().map(String::as_str).collect();
    let rivers = r.catalogue["features"]
        .as_array()
        .ok_or("invalid connected catalogue")?
        .iter()
        .filter(|f| {
            identity(&f["properties"]).is_ok_and(|id| selected.contains(id))
                && truth(&f["geometry"])
        })
        .collect::<Vec<_>>();
    if rivers.is_empty() {
        return Ok(json!({"records":[],"findings":[],"fallback":{}}));
    }
    let phase = diagnostics
        .then(|| crate::worker_protocol::FinalizationPhase::start("waterbody_geometry_index"));
    let lines = rivers
        .iter()
        .map(|f| ctx.read_geojson(&f["geometry"]))
        .collect::<Result<Vec<_>, _>>()?;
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
        if let Some(k) = kind(&way.tags).filter(|_| {
            !members.contains(&way.id)
                && way.nodes.len() >= 4
                && way.nodes.first() == way.nodes.last()
        }) {
            candidates.push((false, position, HashSet::from([way.id]), k));
        }
    }
    if let Some(phase) = phase {
        phase.complete();
    }
    let phase =
        diagnostics.then(|| crate::worker_protocol::FinalizationPhase::start("waterbody_polygons"));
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
        if node_ids.is_empty() || !node_ids.is_subset(&known) {
            continue;
        }
        let (object_type, id, tags) = if relation {
            let obj = &r.relations[position];
            ("relation", obj.id, &obj.tags)
        } else {
            let obj = &r.ways[position];
            ("way", obj.id, &obj.tags)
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
            relation_polygon(ctx, &nodes, &ways, &r.relations[position])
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
            let intersection = polygon.intersection(&lines[position])?;
            if intersection.empty()? {
                continue;
            }
            let props = &rivers[position]["properties"];
            let river_nodes = props["osm_way_ids"]
                .as_array()
                .unwrap_or(&vec![])
                .iter()
                .filter_map(Value::as_i64)
                .filter_map(|w| ways.get(&w))
                .flat_map(|w| w.nodes.iter().copied())
                .collect::<HashSet<_>>();
            if intersection.length()? <= 0. && node_ids.is_disjoint(&river_nodes) {
                continue;
            }
            let rid = identity(props)?;
            let name = if truth(&props["name"]) {
                props["name"].clone()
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
            polygons: vec![],
            objects: vec![],
            connections: BTreeMap::new(),
        });
        group.polygons.push(polygon);
        group
            .objects
            .push(json!({"object_type":object_type,"osm_id":id,"tags":tags,"roles":["main"]}));
        group.connections.extend(connections);
    }
    if let Some(phase) = phase {
        phase.complete();
    }
    let phase = diagnostics
        .then(|| crate::worker_protocol::FinalizationPhase::start("waterbody_union_metrics"));
    let geod = r
        .geodesic_runtime
        .ok_or("missing standing-water geodesic runtime")?
        .open()?;
    let mode = r.sum_mode.as_ref().ok_or("missing sum mode")?;
    let mut records = Vec::new();
    for (id, group) in groups {
        let polygon = ctx.collection(7, &group.polygons)?.union()?;
        let connections = group.connections.into_values().collect::<Vec<_>>();
        let bbox = polygon.bounds()?;
        let geometry = polygon.geojson()?;
        let model = json!({"entity_kind":"waterbody","river_id":id,"wikidata_id":group.qid,"name":group.name,"waterbody_kind":group.kind,"area_m2":area(&polygon,&geod,mode)?,"perimeter_m":geo_length(&polygon.boundary()?,&geod)?,"connections":connections,"metadata":{"osm_objects":group.objects},"events":[],"branches":[],"passages":[],"source_branches":[]});
        let mut relations = group
            .objects
            .iter()
            .filter(|o| o["object_type"] == "relation")
            .map(|o| o["osm_id"].as_i64().unwrap())
            .collect::<Vec<_>>();
        relations.sort();
        let mut ways = group
            .objects
            .iter()
            .filter(|o| o["object_type"] == "way")
            .map(|o| o["osm_id"].as_i64().unwrap())
            .collect::<Vec<_>>();
        ways.sort();
        let props = json!({"entity_kind":"waterbody","feature_type":"waterbody","river_id":id,"wikidata_id":group.qid,"name":group.name,"diagram_available":true,"detail_available":true,"geometry_complete":true,"waterway_types":[group.kind],"osm_relation_ids":relations,"osm_way_ids":ways});
        let feature =
            json!({"type":"Feature","id":id,"bbox":bbox,"geometry":geometry,"properties":props});
        records.push(json!({"model":model,"feature":feature,"geojson":{"type":"FeatureCollection","schema_version":2,"bbox":bbox,"features":[feature]}}));
    }
    if let Some(phase) = phase {
        phase.complete();
    }
    // The geometric index and borrowed catalogue views are no longer needed.
    // Move fallback geometries out of the input instead of duplicating every river.
    drop(index);
    drop(lines);
    drop(rivers);
    let mut fallback = serde_json::Map::new();
    let Value::Array(features) = r.catalogue["features"].take() else {
        return Err("invalid connected catalogue".into());
    };
    for mut f in features {
        if identity(&f["properties"]).is_ok_and(|id| selected.contains(id)) && truth(&f["geometry"])
        {
            fallback.insert(identity(&f["properties"])?.to_owned(), f["geometry"].take());
        }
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
            .min_by(|(_, a), (_, b)| {
                a[0].total_cmp(&b[0]).then_with(|| a[1].total_cmp(&b[1]))
            })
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
fn ports(r: Request, ctx: &Context) -> Result<Value, String> {
    let polygon = ctx.read_geojson(&r.geometry)?;
    let boundary = polygon.boundary()?;
    let center = polygon.centroid()?.coordinates()?[0];
    let mut ports = Vec::<Value>::new();
    let objects = r.model["metadata"]["osm_objects"]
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
    for river in &r.rivers {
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
    }
    rank_shore_ports(ctx, &polygon, &mut ports)?;
    for river in &r.rivers {
        let c = &river["connection"];
        if ports.iter().any(|p| p["river_id"] == c["river_id"]) {
            continue;
        }
        let mut geometries = Vec::new();
        for f in river["geojson"]["features"]
            .as_array()
            .ok_or("invalid river features")?
        {
            if truth(&f["geometry"]) && f["properties"]["feature_type"] == "main_stem" {
                geometries.push(ctx.read_geojson(&f["geometry"])?);
            }
        }
        if truth(&river["fallback"]) {
            geometries.push(ctx.read_geojson(&river["fallback"])?);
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
        json!({"data":{"name":r.model["name"],"river_id":r.model["river_id"],"area_m2":r.model["area_m2"],"waterbody_kind":r.model["waterbody_kind"],"center":center,"ports":ports},"primary":primary,"reason":reason}),
    )
}
pub(super) fn publication_ports(
    model: Value,
    geometry: Value,
    rivers: Vec<Value>,
    ctx: &Context,
) -> Result<Value, String> {
    let request = serde_json::from_value(json!({"schema_version":54,"mode":"ports",
        "geos_library":"","geos_version":"","model":model,"geometry":geometry,"rivers":rivers}))
    .map_err(|e| e.to_string())?;
    ports(request, ctx)
}

pub fn run() -> Result<Value, String> {
    let r: Request = crate::worker_protocol::read_request().map_err(|e| e.to_string())?;
    if r.schema_version != 54 {
        return Err("invalid standing-water schema".into());
    }
    let ctx = Context::new(&r.geos_library, &r.geos_version)?;
    let result = match r.mode.as_str() {
        "prepare" => prepare(r, &ctx, false)?,
        "ports" => ports(r, &ctx)?,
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
