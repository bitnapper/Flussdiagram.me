//! Main-component and path selection; input order is an explicit legacy contract.
use super::*;
use std::cmp::Ordering;
use std::collections::{BinaryHeap, VecDeque};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct WeightedEdge {
    nodes: [i64; 2],
    length_m: f64,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct ComponentsRequest {
    schema_version: u32,
    edges: Vec<WeightedEdge>,
}
#[derive(Serialize)]
struct ComponentsResponse {
    schema_version: u32,
    components: Vec<Vec<i64>>,
}
#[derive(Clone, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Neighbor {
    pub(super) node: i64,
    pub(super) length_m: f64,
}
#[derive(Clone, Deserialize)]
#[serde(deny_unknown_fields)]
struct Component {
    node_order: Vec<i64>,
    adjacency: Vec<Vec<Neighbor>>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Vote {
    nodes: [i64; 2],
    votes: u64,
}
#[derive(Deserialize, Default, Clone, Copy)]
#[serde(rename_all = "snake_case")]
pub(crate) enum SumMode {
    #[default]
    Plain,
    Compensated,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct PathRequest {
    schema_version: u32,
    components: Vec<Component>,
    directed_votes: Vec<Vote>,
    sum_mode: SumMode,
    #[serde(default)]
    forced_mouth: Option<i64>,
}
#[derive(Serialize)]
struct PathResponse {
    schema_version: u32,
    component_index: usize,
    component_weight_m: f64,
    mouth_node_id: i64,
    path_node_ids: Vec<i64>,
}

#[derive(Default)]
struct Graph {
    ids: Vec<i64>,
    index: HashMap<i64, usize>,
    adjacency: Vec<Vec<(usize, f64)>>,
}
impl Graph {
    fn node(&mut self, id: i64) -> usize {
        if let Some(index) = self.index.get(&id) {
            return *index;
        }
        let index = self.ids.len();
        self.ids.push(id);
        self.index.insert(id, index);
        self.adjacency.push(Vec::new());
        index
    }
    fn edge(&mut self, a: i64, b: i64, length: f64) -> Result<(), String> {
        if a == b || !length.is_finite() || length < 0.0 {
            return Err("invalid main edge".into());
        }
        let (a, b) = (self.node(a), self.node(b));
        for (u, v) in [(a, b), (b, a)] {
            if let Some(existing) = self.adjacency[u].iter_mut().find(|(n, _)| *n == v) {
                if existing.1 != length {
                    return Err("inconsistent main edge weights".into());
                }
            } else {
                self.adjacency[u].push((v, length));
            }
        }
        Ok(())
    }
    fn components(&self) -> Vec<Vec<i64>> {
        let mut visited = vec![false; self.ids.len()];
        let mut result = Vec::new();
        for root in 0..self.ids.len() {
            if visited[root] {
                continue;
            }
            visited[root] = true;
            let mut queue = VecDeque::from([root]);
            let mut nodes = vec![self.ids[root]];
            while let Some(u) = queue.pop_front() {
                for (v, _) in &self.adjacency[u] {
                    if !visited[*v] {
                        visited[*v] = true;
                        nodes.push(self.ids[*v]);
                        queue.push_back(*v);
                    }
                }
            }
            result.push(nodes);
        }
        result
    }
}
pub(crate) fn sum(values: impl Iterator<Item = f64>, mode: &SumMode) -> f64 {
    let (mut total, mut compensation) = (0.0_f64, 0.0_f64);
    for x in values {
        let next = total + x;
        if matches!(mode, SumMode::Compensated) {
            compensation += if total.abs() >= x.abs() {
                (total - next) + x
            } else {
                (x - next) + total
            };
        }
        total = next;
    }
    if compensation != 0.0 && compensation.is_finite() {
        total += compensation;
    }
    total
}
fn prepare(component: Component, mode: &SumMode) -> Result<(Graph, f64), String> {
    if component.node_order.is_empty() || component.adjacency.len() != component.node_order.len() {
        return Err("invalid component shape".into());
    }
    let mut graph = Graph::default();
    for id in &component.node_order {
        if graph.index.contains_key(id) {
            return Err("duplicate component node".into());
        }
        graph.node(*id);
    }
    let mut weights = HashMap::new();
    let mut degrees = Vec::new();
    for (u, neighbors) in component.node_order.iter().zip(&component.adjacency) {
        if neighbors.is_empty() {
            return Err("isolated component node".into());
        }
        for n in neighbors {
            if !graph.index.contains_key(&n.node)
                || weights.insert((*u, n.node), n.length_m).is_some()
            {
                return Err("invalid component adjacency".into());
            }
            graph.edge(*u, n.node, n.length_m)?;
        }
        degrees.push(sum(neighbors.iter().map(|n| n.length_m), mode));
    }
    for ((u, v), length) in &weights {
        if weights.get(&(*v, *u)) != Some(length) {
            return Err("asymmetric component adjacency".into());
        }
    }
    if graph.components().len() != 1 {
        return Err("disconnected component".into());
    }
    let weight = sum(degrees.into_iter(), mode) / 2.0;
    if !weight.is_finite() {
        return Err("component weight overflow".into());
    }
    Ok((graph, weight))
}
#[derive(Clone, Copy)]
struct Entry {
    distance: f64,
    counter: u64,
    node: usize,
}
impl PartialEq for Entry {
    fn eq(&self, other: &Self) -> bool {
        self.distance == other.distance && self.counter == other.counter
    }
}
impl Eq for Entry {}
impl PartialOrd for Entry {
    fn partial_cmp(&self, other: &Self) -> Option<Ordering> {
        Some(self.cmp(other))
    }
}
impl Ord for Entry {
    fn cmp(&self, other: &Self) -> Ordering {
        other
            .distance
            .partial_cmp(&self.distance)
            .unwrap()
            .then_with(|| other.counter.cmp(&self.counter))
    }
}
fn farthest(graph: &Graph, mouth: usize) -> Result<usize, String> {
    let n = graph.ids.len();
    let mut settled = vec![None; n];
    let mut seen = vec![None; n];
    let mut heap = BinaryHeap::new();
    heap.push(Entry {
        distance: 0.0,
        counter: 0,
        node: mouth,
    });
    seen[mouth] = Some(0.0);
    let mut counter = 1;
    let mut farthest = mouth;
    let mut maximum = 0.0;
    while let Some(Entry { distance, node, .. }) = heap.pop() {
        if settled[node].is_some() {
            continue;
        }
        settled[node] = Some(distance);
        if distance > maximum {
            maximum = distance;
            farthest = node;
        }
        for (v, cost) in &graph.adjacency[node] {
            let next = distance + cost;
            if !next.is_finite() {
                return Err("path distance overflow".into());
            }
            if let Some(previous) = settled[*v] {
                if next < previous {
                    return Err("contradictory path weights".into());
                }
            } else if seen[*v].is_none_or(|previous| next < previous) {
                seen[*v] = Some(next);
                heap.push(Entry {
                    distance: next,
                    counter,
                    node: *v,
                });
                counter += 1;
            }
        }
    }
    Ok(farthest)
}
fn shortest(graph: &Graph, source: usize, target: usize) -> Result<Vec<i64>, String> {
    if source == target {
        return Ok(vec![graph.ids[source]]);
    }
    let n = graph.ids.len();
    let mut settled = [vec![None; n], vec![None; n]];
    let mut seen = [vec![None; n], vec![None; n]];
    let mut predecessors = [vec![None; n], vec![None; n]];
    let mut heaps = [BinaryHeap::new(), BinaryHeap::new()];
    let mut counter = 2;
    let mut direction = 1;
    let mut final_distance = None;
    let mut meeting = None;
    for (d, node) in [(0, source), (1, target)] {
        seen[d][node] = Some(0.0);
        heaps[d].push(Entry {
            distance: 0.0,
            counter: d as u64,
            node,
        });
    }
    while !heaps[0].is_empty() && !heaps[1].is_empty() {
        direction = 1 - direction;
        let Entry { distance, node, .. } = heaps[direction].pop().unwrap();
        if settled[direction][node].is_some() {
            continue;
        }
        settled[direction][node] = Some(distance);
        if settled[1 - direction][node].is_some() {
            let meet: usize = meeting.ok_or("missing meeting node")?;
            let mut path = vec![meet];
            while let Some(previous) = predecessors[0][*path.last().unwrap()] {
                path.push(previous);
            }
            path.reverse();
            let mut node = predecessors[1][meet];
            while let Some(current) = node {
                path.push(current);
                node = predecessors[1][current];
            }
            return Ok(path.into_iter().map(|index| graph.ids[index]).collect());
        }
        for (v, cost) in &graph.adjacency[node] {
            let next = distance + cost;
            if !next.is_finite() {
                return Err("path distance overflow".into());
            }
            if let Some(previous) = settled[direction][*v] {
                if next < previous {
                    return Err("contradictory path weights".into());
                }
            } else if seen[direction][*v].is_none_or(|previous| next < previous) {
                seen[direction][*v] = Some(next);
                predecessors[direction][*v] = Some(node);
                heaps[direction].push(Entry {
                    distance: next,
                    counter,
                    node: *v,
                });
                counter += 1;
                if let Some(other) = seen[1 - direction][*v] {
                    let total = next + other;
                    if final_distance.is_none_or(|previous| previous > total) {
                        final_distance = Some(total);
                        meeting = Some(*v);
                    }
                }
            }
        }
    }
    Err("no main path found".into())
}
fn select(input: PathRequest) -> Result<(PathResponse, Graph), String> {
    if !((input.schema_version == 9 && input.forced_mouth.is_none())
        || (input.schema_version == 39 && input.forced_mouth.is_some()))
    {
        return Err("main path requires schema_version 9".into());
    }
    let mut selected = None;
    let mut all_nodes = HashSet::new();
    for (index, component) in input.components.into_iter().enumerate() {
        for node in &component.node_order {
            if !all_nodes.insert(*node) {
                return Err("component nodes overlap".into());
            }
        }
        let (graph, weight) = prepare(component, &input.sum_mode)?;
        if selected
            .as_ref()
            .is_none_or(|(_, _, previous)| weight > *previous)
        {
            selected = Some((index, graph, weight));
        }
    }
    let (index, graph, weight) = selected.ok_or("No main-river edges were found")?;
    let mut scores = vec![(0_i128, 0_i128); graph.ids.len()];
    let mut vote_edges = HashSet::new();
    for vote in input.directed_votes {
        if vote.votes == 0 || vote.nodes[0] == vote.nodes[1] || !vote_edges.insert(vote.nodes) {
            return Err("invalid direction votes".into());
        }
        if let (Some(a), Some(b)) = (
            graph.index.get(&vote.nodes[0]),
            graph.index.get(&vote.nodes[1]),
        ) {
            if graph.adjacency[*a].iter().any(|(node, _)| node == b) {
                scores[*a].1 += i128::from(vote.votes);
                scores[*b].0 += i128::from(vote.votes);
            }
        }
    }
    let mut candidates: Vec<_> = (0..graph.ids.len())
        .filter(|n| graph.adjacency[*n].len() == 1)
        .collect();
    // Two arms can meet again exactly at the mouth (Schwarzach, Q878303).
    // The only degree-one node is then the source. Accept an interior sink
    // only when the directions identify a single source and a single sink.
    if candidates.len() == 1 && scores[candidates[0]].0 == 0 {
        let mut sinks = scores.iter().enumerate().filter(|(_, (_, out))| *out == 0);
        if let Some((sink, _)) = sinks.next() {
            if sinks.next().is_none()
                && graph.adjacency[sink].len() >= 2
                && scores.iter().filter(|(incoming, _)| *incoming == 0).count() == 1
            {
                candidates.push(sink);
            }
        }
    }
    if candidates.is_empty() {
        candidates.extend(0..graph.ids.len());
    }
    let score = |node: usize| {
        let (incoming, outgoing) = scores[node];
        (incoming - outgoing, incoming, -outgoing)
    };
    let mut mouth = candidates[0];
    for node in candidates.into_iter().skip(1) {
        if score(node) > score(mouth) {
            mouth = node;
        }
    }
    if let Some(node) = input.forced_mouth {
        mouth = *graph
            .index
            .get(&node)
            .ok_or("forced mouth outside selected component")?;
    }
    let source = farthest(&graph, mouth)?;
    let path = shortest(&graph, mouth, source)?;
    Ok((
        PathResponse {
            schema_version: 1,
            component_index: index,
            component_weight_m: weight,
            mouth_node_id: graph.ids[mouth],
            path_node_ids: path,
        },
        graph,
    ))
}

#[derive(Deserialize)]
pub(super) enum IdOrdering {
    #[serde(rename = "cpython_64_networkx_filtered_v1")]
    Cpython64NetworkxFilteredV1,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct GraphPathRequest {
    schema_version: u32,
    graph: crate::graph::GraphResponse,
    ordering: IdOrdering,
    sum_mode: SumMode,
}
#[derive(Serialize)]
pub(super) struct GraphSelection {
    schema_version: u32,
    selection: PathResponse,
    pub(super) node_order: Vec<i64>,
    pub(super) adjacency: Vec<Vec<Neighbor>>,
    graph_node_count: usize,
    graph_edge_count: usize,
}
impl GraphSelection {
    pub(super) fn path(&self) -> &[i64] {
        &self.selection.path_node_ids
    }
}
pub(super) fn from_graph(
    data: &crate::graph::GraphResponse,
    ordering: IdOrdering,
    sum_mode: SumMode,
) -> Result<GraphSelection, String> {
    let IdOrdering::Cpython64NetworkxFilteredV1 = ordering;
    let edges = validate_graph(data, true)?;
    select_partition(data, &data.main_edge_order, edges, sum_mode)
}

// A supplied canal graph needs the same topology and vote checks, but
// the canal determines its own main edges independently of the river.
pub(super) fn validate_canal_input(data: &crate::graph::GraphResponse) -> Result<(), String> {
    validate_graph(data, false).map(drop)
}

fn validate_graph(
    data: &crate::graph::GraphResponse,
    check_main: bool,
) -> Result<HashMap<[i64; 2], f64>, String> {
    if data.schema_version != 1 {
        return Err("graph main path requires schema_version 74 and graph schema 1".into());
    }
    let mut edges = HashMap::new();
    let mut node_order = Vec::new();
    let mut nodes = HashSet::new();
    let mut main_keys = BTreeSet::new();
    for edge in &data.edges {
        let [a, b] = edge.nodes;
        let key = [a.min(b), a.max(b)];
        if a == b
            || !edge.length_m.is_finite()
            || edge.length_m < 0.0
            || edge.way_ids.is_empty()
            || (check_main
                && edge.is_main != edge.way_ids.iter().any(|id| data.main_way_ids.contains(id)))
            || edges.insert(key, edge.length_m).is_some()
        {
            return Err("invalid retained graph edge".into());
        }
        for id in [a, b] {
            if nodes.insert(id) {
                node_order.push(id);
            }
        }
        if check_main && edge.is_main {
            main_keys.insert(key);
        }
    }
    if node_order != data.node_order
        || (check_main
            && (main_keys != data.main_edge_keys
                || data.main_edge_order.len() != main_keys.len()
                || data
                    .main_edge_order
                    .iter()
                    .copied()
                    .collect::<BTreeSet<_>>()
                    != main_keys))
    {
        return Err("invalid retained graph order or main edge partition".into());
    }
    drop((nodes, node_order, main_keys));
    let mut vote_pairs = HashSet::new();
    for vote in &data.directed_votes {
        let [a, b] = vote.nodes;
        if vote.votes == 0
            || !edges.contains_key(&[a.min(b), a.max(b)])
            || !vote_pairs.insert([a, b])
        {
            return Err("invalid retained graph direction votes".into());
        }
    }
    if edges
        .keys()
        .any(|[a, b]| !vote_pairs.contains(&[*a, *b]) && !vote_pairs.contains(&[*b, *a]))
    {
        return Err("missing retained graph direction votes".into());
    }
    Ok(edges)
}

pub(super) fn select_partition(
    data: &crate::graph::GraphResponse,
    edge_order: &[[i64; 2]],
    edges: HashMap<[i64; 2], f64>,
    sum_mode: SumMode,
) -> Result<GraphSelection, String> {
    use crate::id_order::IdSet;
    let mut graph = Graph::default();
    // set(main_edge_order), then the original NetworkX main-graph insertion.
    for [a, b] in IdSet::from_iter(edge_order.iter().copied()).iter() {
        graph.edge(a, b, edges[&[a, b]])?;
    }
    drop(edges);
    if graph.ids.is_empty() {
        return Err("No main-river edges were found".into());
    }
    let components: Vec<_> = graph
        .components()
        .into_iter()
        .map(|discovery| {
            // Connected-component membership is an insertion-only integer set.
            // Graph.subgraph rebuilds its node filter through a generator. A small
            // filter iterates that rebuilt set; a large filter scans graph order.
            let members = IdSet::from_iter(discovery);
            let filter = IdSet::from_iter(members.iter());
            let membership: HashSet<_> = filter.iter().collect();
            let node_order = if membership.len() * 2 < graph.ids.len() {
                filter.iter().collect::<Vec<_>>()
            } else {
                graph
                    .ids
                    .iter()
                    .copied()
                    .filter(|n| membership.contains(n))
                    .collect()
            };
            let adjacency = node_order
                .iter()
                .map(|id| {
                    graph.adjacency[graph.index[id]]
                        .iter()
                        .map(|(i, length)| Neighbor {
                            node: graph.ids[*i],
                            length_m: *length,
                        })
                        .collect()
                })
                .collect();
            Component {
                node_order,
                adjacency,
            }
        })
        .collect();
    // Only votes on the selected partition can affect the path. Topology
    // and duplicate votes have already been checked on the complete input.
    let directed_votes = data
        .directed_votes
        .iter()
        .filter(|v| graph.index.contains_key(&v.nodes[0]) && graph.index.contains_key(&v.nodes[1]))
        .map(|v| Vote {
            nodes: v.nodes,
            votes: v.votes as u64,
        })
        .collect();
    drop(graph);
    let (selection, selected) = select(PathRequest {
        schema_version: 9,
        components,
        directed_votes,
        sum_mode,
        forced_mouth: None,
    })?;
    // Reuse the exact neighbor order already prepared for shortest-path selection.
    let adjacency = selected
        .adjacency
        .iter()
        .map(|neighbors| {
            neighbors
                .iter()
                .map(|(i, length)| Neighbor {
                    node: selected.ids[*i],
                    length_m: *length,
                })
                .collect()
        })
        .collect();
    Ok(GraphSelection {
        schema_version: 1,
        selection,
        node_order: selected.ids,
        adjacency,
        graph_node_count: data.node_order.len(),
        graph_edge_count: data.edges.len(),
    })
}
pub(super) fn retained_graph(
    graph: &crate::graph::GraphResponse,
    ordering: IdOrdering,
    sum_mode: SumMode,
) -> Result<Value, String> {
    serde_json::to_value(from_graph(graph, ordering, sum_mode)?).map_err(|e| e.to_string())
}
pub(super) fn run_graph() -> Result<Value, String> {
    let input: GraphPathRequest =
        crate::worker_protocol::read_request().map_err(|e| e.to_string())?;
    if input.schema_version != 74 {
        return Err("graph main path requires schema_version 74 and graph schema 1".into());
    }
    retained_graph(&input.graph, input.ordering, input.sum_mode)
}
pub(super) fn run(components: bool) -> Result<Value, String> {
    if components {
        let input: ComponentsRequest =
            crate::worker_protocol::read_request().map_err(|e| e.to_string())?;
        if input.schema_version != 8 {
            return Err("main components require schema_version 8".into());
        }
        let mut graph = Graph::default();
        let mut seen = HashSet::new();
        for e in input.edges {
            let key = if e.nodes[0] < e.nodes[1] {
                e.nodes
            } else {
                [e.nodes[1], e.nodes[0]]
            };
            if !seen.insert(key) {
                return Err("duplicate main edge".into());
            }
            graph.edge(e.nodes[0], e.nodes[1], e.length_m)?;
        }
        if graph.ids.is_empty() {
            return Err("No main-river edges were found".into());
        }
        return serde_json::to_value(ComponentsResponse {
            schema_version: 1,
            components: graph.components(),
        })
        .map_err(|e| e.to_string());
    }
    let input = crate::worker_protocol::read_request().map_err(|e| e.to_string())?;
    serde_json::to_value(select(input)?.0).map_err(|e| e.to_string())
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn canal_selection_preserves_river_and_checks_unrelated_votes() {
        let mut data: crate::graph::GraphResponse = serde_json::from_value(serde_json::json!({
            "schema_version":1, "node_order":[1,2,3,4],
            "edges":[
                {"nodes":[1,2],"length_m":1.0,"way_ids":[10],"is_main":true},
                {"nodes":[2,3],"length_m":2.0,"way_ids":[10,20],"is_main":true},
                {"nodes":[3,4],"length_m":3.0,"way_ids":[20],"is_main":false}
            ],
            "directed_votes":[{"nodes":[1,2],"votes":100},{"nodes":[2,3],"votes":1},{"nodes":[3,4],"votes":1}],
            "main_way_ids":[10],"main_way_parts":null,
            "main_edge_keys":[[1,2],[2,3]],"main_edge_order":[[1,2],[2,3]]
        })).unwrap();
        let ordering = IdOrdering::Cpython64NetworkxFilteredV1;
        let before = retained_graph(&data, ordering, SumMode::Plain).unwrap();
        validate_canal_input(&data).unwrap();
        let canal = select_partition(
            &data,
            &[[2, 3], [3, 4]],
            HashMap::from([([2, 3], 2.), ([3, 4], 3.)]),
            SumMode::Plain,
        )
        .unwrap();
        assert_eq!(canal.path(), &[4, 3, 2]);
        assert_eq!(
            retained_graph(
                &data,
                IdOrdering::Cpython64NetworkxFilteredV1,
                SumMode::Plain
            )
            .unwrap(),
            before
        );
        data.directed_votes[0].votes = 0;
        assert!(validate_canal_input(&data).is_err());
    }

    #[test]
    fn float_sum_modes_match_interpreter_contract() {
        assert_eq!(sum([1e16, 1.0, 1.0].into_iter(), &SumMode::Plain), 1e16);
        assert_eq!(
            sum([1e16, 1.0, 1.0].into_iter(), &SumMode::Compensated),
            1e16 + 2.0
        );
    }
}
