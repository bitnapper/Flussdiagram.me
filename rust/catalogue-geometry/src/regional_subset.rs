//! Python-compatible regional selection over one retained native dataset.
use crate::{geos::BoundsIndex, id_order::IdSet, pbf, raw, Node};
use serde_json::{json, Value};
use std::collections::{HashMap, HashSet};
type Ids = IdSet<i64>;
type Bounds = [f64; 4];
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
fn push(map: &mut HashMap<i64, Vec<i64>>, id: i64, value: i64) {
    let v = map.entry(id).or_default();
    if v.last() != Some(&value) {
        v.push(value);
    }
}
// Store exactly the iteration order of the former temporary CPython-compatible
// set. Preserve each Vec's capacity so retained-memory accounting stays valid.
fn order_adjacency(map: &mut HashMap<i64, Vec<i64>>) {
    for ids in map.values_mut().filter(|ids| ids.len() > 1) {
        let ordered = Ids::from_iter(ids.iter().copied());
        ids.clear();
        ids.extend(ordered.iter());
    }
}
fn adjacent(map: &HashMap<i64, Vec<i64>>, key: i64) -> impl Iterator<Item = i64> + '_ {
    map.get(&key).into_iter().flatten().copied()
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
fn merge_iter(ids: &mut Ids, values: impl IntoIterator<Item = i64>) {
    for id in values {
        ids.insert(id);
    }
}

