//! Catalogue grouping from raw OSM records; no Python groups or metadata.
use super::*;
use std::collections::BTreeMap;
pub(super) type Tags = BTreeMap<String, String>;
#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(super) struct RawWay {
    pub(super) id: i64,
    pub(super) nodes: Vec<i64>,
    pub(super) tags: Tags,
    pub(super) name_key: String,
}
#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Member {
    #[serde(rename = "type")]
    pub(super) kind: String,
    #[serde(default)]
    pub(super) r#ref: Option<i64>,
    #[serde(default)]
    pub(super) role: Option<String>,
}
#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Relation {
    pub(super) id: i64,
    pub(super) tags: Tags,
    pub(super) members: Vec<Member>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct RawRequest {
    pub(super) schema_version: u32,
    pub(super) nodes: Vec<Node>,
    pub(super) ways: Vec<RawWay>,
    pub(super) relations: Vec<Relation>,
    pub(super) generator: Value,
    pub(super) region_bbox: Option<Value>,
    pub(super) diagram_ids: Option<HashSet<String>>,
    #[serde(default)]
    pub(super) measure_phases: bool,
}
pub(super) fn tag<'a>(tags: &'a Tags, key: &str) -> &'a str {
    tags.get(key).map(String::as_str).unwrap_or("")
}
pub(super) fn flowing(value: &str) -> bool {
    crate::shared_data::flowing_kind(value,true)
}
pub(super) fn catalogue(value: &str) -> bool {
    flowing(value) && !crate::shared_data::WATER_RULES.catalogue_excluded.contains(value)
}
pub(super) fn marine(natural: &str, water: &str) -> bool {
    natural == "coastline" || matches!(water, "sea" | "ocean")
}

/// Watercourse surfaces are riverbeds, not standing-water passages or terminals.
pub(super) fn flowing_area(water: &str, waterway: &str) -> bool {
    let rules = &crate::shared_data::WATER_RULES;
    rules.flowing_areas.contains(water) || waterway == rules.riverbank
}
pub(super) fn area_event_kind(water: &str) -> Option<&'static str> {
    crate::shared_data::WATER_RULES.area_events.get(water).map(String::as_str)
}
pub(super) fn waterway(r: &Relation) -> bool {
    tag(&r.tags, "waterway") != "fairway"
        && !crate::shared_data::WATER_RULES.structure_events.iter().any(|[key,value,_]|r.tags.get(key) == Some(value))
        && (tag(&r.tags,"type") == "waterway" || r.tags.contains_key("waterway"))
}
pub(super) fn untyped(tags: &Tags) -> bool {
    tag(tags,"waterway").is_empty()
        && !crate::shared_data::WATER_RULES.non_waterway_keys.iter().any(|key|tags.contains_key(key))
}
pub(super) fn walk(
    root: i64,
    relations: &HashMap<i64, Relation>,
    exclude_tributary: bool,
) -> (BTreeSet<i64>, BTreeSet<i64>) {
    let (mut ways, mut missing, mut seen) = (BTreeSet::new(), BTreeSet::new(), HashSet::new());
    let mut pending = vec![root];
    while let Some(id) = pending.pop() {
        if !seen.insert(id) {
            continue;
        }
        let Some(r) = relations.get(&id) else {
            missing.insert(id);
            continue;
        };
        if tag(&r.tags, "waterway") == "fairway" {
            continue;
        }
        for m in &r.members {
            if exclude_tributary && m.role.as_deref() == Some("tributary") {
                continue;
            }
            let Some(id) = m.r#ref else {
                continue;
            };
            match m.kind.as_str() {
                "way" => {
                    ways.insert(id);
                }
                "relation" => pending.push(id),
                _ => {}
            }
        }
    }
    (ways, missing)
}
#[derive(Default)]
struct RawGroup {
    relations: Vec<i64>,
    direct: Vec<i64>,
    ways: BTreeSet<i64>,
    missing: BTreeSet<i64>,
}
fn renderable(r: &Relation, ways: &HashMap<i64, RawWay>, nodes: &HashSet<i64>) -> bool {
    r.members.iter().any(|m| {
        if m.kind != "way" || !matches!(m.role.as_deref().unwrap_or(""), "" | "main_stream") {
            return false;
        }
        let Some(w) = m.r#ref.and_then(|id| ways.get(&id)) else {
            return false;
        };
        (flowing(tag(&w.tags, "waterway"))
            || (untyped(&w.tags) && flowing(tag(&r.tags, "waterway"))))
            && w.nodes
                .windows(2)
                .any(|p| p[0] != p[1] && nodes.contains(&p[0]) && nodes.contains(&p[1]))
    })
}
fn osm_only(id: &str) -> bool {
    let bytes = id.as_bytes();
    bytes.len() >= 2
        && matches!(bytes[0], b'R' | b'W')
        && matches!(bytes[1], b'1'..=b'9')
        && bytes[2..].iter().all(u8::is_ascii_digit)
}
fn find(parent: &mut HashMap<i64, i64>, mut id: i64) -> i64 {
    while parent[&id] != id {
        let next = parent[&id];
        let root = parent[&next];
        parent.insert(id, root);
        id = root;
    }
    id
}
pub(super) fn prepare(raw: RawRequest) -> Result<Request, String> {
    if raw.schema_version != 3 {
        return Err("raw catalogue requires schema_version 3".into());
    }
    let nodes: HashSet<_> = raw.nodes.iter().map(|n| n.id).collect();
    let mut ways = HashMap::new();
    for w in raw.ways {
        if ways.insert(w.id, w).is_some() {
            return Err("duplicate way ID".into());
        }
    }
    let mut relations = HashMap::new();
    for r in raw.relations {
        if relations.insert(r.id, r).is_some() {
            return Err("duplicate relation ID".into());
        }
    }
    let (groups, _) = groups(&nodes, &ways, &relations, raw.diagram_ids.as_ref());
    Ok(Request {
        schema_version: 2,
        nodes: raw.nodes,
        ways: ways
            .into_values()
            .map(|w| Way {
                id: w.id,
                nodes: w.nodes,
            })
            .collect(),
        groups,
        generator: Some(raw.generator),
        region_bbox: raw.region_bbox,
        measure_phases: raw.measure_phases,
    })
}

