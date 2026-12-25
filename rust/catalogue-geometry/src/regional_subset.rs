//! Python-compatible regional selection over one retained native dataset.
use crate::{id_order::IdSet, pbf, raw, Node};
#[path = "regional_spatial.rs"]
mod spatial;
use spatial::BoundsIndex;
use serde_json::{json, Value};
use std::collections::{BTreeSet, HashMap, HashSet};
#[path = "regional_adjacency.rs"]
mod adjacency;
use adjacency::{Lookup, Table};
type Ids = IdSet<i64>;
type Bounds = [f64; 4];
const MISSING_NODE_LIMIT: usize = 65_536;

fn missing_node_refs(
    data: &pbf::Imported,
    node_ways: &impl Lookup,
    limit: usize,
) -> Option<HashSet<i64>> {
    // Import and materialization list each retained way once in DatasetOrder.
    // The adjacency therefore covers every way node when that order is complete.
    if data.order.as_ref()?.ways.len() != data.ways.len() {
        return None;
    }
    let relation_nodes = data
        .relations
        .values()
        .flat_map(|r| &r.members)
        .filter(|m| m.kind == "node")
        .filter_map(|m| m.r#ref);
    let mut missing = HashSet::new();
    for id in node_ways.node_ids().chain(relation_nodes) {
        if !data.nodes.contains_key(&id) {
            missing.insert(id);
            if missing.len() > limit {
                return None;
            }
        }
    }
    Some(missing)
}

fn selected_nodes(nodes: &Ids, data: &pbf::Imported, missing: Option<&HashSet<i64>>) -> Vec<i64> {
    // Filter only after building the IdSet: missing IDs can affect its order.
    // When the missing-ID index exists, at most MISSING_NODE_LIMIT
    // entries can be filtered out. Avoid growing a second large array
    // geometrically while the complete set is still live.
    if let Some(missing) = missing {
        let mut selected = Vec::with_capacity(nodes.len());
        if missing.is_empty() {
            selected.extend(nodes.iter());
        } else {
            selected.extend(nodes.iter().filter(|id| !missing.contains(id)));
        }
        selected
    } else {
        nodes.iter().filter(|id| data.nodes.contains_key(id)).collect()
    }
}

#[cfg(test)]
#[path = "regional_expansion_tests.rs"]
mod expansion_tests;

#[cfg(test)]
#[path = "regional_attachment_tests.rs"]
mod attachment_tests;

#[cfg(test)]
#[path = "regional_neighbor_tests.rs"]
mod neighbor_tests;
fn water(t: &raw::Tags) -> bool {
    raw::tag(t, "natural") == "water" || !raw::tag(t, "water").is_empty()
}
fn structure(t: &raw::Tags) -> bool {
    matches!(raw::tag(t, "waterway"), "weir" | "dam" | "security_lock")
        || matches!(raw::tag(t, "barrier"), "weir" | "dam")
}
fn linear(t: &raw::Tags) -> bool {
    !raw::tag(t, "waterway").is_empty()
        || matches!(raw::tag(t, "barrier"), "weir" | "dam")
        || matches!(raw::tag(t, "natural"), "water" | "coastline")
        || !raw::tag(t, "water").is_empty()
}
fn bbox(data: &pbf::Imported, ids: impl Iterator<Item = i64>) -> Option<Bounds> {
    ids.filter_map(|id| data.nodes.get(&id))
        .fold(None, |b: Option<Bounds>, n| {
            Some(match b {
                None => [n.lon, n.lat, n.lon, n.lat],
                Some(b) => [
                    b[0].min(n.lon),
                    b[1].min(n.lat),
                    b[2].max(n.lon),
                    b[3].max(n.lat),
                ],
            })
        })
}
fn combine(a: Option<Bounds>, b: Option<Bounds>) -> Option<Bounds> {
    match (a, b) {
        (Some(a), Some(b)) => Some([
            a[0].min(b[0]),
            a[1].min(b[1]),
            a[2].max(b[2]),
            a[3].max(b[3]),
        ]),
        (a, b) => a.or(b),
    }
}
fn main_query_bounds(
    data: &pbf::Imported,
    main: &Ids,
    main_nodes: &Ids,
) -> (Option<Bounds>, Vec<Bounds>) {
    let ways: Vec<_> = main
        .iter()
        .filter_map(|id| data.ways.get(&id))
        .filter_map(|w| bbox(data, w.nodes.read_ids()))
        .collect();
    let overall = ways.iter().copied().map(Some).fold(None, combine);
    // Preserve the original extrema bits for signed zero and non-finite data.
    let overall = match overall {
        Some(b) if b.iter().any(|v| !v.is_finite() || *v == 0.0) => bbox(data, main_nodes.iter()),
        _ => overall,
    };
    (overall, ways)
}
enum Neighbors {
    One(i64),
    // Boxing the Vec header keeps the enum at two words, smaller than a Vec.
    // Only junctions pay for this extra allocation; single neighbors use none.
    #[allow(clippy::box_collection)]
    Many(Box<Vec<i64>>),
}
impl Neighbors {
    fn as_slice(&self) -> &[i64] {
        match self {
            Self::One(id) => std::slice::from_ref(id),
            Self::Many(ids) => ids,
        }
    }
    fn heap_bytes(&self) -> usize {
        match self {
            Self::One(_) => 0,
            Self::Many(ids) => {
                std::mem::size_of::<Vec<i64>>() + ids.capacity() * std::mem::size_of::<i64>()
            }
        }
    }
}
type Adjacency = HashMap<i64, Neighbors>;
fn push(map: &mut Adjacency, id: i64, value: i64) {
    use std::collections::hash_map::Entry;
    match map.entry(id) {
        Entry::Vacant(entry) => {
            entry.insert(Neighbors::One(value));
        }
        Entry::Occupied(mut entry) => {
            let neighbors = entry.get_mut();
            match neighbors {
                Neighbors::One(first) if *first != value => {
                    *neighbors = Neighbors::Many(Box::new(vec![*first, value]));
                }
                Neighbors::One(_) => (),
                Neighbors::Many(ids) => {
                    if ids.last() != Some(&value) {
                        ids.push(value);
                    }
                }
            }
        }
    }
}
// Store exactly the iteration order of the former temporary CPython-compatible
// set. Preserve each Vec's capacity so retained-memory accounting stays valid.
fn order_adjacency(map: &mut Adjacency) {
    for neighbors in map.values_mut() {
        let Neighbors::Many(ids) = neighbors else {
            continue;
        };
        let ordered = Ids::from_iter(ids.iter().copied());
        ids.clear();
        ids.extend(ordered.iter());
    }
}
fn adjacent(map: &Adjacency, key: i64) -> impl Iterator<Item = i64> + '_ {
    map.get(&key)
        .into_iter()
        .flat_map(Neighbors::as_slice)
        .copied()
}
fn members(data: &pbf::Imported, id: i64, ways: &mut Ids, rels: &mut Ids, seen: &mut HashSet<i64>) {
    if !seen.insert(id) {
        return;
    }
    let Some(r) = data.relations.get(&id) else {
        return;
    };
    rels.insert(id);
    for m in &r.members {
        if let Some(id) = m.r#ref {
            match m.kind.as_str() {
                "way" => ways.insert(id),
                "relation" => members(data, id, ways, rels, seen),
                _ => (),
            }
        }
    }
}
fn hashset(ids: &Ids) -> HashSet<i64> {
    ids.iter().collect()
}

