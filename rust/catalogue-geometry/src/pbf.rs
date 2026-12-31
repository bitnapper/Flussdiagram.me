//! Preserve osmium selection, import its PBF stream natively, merge in argument order.
use super::*;
#[path = "pbf_selection.rs"]
mod selection;
#[path = "pbf_shared.rs"]
pub(crate) mod shared;
const BOUNDARY_FILTER: &str = "wr/boundary=administrative,national_park,protected_area";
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
pub(super) fn normalize(
    name: &str,
    folds: &HashMap<char, String>,
    spaces: &HashSet<char>,
) -> String {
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
// Bounded, import-local interning. Collisions only replace the lookup
// candidate. Equality is always checked before sharing a tag map.
pub(crate) struct WayTags {
    slots: Vec<std::sync::Weak<raw::Tags>>,
}
impl WayTags {
    pub(crate) fn new() -> Self {
        Self {
            slots: std::iter::repeat_with(std::sync::Weak::new)
                .take(16384)
                .collect(),
        }
    }
    pub(crate) fn share(&mut self, mut tags: raw::Tags) -> std::sync::Arc<raw::Tags> {
        use std::hash::{Hash, Hasher};
        let mut hash = std::collections::hash_map::DefaultHasher::new();
        tags.hash(&mut hash);
        let index = hash.finish() as usize % self.slots.len();
        if let Some(found) = self.slots[index].upgrade() {
            if *found == tags {
                return found;
            }
        }
        // JSON snapshots grow tag vectors geometrically. Trim only retained maps.
        tags.shrink_to_fit();
        let shared = std::sync::Arc::new(tags);
        self.slots[index] = std::sync::Arc::downgrade(&shared);
        shared
    }
}
// Snapshots serialize shared maps by value. Intern each way as it is
// decoded so restoring a region never requires a second, unshared copy.
pub(crate) struct SnapshotWays(pub(crate) crate::way_map::WayMap);
impl<'de> serde::Deserialize<'de> for SnapshotWays {
    fn deserialize<D: serde::Deserializer<'de>>(decoder: D) -> Result<Self, D::Error> {
        struct Ways;
        impl<'de> serde::de::Visitor<'de> for Ways {
            type Value = SnapshotWays;
            fn expecting(&self, f: &mut std::fmt::Formatter) -> std::fmt::Result {
                f.write_str("regional way map")
            }
            fn visit_map<A: serde::de::MapAccess<'de>>(
                self,
                mut input: A,
            ) -> Result<Self::Value, A::Error> {
                let mut pool = WayTags::new();
                let mut blocks = crate::way_nodes::Blocks::default();
                let dir = std::env::temp_dir();
                let mut ways = crate::way_map::WayMap::default();
                while let Some((id, mut way)) = input.next_entry::<i64, raw::RawWay>()? {
                    way.tags = pool.share(std::sync::Arc::unwrap_or_clone(way.tags));
                    ways.insert(id, way);
                    blocks
                        .add(&dir, &mut ways, id)
                        .map_err(serde::de::Error::custom)?;
                }
                blocks
                    .flush(&dir, &mut ways)
                    .map_err(serde::de::Error::custom)?;
                Ok(SnapshotWays(ways))
            }
        }
        decoder.deserialize_map(Ways)
    }
}
fn tags(tags: osmpbfreader::Tags) -> raw::Tags {
    raw::Tags::from_pbf(tags)
}
#[derive(Default, serde::Serialize, serde::Deserialize)]
pub(super) struct DatasetOrder {
    // Only private native batches may omit the ID list for a complete table.
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub(super) all_nodes_unordered: bool,
    pub(super) nodes: Vec<i64>,
    pub(super) ways: Vec<i64>,
    pub(super) relations: Vec<i64>,
}
#[derive(serde::Serialize, serde::Deserialize)]
pub(super) struct Imported {
    #[serde(with = "crate::node_store::batch_nodes")]
    pub(super) nodes: crate::node_store::Nodes,
    pub(super) ways: crate::way_map::WayMap,
    pub(super) relations: HashMap<i64, raw::Relation>,
    // Only tagged nodes allocate another entry; catalogue-only imports stay unchanged.
    pub(super) node_tags: HashMap<i64, raw::Tags>,
    pub(super) tag_orders: Option<crate::pbf_tag_order::TagOrders>,
    pub(super) order: Option<DatasetOrder>,
}
impl Imported {
    pub(super) fn counts(&self) -> Value {
        json!({"nodes":self.nodes.len(),"ways":self.ways.len(),"relations":self.relations.len()})
    }
}