/// Resolve connected, named ways outside waterway relations. A partial
/// Wikidata tag identifies the component only when all matching contacts agree.
pub(super) fn named_components(
    ways: &HashMap<i64, RawWay>,
    related: &HashSet<i64>,
) -> Vec<(String, BTreeSet<i64>)> {
    let mut way_ids: Vec<_> = ways.keys().copied().collect();
    way_ids.sort_unstable();
    let mut parent = HashMap::new();
    let mut node_ways: HashMap<(&str, i64), i64> = HashMap::new();
    for &id in &way_ids {
        let w = &ways[&id];
        if !catalogue(tag(&w.tags, "waterway")) {
            continue;
        }
        if !tag(&w.tags, "wikidata").is_empty() {
            continue;
        }
        if related.contains(&id) || w.name_key.is_empty() || w.nodes.len() < 2 {
            continue;
        }
        parent.insert(id, id);
        for &node in &w.nodes {
            if let Some(&first) = node_ways.get(&(w.name_key.as_str(), node)) {
                let a = find(&mut parent, id);
                let b = find(&mut parent, first);
                parent.insert(a, b);
            } else {
                node_ways.insert((w.name_key.as_str(), node), id);
            }
        }
    }
    let mut components: BTreeMap<i64, BTreeSet<i64>> = BTreeMap::new();
    for &id in &way_ids {
        if parent.contains_key(&id) {
            let root = find(&mut parent, id);
            components.entry(root).or_default().insert(id);
        }
    }
    let mut anchors = HashMap::new();
    for w in ways.values() {
        let qid = tag(&w.tags, "wikidata");
        if !qid.strip_prefix('Q').is_some_and(|n| !n.starts_with('0') && !n.is_empty() && n.bytes().all(|b| b.is_ascii_digit())) || related.contains(&w.id)
            || !catalogue(tag(&w.tags, "waterway")) || w.nodes.len() < 2 {
            continue;
        }
        for &node in &w.nodes {
            if let Some(&id) = node_ways.get(&(w.name_key.as_str(), node)) {
                let root = find(&mut parent, id);
                let anchor = anchors.entry(root).or_insert(Some(qid));
                if *anchor != Some(qid) {
                    *anchor = None;
                }
            }
        }
    }
    components.into_iter().map(|(root, ids)| {
        let identity = anchors.get(&root).copied().flatten()
            .map(str::to_owned)
            .unwrap_or_else(|| format!("W{}", ids.first().unwrap()));
        (identity, ids)
    }).collect()
}

