//! Directed non-main graph and bounded returning-path search.
//! All adjacency orders are explicit; shortest-path ties use insertion counters.
use crate::main_path::{sum, SumMode};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::cmp::Ordering;
use std::collections::{BinaryHeap, HashMap, HashSet, VecDeque};
#[derive(Deserialize, Serialize, Clone)]
#[serde(deny_unknown_fields)]
pub(crate) struct Edge {
    pub(crate) a: i64,
    pub(crate) b: i64,
    pub(crate) length_m: f64,
    pub(crate) way_ids: Vec<i64>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Adjacency {
    node: i64,
    successors: Vec<i64>,
    predecessors: Vec<i64>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Way {
    id: i64,
    nodes: Vec<i64>,
    waterway: Option<String>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    schema_version: u32,
    sum_mode: SumMode,
    mode: String,
    main_way_ids: Vec<i64>,
    excluded_way_ids: Vec<i64>,
    ways: Vec<Way>,
    edges: Vec<Edge>,
    node_order: Vec<i64>,
    adjacency: Vec<Adjacency>,
    main_nodes: Vec<i64>,
}
#[derive(Default)]
pub(crate) struct Graph {
    pub(crate) sum_mode: SumMode,
    pub(crate) order: Vec<i64>,
    pub(crate) edges: Vec<Edge>,
    pub(crate) lookup: HashMap<(i64, i64), usize>,
    pub(crate) succ: HashMap<i64, Vec<i64>>,
    pub(crate) pred: HashMap<i64, Vec<i64>>,
}
impl Graph {
    pub(crate) fn node(&mut self, n: i64) {
        if let std::collections::hash_map::Entry::Vacant(e) = self.succ.entry(n) {
            e.insert(vec![]);
            self.pred.insert(n, vec![]);
            self.order.push(n);
        }
    }
    pub(crate) fn add(&mut self, e: Edge) {
        self.node(e.a);
        self.node(e.b);
        if let Some(&i) = self.lookup.get(&(e.a, e.b)) {
            let old = &mut self.edges[i];
            old.length_m = old.length_m.min(e.length_m);
            old.way_ids.extend(e.way_ids);
            old.way_ids.sort_unstable();
            old.way_ids.dedup();
        } else {
            self.succ.get_mut(&e.a).unwrap().push(e.b);
            self.pred.get_mut(&e.b).unwrap().push(e.a);
            self.lookup.insert((e.a, e.b), self.edges.len());
            self.edges.push(e);
        }
    }
    pub(crate) fn remove(&mut self, a: i64, b: i64) {
        if let Some(index) = self.lookup.remove(&(a, b)) {
            self.edges.swap_remove(index);
            if let Some(moved) = self.edges.get(index) {
                self.lookup.insert((moved.a, moved.b), index);
            }
            self.succ.get_mut(&a).unwrap().retain(|n| *n != b);
            self.pred.get_mut(&b).unwrap().retain(|n| *n != a);
        }
    }
    pub(crate) fn ordered_edges(&self) -> Vec<Edge> {
        self.order
            .iter()
            .flat_map(|a| {
                self.succ[a]
                    .iter()
                    .map(|b| self.edges[self.lookup[&(*a, *b)]].clone())
            })
            .collect()
    }
    pub(crate) fn length(&self, a: i64, b: i64) -> f64 {
        self.edges[self.lookup[&(a, b)]].length_m
    }
    pub(crate) fn path_length(&self, p: &[i64]) -> f64 {
        sum(
            p.windows(2).map(|w| self.length(w[0], w[1])),
            &self.sum_mode,
        )
    }
}
fn unique(v: &[i64]) -> bool {
    v.iter().copied().collect::<HashSet<_>>().len() == v.len()
}
pub(super) fn validate_edges(edges: &[Edge]) -> Result<(), String> {
    for e in edges {
        if !e.length_m.is_finite()
            || e.length_m < 0.0
            || e.way_ids.is_empty()
            || !unique(&e.way_ids)
        {
            return Err("invalid side edge".into());
        }
    }
    Ok(())
}
fn build_graph(r: Request) -> Result<Value, String> {
    if !r.node_order.is_empty() || !r.adjacency.is_empty() || !r.main_nodes.is_empty() {
        return Err("unexpected graph-mode fields".into());
    }
    let excluded: HashSet<_> = r
        .excluded_way_ids
        .into_iter()
        .chain(r.main_way_ids)
        .collect();
    let ways = r.ways.iter().map(|way| {
        (
            way.id,
            way.nodes.as_slice(),
            way.waterway.as_deref().unwrap_or(""),
        )
    });
    let graph = graph_from_ways(ways, &r.edges, &excluded)?;
    Ok(json!({"schema_version":1,"node_order":graph.order,"edge_order":graph.edges}))
}
pub(super) fn graph_from_ways<'a>(
    ways: impl IntoIterator<Item = (i64, &'a [i64], &'a str)>,
    edges: &[Edge],
    excluded: &HashSet<i64>,
) -> Result<Graph, String> {
    let mut lengths = HashMap::new();
    for e in edges {
        let key = (e.a.min(e.b), e.a.max(e.b));
        if lengths.insert(key, e.length_m).is_some() {
            return Err("duplicate undirected edge".into());
        }
    }
    let mut graph = Graph::default();
    let mut ids = HashSet::new();
    for (id, nodes, waterway) in ways {
        if !ids.insert(id) {
            return Err("duplicate way".into());
        }
        if excluded.contains(&id) || !crate::shared_data::flowing_kind(waterway, false) {
            continue;
        }
        for p in nodes.windows(2) {
            if let Some(&length) = lengths.get(&(p[0].min(p[1]), p[0].max(p[1]))) {
                graph.add(Edge {
                    a: p[0],
                    b: p[1],
                    length_m: length,
                    way_ids: vec![id],
                });
            }
        }
    }
    Ok(graph)
}
#[derive(Clone)]
struct Queue {
    distance: f64,
    counter: usize,
    node: i64,
}
impl PartialEq for Queue {
    fn eq(&self, o: &Self) -> bool {
        self.distance == o.distance && self.counter == o.counter
    }
}
impl Eq for Queue {}
impl PartialOrd for Queue {
    fn partial_cmp(&self, o: &Self) -> Option<Ordering> {
        Some(self.cmp(o))
    }
}
impl Ord for Queue {
    fn cmp(&self, o: &Self) -> Ordering {
        o.distance
            .total_cmp(&self.distance)
            .then_with(|| o.counter.cmp(&self.counter))
    }
}
pub(crate) fn shortest(
    g: &Graph,
    allowed: &HashSet<i64>,
    source: i64,
    target: i64,
) -> Result<Option<Vec<i64>>, String> {
    if !allowed.contains(&source) || !allowed.contains(&target) {
        return Ok(None);
    }
    if source == target {
        return Ok(Some(vec![source]));
    }
    let mut done: [HashMap<i64, f64>; 2] = [HashMap::new(), HashMap::new()];
    let mut seen = [
        HashMap::from([(source, 0.0)]),
        HashMap::from([(target, 0.0)]),
    ];
    let mut prev = [
        HashMap::from([(source, None)]),
        HashMap::from([(target, None)]),
    ];
    let mut heaps = [
        BinaryHeap::from([Queue {
            distance: 0.0,
            counter: 0,
            node: source,
        }]),
        BinaryHeap::from([Queue {
            distance: 0.0,
            counter: 1,
            node: target,
        }]),
    ];
    let mut counter = 2;
    let mut direction = 1;
    let mut final_distance = None;
    let mut meet = None;
    while !heaps[0].is_empty() && !heaps[1].is_empty() {
        direction = 1 - direction;
        let q = heaps[direction].pop().unwrap();
        let v = q.node;
        let dist = q.distance;
        if done[direction].contains_key(&v) {
            continue;
        }
        done[direction].insert(v, dist);
        if done[1 - direction].contains_key(&v) {
            let m = meet.ok_or("no meeting node")?;
            let mut first = vec![];
            let mut curr = Some(m);
            while let Some(n) = curr {
                first.push(n);
                curr = prev[0][&n];
            }
            first.reverse();
            curr = prev[1][&m];
            while let Some(n) = curr {
                first.push(n);
                curr = prev[1][&n];
            }
            return Ok(Some(first));
        }
        let adj = if direction == 0 {
            &g.succ[&v]
        } else {
            &g.pred[&v]
        };
        for &w in adj.iter().filter(|n| allowed.contains(n)) {
            let cost = if direction == 0 {
                g.length(v, w)
            } else {
                g.length(w, v)
            };
            let length = dist + cost;
            if let Some(&old) = done[direction].get(&w) {
                if length < old {
                    return Err("contradictory shortest paths".into());
                }
            } else if seen[direction].get(&w).is_none_or(|old| length < *old) {
                seen[direction].insert(w, length);
                heaps[direction].push(Queue {
                    distance: length,
                    counter,
                    node: w,
                });
                counter += 1;
                prev[direction].insert(w, Some(v));
                if let Some(&other) = seen[1 - direction].get(&w) {
                    let total = length + other;
                    if final_distance.is_none_or(|d| d > total) {
                        final_distance = Some(total);
                        meet = Some(w);
                    }
                }
            }
        }
    }
    Ok(None)
}
fn reachable(g: &Graph, starts: impl IntoIterator<Item = i64>, allowed: &HashSet<i64>, reverse: bool) -> HashSet<i64> {
    let mut found = HashSet::new();
    let mut queue = VecDeque::new();
    for start in starts {
        if allowed.contains(&start) && found.insert(start) {
            queue.push_back(start);
        }
    }
    while let Some(n) = queue.pop_front() {
        let adj = if reverse { &g.pred[&n] } else { &g.succ[&n] };
        for &next in adj {
            if allowed.contains(&next) && found.insert(next) {
                queue.push_back(next);
            }
        }
    }
    found
}
fn acyclic(g: &Graph, inner: &HashSet<i64>) -> bool {
    let mut degree: HashMap<_, _> = inner
        .iter()
        .map(|n| (*n, g.pred[n].iter().filter(|p| inner.contains(p)).count()))
        .collect();
    let mut ready: VecDeque<_> = g
        .order
        .iter()
        .filter(|n| inner.contains(n) && degree[n] == 0)
        .copied()
        .collect();
    let mut count = 0;
    while let Some(n) = ready.pop_front() {
        count += 1;
        for b in g.succ[&n].iter().filter(|n| inner.contains(n)) {
            let d = degree.get_mut(b).unwrap();
            *d -= 1;
            if *d == 0 {
                ready.push_back(*b);
            }
        }
    }
    count == inner.len()
}
#[derive(Clone, Serialize)]
struct Candidate {
    nodes: Vec<i64>,
    outlet: i64,
    inlet: i64,
    length_m: f64,
    #[serde(skip_serializing_if = "Option::is_none")]
    alternatives: Option<Vec<Candidate>>,
}
fn candidate(g: &Graph, nodes: Vec<i64>) -> Candidate {
    Candidate {
        outlet: nodes[0],
        inlet: *nodes.last().unwrap(),
        length_m: g.path_length(&nodes),
        nodes,
        alternatives: None,
    }
}
// Enumerate in outgoing adjacency order, stopping only upon the 17th new alternate.
fn alternatives(
    g: &Graph,
    inner: &HashSet<i64>,
    start: i64,
    end: i64,
    ports: (i64, i64),
    primary: &[i64],
    found: &mut Vec<Candidate>,
) -> bool {
    let (outlet, inlet) = ports;
    let mut path = vec![start];
    let mut stack = vec![0usize];
    if start == end {
        let nodes = vec![outlet, start, inlet];
        if nodes != primary && !found.iter().any(|c| c.nodes == nodes) {
            if found.len() >= 16 {
                return true;
            }
            found.push(candidate(g, nodes));
        }
        return false;
    }
    while let Some(index) = stack.last_mut() {
        let node = *path.last().unwrap();
        if *index >= g.succ[&node].len() {
            stack.pop();
            path.pop();
            continue;
        }
        let next = g.succ[&node][*index];
        *index += 1;
        if !inner.contains(&next) {
            continue;
        }
        if next == end {
            let mut nodes = vec![outlet];
            nodes.extend(&path);
            nodes.extend([end, inlet]);
            if nodes != primary && !found.iter().any(|c| c.nodes == nodes) {
                if found.len() >= 16 {
                    return true;
                }
                found.push(candidate(g, nodes));
            }
        } else {
            path.push(next);
            stack.push(0);
        }
    }
    false
}
fn paths(r: Request) -> Result<Value, String> {
    if !r.ways.is_empty() || !r.main_way_ids.is_empty() || !r.excluded_way_ids.is_empty() {
        return Err("unexpected path-mode fields".into());
    }
    if !unique(&r.node_order) || !unique(&r.main_nodes) {
        return Err("duplicate node order or main nodes".into());
    }
    let mut g = Graph {
        sum_mode: r.sum_mode,
        ..Graph::default()
    };
    for n in &r.node_order {
        g.node(*n);
    }
    for e in r.edges {
        if !g.succ.contains_key(&e.a)
            || !g.succ.contains_key(&e.b)
            || g.lookup.contains_key(&(e.a, e.b))
        {
            return Err("unknown or duplicate directed edge".into());
        }
        g.add(e);
    }
    let mut audit = HashSet::new();
    for a in r.adjacency {
        if !audit.insert(a.node)
            || !unique(&a.successors)
            || !unique(&a.predecessors)
            || !g.succ.contains_key(&a.node)
            || a.successors.iter().copied().collect::<HashSet<_>>()
                != g.succ[&a.node].iter().copied().collect()
            || a.predecessors.iter().copied().collect::<HashSet<_>>()
                != g.pred[&a.node].iter().copied().collect()
        {
            return Err("invalid adjacency order".into());
        }
        g.succ.insert(a.node, a.successors);
        g.pred.insert(a.node, a.predecessors);
    }
    if audit.len() != g.order.len() {
        return Err("missing adjacency".into());
    }
    find_paths(&g, r.main_nodes.into_iter().collect(), &HashSet::new())
}
pub(crate) fn retained_paths(graph: &Graph, main_nodes: &[i64], receiver_nodes: &HashSet<i64>) -> Result<Value, String> {
    validate_edges(&graph.edges)?;
    find_paths(graph, main_nodes.iter().copied().collect(), receiver_nodes)
}
fn find_paths(g: &Graph, main: HashSet<i64>, receiver_nodes: &HashSet<i64>) -> Result<Value, String> {
    let interior: HashSet<_> = g
        .order
        .iter()
        .filter(|n| !main.contains(n) && !receiver_nodes.contains(n))
        .copied()
        .collect();
    let mut outlets = vec![];
    let mut inlets = vec![];
    let mut candidates = vec![];
    for &a in &g.order {
        for &b in &g.succ[&a] {
            match (main.contains(&a), main.contains(&b)) {
                (true, true) => candidates.push(candidate(g, vec![a, b])),
                (true, false) if interior.contains(&b) => outlets.push((a, b)),
                (false, true) if interior.contains(&a) => inlets.push((a, b)),
                _ => (),
            }
        }
    }
    let returning = reachable(g, inlets.iter().map(|(node, _)| *node), &interior, true);
    for &(outlet, start) in &outlets {
        let reachable_ends = reachable(g, [start], &returning, false);
        for &(end, inlet) in &inlets {
            if !reachable_ends.contains(&end) {
                continue;
            }
            let middle = if start == end {
                Some(vec![start])
            } else {
                shortest(g, &interior, start, end)?
            };
            if let Some(middle) = middle {
                let mut nodes = vec![outlet];
                nodes.extend(middle);
                nodes.push(inlet);
                candidates.push(candidate(g, nodes));
            }
        }
    }
    let mut primary: Vec<Candidate> = vec![];
    let mut ports = HashMap::new();
    for c in candidates {
        let key = (c.outlet, c.inlet);
        if let Some(&i) = ports.get(&key) {
            let i: usize = i;
            if c.length_m < primary[i].length_m {
                primary[i] = c;
            }
        } else {
            ports.insert(key, primary.len());
            primary.push(c);
        }
    }
    let mut diagnostics = vec![];
    for c in &mut primary {
        let starts: Vec<_> = outlets
            .iter()
            .filter(|(a, _)| *a == c.outlet)
            .map(|(_, b)| *b)
            .collect();
        let ends: Vec<_> = inlets
            .iter()
            .filter(|(_, b)| *b == c.inlet)
            .map(|(a, _)| *a)
            .collect();
        let relevant = reachable(g, starts.iter().copied(), &returning, false);
        let inner = reachable(g, ends.iter().copied(), &relevant, true);
        let mut nodes: Vec<_> = inner.iter().copied().chain([c.outlet, c.inlet]).collect();
        nodes.sort_unstable();
        nodes.dedup();
        let node_set: HashSet<_> = nodes.iter().copied().collect();
        let mut ways: Vec<_> = g
            .edges
            .iter()
            .filter(|e| node_set.contains(&e.a) && node_set.contains(&e.b))
            .flat_map(|e| e.way_ids.iter().copied())
            .collect();
        ways.sort_unstable();
        ways.dedup();
        let mut diagnostic = json!({"outlet_node_id":c.outlet,"inlet_node_id":c.inlet,"node_count":inner.len(),"node_ids":nodes,"way_ids":ways});
        if !acyclic(g, &inner) {
            diagnostic["reason"] = json!("cycle");
            diagnostics.push(diagnostic);
            continue;
        }
        let starts_set: HashSet<_> = starts.iter().copied().collect();
        let ends_set: HashSet<_> = ends.iter().copied().collect();
        let branch_nodes = inner.iter().copied().filter(|n| {
            g.pred[n].iter().filter(|p| inner.contains(p)).take(2).count()
                + usize::from(starts_set.contains(n)) > 1
                || g.succ[n].iter().filter(|p| inner.contains(p)).take(2).count()
                    + usize::from(ends_set.contains(n)) > 1
        }).count();
        if branch_nodes > 80 {
            diagnostic["branch_node_count"] = json!(branch_nodes);
            diagnostic["reason"] = json!("too_large");
            diagnostic["limit"] = json!(80);
            diagnostics.push(diagnostic);
            continue;
        }
        let routes_to_end: HashMap<_, _> = ends.iter().copied().filter(|n| inner.contains(n))
            .map(|end| (end, reachable(g, [end], &inner, true))).collect();
        let mut found = vec![];
        let mut truncated = false;
        'search: for &start in &starts {
            for &end in &ends {
                let Some(route) = routes_to_end.get(&end).filter(|route| route.contains(&start)) else {
                    continue;
                };
                if alternatives(
                    g,
                    route,
                    start,
                    end,
                    (c.outlet, c.inlet),
                    &c.nodes,
                    &mut found,
                ) {
                    truncated = true;
                    break 'search;
                }
            }
        }
        c.alternatives = Some(found);
        if truncated {
            diagnostic["reason"] = json!("path_limit");
            diagnostic["limit"] = json!(16);
            diagnostics.push(diagnostic);
        }
    }
    Ok(json!({"schema_version":1,"candidates":primary,"diagnostics":diagnostics}))
}
fn build(r: Request) -> Result<Value, String> {
    if r.schema_version != 25 {
        return Err("invalid side paths schema".into());
    }
    validate_edges(&r.edges)?;
    match r.mode.as_str() {
        "graph" => build_graph(r),
        "paths" => paths(r),
        _ => Err("invalid side paths mode".into()),
    }
}
pub fn run() -> Result<Value, String> {
    let r = crate::worker_protocol::read_request().map_err(|e| e.to_string())?;
    build(r)
}
#[cfg(test)]
mod tests {
    use super::*;

