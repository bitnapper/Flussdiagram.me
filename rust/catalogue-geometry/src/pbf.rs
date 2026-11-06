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
fn tags(tags: osmpbfreader::Tags) -> raw::Tags {
    tags.iter()
        .map(|(k, v)| (k.to_string(), v.to_string()))
        .collect()
}
#[derive(Default)]
pub(super) struct DatasetOrder {
    pub(super) nodes: Vec<i64>,
    pub(super) ways: Vec<i64>,
    pub(super) relations: Vec<i64>,
}
// The sorted variant is experimental and only constructed directly from a
// single ordered PBF. Per-river subsets and other importers keep their maps.
pub(super) enum NodeStore {
    Hash(HashMap<i64, Node>),
    Sorted(Vec<Node>),
}

impl Default for NodeStore {
    fn default() -> Self {
        Self::Hash(HashMap::new())
    }
}

impl FromIterator<(i64, Node)> for NodeStore {
    fn from_iter<T: IntoIterator<Item = (i64, Node)>>(iter: T) -> Self {
        Self::Hash(iter.into_iter().collect())
    }
}

impl std::ops::Index<&i64> for NodeStore {
    type Output = Node;

    fn index(&self, id: &i64) -> &Node {
        self.get(id).expect("missing node ID")
    }
}

impl NodeStore {
    pub(super) fn len(&self) -> usize {
        match self {
            Self::Hash(nodes) => nodes.len(),
            Self::Sorted(nodes) => nodes.len(),
        }
    }

    pub(super) fn capacity(&self) -> usize {
        match self {
            Self::Hash(nodes) => nodes.capacity(),
            Self::Sorted(nodes) => nodes.capacity(),
        }
    }

    pub(super) fn get(&self, id: &i64) -> Option<&Node> {
        match self {
            Self::Hash(nodes) => nodes.get(id),
            Self::Sorted(nodes) => nodes
                .binary_search_by_key(id, |node| node.id)
                .ok()
                .map(|index| &nodes[index]),
        }
    }

    pub(super) fn contains_key(&self, id: &i64) -> bool {
        self.get(id).is_some()
    }

    pub(super) fn insert(&mut self, id: i64, node: Node) -> Option<Node> {
        match self {
            Self::Hash(nodes) => nodes.insert(id, node),
            Self::Sorted(nodes) => match nodes.binary_search_by_key(&id, |node| node.id) {
                Ok(index) => Some(std::mem::replace(&mut nodes[index], node)),
                Err(index) => {
                    nodes.insert(index, node);
                    None
                }
            },
        }
    }

    pub(super) fn remove(&mut self, id: &i64) -> Option<Node> {
        match self {
            Self::Hash(nodes) => nodes.remove(id),
            Self::Sorted(nodes) => nodes
                .binary_search_by_key(id, |node| node.id)
                .ok()
                .map(|index| nodes.remove(index)),
        }
    }

    pub(super) fn keys(&self) -> impl Iterator<Item = &i64> {
        let (hash, sorted) = match self {
            Self::Hash(nodes) => (Some(nodes.keys()), None),
            Self::Sorted(nodes) => (None, Some(nodes.iter().map(|node| &node.id))),
        };
        hash.into_iter()
            .flatten()
            .chain(sorted.into_iter().flatten())
    }

    fn into_vec(self) -> Vec<Node> {
        match self {
            Self::Hash(nodes) => nodes.into_values().collect(),
            Self::Sorted(nodes) => nodes,
        }
    }

    fn push_imported(&mut self, node: Node) -> Result<bool, String> {
        match self {
            Self::Hash(nodes) => Ok(nodes.insert(node.id, node).is_none()),
            Self::Sorted(nodes) => {
                if let Some(last) = nodes.last_mut() {
                    if last.id > node.id {
                        return Err("sorted node experiment requires ascending PBF node IDs".into());
                    }
                    if last.id == node.id {
                        *last = node;
                        return Ok(false);
                    }
                }
                nodes.push(node);
                Ok(true)
            }
        }
    }
}

pub(super) struct Imported {
    pub(super) nodes: NodeStore,
    pub(super) ways: HashMap<i64, raw::RawWay>,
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
    read_with_tag_order(paths, osmium_command, filters, full_dataset, false)
}