/// Group retained records without cloning tags or node sequences.
pub(super) fn groups(
    nodes: &HashSet<i64>,
    ways: &HashMap<i64, RawWay>,
    relations: &HashMap<i64, Relation>,
    diagram_ids: Option<&HashSet<String>>,
) -> (Vec<Group>, BTreeMap<i64, String>) {
    let mut groups: BTreeMap<String, RawGroup> = BTreeMap::new();
    let mut relation_ids: Vec<_> = relations.keys().copied().collect();
    relation_ids.sort_unstable();
    let mut related = HashSet::new();
    for id in relation_ids {
        let r = &relations[&id];
        if !waterway(r) {
            continue;
        }
        related.extend(walk(id, relations, false).0);
        if tag(&r.tags, "wikidata").is_empty() && !renderable(r, ways, nodes) {
            continue;
        }
        let ident = if tag(&r.tags, "wikidata").is_empty() {
            format!("R{id}")
        } else {
            tag(&r.tags, "wikidata").into()
        };
        let g = groups.entry(ident).or_default();
        g.relations.push(id);
        let (members, missing) = walk(id, relations, true);
        g.ways.extend(members);
        g.missing.extend(missing);
    }
    let mut tagged: Vec<_> = ways.values().filter(|w| {
        catalogue(tag(&w.tags, "waterway")) && !tag(&w.tags, "wikidata").is_empty()
    }).collect();
    tagged.sort_unstable_by_key(|w| w.id);
    for w in tagged {
        let g = groups.entry(tag(&w.tags, "wikidata").into()).or_default();
        g.direct.push(w.id);
        g.ways.insert(w.id);
    }
    let mut way_river_ids = BTreeMap::new();
    for (identity, ids) in named_components(ways, &related) {
        for id in &ids {
            way_river_ids.insert(*id, identity.clone());
        }
        let group = groups.entry(identity).or_default();
        group.direct.extend(ids.iter().copied());
        group.ways.extend(ids);
    }
    let groups = groups.into_iter().map(|(id,g)| {
        let mut names=Vec::new(); let mut types=BTreeSet::new();
        for tags in g.relations.iter().map(|id| &relations[id].tags).chain(g.direct.iter().map(|id| &ways[id].tags)) {
            let name=tag(tags,"name"); if !name.is_empty() && !names.contains(&name) { names.push(name); }
            let kind=tag(tags,"waterway"); if !kind.is_empty() { types.insert(kind); }
        }
        let mut properties=json!({"feature_type":"waterway","wikidata_id":if osm_only(&id) {Value::Null} else {json!(id)},
            "name":names.first(), "waterway_types":types, "osm_relation_ids":g.relations,
            "osm_way_ids":g.ways, "geometry_complete":g.missing.is_empty()});
        if osm_only(&id) { properties["river_id"]=json!(id); }
        if let Some(diagrams)=diagram_ids { properties["diagram_available"]=json!(diagrams.contains(&id)); }
        Group{id,way_ids:g.ways.into_iter().collect(),properties:Some(properties.as_object().unwrap().clone())}
    }).collect();
    (groups, way_river_ids)
}

pub(super) fn retained_catalogue(
    data: &crate::pbf::Imported,
    generator: Value,
) -> Result<Value, String> {
    let nodes = data.nodes.keys().copied().collect();
    let (groups, identities) = groups(&nodes, &data.ways, &data.relations, None);
    // Membership is only needed while forming groups, not while building geometry.
    drop(nodes);
    let mut features = Vec::new();
    let mut overall: Option<[f64; 4]> = None;
    for mut group in groups {
        let mut properties = group
            .properties
            .take()
            .ok_or("missing catalogue properties")?;
        let geometry = crate::group_geometry(
            group,
            |id| data.nodes.get(id).map(|n| [n.lon, n.lat]),
            |id| data.ways.get(id).map(|w| w.nodes.as_slice()),
        )?;
        let complete = properties["geometry_complete"]
            .as_bool()
            .ok_or("invalid completeness")?
            && geometry.missing_way_ids.is_empty()
            && geometry.missing_node_ids.is_empty();
        properties.insert("geometry_complete".into(), json!(complete));
        let line = match geometry.segments.len() {
            0 => Value::Null,
            1 => json!({"type":"LineString", "coordinates":geometry.segments[0]}),
            _ => json!({"type":"MultiLineString", "coordinates":geometry.segments}),
        };
        let mut feature = json!({"type":"Feature", "id":format!("waterway-{}",geometry.id),
            "properties":null, "geometry":null});
        feature["properties"] = Value::Object(properties);
        feature["geometry"] = line;
        if let Some(b) = geometry.bbox {
            feature["bbox"] = json!(b);
            match &mut overall {
                None => overall = Some(b),
                Some(current) => {
                    for i in 0..2 {
                        if b[i] < current[i] {
                            current[i] = b[i];
                        }
                        if b[i + 2] > current[i + 2] {
                            current[i + 2] = b[i + 2];
                        }
                    }
                }
            }
        }
        features.push(feature);
    }
    let mut catalogue = json!({"type":"FeatureCollection", "schema_version":1,
        "generator":generator, "features":null});
    catalogue["features"] = Value::Array(features);
    if let Some(b) = overall {
        catalogue["bbox"] = json!(b);
    }
    let mut result = json!({"schema_version":1, "catalogue":null,
        "way_river_ids":identities.into_iter().map(|(way_id,river_id)| json!({"way_id":way_id,"river_id":river_id})).collect::<Vec<_>>() });
    result["catalogue"] = catalogue;
    Ok(result)
}