    fn graph(edges: impl IntoIterator<Item = (i64, i64)>) -> Graph {
        let mut graph = Graph::default();
        for (a, b) in edges {
            graph.add(Edge { a, b, length_m: 1.0, way_ids: vec![a] });
        }
        graph
    }

    #[test]
    fn shared_receiver_stops_search_but_a_separate_branch_can_return_to_main() {
        // A: 1..4. B enters C at 12. C passes another node of A.
        // Another route from the same outlet returns to A without entering C.
        let graph = graph([(1, 10), (10, 12), (12, 13), (13, 4), (10, 20), (20, 3),
                           (2, 30), (30, 31)]);
        let output = retained_paths(&graph, &[1, 2, 3, 4], &HashSet::from([12, 13])).unwrap();
        assert_eq!(output["candidates"].as_array().unwrap().len(), 1);
        assert_eq!(output["candidates"][0]["nodes"], json!([1, 10, 20, 3]));
        assert_eq!(output["diagnostics"], json!([]));
    }

    #[test]
    fn dense_geometry_at_only_two_junctions_keeps_the_alternative() {
        let graph = graph([(1, 10), (10, 11), (11, 12), (12, 2), (10, 100), (299, 12)]
            .into_iter().chain((100..299).map(|id| (id, id + 1))));
        let output = retained_paths(&graph, &[1, 2], &HashSet::new()).unwrap();
        assert_eq!(output["diagnostics"], json!([]));
        assert_eq!(output["candidates"][0]["nodes"], json!([1, 10, 11, 12, 2]));
        assert_eq!(output["candidates"][0]["alternatives"][0]["nodes"].as_array().unwrap().len(), 204);
    }