// Return (touches the main course, contains an edge leaving it).
#[cfg(test)]
fn main_contact(nodes: &[i64], main: &Ids) -> (bool, bool) {
    contact_ids(nodes.iter().copied(), main)
}
fn contact_ids(nodes: impl Iterator<Item = i64>, main: &Ids) -> (bool, bool) {
    let mut previous = false;
    let mut touching = false;
    for node in nodes {
        let current = main.contains(node);
        if previous && !current {
            return (true, true);
        }
        touching |= current;
        previous = current;
    }
    (touching, false)
}
fn merge_iter(ids: &mut Ids, values: impl IntoIterator<Item = i64>) {
    for id in values {
        ids.insert(id);
    }
}

fn at_nodes(map: &impl Lookup, nodes: &Ids) -> Ids {
    let mut ids = Ids::default();
    let mut last_single = None;
    for n in nodes.iter() {
        let mut neighbors = map.neighbors(n);
        let Some(first) = neighbors.next() else { continue };
        if let Some(second) = neighbors.next() {
            ids.insert(first);
            ids.insert(second);
            merge_iter(&mut ids, neighbors);
            last_single = None;
        } else if last_single != Some(first) {
            ids.insert(first);
            last_single = Some(first);
        }
    }
    ids
}

fn expand_flowing(
    map: &impl Lookup,
    data: &pbf::Imported,
    main_nodes: &Ids,
    ways: &mut Ids,
) -> Option<Ids> {
    let mut frontier = main_nodes.copied();
    // set.copy() can change iteration order. Reuse the first lookup only
    // when it inserts neighboring ways in the same order as the main lookup.
    let reuse_first = frontier.iter().eq(main_nodes.iter());
    let mut main_candidates = None;
    let mut expanded = Ids::default();
    for depth in 0..3 {
        let candidates = at_nodes(map, &frontier);
        // Release this round's nodes before allocating the next frontier.
        drop(frontier);
        let flowing = Ids::from_iter(
            candidates
                .iter()
                .filter(|id| !raw::tag(&data.ways[id].tags, "waterway").is_empty()),
        );
        if depth == 0 && reuse_first {
            main_candidates = Some(candidates);
        } else {
            drop(candidates);
        }
        ways.merge(&flowing);
        // No fourth round consumes the final frontier or expansion history.
        if depth == 2 {
            break;
        }
        let new = flowing.difference(&hashset(&expanded));
        drop(flowing);
        expanded.merge(&new);
        frontier = Ids::from_iter(
            new.iter()
                .flat_map(|id| data.ways[&id].nodes.read_ids()),
        );
    }
    main_candidates
}

