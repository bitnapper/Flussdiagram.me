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
// Read the original edge provenance in place for both input formats.
#[derive(Clone, Copy)]
pub(super) enum OriginalEdges<'a> {
    Native(&'a [crate::graph::Edge]),
    Supplied(&'a [Edge]),
}

pub(super) struct EdgeView<'a> {
    pub a: i64,
    pub b: i64,
    pub length_m: f64,
    pub way_ids: &'a [i64],
}

impl<'a> OriginalEdges<'a> {
    pub(super) fn len(self) -> usize {
        match self {
            Self::Native(edges) => edges.len(),
            Self::Supplied(edges) => edges.len(),
        }
    }

    pub(super) fn iter(self) -> impl Iterator<Item = EdgeView<'a>> {
        let (native, supplied): (&[_], &[_]) = match self {
            Self::Native(edges) => (edges, &[]),
            Self::Supplied(edges) => (&[], edges),
        };
        native
            .iter()
            .map(|e| EdgeView {
                a: e.nodes[0],
                b: e.nodes[1],
                length_m: e.length_m,
                way_ids: &e.way_ids,
            })
            .chain(supplied.iter().map(|e| EdgeView {
                a: e.a,
                b: e.b,
                length_m: e.length_m,
                way_ids: &e.way_ids,
            }))
    }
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
// A directed river segment normally has one predecessor and one successor.
// Allocate a growable list only at a junction, preserving insertion order.
#[derive(Default)]
enum Neighbors {
    #[default]
    Empty,
    One(i64),
    // Box the Vec header so even a high-degree junction costs just one
    // pointer in the table shared by all nodes.
    #[expect(
        clippy::box_collection,
        reason = "Keep the common zero- and one-neighbor entries compact"
    )]
    Many(Box<Vec<i64>>),
}

impl Neighbors {
    fn slice(&self) -> &[i64] {
        match self {
            Self::Empty => &[],
            Self::One(n) => std::slice::from_ref(n),
            Self::Many(ids) => ids,
        }
    }

    fn push(&mut self, n: i64) {
        match self {
            Self::Empty => *self = Self::One(n),
            Self::One(first) => *self = Self::Many(Box::new(vec![*first, n])),
            Self::Many(ids) => ids.push(n),
        }
    }

    fn remove(&mut self, n: i64) {
        match self {
            Self::One(id) if *id == n => *self = Self::Empty,
            Self::Many(ids) => {
                ids.retain(|id| *id != n);
                if ids.len() == 1 {
                    *self = Self::One(ids[0]);
                }
            }
            _ => {}
        }
    }
}

#[derive(Default)]
struct Links {
    succ: Neighbors,
    pred: Neighbors,
}

#[derive(Default)]
pub(crate) struct Graph {
    pub(crate) sum_mode: SumMode,
    pub(crate) order: Vec<i64>,
    pub(crate) edges: Vec<Edge>,
    pub(crate) lookup: HashMap<(i64, i64), usize>,
    links: HashMap<i64, Links>,
}
impl Graph {
    pub(crate) fn contains(&self, n: &i64) -> bool {
        self.links.contains_key(n)
    }
    pub(crate) fn successors(&self, n: &i64) -> &[i64] {
        self.links[n].succ.slice()
    }
    pub(crate) fn predecessors(&self, n: &i64) -> &[i64] {
        self.links[n].pred.slice()
    }
    pub(crate) fn node(&mut self, n: i64) {
        if let std::collections::hash_map::Entry::Vacant(e) = self.links.entry(n) {
            e.insert(Links::default());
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
            self.links.get_mut(&e.a).unwrap().succ.push(e.b);
            self.links.get_mut(&e.b).unwrap().pred.push(e.a);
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
            self.links.get_mut(&a).unwrap().succ.remove(b);
            self.links.get_mut(&b).unwrap().pred.remove(a);
        }
    }
    pub(crate) fn ordered_edges(&self, keep: impl Fn(i64, i64) -> bool) -> Vec<Edge> {
        self.order
            .iter()
            .flat_map(|&a| self.successors(&a).iter().map(move |&b| (a, b)))
            .filter(|&(a, b)| keep(a, b))
            .map(|pair| self.edges[self.lookup[&pair]].clone())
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
pub(super) fn validate_edges(edges: OriginalEdges<'_>) -> Result<(), String> {
    for e in edges.iter() {
        if !e.length_m.is_finite()
            || e.length_m < 0.0
            || e.way_ids.is_empty()
            || (e.way_ids.len() > 1 && !unique(e.way_ids))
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
    let graph = graph_from_ways(ways, OriginalEdges::Supplied(&r.edges), &excluded)?;
    Ok(json!({"schema_version":1,"node_order":graph.order,"edge_order":graph.edges}))
}
pub(super) fn graph_from_ways<'a>(
    ways: impl IntoIterator<Item = (i64, &'a [i64], &'a str)>,
    edges: OriginalEdges<'_>,
    excluded: &HashSet<i64>,
) -> Result<Graph, String> {
    let mut graph = Graph::default();
    visit_segments(ways, edges, excluded, |a, b, length_m, id| {
        graph.add(Edge {
            a,
            b,
            length_m,
            way_ids: vec![id],
        });
    })?;
    Ok(graph)
}

fn visit_segments<'a>(
    ways: impl IntoIterator<Item = (i64, &'a [i64], &'a str)>,
    edges: OriginalEdges<'_>,
    excluded: &HashSet<i64>,
    mut visit: impl FnMut(i64, i64, f64, i64),
) -> Result<(), String> {
    let mut lengths = HashMap::new();
    for e in edges.iter() {
        let key = (e.a.min(e.b), e.a.max(e.b));
        if lengths.insert(key, e.length_m).is_some() {
            return Err("duplicate undirected edge".into());
        }
    }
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
                visit(p[0], p[1], length, id);
            }
        }
    }
    Ok(())
}

