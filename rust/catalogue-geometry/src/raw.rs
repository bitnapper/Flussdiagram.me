//! Catalogue grouping from raw OSM records; no Python groups or metadata.
use super::*;
pub(crate) use smartstring::alias::String as TagText;
use std::collections::BTreeMap;
// Retain the PBF reader’s inline storage for short keys and values.
// Most OSM records have only a few tags. Store the sorted pairs contiguously
// while keeping map serialization and last-write-wins merge semantics.
#[derive(Clone, Debug, Default, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(transparent)]
pub(super) struct Tags(flat_map::FlatMap<TagText, TagText>);

impl Tags {
    pub(crate) fn from_pbf(tags: osmpbfreader::Tags) -> Self {
        Self(tags.into_inner())
    }

    // Arc header, the flat vector itself and allocator slack for both
    // allocations. Short SmartStrings already live inside the pair.
    pub(crate) fn shared_bytes(&self) -> usize {
        let header = size_of::<Tags>() + 2 * size_of::<usize>() + 32;
        self.iter().fold(
            header.saturating_add(
                self.capacity()
                    .saturating_mul(size_of::<(TagText, TagText)>()),
            ),
            |mut bytes, (key, value)| {
                for text in [key, value] {
                    if !text.is_inline() {
                        bytes = bytes.saturating_add(text.capacity()).saturating_add(16);
                    }
                }
                bytes
            },
        )
    }

    pub(crate) fn strings(&self) -> impl Iterator<Item = (String, String)> + '_ {
        self.iter().map(|(k, v)| (k.to_string(), v.to_string()))
    }

    pub(super) fn new() -> Self {
        Self::default()
    }
}
impl std::ops::Deref for Tags {
    type Target = flat_map::FlatMap<TagText, TagText>;
    fn deref(&self) -> &Self::Target {
        &self.0
    }
}
impl std::ops::DerefMut for Tags {
    fn deref_mut(&mut self) -> &mut Self::Target {
        &mut self.0
    }
}
impl<const N: usize> From<[(String, String); N]> for Tags {
    fn from(pairs: [(String, String); N]) -> Self {
        pairs.into_iter().collect()
    }
}
impl FromIterator<(String, String)> for Tags {
    fn from_iter<I: IntoIterator<Item = (String, String)>>(pairs: I) -> Self {
        let pairs = pairs.into_iter();
        let mut tags = flat_map::FlatMap::with_capacity(pairs.size_hint().0);
        tags.extend(pairs.map(|(k, v)| (TagText::from(k), TagText::from(v))));
        Self(tags)
    }
}
impl FromIterator<(TagText, TagText)> for Tags {
    fn from_iter<I: IntoIterator<Item = (TagText, TagText)>>(pairs: I) -> Self {
        Self(pairs.into_iter().collect())
    }
}
impl IntoIterator for Tags {
    type Item = (TagText, TagText);
    type IntoIter = <flat_map::FlatMap<TagText, TagText> as IntoIterator>::IntoIter;
    fn into_iter(self) -> Self::IntoIter {
        self.0.into_iter()
    }
}
impl<'a> IntoIterator for &'a Tags {
    type Item = (&'a TagText, &'a TagText);
    type IntoIter = <&'a flat_map::FlatMap<TagText, TagText> as IntoIterator>::IntoIter;
    fn into_iter(self) -> Self::IntoIter {
        self.0.iter()
    }
}
#[test]
fn pbf_tags_preserve_inline_and_long_unicode_values() {
    let mut source = osmpbfreader::Tags::new();
    let long = "Donaudampfschifffahrtsgesellschaft – Österreich";
    source.insert("name".into(), long.into());
    source.insert("ref".into(), "Ä".into());
    let tags = Tags::from_pbf(source);
    assert!(tags["ref"].is_inline());
    assert_eq!(tags["name"], long);
    let restored: Tags = serde_json::from_slice(&serde_json::to_vec(&tags).unwrap()).unwrap();
    assert_eq!(restored, tags);
    assert!(restored["ref"].is_inline());
}
#[test]
fn compact_tags_preserve_order_and_last_value() {
    let tags = Tags::from([
        ("z".into(), "first".into()),
        ("a".into(), "Ä".into()),
        ("z".into(), "last".into()),
    ]);
    let decoded: Tags = serde_json::from_str(r#"{"z":"first","a":"Ä","z":"last"}"#).unwrap();
    assert_eq!(decoded, tags);
    assert_eq!(
        serde_json::to_string(&tags).unwrap(),
        r#"{"a":"Ä","z":"last"}"#
    );
}

// A regional hash table reserves space for every bucket, including empty
// ones. Keep just one pointer per bucket and allocate only for named ways.
#[derive(Clone, Default, Deserialize)]
#[serde(from = "String")]
#[expect(
    clippy::box_collection,
    reason = "Keep unnamed regional way buckets one pointer wide"
)]
pub(super) struct WayName(Option<Box<String>>);