pub(crate) struct Index {
    direct: HashMap<String, Ids>,
    included: HashMap<String, Ids>,
    excluded: HashMap<String, Ids>,
    relations: HashMap<String, Ids>,
    node_ways: HashMap<i64, Vec<i64>>,
    way_relations: HashMap<i64, Vec<i64>>,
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
        pbf::Imported {
            tag_orders: data
                .tag_orders
                .as_ref()
                .map(|orders| orders.subset(&self.nodes, &self.ways, &self.relations)),
            nodes: self
                .nodes
                .iter()
                .map(|id| {
                    let n = &data.nodes[id];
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
            ways: self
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
                .collect(),
            relations: self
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
                .collect(),
            node_tags: self
                .nodes
                .iter()
                .filter_map(|id| data.node_tags.get(id).map(|t| (*id, t.clone())))
                .collect(),
            order: Some(pbf::DatasetOrder {
                nodes: self.nodes.clone(),
                ways: self.ways.clone(),
                relations: self.relations.clone(),
            }),
        }
    }
}
impl Index {
    pub(crate) fn new(data: &pbf::Imported, library: &str, version: &str) -> Result<Self, String> {
        let order = data.order.as_ref().ok_or("missing native dataset order")?;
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
        let mut parent = HashMap::new();
        let mut ports: HashMap<(&str, i64), i64> = HashMap::new();
        fn find(parent: &mut HashMap<i64, i64>, id: i64) -> i64 {
            let mut n = id;
            while parent[&n] != n {
                let p = parent[&n];
                let root = parent[&p];
                parent.insert(n, root);
                n = root;
            }
            n
        }
        for id in &order.ways {
            let w = &data.ways[id];
            if !related.contains(id)
                && raw::tag(&w.tags, "wikidata").is_empty()
                && raw::catalogue(raw::tag(&w.tags, "waterway"))
                && !w.name_key.is_empty()
                && w.nodes.len() >= 2
            {
                parent.insert(*id, *id);
                for node in &w.nodes {
                    if let Some(first) = ports.get(&(w.name_key.as_str(), *node)) {
                        let a = find(&mut parent, *id);
                        let b = find(&mut parent, *first);
                        parent.insert(a, b);
                    } else {
                        ports.insert((w.name_key.as_str(), *node), *id);
                    }
                }
            }
        }
        let mut candidates: Vec<_> = parent.keys().copied().collect();
        candidates.sort_unstable();
        let mut components: HashMap<i64, Ids> = HashMap::new();
        for id in candidates {
            let root = find(&mut parent, id);
            components.entry(root).or_default().insert(id);
        }
        for ids in components.into_values() {
            let first = ids.iter().min().unwrap();
            direct.insert(format!("W{first}"), ids.copied());
        }
        for id in &order.ways {
            let w = &data.ways[id];
            let wd = raw::tag(&w.tags, "wikidata");
            if !wd.is_empty() {
                direct.entry(wd.into()).or_default().insert(*id);
            }
            for n in &w.nodes {
                push(&mut node_ways, *n, *id);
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
                if let Some(b) = bbox(data, w.nodes.iter().copied()) {
                    bridges.push((*id, b));
                }
            }
            if w.nodes.len() >= 4 && w.nodes.first() == w.nodes.last() && water(&w.tags) {
                if let Some(b) = bbox(data, w.nodes.iter().copied()) {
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
                .map(|w| bbox(data, w.nodes.iter().copied()))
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
        order_adjacency(&mut node_ways);
        order_adjacency(&mut way_relations);
        let map_bytes = |m: &HashMap<i64, Vec<i64>>| {
            m.capacity() * 64 + m.values().map(|v| v.capacity() * 8).sum::<usize>()
        };
        let seed_bytes = |m: &HashMap<String, Ids>| {
            m.capacity() * 96
                + m.iter()
                    .map(|(k, v)| k.capacity() + v.estimated_bytes())
                    .sum::<usize>()
        };
        let bytes = map_bytes(&node_ways)
            + map_bytes(&way_relations)
            + seed_bytes(&direct)
            + seed_bytes(&included)
            + seed_bytes(&excluded)
            + seed_bytes(&relations)
            + transfer.estimated_bytes()
            + (waters.len() + bridges.len() + water_rels.len() + structures.len()) * 1024
            + 16384;
        Ok(Self {
            direct,
            included,
            excluded,
            relations,
            node_ways,
            way_relations,
            transfer,
            area_ways: waters.iter().map(|e| e.0).collect(),
            area_relations: water_rels.iter().map(|e| e.0).collect(),
            water_index: BoundsIndex::new(library, version, &waters)?,
            bridge_index: BoundsIndex::new(library, version, &bridges)?,
            relation_index: BoundsIndex::new(library, version, &water_rels)?,
            structure_index: BoundsIndex::new(library, version, &structures)?,
            bytes,
            library: library.into(),
            version: version.into(),
        })
    }
    fn at_nodes(&self, nodes: &Ids) -> Ids {
        let mut ids = Ids::default();
        for n in nodes.iter() {
            merge_iter(&mut ids, adjacent(&self.node_ways, n));
        }
        ids
    }
    fn related(&self, ways: &Ids, data: &pbf::Imported) -> Ids {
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
        let main = self
            .direct
            .get(identity)
            .unwrap_or(&empty)
            .difference(&hashset(self.excluded.get(identity).unwrap_or(&empty)))
            .union(self.included.get(identity).unwrap_or(&empty));
        let mut ways = main.copied();
        let mut rels = self.relations.get(identity).unwrap_or(&empty).copied();
        let main_nodes = Ids::from_iter(
            main.iter()
                .filter_map(|id| data.ways.get(&id))
                .flat_map(|w| w.nodes.iter().copied()),
        );
        let mut frontier = main_nodes.copied();
        let mut expanded = Ids::default();
        for _ in 0..3 {
            let candidates = self.at_nodes(&frontier);
            let flowing = Ids::from_iter(
                candidates
                    .iter()
                    .filter(|id| !raw::tag(&data.ways[id].tags, "waterway").is_empty()),
            );
            ways.merge(&flowing);
            let new = flowing.difference(&hashset(&expanded));
            expanded.merge(&new);
            frontier = Ids::from_iter(
                new.iter()
                    .flat_map(|id| data.ways[&id].nodes.iter().copied()),
            );
        }
        merge_iter(
            &mut ways,
            self.at_nodes(&main_nodes)
                .iter()
                .filter(|id| linear(&data.ways[id].tags)),
        );
        if let Some(b) = bbox(data, main_nodes.iter()) {
            let main_bounds: Vec<_> = main
                .iter()
                .filter_map(|id| data.ways.get(&id))
                .filter_map(|w| bbox(data, w.nodes.iter().copied()))
                .collect();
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
        for id in ways.iter() {
            if let Some(rs) = self.way_relations.get(&id) {
                for rid in rs.iter().copied() {
                    if raw::waterway(&data.relations[&rid]) {
                        rels.insert(rid);
                    }
                }
            }
        }
        let (mut outlets, mut touching) = (Ids::default(), Ids::default());
        for id in ways.difference(&hashset(&main)).iter() {
            let Some(w) = data.ways.get(&id) else {
                continue;
            };
            let kind = raw::tag(&w.tags, "waterway");
            if !raw::flowing(kind) || kind == "pressurised" {
                continue;
            }
            if w.nodes.iter().any(|n| main_nodes.contains(*n)) {
                touching.insert(id);
            }
            if w.nodes
                .windows(2)
                .any(|p| main_nodes.contains(p[0]) && !main_nodes.contains(p[1]))
            {
                outlets.insert(id);
            }
        }
        let outlet_rels = self.related(&outlets, data);
        let transfer_rels = self.related(&touching, data).intersection(&self.transfer);
        for id in outlet_rels.union(&transfer_rels).iter() {
            members(data, id, &mut ways, &mut rels, &mut HashSet::new());
        }
        let transfer_ways = Ids::from_iter(
            transfer_rels
                .iter()
                .flat_map(|id| data.relations[&id].members.iter())
                .filter(|m| m.kind == "way")
                .filter_map(|m| m.r#ref),
        );
        let transfer_nodes = Ids::from_iter(
            transfer_ways
                .iter()
                .filter_map(|id| data.ways.get(&id))
                .flat_map(|w| w.nodes.iter().copied()),
        );
        let neighbors = Ids::from_iter(
            self.at_nodes(&transfer_nodes)
                .iter()
                .filter(|id| !raw::tag(&data.ways[id].tags, "waterway").is_empty()),
        );
        ways.merge(&neighbors);
        // This update receives a generator in Python, not a temporary set.
        for id in neighbors.iter() {
            if let Some(rs) = self.way_relations.get(&id) {
                for rid in rs.iter().copied() {
                    if raw::waterway(&data.relations[&rid]) {
                        rels.insert(rid);
                    }
                }
            }
        }
        let mut boundary = Ids::from_iter(ways.iter().filter(|id| self.area_ways.contains(id)));
        merge_iter(
            &mut boundary,
            rels.iter()
                .filter(|id| self.area_relations.contains(id))
                .flat_map(|id| data.relations[&id].members.iter())
                .filter(|m| m.kind == "way")
                .filter_map(|m| m.r#ref),
        );
        let boundary_nodes = Ids::from_iter(
            boundary
                .iter()
                .filter_map(|id| data.ways.get(&id))
                .flat_map(|w| w.nodes.iter().copied()),
        );
        merge_iter(
            &mut ways,
            self.at_nodes(&boundary_nodes).iter().filter(|id| {
                let t = &data.ways[id].tags;
                matches!(raw::tag(t, "waterway"), "weir" | "dam")
                    || matches!(raw::tag(t, "barrier"), "weir" | "dam")
            }),
        );
        let way_ids: Vec<_> = ways
            .iter()
            .filter(|id| data.ways.contains_key(id))
            .collect();
        let mut nodes = Ids::from_iter(
            way_ids
                .iter()
                .flat_map(|id| data.ways[id].nodes.iter().copied()),
        );
        merge_iter(
            &mut nodes,
            rels.iter()
                .filter_map(|id| data.relations.get(&id))
                .flat_map(|r| r.members.iter())
                .filter(|m| m.kind == "node")
                .filter_map(|m| m.r#ref),
        );
        Ok(Selection {
            nodes: nodes
                .iter()
                .filter(|id| data.nodes.contains_key(id))
                .collect(),
            ways: way_ids,
            relations: rels
                .iter()
                .filter(|id| data.relations.contains_key(id))
                .collect(),
        })
    }
}

#[cfg(test)]
mod adjacency_tests {
    use super::*;

    fn legacy(map: &HashMap<i64, Vec<i64>>, keys: &Ids) -> Ids {
        let mut ids = Ids::default();
        for key in keys.iter() {
            if let Some(values) = map.get(&key) {
                merge_iter(&mut ids, Ids::from_iter(values.iter().copied()).iter());
            }
        }
        ids
    }
    fn prepared(map: &HashMap<i64, Vec<i64>>, keys: &Ids) -> Ids {
        let mut ids = Ids::default();
        for key in keys.iter() {
            merge_iter(&mut ids, adjacent(map, key));
        }
        ids
    }
    #[test]
    fn prepared_adjacency_preserves_exact_iteration_and_capacity() {
        let ids = [0, -1, -2, i64::MIN, i64::MAX, (1_i64 << 61) - 1, 8, 16, 24];
        for length in 0..256 {
            let original: Vec<_> = (0..length).map(|i| ids[i % ids.len()]).collect();
            let mut map = HashMap::from([(1, original.clone())]);
            let capacity = map[&1].capacity();
            order_adjacency(&mut map);
            let expected: Vec<_> = Ids::from_iter(original).iter().collect();
            assert_eq!(map[&1], expected);
            assert_eq!(map[&1].capacity(), capacity);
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
        let mut ordered = original.clone();
        order_adjacency(&mut ordered);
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
        let mut ordered = original.clone();
        let started = std::time::Instant::now();
        order_adjacency(&mut ordered);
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