pub(super) fn read_with_tag_order(
    paths: Vec<String>,
    osmium_command: &str,
    filters: &[String],
    full_dataset: bool,
    preserve_tag_order: bool,
) -> Result<Imported, String> {
    if preserve_tag_order && !full_dataset {
        return Err("PBF tag order requires full dataset import".into());
    }
    if paths.is_empty() || filters.is_empty() {
        return Err("PBF import requires paths and filters".into());
    }
    let sorted = preserve_tag_order
        && std::env::var_os("RIVERFAHRPLAN_EXPERIMENT_SORTED_NODES").is_some_and(|v| v == "1");
    if sorted && paths.len() != 1 {
        return Err("sorted node experiment requires exactly one PBF".into());
    }
    let mut nodes = if sorted {
        NodeStore::Sorted(Vec::new())
    } else {
        NodeStore::default()
    };
    let mut ways = HashMap::<i64, raw::RawWay>::new();
    let mut relations = HashMap::new();
    let mut node_tags = HashMap::<i64, raw::Tags>::new();
    let mut tag_orders = preserve_tag_order.then(crate::pbf_tag_order::TagOrders::default);
    let mut order = full_dataset.then(DatasetOrder::default);
    for path in paths {
        File::open(&path).map_err(|e| format!("PBF {path}: {e}"))?;
        let mut errors = tempfile::tempfile().map_err(|e| e.to_string())?;
        let mut child = Command::new(osmium_command)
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
            .stdout(Stdio::piped())
            .stderr(errors.try_clone().map_err(|e| e.to_string())?)
            .spawn()
            .map_err(|e| format!("osmium: {e}"))?;
        let mut seen_ways = HashSet::new();
        let mut seen_tagged_nodes = HashSet::new();
        let result = (|| -> Result<(), String> {
            let source = child.stdout.take().ok_or("missing osmium stdout")?;
            let mut reader = OsmPbfReader::new(source);
            for block in reader.primitive_blocks() {
                let block = block.map_err(|e| format!("PBF decode: {e}"))?;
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
                                if full_dataset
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

                                let inserted = nodes.push_imported(Node {
                                    id: n.id.0,
                                    // Division yields the same closest f64 as Python parsing osmium's decimal XML.
                                    lon: f64::from(n.decimicro_lon) / 10_000_000.0,
                                    lat: f64::from(n.decimicro_lat) / 10_000_000.0,
                                })?;
                                if let Some(order) = &mut order {
                                    if inserted {
                                        order.nodes.push(n.id.0);
                                    }
                                }
                            }
                            OsmObj::Way(w) => {
                                let id = w.id.0;
                                if let Some(order) = &mut order {
                                    if !ways.contains_key(&id) {
                                        order.ways.push(id);
                                    }
                                }
                                let mut record = raw::RawWay {
                                    id,
                                    nodes: w.nodes.into_iter().map(|n| n.0).collect(),
                                    tags: tags(w.tags),
                                    name_key: String::new(),
                                };
                                if full_dataset {
                                    if let Some(orders) = &mut tag_orders {
                                        crate::pbf_tag_order::update(
                                            &mut orders.ways,
                                            id,
                                            object_keys,
                                            &record.tags,
                                            if seen_ways.contains(&id) {
                                                ways.get(&id).map(|w| &w.tags)
                                            } else {
                                                None
                                            },
                                        );
                                    }
                                }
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
                                if let Some(order) = &mut order {
                                    if !relations.contains_key(&r.id.0) {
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
                                relations.insert(
                                    r.id.0,
                                    raw::Relation {
                                        id: r.id.0,
                                        tags: current_tags,
                                        members,
                                    },
                                );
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
    if sorted {
        eprintln!(
            "Rust: experimental sorted node store active ({} nodes)",
            nodes.len()
        );
    }
    Ok(Imported {
        nodes,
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
            way.tags.get("name").map(String::as_str).unwrap_or(""),
            &input.casefold,
            &spaces,
        );
    }
    let counts = json!({"nodes":nodes.len(),"ways":ways.len(),"relations":relations.len()});
    Ok((
        raw::RawRequest {
            schema_version: 3,
            nodes: nodes.into_vec(),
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
    fn sorted_import_replaces_duplicate_nodes_and_rejects_disorder() {
        let mut store = NodeStore::Sorted(Vec::new());
        let node = |id, lat| Node { id, lon: 0., lat };
        assert!(store.push_imported(node(1, 1.)).unwrap());
        assert!(!store.push_imported(node(1, 2.)).unwrap());
        assert!(store.push_imported(node(3, 3.)).unwrap());
        assert!(store.push_imported(node(2, 4.)).is_err());
        assert_eq!(store.keys().copied().collect::<Vec<_>>(), [1, 3]);
        assert_eq!(store[&1].lat, 2.);
        assert!(store.get(&2).is_none());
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