impl WayName {
    pub(super) fn as_str(&self) -> &str {
        self.0.as_deref().map_or("", String::as_str)
    }

    pub(super) fn allocated_bytes(&self) -> usize {
        self.0
            .as_ref()
            .map_or(0, |name| size_of::<String>() + name.capacity())
    }
}
impl From<String> for WayName {
    fn from(name: String) -> Self {
        Self((!name.is_empty()).then(|| Box::new(name)))
    }
}
impl From<&str> for WayName {
    fn from(name: &str) -> Self {
        Self::from(name.to_owned())
    }
}
impl std::ops::Deref for WayName {
    type Target = str;
    fn deref(&self) -> &str {
        self.as_str()
    }
}
impl Serialize for WayName {
    fn serialize<S: serde::Serializer>(&self, serializer: S) -> Result<S::Ok, S::Error> {
        serializer.serialize_str(self.as_str())
    }
}

#[test]
fn way_names_allocate_only_for_nonempty_strings() {
    assert_eq!(size_of::<WayName>(), size_of::<usize>());
    for text in ["", "öker"] {
        let json = serde_json::to_string(text).unwrap();
        let name: WayName = serde_json::from_str(&json).unwrap();
        assert_eq!(name.allocated_bytes() == 0, text.is_empty());
        assert_eq!(name.as_str(), text);
        assert_eq!(serde_json::to_string(&name).unwrap(), json);
    }
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(super) struct RawWay {
    pub(super) id: i64,
    pub(super) nodes: crate::way_nodes::WayNodes,
    pub(super) tags: std::sync::Arc<Tags>,
    pub(super) name_key: WayName,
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
    tags.get(key).map(TagText::as_str).unwrap_or("")
}
pub(super) fn flowing(value: &str) -> bool {
    crate::shared_data::flowing_kind(value, true)
}
pub(super) fn catalogue(value: &str) -> bool {
    flowing(value)
        && !crate::shared_data::WATER_RULES
            .catalogue_excluded
            .contains(value)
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
    crate::shared_data::WATER_RULES
        .area_events
        .get(water)
        .map(String::as_str)
}
pub(super) fn waterway(r: &Relation) -> bool {
    tag(&r.tags, "waterway") != "fairway"
        && !crate::shared_data::WATER_RULES
            .structure_events
            .iter()
            .any(|[key, value, _]| {
                r.tags.get(key.as_str()).map(|v| v.as_str()) == Some(value.as_str())
            })
        && (tag(&r.tags, "type") == "waterway" || r.tags.contains_key("waterway"))
}
pub(super) fn untyped(tags: &Tags) -> bool {
    tag(tags, "waterway").is_empty()
        && !crate::shared_data::WATER_RULES
            .non_waterway_keys
            .iter()
            .any(|key| tags.contains_key(key.as_str()))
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
fn renderable(
    r: &Relation,
    ways: &crate::way_map::WayMap,
    contains: &impl Fn(&i64) -> bool,
) -> bool {
    r.members.iter().any(|m| {
        if m.kind != "way" || !matches!(m.role.as_deref().unwrap_or(""), "" | "main_stream") {
            return false;
        }
        let Some(w) = m.r#ref.and_then(|id| ways.get(&id)) else {
            return false;
        };
        (flowing(tag(&w.tags, "waterway"))
            || (untyped(&w.tags) && flowing(tag(&r.tags, "waterway"))))
            && {
                let mut ids = w.nodes.read_ids();
                let Some(mut previous) = ids.next() else {
                    return false;
                };
                ids.any(|next| {
                    let first = std::mem::replace(&mut previous, next);
                    first != next && contains(&first) && contains(&next)
                })
            }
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
    let mut ways = crate::way_map::WayMap::default();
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
    let (groups, _) = groups(
        |id| nodes.contains(id),
        &ways,
        &relations,
        raw.diagram_ids.as_ref(),
        false,
    );
    let groups = groups.collect();
    Ok(Request {
        schema_version: 2,
        nodes: raw.nodes,
        ways: ways
            .into_values()
            .map(|w| Way {
                id: w.id,
                nodes: w.nodes.into_vec(),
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
    ways: &crate::way_map::WayMap,
    related: &HashSet<i64>,
) -> Vec<(String, BTreeSet<i64>)> {
    let named = ways
        .values()
        .filter(|w| {
            !related.contains(&w.id)
                && !w.name_key.is_empty()
                && w.nodes.len() >= 2
                && catalogue(tag(&w.tags, "waterway"))
        })
        .map(|w| (w.name_key.as_str(), w.id))
        .collect();
    components_by_name(ways, named)
}

pub(super) fn components_by_name(
    ways: &crate::way_map::WayMap,
    mut named: Vec<(&str, i64)>,
) -> Vec<(String, BTreeSet<i64>)> {
    // Match main's root order while discarding node contacts after each name.
    let mut components: BTreeMap<i64, BTreeSet<i64>> = BTreeMap::new();
    let mut anchors = HashMap::new();
    named.sort_unstable();
    let mut scratch = [0i64; 512];
    for group in named.chunk_by(|a, b| a.0 == b.0) {
        let mut parent = HashMap::new();
        let mut node_ways = HashMap::new();
        for &(_, id) in group {
            let w = &ways[&id];
            if !tag(&w.tags, "wikidata").is_empty() {
                continue;
            }
            parent.insert(id, id);
            if group.len() == 1 {
                continue;
            }
            w.nodes.visit_buffered(&mut scratch, |node| {
                let first = *node_ways.entry(node).or_insert(id);
                if first != id {
                    let a = find(&mut parent, id);
                    let b = find(&mut parent, first);
                    parent.insert(a, b);
                }
            });
        }
        for &(_, id) in group {
            if parent.contains_key(&id) {
                let root = find(&mut parent, id);
                components.entry(root).or_default().insert(id);
                continue;
            }
            let w = &ways[&id];
            let qid = tag(&w.tags, "wikidata");
            if node_ways.is_empty()
                || !qid.strip_prefix('Q').is_some_and(|n| {
                    !n.starts_with('0') && !n.is_empty() && n.bytes().all(|b| b.is_ascii_digit())
                })
            {
                continue;
            }
            w.nodes.visit_buffered(&mut scratch, |node| {
                if let Some(&first) = node_ways.get(&node) {
                    let root = find(&mut parent, first);
                    let anchor = anchors.entry(root).or_insert(Some(qid));
                    if *anchor != Some(qid) {
                        *anchor = None;
                    }
                }
            });
        }
    }
    components
        .into_iter()
        .map(|(root, ids)| {
            let identity = anchors
                .get(&root)
                .copied()
                .flatten()
                .map(str::to_owned)
                .unwrap_or_else(|| format!("W{}", ids.first().unwrap()));
            (identity, ids)
        })
        .collect()
}

// Each named way belongs to one component. Keep its target once and
// sort the flat table by way ID for lookup and deterministic serialization.
pub(crate) type WayLinks = Vec<(i64, std::sync::Arc<str>)>;

pub(super) fn groups<'a>(
    contains: impl Fn(&i64) -> bool,
    ways: &'a crate::way_map::WayMap,
    relations: &'a HashMap<i64, Relation>,
    diagram_ids: Option<&'a HashSet<String>>,
    include_identities: bool,
) -> (impl Iterator<Item = Group> + 'a, WayLinks) {
    groups_with_trace(
        contains,
        ways,
        relations,
        diagram_ids,
        include_identities,
        |_| {},
    )
}

pub(super) fn groups_with_trace<'a>(
    contains: impl Fn(&i64) -> bool,
    ways: &'a crate::way_map::WayMap,
    relations: &'a HashMap<i64, Relation>,
    diagram_ids: Option<&'a HashSet<String>>,
    include_identities: bool,
    trace: impl Fn(&'static str),
) -> (impl Iterator<Item = Group> + 'a, WayLinks) {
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
        if tag(&r.tags, "wikidata").is_empty() && !renderable(r, ways, &contains) {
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
    trace("regional_relations_grouped");
    let mut tagged: Vec<_> = ways
        .values()
        .filter(|w| catalogue(tag(&w.tags, "waterway")) && !tag(&w.tags, "wikidata").is_empty())
        .collect();
    tagged.sort_unstable_by_key(|w| w.id);
    for w in tagged {
        let g = groups.entry(tag(&w.tags, "wikidata").into()).or_default();
        g.direct.push(w.id);
        g.ways.insert(w.id);
    }
    trace("regional_ways_classified");
    trace("regional_named_components_start");
    let components = named_components(ways, &related);
    drop(related);
    trace("regional_named_components_ready");
    let mut way_river_ids = WayLinks::new();
    for (identity, ids) in components {
        if include_identities {
            let shared = std::sync::Arc::<str>::from(identity.as_str());
            way_river_ids.extend(ids.iter().map(|&id| (id, shared.clone())));
        }
        let group = groups.entry(identity).or_default();
        group.direct.extend(ids.iter().copied());
        group.ways.extend(ids);
    }
    way_river_ids.sort_unstable_by_key(|row| row.0);
    let groups = groups.into_iter().map(move |(id,g)| {
        let mut names=Vec::new(); let mut types=BTreeSet::new();
        for tags in g.relations.iter().map(|id| &relations[id].tags).chain(g.direct.iter().map(|id| ways[id].tags.as_ref())) {
            let name=tag(tags,"name"); if !name.is_empty() && !names.contains(&name) { names.push(name); }
            let kind=tag(tags,"waterway"); if !kind.is_empty() { types.insert(kind); }
        }
        let mut properties=json!({"feature_type":"waterway","wikidata_id":if osm_only(&id) {Value::Null} else {json!(id)},
            "name":names.first(), "waterway_types":types, "osm_relation_ids":g.relations,
            "osm_way_ids":g.ways, "geometry_complete":g.missing.is_empty()});
        if osm_only(&id) { properties["river_id"]=json!(id); }
        if let Some(diagrams)=diagram_ids { properties["diagram_available"]=json!(diagrams.contains(&id)); }
        Group{id,way_ids:g.ways.into_iter().collect(),properties:Some(std::mem::take(properties.as_object_mut().unwrap()))}
    });
    (groups, way_river_ids)
}

pub(super) fn retained_catalogue(
    data: &crate::pbf::Imported,
    generator: Value,
) -> Result<Value, String> {
    build_catalogue(data, generator, true, None, |_| true, |_| true, None)
}

// Both catalogue passes replay the same immutable groups, one at a time.
#[derive(Debug)]
pub(crate) struct SavedGroups {
    pub(crate) file: std::fs::File,
    pub(crate) offset: u64,
    pub(crate) length: u64,
}

pub(super) fn visit_publication(
    data: &crate::pbf::Imported,
    saved: Option<&SavedGroups>,
    include_id: impl Fn(&str) -> bool,
    include_geometry: impl Fn(&[Vec<[f64; 2]>]) -> bool,
    mut emit: impl FnMut(Value) -> Result<(), String>,
) -> Result<(), String> {
    build_catalogue(
        data,
        Value::Null,
        false,
        saved,
        include_id,
        include_geometry,
        Some(&mut emit),
    )?;
    Ok(())
}

fn build_catalogue(
    data: &crate::pbf::Imported,
    generator: Value,
    include_identities: bool,
    saved: Option<&SavedGroups>,
    include_id: impl Fn(&str) -> bool,
    include_geometry: impl Fn(&[Vec<[f64; 2]>]) -> bool,
    mut emit: Option<&mut dyn FnMut(Value) -> Result<(), String>>,
) -> Result<Value, String> {
    let identities;
    let input: Box<dyn Iterator<Item = Result<Group, String>> + '_> = if let Some(saved) = saved {
        use std::io::{BufReader, Read, Seek, SeekFrom};
        let mut file = &saved.file;
        file.seek(SeekFrom::Start(saved.offset))
            .map_err(|e| e.to_string())?;
        identities = WayLinks::new();
        Box::new(
            serde_json::Deserializer::from_reader(BufReader::new(file.take(saved.length)))
                .into_iter::<Group>()
                .map(|r| r.map_err(|e| format!("reading catalogue group: {e}"))),
        )
    } else {
        let (groups, links) = groups(
            |id| data.nodes.contains_key(id),
            &data.ways,
            &data.relations,
            None,
            include_identities,
        );
        identities = links;
        Box::new(groups.map(Ok))
    };
    let mut features = Vec::new();
    let mut overall: Option<[f64; 4]> = None;
    for group in input {
        let mut group = group?;
        if !include_id(&group.id) {
            continue;
        }
        let mut properties = group
            .properties
            .take()
            .ok_or("missing catalogue properties")?;
        let geometry = crate::group_geometry(
            group,
            |id| data.nodes.get(id).map(|n| [n.lon, n.lat]),
            |id| data.ways.get(id).map(|w| w.nodes.as_slice()),
        )?;
        if !include_geometry(&geometry.segments) {
            continue;
        }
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
        if let Some(write) = &mut emit {
            write(feature)?;
        } else {
            features.push(feature);
        }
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

#[test]
fn named_components_join_transitively_but_never_cross_names() {
    let ways = [
        (4, "a", vec![8, 9]),
        (3, "a", vec![3, 4]),
        (2, "b", vec![2, 3]),
        (1, "a", vec![1, 2, 2]),
        (5, "a", vec![2, 3]),
    ]
    .into_iter()
    .map(|(id, name, nodes)| {
        (
            id,
            RawWay {
                id,
                nodes: nodes.into(),
                name_key: name.into(),
                tags: Default::default(),
            },
        )
    })
    .collect::<crate::way_map::WayMap>();
    let named = ways.values().map(|w| (w.name_key.as_str(), w.id)).collect();
    let mut groups = components_by_name(&ways, named)
        .into_iter()
        .map(|(_, ids)| ids.into_iter().collect::<Vec<_>>())
        .collect::<Vec<_>>();
    groups.sort();
    assert_eq!(groups, vec![vec![1, 3, 5], vec![2], vec![4]]);
}

#[cfg(test)]
#[test]
fn classification_respects_catalogue_and_area_rules() {
    assert!(!catalogue("fish_pass"));
    assert!(catalogue("pressurised"));
    assert!(flowing_area("canal", ""));
    assert!(!flowing_area("fish_pass", ""));
    assert_eq!(area_event_kind("fish_pass"), Some("fish_pass"));
}