// Keep the full weak component between main-stem contacts. Dropping
// individual dead ends could change the order of bidirectional search ties.
#[derive(Default)]
pub(super) struct Segments(Vec<(i64, i64, f64, i64)>);

impl Segments {
    pub(super) fn collect<'a>(
        ways: impl IntoIterator<Item = (i64, &'a [i64], &'a str)>,
        edges: OriginalEdges<'_>,
        excluded: &HashSet<i64>,
    ) -> Result<Self, String> {
        let mut segments = Self::default();
        visit_segments(ways, edges, excluded, |a, b, length, id| {
            segments.0.push((a, b, length, id));
        })?;
        Ok(segments)
    }

    pub(super) fn available(&self) -> HashSet<i64> {
        // Do not reserve a slot for each segment of a multi-node way.
        let mut ids = HashSet::new();
        for segment in &self.0 {
            ids.insert(segment.3);
        }
        ids
    }

    pub(super) fn graph(self, main: Option<&[i64]>, edits: &[Edge]) -> Graph {
        let keep = main.map(|path| self.returning_nodes(path, edits));
        let mut graph = Graph::default();
        for (a, b, length_m, id) in self.0 {
            if let Some(nodes) = &keep {
                let (left, right) = (nodes.contains(&a), nodes.contains(&b));
                // Even a skipped edge may establish a main node's first position.
                if !left || !right {
                    if left {
                        graph.node(a);
                    }
                    if right {
                        graph.node(b);
                    }
                    continue;
                }
            }
            graph.add(Edge {
                a,
                b,
                length_m,
                way_ids: vec![id],
            });
        }
        graph
    }

    fn returning_nodes(&self, path: &[i64], edits: &[Edge]) -> HashSet<i64> {
        let mut keep: HashSet<_> = path.iter().copied().collect();
        // Include both the original and the proposed canal directions. This
        // can retain an extra component but cannot discard a possible return.
        let pairs = self
            .0
            .iter()
            .map(|s| (s.0, s.1))
            .chain(edits.iter().map(|e| (e.a, e.b)));
        let mut index = HashMap::new();
        let mut parents = Vec::new();
        fn root(parents: &mut [usize], mut i: usize) -> usize {
            while parents[i] != i {
                parents[i] = parents[parents[i]];
                i = parents[i];
            }
            i
        }
        for (a, b) in pairs.clone() {
            let mut add = |n| {
                if keep.contains(&n) {
                    return None;
                }
                Some(*index.entry(n).or_insert_with(|| {
                    let i = parents.len();
                    parents.push(i);
                    i
                }))
            };
            if let (Some(i), Some(j)) = (add(a), add(b)) {
                let (x, y) = (root(&mut parents, i), root(&mut parents, j));
                parents[y] = x;
            }
        }
        let mut contacts = vec![0u8; parents.len()];
        for (a, b) in pairs {
            let (n, flag) = match (keep.contains(&a), keep.contains(&b)) {
                (true, false) => (b, 1),
                (false, true) => (a, 2),
                _ => continue,
            };
            contacts[root(&mut parents, index[&n])] |= flag;
        }
        for (n, i) in index {
            if contacts[root(&mut parents, i)] == 3 {
                keep.insert(n);
            }
        }
        keep
    }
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
            g.successors(&v)
        } else {
            g.predecessors(&v)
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
fn reachable(
    g: &Graph,
    starts: impl IntoIterator<Item = i64>,
    allowed: &HashSet<i64>,
    reverse: bool,
) -> HashSet<i64> {
    let mut found = HashSet::new();
    let mut queue = VecDeque::new();
    for start in starts {
        if allowed.contains(&start) && found.insert(start) {
            queue.push_back(start);
        }
    }
    while let Some(n) = queue.pop_front() {
        let adj = if reverse {
            g.predecessors(&n)
        } else {
            g.successors(&n)
        };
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
        .map(|n| {
            (
                *n,
                g.predecessors(n)
                    .iter()
                    .filter(|p| inner.contains(p))
                    .count(),
            )
        })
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
        for b in g.successors(&n).iter().filter(|n| inner.contains(n)) {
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
        if *index >= g.successors(&node).len() {
            stack.pop();
            path.pop();
            continue;
        }
        let next = g.successors(&node)[*index];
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
        if !g.contains(&e.a) || !g.contains(&e.b) || g.lookup.contains_key(&(e.a, e.b)) {
            return Err("unknown or duplicate directed edge".into());
        }
        g.add(e);
    }
    let mut audit = HashSet::new();
    for a in r.adjacency {
        if !audit.insert(a.node)
            || !unique(&a.successors)
            || !unique(&a.predecessors)
            || !g.contains(&a.node)
            || a.successors.iter().copied().collect::<HashSet<_>>()
                != g.successors(&a.node).iter().copied().collect()
            || a.predecessors.iter().copied().collect::<HashSet<_>>()
                != g.predecessors(&a.node).iter().copied().collect()
        {
            return Err("invalid adjacency order".into());
        }
        let links = g.links.get_mut(&a.node).unwrap();
        *links = Links::default();
        for n in a.successors {
            links.succ.push(n);
        }
        for n in a.predecessors {
            links.pred.push(n);
        }
    }
    if audit.len() != g.order.len() {
        return Err("missing adjacency".into());
    }
    find_paths(&g, r.main_nodes.into_iter().collect(), &HashSet::new())
}
pub(crate) fn retained_paths(
    graph: &Graph,
    main_nodes: &[i64],
    receiver_nodes: &HashSet<i64>,
) -> Result<Value, String> {
    validate_edges(OriginalEdges::Supplied(&graph.edges))?;
    find_paths(graph, main_nodes.iter().copied().collect(), receiver_nodes)
}
fn find_paths(
    g: &Graph,
    main: HashSet<i64>,
    receiver_nodes: &HashSet<i64>,
) -> Result<Value, String> {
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
        for &b in g.successors(&a) {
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
        let branch_nodes = inner
            .iter()
            .copied()
            .filter(|n| {
                g.predecessors(n)
                    .iter()
                    .filter(|p| inner.contains(p))
                    .take(2)
                    .count()
                    + usize::from(starts_set.contains(n))
                    > 1
                    || g.successors(n)
                        .iter()
                        .filter(|p| inner.contains(p))
                        .take(2)
                        .count()
                        + usize::from(ends_set.contains(n))
                        > 1
            })
            .count();
        if branch_nodes > 80 {
            diagnostic["branch_node_count"] = json!(branch_nodes);
            diagnostic["reason"] = json!("too_large");
            diagnostic["limit"] = json!(80);
            diagnostics.push(diagnostic);
            continue;
        }
        let routes_to_end: HashMap<_, _> = ends
            .iter()
            .copied()
            .filter(|n| inner.contains(n))
            .map(|end| (end, reachable(g, [end], &inner, true)))
            .collect();
        let mut found = vec![];
        let mut truncated = false;
        'search: for &start in &starts {
            for &end in &ends {
                let Some(route) = routes_to_end
                    .get(&end)
                    .filter(|route| route.contains(&start))
                else {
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
    validate_edges(OriginalEdges::Supplied(&r.edges))?;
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
            graph.add(Edge {
                a,
                b,
                length_m: 1.0,
                way_ids: vec![a],
            });
        }
        graph
    }

    #[test]
    fn component_filter_preserves_main_order_dead_ends_and_canal_edits() {
        // The first edge establishes the order of main node 2, although
        // its component has no return. Only the edit permits 1 -> 10 -> 3.
        let segments = Segments(vec![
            (2, 20, 1., 1),
            (1, 10, 1., 2),
            (3, 10, 1., 3),
            (10, 11, 1., 4),
            (2, 3, 1., 5),
            (21, 2, 1., 6),
            (30, 31, 1., 7),
            (1, 40, 1., 8),
            (40, 1, 1., 9),
        ]);
        let path = [1, 2, 3];
        let edits = vec![Edge {
            a: 10,
            b: 3,
            length_m: 1.,
            way_ids: vec![3],
        }];
        let mut full = Segments(segments.0.clone()).graph(None, &edits);
        let mut reduced = segments.graph(Some(&path), &edits);
        assert_eq!(reduced.order, [2, 1, 10, 3, 11, 40]);
        crate::model_canals::apply(&mut full, edits.clone());
        crate::model_canals::apply(&mut reduced, edits);
        assert_eq!(reduced.successors(&10), [11, 3]);
        assert_eq!(
            retained_paths(&full, &path, &HashSet::new()).unwrap(),
            retained_paths(&reduced, &path, &HashSet::new()).unwrap()
        );
    }

    #[test]
    fn filtered_paths_match_all_small_directed_graphs() {
        let pairs = [
            (1, 3),
            (3, 1),
            (2, 4),
            (4, 2),
            (3, 4),
            (4, 3),
            (1, 2),
            (4, 1),
            (3, 2),
            (5, 3),
        ];
        for mask in 0..(1 << pairs.len()) {
            let segments = Segments(
                pairs
                    .iter()
                    .enumerate()
                    .filter(|(i, _)| mask & (1 << i) != 0)
                    .map(|(i, &(a, b))| (a, b, 1., i as i64))
                    .collect(),
            );
            let full = Segments(segments.0.clone()).graph(None, &[]);
            let reduced = segments.graph(Some(&[1, 2]), &[]);
            for receivers in [HashSet::new(), HashSet::from([4])] {
                assert_eq!(
                    retained_paths(&full, &[1, 2], &receivers).unwrap(),
                    retained_paths(&reduced, &[1, 2], &receivers).unwrap(),
                    "mask {mask}, receivers {receivers:?}"
                );
            }
        }
    }

    #[test]
    fn shared_receiver_stops_search_but_a_separate_branch_can_return_to_main() {
        // A: 1..4. B enters C at 12. C passes another node of A.
        // Another route from the same outlet returns to A without entering C.
        let graph = graph([
            (1, 10),
            (10, 12),
            (12, 13),
            (13, 4),
            (10, 20),
            (20, 3),
            (2, 30),
            (30, 31),
        ]);
        let output = retained_paths(&graph, &[1, 2, 3, 4], &HashSet::from([12, 13])).unwrap();
        assert_eq!(output["candidates"].as_array().unwrap().len(), 1);
        assert_eq!(output["candidates"][0]["nodes"], json!([1, 10, 20, 3]));
        assert_eq!(output["diagnostics"], json!([]));
    }

    #[test]
    fn dense_geometry_at_only_two_junctions_keeps_the_alternative() {
        let graph = graph(
            [(1, 10), (10, 11), (11, 12), (12, 2), (10, 100), (299, 12)]
                .into_iter()
                .chain((100..299).map(|id| (id, id + 1))),
        );
        let output = retained_paths(&graph, &[1, 2], &HashSet::new()).unwrap();
        assert_eq!(output["diagnostics"], json!([]));
        assert_eq!(output["candidates"][0]["nodes"], json!([1, 10, 11, 12, 2]));
        assert_eq!(
            output["candidates"][0]["alternatives"][0]["nodes"]
                .as_array()
                .unwrap()
                .len(),
            204
        );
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
        let graph = graph(
            [(1, 100), (181, 2)]
                .into_iter()
                .chain((100..181).flat_map(|id| {
                    [
                        (id, id + 1000),
                        (id, id + 2000),
                        (id + 1000, id + 1),
                        (id + 2000, id + 1),
                    ]
                })),
        );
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
    fn only_junctions_allocate_neighbor_lists() {
        let mut g = graph([(1, 2), (2, 3), (2, 3)]);
        assert!(matches!(g.links[&2].pred, Neighbors::One(1)));
        assert!(matches!(g.links[&2].succ, Neighbors::One(3)));
        for b in [5, 4, 6] {
            g.add(Edge {
                a: 2,
                b,
                length_m: 1.,
                way_ids: vec![b],
            });
        }
        assert_eq!(g.successors(&2), &[3, 5, 4, 6]);
        for b in [5, 3, 6] {
            g.remove(2, b);
            assert!(g.predecessors(&b).is_empty());
        }
        assert!(matches!(g.links[&2].succ, Neighbors::One(4)));
        g.remove(2, 4);
        assert!(matches!(g.links[&2].succ, Neighbors::Empty));
        assert_eq!(g.predecessors(&2), &[1]);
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
        assert_eq!(g.successors(&1), vec![3, 2]);
        assert_eq!(g.predecessors(&4), vec![2, 3]);
        assert_eq!(
            g.ordered_edges(|_, _| true)
                .iter()
                .map(|e| (e.a, e.b))
                .collect::<Vec<_>>(),
            vec![(1, 3), (1, 2), (2, 4), (3, 4)]
        );
        let selected = g.ordered_edges(|a, b| a == 1 || b == 3);
        assert_eq!(
            selected.iter().map(|e| (e.a, e.b)).collect::<Vec<_>>(),
            vec![(1, 3), (1, 2)]
        );
        assert!(g
            .ordered_edges(|_, _| true)
            .iter()
            .all(|e| e.way_ids == vec![e.a * 10 + e.b]));
    }
}