fn merge_node_tags(
    current: &mut HashMap<i64, raw::Tags>,
    seen: &mut HashSet<i64>,
    id: i64,
    mut tags: raw::Tags,
) {
    if !seen.insert(id) {
        if let Some(mut previous) = current.remove(&id) {
            previous.extend(tags);
            tags = previous;
        }
    }
    if tags.is_empty() {
        current.remove(&id);
    } else {
        current.insert(id, tags);
    }
}

pub(super) fn read(
    paths: Vec<String>,
    osmium_command: &str,
    filters: &[String],
    full_dataset: bool,
) -> Result<Imported, String> {
    let mode = if full_dataset {
        ImportMode::Full
    } else {
        ImportMode::Geometry
    };
    read_with_tag_order(paths, osmium_command, filters, mode, false, None)
}

#[derive(Clone, Copy, PartialEq, Eq)]
pub(super) enum ImportMode {
    Geometry,
    Full,
    // Regional selections establish their own node order. Preserve way and
    // relation order and all tags, even when skipping the original node IDs.
    Regional,
}

pub(super) fn read_with_tag_order(
    paths: Vec<String>,
    osmium_command: &str,
    filters: &[String],
    mode: ImportMode,
    preserve_tag_order: bool,
    node_dir: Option<&std::path::Path>,
) -> Result<Imported, String> {
    read_objects(
        paths,
        osmium_command,
        filters,
        mode,
        preserve_tag_order,
        node_dir,
        ObjectSource::Dataset,
    )
}

pub(super) fn read_boundaries(
    paths: Vec<String>,
    osmium_command: &str,
    node_dir: Option<&std::path::Path>,
    archive: Option<&mut crate::areas::Archive>,
) -> Result<Imported, String> {
    // Boundary geometry needs node order and coordinates, but no node tags.
    read_objects(
        paths,
        osmium_command,
        &[BOUNDARY_FILTER.into()],
        ImportMode::Full,
        false,
        node_dir,
        ObjectSource::Boundaries(archive),
    )
}

enum ObjectSource<'a> {
    Dataset,
    Boundaries(Option<&'a mut crate::areas::Archive>),
}