pub(crate) struct Index {
    direct: HashMap<String, Ids>,
    included: HashMap<String, Ids>,
    excluded: HashMap<String, Ids>,
    relations: HashMap<String, Ids>,
    node_ways: Table,
    missing_nodes: Option<HashSet<i64>>,
    way_relations: Adjacency,
    transfer: Ids,
    area_ways: HashSet<i64>,
    area_relations: HashSet<i64>,
    water_index: BoundsIndex,
    bridge_index: BoundsIndex,
    relation_index: BoundsIndex,
    structure_index: BoundsIndex,
    pub(crate) bytes: usize,
    pub(crate) library: String,
    pub(crate) version: String,
}
pub(crate) struct Selection {
    pub(crate) nodes: Vec<i64>,
    pub(crate) ways: Vec<i64>,
    pub(crate) relations: Vec<i64>,
}
impl Selection {
    pub(crate) fn value(&self) -> Value {
        json!({"schema_version":1,"node_ids":self.nodes,"way_ids":self.ways,"relation_ids":self.relations})
    }
    pub(crate) fn materialize(&self, data: &pbf::Imported) -> pbf::Imported {
        let ways = self
            .ways
            .iter()
            .map(|id| {
                let w = &data.ways[id];
                (
                    *id,
                    raw::RawWay {
                        id: *id,
                        nodes: w.nodes.clone(),
                        tags: w.tags.clone(),
                        name_key: w.name_key.clone(),
                    },
                )
            })
            .collect();
        let relations = self
            .relations
            .iter()
            .map(|id| {
                let r = &data.relations[id];
                (
                    *id,
                    raw::Relation {
                        id: *id,
                        tags: r.tags.clone(),
                        members: r
                            .members
                            .iter()
                            .map(|m| raw::Member {
                                kind: m.kind.clone(),
                                r#ref: m.r#ref,
                                role: m.role.clone(),
                            })
                            .collect(),
                    },
                )
            })
            .collect();
        self.with_records(data, ways, relations)
    }

