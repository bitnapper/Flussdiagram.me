//! Directed terminal-parent proof and ordered positions on the selected stem.
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::collections::{BTreeSet, HashMap, HashSet};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Way {
    pub(crate) id: i64,
    pub(crate) nodes: Vec<i64>,
    pub(crate) tags: crate::raw::Tags,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Relation {
    pub(crate) id: i64,
    pub(crate) tags: crate::raw::Tags,
    // Preserve the reference set iteration for equal-hop parent routes.
    pub(crate) main_way_ids: Vec<i64>,
    pub(crate) member_way_ids: Vec<i64>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Membership {
    pub(crate) way_id: i64,
    pub(crate) relation_ids: Vec<i64>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct TerminalRequest {
    pub(crate) schema_version: u32,
    pub(crate) path: Vec<i64>,
    pub(crate) main_nodes: Vec<i64>,
    pub(crate) main_edges: Vec<[i64; 2]>,
    pub(crate) main_way_ids: Vec<i64>,
    pub(crate) terminal_way_ids: [Vec<i64>; 2],
    pub(crate) existing_nodes: Vec<i64>,
    pub(crate) ways: Vec<Way>,
    pub(crate) relations: Vec<Relation>,
    pub(crate) memberships: Vec<Membership>,
}
#[derive(Serialize)]
struct Context {
    relation_id: i64,
    source_node_id: i64,
    mouth_node_id: i64,
    way_ids: Vec<i64>,
    all_parent_way_ids: Vec<i64>,
    route: Vec<i64>,
}
#[derive(Default)]
struct Directed {
    successors: HashMap<i64, Vec<i64>>,
    predecessors: HashMap<i64, Vec<i64>>,
}
impl Directed {
    fn add(&mut self, a: i64, b: i64) {
        self.successors.entry(b).or_default();
        self.predecessors.entry(a).or_default();
        let out = self.successors.entry(a).or_default();
        if !out.contains(&b) {
            out.push(b);
            self.predecessors.entry(b).or_default().push(a);
        }
    }
    // NetworkX's unweighted bidirectional BFS, including fringe-size ties.
    fn route(&self, source: i64, target: i64) -> Option<Vec<i64>> {
        let mut pred = HashMap::from([(source, None)]);
        let mut succ = HashMap::from([(target, None)]);
        let mut forward = vec![source];
        let mut reverse = vec![target];
        let mut meeting = None;
        'search: while !forward.is_empty() && !reverse.is_empty() {
            let ahead = forward.len() <= reverse.len();
            let level = if ahead {
                std::mem::take(&mut forward)
            } else {
                std::mem::take(&mut reverse)
            };
            for node in level {
                let neighbors = if ahead {
                    self.successors.get(&node)
                } else {
                    self.predecessors.get(&node)
                };
                for &other in neighbors.into_iter().flatten() {
                    if ahead {
                        if let std::collections::hash_map::Entry::Vacant(e) = pred.entry(other) {
                            e.insert(Some(node));
                            forward.push(other);
                        }
                        if succ.contains_key(&other) {
                            meeting = Some(other);
                            break 'search;
                        }
                    } else {
                        if let std::collections::hash_map::Entry::Vacant(e) = succ.entry(other) {
                            e.insert(Some(node));
                            reverse.push(other);
                        }
                        if pred.contains_key(&other) {
                            meeting = Some(other);
                            break 'search;
                        }
                    }
                }
            }
        }
        let middle = meeting?;
        let mut route = vec![middle];
        let mut node = middle;
        while let Some(previous) = pred[&node] {
            route.push(previous);
            node = previous;
        }
        route.reverse();
        node = middle;
        while let Some(next) = succ[&node] {
            route.push(next);
            node = next;
        }
        Some(route)
    }
}
fn unique(ids: &[i64]) -> Result<HashSet<i64>, String> {
    let set: HashSet<_> = ids.iter().copied().collect();
    if set.len() != ids.len() {
        return Err("duplicate IDs".into());
    }
    Ok(set)
}
fn flowing(tags: &crate::raw::Tags) -> bool {
    crate::shared_data::flowing_kind(
        tags.get("waterway").map(|v| v.as_str()).unwrap_or(""),
        false,
    )
}
fn river(tags: &crate::raw::Tags) -> bool {
    matches!(
        tags.get("waterway").map(|v| v.as_str()),
        Some("river" | "stream")
    )
}
fn truth(tags: &crate::raw::Tags, key: &str) -> bool {
    tags.get(key).is_some_and(|value| !value.is_empty())
}
fn sorted(ids: &HashSet<i64>) -> Vec<i64> {
    let mut ids: Vec<_> = ids.iter().copied().collect();
    ids.sort_unstable();
    ids
}
fn terminal(mut request: TerminalRequest) -> Result<Value, String> {
    let existing = unique(&request.existing_nodes)?;
    let mut ways = HashMap::new();
    for way in std::mem::take(&mut request.ways) {
        if ways.insert(way.id, way).is_some() {
            return Err("duplicate way".into());
        }
    }
    prove(
        request,
        |id| existing.contains(id),
        |id| ways.get(id).map(|w| (w.nodes.as_slice(), &w.tags)),
    )
}

// Native imports already index nodes and ways. Borrow their geometry and tags
// for the few parent relations that actually connect both endpoints.
pub(crate) fn terminal_retained(
    data: &crate::pbf::Imported,
    request: TerminalRequest,
) -> Result<Value, String> {
    debug_assert!(request.ways.is_empty() && request.existing_nodes.is_empty());
    prove(
        request,
        |id| data.nodes.contains_key(id),
        |id| {
            data.ways
                .get(id)
                .map(|w| (w.nodes.as_slice(), w.tags.as_ref()))
        },
    )
}

fn prove<'a>(
    request: TerminalRequest,
    exists: impl Fn(&i64) -> bool,
    lookup: impl Fn(&i64) -> Option<(&'a [i64], &'a crate::raw::Tags)>,
) -> Result<Value, String> {
    if request.schema_version != 10 {
        return Err("unsupported terminal schema_version".into());
    }
    let nodes = unique(&request.main_nodes)?;
    let path_nodes = unique(&request.path)?;
    if request.path.is_empty() || !path_nodes.is_subset(&nodes) {
        return Err("invalid terminal path".into());
    }

    let main_ids = unique(&request.main_way_ids)?;
    let mut degree: HashMap<i64, usize> = nodes.iter().map(|n| (*n, 0)).collect();
    let mut edges = HashSet::new();
    for [a, b] in request.main_edges {
        if a == b
            || !nodes.contains(&a)
            || !nodes.contains(&b)
            || !edges.insert((a.min(b), a.max(b)))
        {
            return Err("invalid terminal main edge".into());
        }
        *degree.get_mut(&a).unwrap() += 1;
        *degree.get_mut(&b).unwrap() += 1;
    }
    if request
        .path
        .windows(2)
        .any(|p| !edges.contains(&(p[0].min(p[1]), p[0].max(p[1]))))
    {
        return Err("terminal path leaves main edges".into());
    }
    let mut relations = HashMap::new();
    for relation in request.relations {
        let main = unique(&relation.main_way_ids)?;
        let members = unique(&relation.member_way_ids)?;
        if !main.is_subset(&members) || relations.insert(relation.id, relation).is_some() {
            return Err("invalid relation".into());
        }
    }
    let mut memberships = HashMap::new();
    for entry in request.memberships {
        unique(&entry.relation_ids)?;
        if entry
            .relation_ids
            .iter()
            .any(|rid| !relations.contains_key(rid))
            || memberships
                .insert(entry.way_id, entry.relation_ids)
                .is_some()
        {
            return Err("invalid relation membership".into());
        }
    }
    for ids in &request.terminal_way_ids {
        if !unique(ids)?.is_disjoint(&main_ids) {
            return Err("terminal ways include target ways".into());
        }
    }
    let empty =
        || json!({"schema_version":1,"has_candidates":false,"context":null,"diagnostics":[]});
    if main_ids.is_empty()
        || main_ids
            .iter()
            .any(|id| lookup(id).is_none_or(|(_, tags)| !flowing(tags)))
    {
        return Ok(empty());
    }
    if !main_ids
        .iter()
        .any(|id| memberships.get(id).is_some_and(|r| !r.is_empty()))
        && !main_ids.iter().any(|id| {
            lookup(id).is_some_and(|(_, tags)| truth(tags, "name") || truth(tags, "wikidata"))
        })
    {
        return Ok(empty());
    }
    let ends: HashSet<_> = [request.path[0], *request.path.last().unwrap()]
        .into_iter()
        .collect();
    let endpoints: HashSet<_> = degree
        .iter()
        .filter_map(|(n, d)| (*d == 1).then_some(*n))
        .collect();
    if ends.len() != 2 || ends != endpoints {
        return Ok(empty());
    }
    let terminal_relations: Vec<HashSet<i64>> = request
        .terminal_way_ids
        .iter()
        .map(|ids| {
            ids.iter()
                .flat_map(|id| memberships.get(id).into_iter().flatten())
                .filter(|id| river(&relations[id].tags))
                .copied()
                .collect()
        })
        .collect();
    let candidates: BTreeSet<_> = terminal_relations[0]
        .intersection(&terminal_relations[1])
        .copied()
        .collect();
    let has_candidates = !candidates.is_empty();
    let mut matches = Vec::new();
    let mut diagnostics = Vec::new();
    for rid in candidates {
        let relation = &relations[&rid];
        let ids: HashSet<_> = relation.main_way_ids.iter().copied().collect();
        if !ids.is_disjoint(&main_ids) {
            diagnostics.push(json!({"reason":"overlapping_identity","relation_id":rid}));
            continue;
        }
        let mut graph = Directed::default();
        for id in &relation.main_way_ids {
            let Some((way_nodes, tags)) = lookup(id) else {
                continue;
            };
            if !river(tags)
                || (truth(tags, "wikidata")
                    && tags.get("wikidata") != relation.tags.get("wikidata"))
            {
                continue;
            }
            for pair in way_nodes.windows(2) {
                if pair[0] != pair[1] && exists(&pair[0]) && exists(&pair[1]) {
                    graph.add(pair[0], pair[1]);
                }
            }
        }
        let contacts: HashSet<_> = graph
            .successors
            .keys()
            .filter(|id| nodes.contains(id))
            .copied()
            .collect();
        if contacts != ends {
            diagnostics.push(json!({"reason":"additional_contacts","relation_id":rid,"node_ids":sorted(&contacts)}));
            continue;
        }
        let a = request.path[0];
        let b = *request.path.last().unwrap();
        let ab = graph.route(a, b);
        let ba = graph.route(b, a);
        if ab.is_some() == ba.is_some() {
            diagnostics.push(json!({"reason":"uncertain_parent_direction","relation_id":rid}));
            continue;
        }
        let (source, mouth, route) = if let Some(route) = ab {
            (a, b, route)
        } else {
            (b, a, ba.unwrap())
        };
        let route_nodes: HashSet<_> = route.iter().copied().collect();
        if !graph.predecessors[&source]
            .iter()
            .any(|n| !route_nodes.contains(n))
            || !graph.successors[&mouth]
                .iter()
                .any(|n| !route_nodes.contains(n))
        {
            diagnostics.push(json!({"reason":"incomplete_parent_continuation","relation_id":rid}));
            continue;
        }
        let parent_ids: HashSet<_> = relation
            .member_way_ids
            .iter()
            .filter(|id| {
                lookup(id).is_some_and(|(_, tags)| {
                    flowing(tags)
                        && (!truth(tags, "wikidata")
                            || tags.get("wikidata") == relation.tags.get("wikidata"))
                })
            })
            .copied()
            .collect();
        let parent_contacts: HashSet<_> = parent_ids
            .iter()
            .filter_map(|id| lookup(id))
            .flat_map(|(nodes, _)| nodes)
            .filter(|n| nodes.contains(n))
            .copied()
            .collect();
        if parent_contacts != ends || !parent_ids.is_disjoint(&main_ids) {
            diagnostics.push(json!({"reason":"additional_contacts","relation_id":rid,"node_ids":sorted(&parent_contacts)}));
            continue;
        }
        matches.push(Context {
            relation_id: rid,
            source_node_id: source,
            mouth_node_id: mouth,
            way_ids: sorted(&ids),
            all_parent_way_ids: sorted(&parent_ids),
            route,
        });
    }
    let context = if matches.len() == 1 && diagnostics.is_empty() {
        Some(matches.remove(0))
    } else {
        if matches.len() > 1 {
            diagnostics.push(json!({"reason":"multiple_parent_rivers","relation_ids":matches.iter().map(|m| m.relation_id).collect::<Vec<_>>()}));
        }
        None
    };
    Ok(
        json!({"schema_version":1,"has_candidates":has_candidates,"context":context,"diagnostics":diagnostics}),
    )
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct PositionRequest {
    schema_version: u32,
    path: Vec<i64>,
    edge_lengths_m: Vec<f64>,
    terminal_mouth_node_id: Option<i64>,
}
fn positions(request: PositionRequest) -> Result<Value, String> {
    if request.schema_version != 11 {
        return Err("unsupported position schema_version".into());
    }
    unique(&request.path)?;
    if request.path.is_empty()
        || request.edge_lengths_m.len() + 1 != request.path.len()
        || request
            .edge_lengths_m
            .iter()
            .any(|n| !n.is_finite() || *n < 0.)
    {
        return Err("invalid stem path or lengths".into());
    }
    let mut path = request.path;
    let mut lengths = request.edge_lengths_m;
    if let Some(mouth) = request.terminal_mouth_node_id {
        if mouth != path[0] {
            if Some(&mouth) != path.last() {
                return Err("terminal mouth is not an endpoint".into());
            }
            path.reverse();
            lengths.reverse();
        }
    }
    let mut distances = vec![0.0];
    for length in lengths {
        let distance = distances.last().unwrap() + length;
        if !distance.is_finite() {
            return Err("non-finite cumulative distance".into());
        }
        distances.push(distance);
    }
    Ok(json!({"schema_version":1,"path_node_ids":path,"distances_m":distances}))
}
pub fn run(terminal_mode: bool) -> Result<Value, String> {
    if terminal_mode {
        terminal(
            crate::worker_protocol::read_request()
                .map_err(|e| format!("invalid terminal request: {e}"))?,
        )
    } else {
        positions(
            crate::worker_protocol::read_request()
                .map_err(|e| format!("invalid positions request: {e}"))?,
        )
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parent_shortest_route_preserves_adjacency_ties() {
        let mut graph = Directed::default();
        for (a, b) in [(4, 1), (1, 6), (6, 3), (1, 7), (7, 3), (3, 5)] {
            graph.add(a, b);
        }
        assert_eq!(graph.route(1, 3), Some(vec![1, 6, 3]));
        assert_eq!(graph.route(3, 1), None);
    }

    #[test]
    fn orientation_precedes_sequential_sum() {
        let make = |mouth| PositionRequest {
            schema_version: 11,
            path: vec![1, 2, 3, 4],
            edge_lengths_m: vec![1e16, 1.0, 1.0],
            terminal_mouth_node_id: mouth,
        };
        assert_eq!(
            positions(make(None)).unwrap()["distances_m"],
            json!([0.0, 1e16, 1e16, 1e16])
        );
        let reversed = positions(make(Some(4))).unwrap();
        assert_eq!(reversed["path_node_ids"], json!([4, 3, 2, 1]));
        assert_eq!(reversed["distances_m"], json!([0.0, 1.0, 2.0, 1e16 + 2.0]));
    }

    #[test]
    fn retained_parent_proof_matches_standalone_with_missing_geometry() {
        for complete in [true, false] {
            let ids: Vec<_> = (1..=5).filter(|id| complete || *id != 4).collect();
            let request = json!({
                "schema_version":10, "path":[2,3], "main_nodes":[2,3],
                "main_edges":[[2,3]], "main_way_ids":[10], "terminal_way_ids":[[20],[20]],
                "existing_nodes":ids,
                "ways":[
                    {"id":10,"nodes":[2,3],"tags":{"waterway":"canal","name":"Kanal"}},
                    {"id":20,"nodes":[1,2,4,3,5],"tags":{"waterway":"river"}}
                ],
                "relations":[{"id":30,"tags":{"waterway":"river"},"main_way_ids":[20],"member_way_ids":[20]}],
                "memberships":[{"way_id":20,"relation_ids":[30]}]
            });
            let expected = terminal(serde_json::from_value(request.clone()).unwrap()).unwrap();
            assert_eq!(expected["context"].is_object(), complete);
            let mut input: TerminalRequest = serde_json::from_value(request).unwrap();
            let data = crate::pbf::Imported {
                nodes: std::mem::take(&mut input.existing_nodes)
                    .into_iter()
                    .map(|id| {
                        (
                            id,
                            crate::Node {
                                id,
                                lon: 0.,
                                lat: 0.,
                            },
                        )
                    })
                    .collect(),
                ways: std::mem::take(&mut input.ways)
                    .into_iter()
                    .map(|w| {
                        (
                            w.id,
                            crate::raw::RawWay {
                                id: w.id,
                                nodes: w.nodes.into(),
                                tags: w.tags.into(),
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
            assert_eq!(terminal_retained(&data, input).unwrap(), expected);
        }
    }
}