fn read_objects(
    paths: Vec<String>,
    osmium_command: &str,
    filters: &[String],
    mode: ImportMode,
    preserve_tag_order: bool,
    node_dir: Option<&std::path::Path>,
    source: ObjectSource<'_>,
) -> Result<Imported, String> {
    let full_dataset = mode != ImportMode::Geometry;
    let (keep_node_tags, mut archive) = match source {
        ObjectSource::Dataset => (full_dataset, None),
        ObjectSource::Boundaries(archive) => (false, archive),
    };
    if preserve_tag_order && !full_dataset {
        return Err("PBF tag order requires full dataset import".into());
    }
    if paths.is_empty() || filters.is_empty() {
        return Err("PBF import requires paths and filters".into());
    }
    let (mut nodes, mut ways, mut relations) = (
        crate::node_store::Import::new(node_dir)
            .map_err(|e| format!("creating node table: {e}"))?,
        crate::way_map::WayMap::default(),
        HashMap::new(),
    );
    let mut way_tags = WayTags::new();
    let mut blocks = crate::way_nodes::Blocks::default();
    let mut node_tags = HashMap::<i64, raw::Tags>::new();
    let mut tag_orders = preserve_tag_order.then(crate::pbf_tag_order::TagOrders::default);
    let mut order = full_dataset.then(DatasetOrder::default);
    for (index, path) in paths.into_iter().enumerate() {
        if index != 0 {
            nodes
                .next_source()
                .map_err(|e| format!("merging node tables: {e}"))?;
        }
        let mut input = File::open(&path).map_err(|e| format!("PBF {path}: {e}"))?;
        let mut selection = if crate::runtime_profile::memory_option("FLUSSDIAGRAMME_NATIVE_PBF")
            && path.ends_with(".pbf")
            && !path.ends_with(".osh.pbf")
        {
            selection::Selection::scan(&mut input, filters)?
        } else {
            None
        };
        let mut errors = tempfile::tempfile().map_err(|e| e.to_string())?;
        // With mapped nodes, keep the filter's reference index and the new
        // Rust tables out of memory at the same time. One anonymous file per
        // input also preserves merge order and cleanup on failure.
        let staged = node_dir
            .filter(|_| selection.is_none())
            .filter(|_| std::env::var("FLUSSDIAGRAMME_STAGE_PBF").as_deref() == Ok("1"))
            .map(tempfile::tempfile_in)
            .transpose()
            .map_err(|e| format!("creating filtered PBF: {e}"))?;
        let stdout = match &staged {
            Some(file) => Stdio::from(file.try_clone().map_err(|e| e.to_string())?),
            None => Stdio::piped(),
        };
        let mut child = if selection.is_some() {
            None
        } else {
            Some(
                Command::new(osmium_command)
                    .args([
                        "tags-filter",
                        "--no-progress",
                        "-f",
                        "pbf",
                        "-o",
                        "-",
                        &path,
                    ])
                    .args(filters)
                    .stdin(Stdio::null())
                    .stdout(stdout)
                    .stderr(errors.try_clone().map_err(|e| e.to_string())?)
                    .spawn()
                    .map_err(|e| format!("osmium: {e}"))?,
            )
        };
        let mut reserve_ways = mode == ImportMode::Regional && archive.is_none();
        let mut seen_ways = HashSet::new();
        let mut seen_tagged_nodes = HashSet::new();
        let result = (|| -> Result<(), String> {
            let source: Box<dyn Read> = if let Some(child) = child.as_mut() {
                if let Some(mut file) = staged {
                    // wait() caches the exit status for the common error handler.
                    if !child.wait().map_err(|e| e.to_string())?.success() {
                        return Ok(());
                    }
                    let bytes = file.stream_position().map_err(|e| e.to_string())?;
                    file.rewind().map_err(|e| e.to_string())?;
                    eprintln!("Rust: osmium filter exited; decoding staged PBF ({bytes} bytes)");
                    Box::new(std::io::BufReader::new(file))
                } else {
                    Box::new(child.stdout.take().ok_or("missing osmium stdout")?)
                }
            } else {
                Box::new(input)
            };
            let mut reader = OsmPbfReader::new(source);
            for block in reader.primitive_blocks() {
                let mut block = block.map_err(|e| format!("PBF decode: {e}"))?;
                if let Some(selected) = &mut selection {
                    for group in &mut block.primitivegroup {
                        selected.prune(group, &block.stringtable.s)?;
                    }
                }
                for group in &block.primitivegroup {
                    let mut keys = if preserve_tag_order {
                        Some(crate::pbf_tag_order::group_orders(group, &block)?.into_iter())
                    } else {
                        None
                    };
                    for object in osmpbfreader::groups::iter(group, &block) {
                        let object_keys = match &mut keys {
                            Some(keys) => keys.next().ok_or("missing PBF tag-order record")?,
                            None => None,
                        };
                        match object {
                            OsmObj::Node(n) => {
                                let fresh = nodes
                                    .push(Node {
                                        id: n.id.0,
                                        // Match Python parsing osmium's decimal coordinates.
                                        lon: f64::from(n.decimicro_lon) / 10_000_000.0,
                                        lat: f64::from(n.decimicro_lat) / 10_000_000.0,
                                    })
                                    .map_err(|e| format!("writing node table: {e}"))?;
                                if fresh && mode == ImportMode::Full {
                                    if let Some(order) = &mut order {
                                        order.nodes.push(n.id.0);
                                    }
                                }
                                if keep_node_tags
                                    && (!n.tags.is_empty() || node_tags.contains_key(&n.id.0))
                                {
                                    let current = tags(n.tags);
                                    if let Some(orders) = &mut tag_orders {
                                        crate::pbf_tag_order::update(
                                            &mut orders.nodes,
                                            n.id.0,
                                            object_keys,
                                            &current,
                                            if seen_tagged_nodes.contains(&n.id.0) {
                                                node_tags.get(&n.id.0)
                                            } else {
                                                None
                                            },
                                        );
                                    }
                                    merge_node_tags(
                                        &mut node_tags,
                                        &mut seen_tagged_nodes,
                                        n.id.0,
                                        current,
                                    );
                                }
                            }
                            OsmObj::Way(w) => {
                                // Delay allocation until node filtering has usually finished.
                                // Avoid multiple rehashes without counting overlapping ways twice.
                                if reserve_ways {
                                    reserve_ways = false;
                                    if let Some(selected) = &selection {
                                        let ids = selected.way_ids();
                                        if index == 0 {
                                            if let Some(order) = &mut order {
                                                order.ways.reserve_exact(ids.len());
                                            }
                                        }
                                        if ids.len() > ways.capacity() - ways.len() {
                                            ways.reserve_missing(ids);
                                        }
                                    }
                                }
                                let id = w.id.0;
                                let mut record = raw::RawWay {
                                    id,
                                    nodes: w.nodes.into_iter().map(|n| n.0).collect(),
                                    tags: way_tags.share(tags(w.tags)),
                                    name_key: Default::default(),
                                };
                                if let Some(out) = archive.as_deref_mut() {
                                    out.push_way(record, !seen_ways.insert(id))?;
                                    continue;
                                }
                                // The first input starts with an empty map. It already
                                // tracks every way seen in this extract. Later extracts
                                // must distinguish replacements from local duplicates.
                                let known = ways.contains_key(&id);
                                if !known {
                                    if let Some(order) = &mut order {
                                        order.ways.push(id);
                                    }
                                }
                                let duplicate = if index == 0 {
                                    known
                                } else {
                                    !seen_ways.insert(id)
                                };
                                if let Some(orders) = &mut tag_orders {
                                    crate::pbf_tag_order::update(
                                        &mut orders.ways,
                                        id,
                                        object_keys,
                                        &record.tags,
                                        if duplicate {
                                            ways.get(&id).map(|w| w.tags.as_ref())
                                        } else {
                                            None
                                        },
                                    );
                                }
                                if duplicate {
                                    if let Some(previous) = ways.remove(&id) {
                                        if record.nodes.is_empty() {
                                            record.nodes = previous.nodes;
                                        }
                                        let mut merged =
                                            std::sync::Arc::unwrap_or_clone(previous.tags);
                                        merged.extend(std::sync::Arc::unwrap_or_clone(record.tags));
                                        record.tags = way_tags.share(merged);
                                    }
                                }
                                ways.insert(id, record);
                                if let Some(dir) = node_dir {
                                    blocks
                                        .add(dir, &mut ways, id)
                                        .map_err(|e| format!("writing way nodes: {e}"))?;
                                }
                            }
                            OsmObj::Relation(r) => {
                                if let Some(order) = &mut order {
                                    if archive.is_none() && !relations.contains_key(&r.id.0) {
                                        order.relations.push(r.id.0);
                                    }
                                }
                                let current_tags = tags(r.tags);
                                if full_dataset {
                                    if let Some(orders) = &mut tag_orders {
                                        crate::pbf_tag_order::update(
                                            &mut orders.relations,
                                            r.id.0,
                                            object_keys,
                                            &current_tags,
                                            None,
                                        );
                                    }
                                }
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
                                let record = raw::Relation {
                                    id: r.id.0,
                                    tags: current_tags,
                                    members,
                                };
                                if let Some(out) = archive.as_deref_mut() {
                                    out.push_relation(record)?;
                                } else {
                                    relations.insert(record.id, record);
                                }
                            }
                        }
                    }
                    if keys.is_some_and(|mut keys| keys.next().is_some()) {
                        return Err("excess PBF tag-order records".into());
                    }
                }
            }
            Ok(())
        })();
        if let Some(mut child) = child {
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
                if let Err(reason) = result {
                    return Err(format!(
                        "osmium tags-filter failed ({status}): {message} ({reason})"
                    ));
                }
                return Err(format!("osmium tags-filter failed ({status}): {message}"));
            }
        }
        result?;
    }
    if let Some(dir) = node_dir {
        blocks
            .flush(dir, &mut ways)
            .map_err(|e| format!("writing way nodes: {e}"))?;
    }
    Ok(Imported {
        nodes: nodes
            .finish()
            .map_err(|e| format!("mapping node table: {e}"))?,
        ways,
        relations,
        node_tags,
        tag_orders,
        order,
    })
}