    pub(crate) fn with_records(
        &self,
        data: &pbf::Imported,
        ways: crate::way_map::WayMap,
        relations: HashMap<i64, raw::Relation>,
    ) -> pbf::Imported {
        pbf::Imported {
            tag_orders: data
                .tag_orders
                .as_ref()
                .map(|orders| orders.subset(&self.nodes, &self.ways, &self.relations)),
            nodes: self
                .nodes
                .iter()
                .map(|id| {
                    let n = &data.nodes.at(id);
                    (
                        *id,
                        Node {
                            id: *id,
                            lon: n.lon,
                            lat: n.lat,
                        },
                    )
                })
                .collect(),
            ways,
            relations,
            node_tags: self
                .nodes
                .iter()
                .filter_map(|id| data.node_tags.get(id).map(|t| (*id, t.clone())))
                .collect(),
            order: Some(pbf::DatasetOrder {
                all_nodes_unordered: false,
                nodes: self.nodes.clone(),
                ways: self.ways.clone(),
                relations: self.relations.clone(),
            }),
        }
    }
}
impl Index {
    pub(crate) fn new(data: &pbf::Imported, library: &str, version: &str, directory: Option<&std::path::Path>) -> Result<Self, String> {
        let order = data.order.as_ref().ok_or("missing native dataset order")?;
        // Finish sorting the file-backed pairs before allocating the
        // identity tables, relation memberships and spatial indexes.
        let sorted = directory
            .map(|root| Table::build(root, data, &order.ways))
            .transpose()
            .map_err(|e| format!("node-way index: {e}"))?;
        let mut node_ways = HashMap::new();
        let mut way_relations = HashMap::new();
        let mut direct: HashMap<String, Ids> = HashMap::new();
        let mut included: HashMap<String, Ids> = HashMap::new();
        let mut excluded: HashMap<String, Ids> = HashMap::new();
        let mut relations: HashMap<String, Ids> = HashMap::new();
        // Way-only identities use sorted insertion into each component's set,
        // then CPython's set copy, exactly like way_only_components().
        let related: HashSet<_> = order
            .relations
            .iter()
            .filter(|id| raw::waterway(&data.relations[id]))
            .flat_map(|id| raw::walk(*id, &data.relations, false).0)
            .collect();
        let mut named = Vec::new();
        for id in &order.ways {
            let w = &data.ways[id];
            if !related.contains(id)
                && raw::tag(&w.tags, "wikidata").is_empty()
                && raw::catalogue(raw::tag(&w.tags, "waterway"))
                && !w.name_key.is_empty()
                && w.nodes.len() >= 2
            {
                named.push((w.name_key.as_str(), *id));
            }
        }
        drop(related);
        for ids in raw::named_components(&data.ways, named).into_values() {
            let first = *ids.first().unwrap();
            direct.insert(format!("W{first}"), Ids::from_iter(ids).copied());
        }
        for id in &order.ways {
            let w = &data.ways[id];
            let wd = raw::tag(&w.tags, "wikidata");
            if !wd.is_empty() {
                direct.entry(wd.into()).or_default().insert(*id);
            }
            if directory.is_none() {
                for n in &w.nodes {
                    push(&mut node_ways, *n, *id);
                }
            }
        }
        let mut transfers = Vec::new();
        for id in &order.relations {
            let r = &data.relations[id];
            let wd = raw::tag(&r.tags, "wikidata");
            let identity = if !wd.is_empty() {
                Some(wd.to_string())
            } else if raw::waterway(r) {
                Some(format!("R{id}"))
            } else {
                None
            };
            if let Some(wd) = &identity {
                relations.entry(wd.clone()).or_default().insert(*id);
            }
            if !raw::tag(&r.tags, "destination").is_empty()
                || r.members.iter().any(|m| {
                    m.kind == "way"
                        && matches!(m.role.as_deref(), Some("side_stream" | "anabranch"))
                })
            {
                transfers.push(*id);
            }
            for m in &r.members {
                if m.kind != "way" {
                    continue;
                }
                let Some(wid) = m.r#ref else {
                    continue;
                };
                push(&mut way_relations, wid, *id);
                if let Some(wd) = &identity {
                    if raw::waterway(r) {
                        let dest = if matches!(
                            m.role.as_deref(),
                            Some("side_stream" | "anabranch" | "tributary")
                        ) {
                            &mut excluded
                        } else {
                            &mut included
                        };
                        dest.entry(wd.clone()).or_default().insert(wid);
                    }
                }
            }
        }
        transfers.sort_unstable();
        let transfer = Ids::from_iter(transfers);
        let (mut waters, mut bridges, mut water_rels, mut structures) =
            (Vec::new(), Vec::new(), Vec::new(), Vec::new());
        for id in &order.ways {
            let w = &data.ways[id];
            let bridge = raw::tag(&w.tags, "bridge");
            if !bridge.is_empty() && bridge != "no" {
                if let Some(b) = bbox(data, w.nodes.read_ids()) {
                    bridges.push((*id, b));
                }
            }
            if w.nodes.len() >= 4
                && water(&w.tags)
                && w.nodes.endpoints().is_some_and(|(first, last)| first == last)
            {
                if let Some(b) = bbox(data, w.nodes.read_ids()) {
                    waters.push((*id, b));
                }
            }
        }
        for id in &order.relations {
            let r = &data.relations[id];
            if !structure(&r.tags)
                && !(raw::tag(&r.tags, "type") == "multipolygon" && water(&r.tags))
            {
                continue;
            }
            let b = r
                .members
                .iter()
                .filter(|m| m.kind == "way")
                .filter_map(|m| m.r#ref)
                .filter_map(|id| data.ways.get(&id))
                .map(|w| bbox(data, w.nodes.read_ids()))
                .fold(None, combine);
            if let Some(b) = b {
                if structure(&r.tags) {
                    structures.push((*id, b));
                }
                if raw::tag(&r.tags, "type") == "multipolygon" && water(&r.tags) {
                    water_rels.push((*id, b));
                }
            }
        }
        let area_ways = waters.iter().map(|e| e.0).collect();
        let area_relations = water_rels.iter().map(|e| e.0).collect();
        // Keep the conservative allowance for GEOS construction, even when
        // only the page directory survives for subsequent queries.
        let spatial_bytes = (waters.len() + bridges.len() + water_rels.len() + structures.len()) * 1024;
        let water_index = BoundsIndex::new(library, version, waters, directory)?;
        let bridge_index = BoundsIndex::new(library, version, bridges, directory)?;
        let relation_index = BoundsIndex::new(library, version, water_rels, directory)?;
        let structure_index = BoundsIndex::new(library, version, structures, directory)?;
        let node_ways = if let Some(table) = sorted {
            table
        } else {
            order_adjacency(&mut node_ways);
            Table::Heap(node_ways)
        };
        order_adjacency(&mut way_relations);
        let missing_nodes = missing_node_refs(data, &node_ways, MISSING_NODE_LIMIT);
        let map_bytes = |m: &Adjacency| {
            m.capacity() * 64 + m.values().map(Neighbors::heap_bytes).sum::<usize>()
        };
        let seed_bytes = |m: &HashMap<String, Ids>| {
            m.capacity() * 96
                + m.iter()
                    .map(|(k, v)| k.capacity() + v.estimated_bytes())
                    .sum::<usize>()
        };
        let bytes = node_ways.bytes()
            + missing_nodes.as_ref().map_or(0, |ids| ids.capacity() * 16)
            + map_bytes(&way_relations)
            + seed_bytes(&direct)
            + seed_bytes(&included)
            + seed_bytes(&excluded)
            + seed_bytes(&relations)
            + transfer.estimated_bytes()
            + spatial_bytes
            + 16384;
        Ok(Self {
            direct,
            included,
            excluded,
            relations,
            node_ways,
            missing_nodes,
            way_relations,
            transfer,
            area_ways,
            area_relations,
            water_index,
            bridge_index,
            relation_index,
            structure_index,
            bytes,
            library: library.into(),
            version: version.into(),
        })
    }
    fn at_nodes(&self, nodes: &Ids) -> Ids {
        at_nodes(&self.node_ways, nodes)
    }
    // Consume each temporary way set before looking up its neighbors.
    // The node set is local so it cannot overlap the next selection phase.
    fn adjacent_ways(&self, ways: Ids, data: &pbf::Imported) -> Ids {
        let nodes = Ids::from_iter(
            ways.iter()
                .filter_map(|id| data.ways.get(&id))
                .flat_map(|w| w.nodes.read_ids()),
        );
        drop(ways);
        self.at_nodes(&nodes)
    }
    fn related(&self, ways: Ids, data: &pbf::Imported) -> Ids {
        Ids::from_iter(
            ways.iter()
                .flat_map(|id| adjacent(&self.way_relations, id))
                .filter(|id| raw::waterway(&data.relations[id])),
        )
    }
    fn query_many(index: &BoundsIndex, bounds: &[Bounds]) -> Result<Ids, String> {
        let mut ids = Ids::default();
        for b in bounds {
            merge_iter(&mut ids, index.query(*b)?);
        }
        Ok(ids)
    }
    pub(crate) fn select(&self, data: &pbf::Imported, identity: &str) -> Result<Selection, String> {
        if identity.is_empty() {
            return Err("empty regional river identity".into());
        }
        let empty = Ids::default();
        let mut main = self
            .direct
            .get(identity)
            .unwrap_or(&empty)
            .difference(&hashset(self.excluded.get(identity).unwrap_or(&empty)))
            .union(self.included.get(identity).unwrap_or(&empty));
        let mut rels = self.relations.get(identity).unwrap_or(&empty).copied();
        let relation_id = {
            let mut mapped_relations = rels.iter().filter(|id| {
                data.relations.get(id).is_some_and(|relation| {
                    raw::waterway(relation) && crate::graph::matches_relation(relation, identity)
                })
            });
            match (mapped_relations.next(), mapped_relations.next()) {
                (first, None) => first,
                _ => None,
            }
        };
        let seeds: BTreeSet<_> = main.iter().collect();
        let repairs = crate::graph::repair::extend(
            data,
            identity,
            &seeds,
            relation_id,
            |node| self.node_ways.neighbors(node).collect(),
            |wid| adjacent(&self.way_relations, wid).any(|id| raw::waterway(&data.relations[&id])),
        );
        drop(seeds);
        merge_iter(&mut main, repairs.into_iter().map(|repair| repair.way_id));
        let mut ways = main.copied();
        let main_nodes = Ids::from_iter(
            main.iter()
                .filter_map(|id| data.ways.get(&id))
                .flat_map(|w| w.nodes.read_ids()),
        );
        {
            let candidates = expand_flowing(&self.node_ways, data, &main_nodes, &mut ways)
                .unwrap_or_else(|| self.at_nodes(&main_nodes));
            merge_iter(
                &mut ways,
                candidates.iter().filter(|id| linear(&data.ways[id].tags)),
            );
        }
        let (overall, main_bounds) = main_query_bounds(data, &main, &main_nodes);
        if let Some(b) = overall {
            ways.merge(&Ids::from_iter(self.water_index.query(b)?));
            ways.merge(&Self::query_many(&self.bridge_index, &main_bounds)?);
            let mut ids = self.relation_index.query(b)?;
            ids.sort_unstable();
            for id in ids {
                members(data, id, &mut ways, &mut rels, &mut HashSet::new());
            }
            let mut ids: Vec<_> = Self::query_many(&self.structure_index, &main_bounds)?
                .iter()
                .collect();
            ids.sort_unstable();
            for id in ids {
                members(data, id, &mut ways, &mut rels, &mut HashSet::new());
            }
        }
        drop(main_bounds);
        for id in ways.iter() {
            if let Some(rs) = self.way_relations.get(&id) {
                for rid in rs.as_slice().iter().copied() {
                    if raw::waterway(&data.relations[&rid]) {
                        rels.insert(rid);
                    }
                }
            }
        }
        let (mut outlets, mut touching) = (Ids::default(), Ids::default());
        let side_ways = ways.difference(&hashset(&main));
        drop(main);
        for id in side_ways.iter() {
            let Some(w) = data.ways.get(&id) else {
                continue;
            };
            let kind = raw::tag(&w.tags, "waterway");
            if !crate::shared_data::flowing_kind(kind, false) {
                continue;
            }
            let (touches, leaves) = contact_ids(w.nodes.read_ids(), &main_nodes);
            if touches {
                touching.insert(id);
            }
            if leaves {
                outlets.insert(id);
            }
        }
        drop((side_ways, main_nodes));
        let outlet_rels = self.related(outlets, data);
        let transfer_rels = self.related(touching, data).intersection(&self.transfer);
        for id in outlet_rels.union(&transfer_rels).iter() {
            members(data, id, &mut ways, &mut rels, &mut HashSet::new());
        }
        drop(outlet_rels);
        let transfer_ways = Ids::from_iter(
            transfer_rels
                .iter()
                .flat_map(|id| data.relations[&id].members.iter())
                .filter(|m| m.kind == "way")
                .filter_map(|m| m.r#ref),
        );
        drop(transfer_rels);
        let adjacent = self.adjacent_ways(transfer_ways, data);
        let neighbors = Ids::from_iter(
            adjacent
                .iter()
                .filter(|id| !raw::tag(&data.ways[id].tags, "waterway").is_empty()),
        );
        drop(adjacent);
        ways.merge(&neighbors);
        // This update receives a generator in Python, not a temporary set.
        for id in neighbors.iter() {
            if let Some(rs) = self.way_relations.get(&id) {
                for rid in rs.as_slice().iter().copied() {
                    if raw::waterway(&data.relations[&rid]) {
                        rels.insert(rid);
                    }
                }
            }
        }
        drop(neighbors);
        let mut boundary = Ids::from_iter(ways.iter().filter(|id| self.area_ways.contains(id)));
        merge_iter(
            &mut boundary,
            rels.iter()
                .filter(|id| self.area_relations.contains(id))
                .flat_map(|id| data.relations[&id].members.iter())
                .filter(|m| m.kind == "way")
                .filter_map(|m| m.r#ref),
        );
        let adjacent = self.adjacent_ways(boundary, data);
        merge_iter(
            &mut ways,
            adjacent.iter().filter(|id| {
                let t = &data.ways[id].tags;
                matches!(raw::tag(t, "waterway"), "weir" | "dam")
                    || matches!(raw::tag(t, "barrier"), "weir" | "dam")
            }),
        );
        drop(adjacent);
        let way_ids: Vec<_> = ways
            .iter()
            .filter(|id| data.ways.contains_key(id))
            .collect();
        // The final node set can be larger than all the way sets combined.
        drop(ways);
        let mut nodes = Ids::from_iter(
            way_ids
                .iter()
                .flat_map(|id| data.ways[id].nodes.read_ids()),
        );
        merge_iter(
            &mut nodes,
            rels.iter()
                .filter_map(|id| data.relations.get(&id))
                .flat_map(|r| r.members.iter())
                .filter(|m| m.kind == "node")
                .filter_map(|m| m.r#ref),
        );
        let relations = rels
            .iter()
            .filter(|id| data.relations.contains_key(id))
            .collect();
        drop(rels);
        Ok(Selection {
            nodes: selected_nodes(&nodes, data, self.missing_nodes.as_ref()),
            ways: way_ids,
            relations,
        })
    }
}

#[cfg(test)]
mod node_reference_tests {
    use super::*;

    #[test]
    fn main_bounds_preserve_the_previous_query_boxes() {
        let data = pbf::Imported {
            nodes: [
                (1, 7.0, 50.0),
                (9, 8.0, 49.0),
                (17, 6.0, 51.0),
                (25, 0.0, 50.0),
                (33, -0.0, 50.0),
                (41, f64::from_bits(0x7ff8_0000_0000_0001), 50.0),
                (49, f64::from_bits(0x7ff8_0000_0000_0002), 50.0),
            ]
            .into_iter()
            .map(|(id, lon, lat)| (id, Node { id, lon, lat }))
            .collect(),
            ways: [
                (1, vec![1, 9, 1, 57]),
                (9, vec![17, 9]),
                (17, vec![57]),
                (25, vec![33, 25]),
                (33, vec![25, 33, 1]),
                (41, vec![49, 41]),
                (49, vec![41, 1]),
            ]
            .into_iter()
            .map(|(id, nodes)| {
                (
                    id,
                    raw::RawWay {
                        id,
                        nodes: nodes.into(),
                        tags: Default::default(),
                        name_key: Default::default(),
                    },
                )
            })
            .collect(),
            relations: HashMap::new(),
            node_tags: HashMap::new(),
            tag_orders: None,
            order: None,
        };
        for ids in [
            vec![],
            vec![1],
            vec![9, 1, 17, 57],
            vec![17, 57],
            vec![25, 33],
            vec![41],
            vec![1, 49, 41],
        ] {
            let main = Ids::from_iter(ids);
            let ways: Vec<_> = main.iter().filter_map(|id| data.ways.get(&id)).collect();
            let nodes = Ids::from_iter(ways.iter().flat_map(|w| w.nodes.iter().copied()));
            let expected = bbox(&data, nodes.iter());
            let expected_ways = ways
                .iter()
                .filter_map(|w| bbox(&data, w.nodes.iter().copied()))
                .map(|b| b.map(f64::to_bits))
                .collect::<Vec<_>>();
            let (overall, way_bounds) = main_query_bounds(&data, &main, &nodes);
            assert_eq!(
                overall.map(|b| b.map(f64::to_bits)),
                expected.map(|b| b.map(f64::to_bits))
            );
            assert_eq!(
                way_bounds
                    .into_iter()
                    .map(|b| b.map(f64::to_bits))
                    .collect::<Vec<_>>(),
                expected_ways
            );
        }
    }

    #[test]
    fn missing_way_and_relation_nodes_keep_the_final_order_and_fallback() {
        let mut data = pbf::Imported {
            nodes: [1, 9, 25, 33, 41]
                .into_iter()
                .map(|id| {
                    (
                        id,
                        Node {
                            id,
                            lon: 0.0,
                            lat: 0.0,
                        },
                    )
                })
                .collect(),
            ways: crate::way_map::WayMap::from([(
                1,
                raw::RawWay {
                    id: 1,
                    nodes: vec![1, 9, 17, 25, 33].into(),
                    tags: Default::default(),
                    name_key: Default::default(),
                },
            )]),
            relations: HashMap::from([(
                1,
                raw::Relation {
                    id: 1,
                    tags: Default::default(),
                    members: [("node", 41), ("node", 49), ("way", 57)]
                        .into_iter()
                        .map(|(kind, id)| raw::Member {
                            kind: kind.into(),
                            r#ref: Some(id),
                            role: None,
                        })
                        .collect(),
                },
            )]),
            node_tags: HashMap::new(),
            tag_orders: None,
            order: Some(pbf::DatasetOrder {
                all_nodes_unordered: false,
                nodes: vec![1, 9, 25, 33, 41],
                ways: vec![1],
                relations: vec![1],
            }),
        };
        let mut adjacency = Adjacency::new();
        for id in &data.ways[&1].nodes {
            push(&mut adjacency, *id, 1);
        }
        let candidates = Ids::from_iter([1, 9, 17, 25, 33, 41, 49]);
        let expected = selected_nodes(&candidates, &data, None);
        let missing = missing_node_refs(&data, &adjacency, 2).unwrap();
        assert_eq!(missing, HashSet::from([17, 49]));
        assert_eq!(selected_nodes(&candidates, &data, Some(&missing)), expected);
        let fallback = missing_node_refs(&data, &adjacency, 1);
        assert!(fallback.is_none());
        assert_eq!(
            selected_nodes(&candidates, &data, fallback.as_ref()),
            expected
        );

        for id in [17, 49] {
            data.nodes.insert(
                id,
                Node {
                    id,
                    lon: 0.0,
                    lat: 0.0,
                },
            );
        }
        let complete = missing_node_refs(&data, &adjacency, 0).unwrap();
        assert!(complete.is_empty());
        assert_eq!(
            selected_nodes(&candidates, &data, Some(&complete)),
            candidates.iter().collect::<Vec<_>>()
        );
        data.order.as_mut().unwrap().ways.clear();
        assert!(missing_node_refs(&data, &adjacency, 2).is_none());
    }
}

#[cfg(test)]
mod adjacency_tests {
    use super::*;

    fn compact(original: &HashMap<i64, Vec<i64>>) -> Adjacency {
        let mut map =
            Adjacency::with_capacity_and_hasher(original.capacity(), original.hasher().clone());
        for (key, values) in original {
            for value in values {
                push(&mut map, *key, *value);
            }
        }
        order_adjacency(&mut map);
        map
    }
    fn legacy(map: &HashMap<i64, Vec<i64>>, keys: &Ids) -> Ids {
        let mut ids = Ids::default();
        for key in keys.iter() {
            if let Some(values) = map.get(&key) {
                merge_iter(&mut ids, Ids::from_iter(values.iter().copied()).iter());
            }
        }
        ids
    }
    fn prepared(map: &Adjacency, keys: &Ids) -> Ids {
        let mut ids = Ids::default();
        for key in keys.iter() {
            merge_iter(&mut ids, adjacent(map, key));
        }
        ids
    }
    #[test]
    fn compact_adjacency_preserves_exact_iteration() {
        let ids = [0, -1, -2, i64::MIN, i64::MAX, (1_i64 << 61) - 1, 8, 16, 24];
        for length in 0..256 {
            let original: Vec<_> = (0..length).map(|i| ids[i % ids.len()]).collect();
            let map = compact(&HashMap::from([(1, original.clone())]));
            let expected: Vec<_> = Ids::from_iter(original).iter().collect();
            assert_eq!(adjacent(&map, 1).collect::<Vec<_>>(), expected);
            assert_eq!(adjacent(&map, 2).count(), 0);
        }
    }
    #[test]
    fn repeated_and_overlapping_queries_preserve_final_set_order() {
        let mut original = HashMap::new();
        for key in -50_i64..50 {
            let values = (0..key.unsigned_abs() % 19)
                .map(|i| (i as i64 * 8 + key) % 53)
                .collect();
            original.insert(key, values);
        }
        let ordered = compact(&original);
        for offset in -75_i64..75 {
            let keys = Ids::from_iter((0..32).map(|i| (offset + i * 7) % 71));
            assert_eq!(
                prepared(&ordered, &keys).iter().collect::<Vec<_>>(),
                legacy(&original, &keys).iter().collect::<Vec<_>>()
            );
            // related() feeds a generator into a second set constructor.
            let expected = Ids::from_iter(keys.iter().flat_map(|key| {
                original
                    .get(&key)
                    .map(|v| Ids::from_iter(v.iter().copied()).iter().collect::<Vec<_>>())
                    .unwrap_or_default()
            }));
            let actual = Ids::from_iter(keys.iter().flat_map(|key| adjacent(&ordered, key)));
            assert_eq!(
                actual.iter().collect::<Vec<_>>(),
                expected.iter().collect::<Vec<_>>()
            );
        }
    }

    #[test]
    fn singleton_promotion_deduplicates_and_accounts_for_heap_storage() {
        assert_eq!(
            std::mem::size_of::<Neighbors>(),
            2 * std::mem::size_of::<i64>()
        );
        let mut map = Adjacency::new();
        push(&mut map, 17, 33);
        push(&mut map, 17, 33);
        assert_eq!(map[&17].as_slice(), &[33]);
        assert_eq!(map[&17].heap_bytes(), 0);
        push(&mut map, 17, -2);
        push(&mut map, 17, -2);
        push(&mut map, 17, 33);
        let Neighbors::Many(ids) = &map[&17] else {
            panic!("junction must be promoted")
        };
        assert_eq!(ids.as_slice(), &[33, -2, 33]);
        let bytes = map[&17].heap_bytes();
        assert_eq!(
            bytes,
            std::mem::size_of::<Vec<i64>>() + ids.capacity() * std::mem::size_of::<i64>()
        );
        order_adjacency(&mut map);
        assert_eq!(
            map[&17].as_slice(),
            Ids::from_iter([33, -2, 33]).iter().collect::<Vec<_>>()
        );
        assert_eq!(map[&17].heap_bytes(), bytes);
    }

    #[test]
    #[ignore = "manual release-mode inline versus prepared Vec adjacency benchmark"]
    fn compare_inline_adjacency() {
        use std::{hint::black_box, time::Instant};
        let count: i64 = std::env::var("FLUSSDIAGRAMME_ADJACENCY_BENCH_NODES")
            .ok()
            .map(|s| s.parse().unwrap())
            .unwrap_or(1_000_000);
        let mut previous: HashMap<i64, Vec<i64>> = HashMap::new();
        for key in 0..count {
            let degree = if key % 10 == 0 { 3 } else { 1 };
            for i in 0..degree {
                let value = key / 16 + i * 8;
                let ids = previous.entry(key).or_default();
                if ids.last() != Some(&value) {
                    ids.push(value);
                }
            }
        }
        let ordered = compact(&previous);
        for values in previous.values_mut() {
            if values.len() > 1 {
                let ids = Ids::from_iter(values.iter().copied());
                values.clear();
                values.extend(ids.iter());
            }
        }
        let old_bytes =
            previous.capacity() * 64 + previous.values().map(|v| v.capacity() * 8).sum::<usize>();
        let new_bytes =
            ordered.capacity() * 64 + ordered.values().map(Neighbors::heap_bytes).sum::<usize>();
        eprintln!("entries={count} previous_estimate={old_bytes} inline_estimate={new_bytes}");
        for width in [32_i64, 4096, 65536] {
            let keys = Ids::from_iter((0..width).map(|i| i * 104729 % count));
            let reference = || {
                let mut ids = Ids::default();
                for key in keys.iter() {
                    merge_iter(&mut ids, previous.get(&key).into_iter().flatten().copied());
                }
                ids
            };
            assert_eq!(
                reference().iter().collect::<Vec<_>>(),
                prepared(&ordered, &keys).iter().collect::<Vec<_>>()
            );
            let repeats = (1_000_000 / width).max(10);
            for round in 0..7 {
                let run_old = || {
                    let started = Instant::now();
                    for _ in 0..repeats {
                        black_box(reference());
                    }
                    started.elapsed().as_secs_f64()
                };
                let run_new = || {
                    let started = Instant::now();
                    for _ in 0..repeats {
                        black_box(prepared(&ordered, &keys));
                    }
                    started.elapsed().as_secs_f64()
                };
                let (old, new) = if round % 2 == 0 {
                    (run_old(), run_new())
                } else {
                    let new = run_new();
                    (run_old(), new)
                };
                eprintln!(
                    "width={width} round={round} previous={old:.6}s inline={new:.6}s ratio={:.4}",
                    new / old
                );
            }
        }
    }
    #[test]
    #[ignore = "manual release-mode adjacency preparation/query timing"]
    fn compare_adjacency_preparation_and_queries() {
        let original: HashMap<_, _> = (0..100_000_i64)
            .map(|key| {
                let degree = if key % 10 == 0 { 3 } else { 1 };
                (
                    key,
                    (0..degree).map(|i| key / 4 + i * 8).collect::<Vec<_>>(),
                )
            })
            .collect();
        let keys = Ids::from_iter(0..100_000);
        let started = std::time::Instant::now();
        let ordered = compact(&original);
        let preparation = started.elapsed().as_secs_f64();
        let started = std::time::Instant::now();
        let mut old = Vec::new();
        for _ in 0..10 {
            old = std::hint::black_box(legacy(&original, &keys))
                .iter()
                .collect();
        }
        let legacy_seconds = started.elapsed().as_secs_f64();
        let started = std::time::Instant::now();
        let mut new = Vec::new();
        for _ in 0..10 {
            new = std::hint::black_box(prepared(&ordered, &keys))
                .iter()
                .collect();
        }
        let prepared_seconds = started.elapsed().as_secs_f64();
        assert_eq!(old, new);
        eprintln!(
            "prepare={preparation:.6}s legacy={legacy_seconds:.6}s prepared={prepared_seconds:.6}s"
        );
    }
}