    #[test]
    fn returning_cycles_keep_the_primary_path_and_report_the_cycle() {
        let graph = graph([(1, 10), (10, 11), (11, 12), (12, 10), (12, 2)]);
        let output = retained_paths(&graph, &[1, 2], &HashSet::new()).unwrap();
        assert_eq!(output["candidates"][0]["nodes"], json!([1, 10, 11, 12, 2]));
        assert_eq!(output["diagnostics"][0]["reason"], "cycle");
    }

    #[test]
    fn many_actual_junctions_still_limit_alternative_paths() {
        let graph = graph([(1, 100), (181, 2)].into_iter().chain((100..181).flat_map(|id| {
            [(id, id + 1000), (id, id + 2000), (id + 1000, id + 1), (id + 2000, id + 1)]
        })));
        let output = retained_paths(&graph, &[1, 2], &HashSet::new()).unwrap();
        assert_eq!(output["candidates"].as_array().unwrap().len(), 1);
        assert_eq!(output["diagnostics"][0]["reason"], "too_large");
        assert_eq!(output["diagnostics"][0]["branch_node_count"], 82);
    }

    #[test]
    fn shortest_tie_and_cycle() {
        let mut g = Graph::default();
        for (a, b) in [(1, 2), (1, 3), (2, 4), (3, 4)] {
            g.add(Edge {
                a,
                b,
                length_m: 1.,
                way_ids: vec![a],
            });
        }
        let all = g.order.iter().copied().collect();
        assert_eq!(shortest(&g, &all, 1, 4).unwrap(), Some(vec![1, 2, 4]));
        assert!(acyclic(&g, &all));
        g.add(Edge {
            a: 4,
            b: 1,
            length_m: 0.,
            way_ids: vec![9],
        });
        assert!(!acyclic(&g, &all));
    }
    #[test]
    fn removed_edges_keep_node_and_neighbor_history() {
        let mut g = Graph::default();
        for (a, b) in [(1, 2), (1, 3), (2, 4), (3, 4)] {
            g.add(Edge {
                a,
                b,
                length_m: (a + b) as f64,
                way_ids: vec![a * 10 + b],
            });
        }
        g.remove(1, 2);
        g.remove(1, 2);
        assert_eq!(g.order, vec![1, 2, 3, 4]);
        assert_eq!(g.length(3, 4), 7.);
        g.add(Edge {
            a: 1,
            b: 2,
            length_m: 3.,
            way_ids: vec![12],
        });
        assert_eq!(g.succ[&1], vec![3, 2]);
        assert_eq!(g.pred[&4], vec![2, 3]);
        assert_eq!(
            g.ordered_edges()
                .iter()
                .map(|e| (e.a, e.b))
                .collect::<Vec<_>>(),
            vec![(1, 3), (1, 2), (2, 4), (3, 4)]
        );
        assert!(g
            .ordered_edges()
            .iter()
            .all(|e| e.way_ids == vec![e.a * 10 + e.b]));
    }
}