pub(super) fn load(input: PbfRequest) -> Result<(raw::RawRequest, Value, f64), String> {
    if input.schema_version != 4 {
        return Err("PBF catalogue import requires schema_version 4".into());
    }
    let started = Instant::now();
    let Imported {
        nodes,
        mut ways,
        relations,
        ..
    } = read(input.paths, &input.osmium_command, &input.filters, false)?;
    let spaces: HashSet<_> = input.whitespace.chars().collect();
    for way in ways.values_mut() {
        way.name_key = normalize(
            way.tags.get("name").map(|v| v.as_str()).unwrap_or(""),
            &input.casefold,
            &spaces,
        )
        .into();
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

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn regional_import_skips_only_node_order_across_overlapping_inputs() {
        let dir = tempfile::tempdir().unwrap();
        let xml = dir.path().join("input.osm");
        let pbf = dir.path().join("input.osm.pbf");
        std::fs::write(
            &xml,
            r#"<osm version="0.6">
                <node id="1" lat="48" lon="11"><tag k="name" v="source"/></node>
                <node id="2" lat="49" lon="12"/>
                <way id="3"><nd ref="1"/><nd ref="2"/><tag k="waterway" v="river"/></way>
                <relation id="4"><member type="way" ref="3" role="main_stream"/>
                    <tag k="type" v="waterway"/></relation>
            </osm>"#,
        )
        .unwrap();
        let status = Command::new("osmium")
            .arg("cat")
            .arg(xml)
            .arg("-o")
            .arg(&pbf)
            .status();
        match status {
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => return,
            result => assert!(result.unwrap().success()),
        }
        let import = |mode| {
            read_with_tag_order(
                vec![pbf.to_str().unwrap().to_owned(); 2],
                "osmium",
                &["w/waterway".into(), "r/type=waterway".into()],
                mode,
                true,
                Some(dir.path()),
            )
            .unwrap()
        };
        let mut full = import(ImportMode::Full);
        let mut regional = import(ImportMode::Regional);
        let order = full.order.as_mut().unwrap();
        assert_eq!(order.nodes, [1, 2]);
        assert_eq!(order.ways, [3]);
        assert_eq!(order.relations, [4]);
        order.nodes.clear();
        assert_eq!(regional.order.as_ref().unwrap().nodes.capacity(), 0);
        assert_eq!(regional.node_tags[&1]["name"], "source");
        // Batch serialization expects materialized coordinates.
        full.nodes = full.nodes.iter().collect();
        regional.nodes = regional.nodes.iter().collect();
        assert_eq!(
            serde_json::to_value(&full).unwrap(),
            serde_json::to_value(&regional).unwrap()
        );
    }

    #[test]
    fn way_tag_sharing_checks_collisions_and_releases_unused_maps() {
        let mut pool = WayTags {
            slots: vec![std::sync::Weak::new()],
        };
        let tags = raw::Tags::from([("waterway".into(), "stream".into())]);
        let first = pool.share(tags.clone());
        let second = pool.share(tags);
        assert!(std::sync::Arc::ptr_eq(&first, &second));
        let other = pool.share(raw::Tags::new());
        assert!(other.is_empty());
        assert_eq!(first["waterway"], "stream");
        drop(other);
        assert!(pool.slots[0].upgrade().is_none());
    }

    #[test]
    fn snapshot_ways_restore_sharing_without_changing_json() {
        let input = serde_json::json!({
            "1":{"id":1,"nodes":[2,3],"tags":{"waterway":"stream"},"name_key":""},
            "2":{"id":2,"nodes":[3,4],"tags":{"waterway":"stream"},"name_key":""}
        });
        let SnapshotWays(ways) =
            serde_json::from_slice(&serde_json::to_vec(&input).unwrap()).unwrap();
        assert!(std::sync::Arc::ptr_eq(&ways[&1].tags, &ways[&2].tags));
        assert_eq!(serde_json::to_value(ways).unwrap(), input);
    }

    #[test]
    fn node_tags_merge_within_extract_and_replace_between_extracts() {
        let mut tags = HashMap::new();
        let mut seen = HashSet::new();
        let named = raw::Tags::from([("name".into(), "first".into())]);
        merge_node_tags(&mut tags, &mut seen, 1, named.clone());
        merge_node_tags(&mut tags, &mut seen, 1, raw::Tags::new());
        assert_eq!(tags[&1], named);
        merge_node_tags(
            &mut tags,
            &mut seen,
            1,
            raw::Tags::from([("waterway".into(), "weir".into())]),
        );
        assert_eq!(tags[&1].len(), 2);
        seen.clear(); // The next extract replaces all old tags.
        merge_node_tags(&mut tags, &mut seen, 1, raw::Tags::new());
        assert!(!tags.contains_key(&1));
        merge_node_tags(&mut tags, &mut seen, 1, named.clone());
        assert_eq!(tags[&1], named);
    }
}
