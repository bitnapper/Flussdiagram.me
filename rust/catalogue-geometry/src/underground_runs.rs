//! Adjacent main/side tunnel runs and side-spine projection.
use crate::transfer_donor::node_matches;
use serde::Deserialize;
use serde_json::{json, Value};
use std::collections::{HashMap, HashSet};
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Way {
    id: i64,
    tags: HashMap<String, String>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Edge {
    a: i64,
    b: i64,
    length_m: f64,
    way_ids: Vec<i64>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Distance {
    node: i64,
    distance_m: f64,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Connection {
    node_id: Option<Value>,
    role: Option<String>,
    km: Option<f64>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    schema_version: u32,
    mode: String,
    path: Vec<i64>,
    selected_way_ids: Vec<i64>,
    ways: Vec<Way>,
    edges: Vec<Edge>,
    distances: Vec<Distance>,
    path_length_km: Option<f64>,
    connections: Vec<Connection>,
    minimum_km: f64,
    whitespace: String,
}
pub(crate) fn tagged(tags: &HashMap<String, String>, spaces: &str) -> bool {
    tagged_values(
        tags.get("tunnel").map(String::as_str),
        tags.get("covered").map(String::as_str),
        tags.get("location").map(String::as_str),
        spaces,
    )
}
pub(crate) fn tagged_values(
    tunnel: Option<&str>,
    covered: Option<&str>,
    location: Option<&str>,
    spaces: &str,
) -> bool {
    let tunnel = tunnel
        .unwrap_or_default()
        .trim_matches(|c| spaces.contains(c))
        .to_ascii_lowercase();
    if tunnel == "culvert" {
        return false;
    }
    (!tunnel.is_empty() && !matches!(tunnel.as_str(), "no" | "false" | "0"))
        || covered == Some("yes")
        || location == Some("underground")
}

enum Edges<'a> {
    Owned(HashMap<(i64, i64), Edge>),
    Native(Vec<&'a crate::graph::Edge>),
}

fn key([a, b]: [i64; 2]) -> (i64, i64) {
    (a.min(b), a.max(b))
}

impl<'a> Edges<'a> {
    // Preserve graph traversal order and share the original way ID lists.
    fn native(edges: &'a [crate::graph::Edge]) -> Result<Self, String> {
        let mut index: Vec<_> = edges.iter().collect();
        index.sort_unstable_by_key(|e| key(e.nodes));
        if index
            .iter()
            .any(|e| !e.length_m.is_finite() || e.length_m < 0.)
            || index
                .windows(2)
                .any(|pair| key(pair[0].nodes) == key(pair[1].nodes))
        {
            return Err("invalid underground edge".into());
        }
        Ok(Self::Native(index))
    }

    fn get(&self, nodes: [i64; 2]) -> Option<(f64, &[i64])> {
        let k = key(nodes);
        match self {
            Self::Owned(edges) => {
                let edge = edges.get(&k)?;
                Some((edge.length_m, &edge.way_ids))
            }
            Self::Native(index) => {
                let i = index.binary_search_by_key(&k, |e| key(e.nodes)).ok()?;
                let edge = index[i];
                Some((edge.length_m, &edge.way_ids))
            }
        }
    }
}

/// One immutable, job-local topology shared by all main/side run queries.
pub(crate) struct Prepared<'a> {
    ways: HashMap<i64, bool>,
    edges: Edges<'a>,
    whitespace: String,
}
impl<'a> Prepared<'a> {
    fn new(
        ways: impl IntoIterator<Item = (i64, bool)>,
        edges: impl IntoIterator<Item = Edge>,
        whitespace: String,
    ) -> Result<Self, String> {
        let mut flags = HashMap::new();
        for (id, flag) in ways {
            if flags.insert(id, flag).is_some() {
                return Err("duplicate Way".into());
            }
        }
        let mut owned = HashMap::new();
        for edge in edges {
            if !edge.length_m.is_finite()
                || edge.length_m < 0.
                || owned.insert(key([edge.a, edge.b]), edge).is_some()
            {
                return Err("invalid underground edge".into());
            }
        }
        Ok(Self {
            ways: flags,
            edges: Edges::Owned(owned),
            whitespace,
        })
    }
    pub(crate) fn native(
        data: &crate::pbf::Imported,
        graph: &Value,
        whitespace: &str,
        native: Option<&'a crate::graph::GraphResponse>,
    ) -> Result<Self, String> {
        let order = data.order.as_ref().ok_or("missing native dataset order")?;
        let ways = order.ways.iter().map(|id| {
            let tags = &data.ways[id].tags;
            (
                *id,
                tagged_values(
                    tags.get("tunnel").map(|v| v.as_str()),
                    tags.get("covered").map(|v| v.as_str()),
                    tags.get("location").map(|v| v.as_str()),
                    whitespace,
                ),
            )
        });
        if let Some(g) = native {
            let mut prepared = Self::new(ways, [], whitespace.into())?;
            prepared.edges = Edges::native(&g.edges)?;
            return Ok(prepared);
        }
        let integer = |v: &Value| v.as_i64().ok_or("invalid underground edge ID");
        let mut edges = Vec::new();
        for edge in graph["edges"]
            .as_array()
            .ok_or("missing native underground edges")?
        {
            edges.push(Edge {
                a: integer(&edge["nodes"][0])?,
                b: integer(&edge["nodes"][1])?,
                length_m: edge["length_m"]
                    .as_f64()
                    .ok_or("invalid underground edge length")?,
                way_ids: edge["way_ids"]
                    .as_array()
                    .ok_or("missing underground edge Ways")?
                    .iter()
                    .map(integer)
                    .collect::<Result<_, _>>()?,
            });
        }
        Self::new(ways, edges, whitespace.into())
    }
    pub(crate) fn run(&self, request: Value) -> Result<Value, String> {
        let request: Request = serde_json::from_value(request).map_err(|e| e.to_string())?;
        if request.whitespace != self.whitespace
            || !request.ways.is_empty()
            || !request.edges.is_empty()
        {
            return Err("prepared underground context mismatch".into());
        }
        build_with(request, Some(self))
    }
}
fn build(r: Request) -> Result<Value, String> {
    build_with(r, None)
}
fn build_with(r: Request, prepared: Option<&Prepared>) -> Result<Value, String> {
    if r.schema_version != 30
        || !r.minimum_km.is_finite()
        || r.minimum_km < 0.0
        || !matches!(r.mode.as_str(), "main" | "side")
    {
        return Err("invalid underground runs schema".into());
    }
    if r.mode == "side" && (r.path.len() < 2 || r.path_length_km.is_none_or(|n| n == 0.0)) {
        return Ok(json!({"schema_version":1,"sections":[],"full":false}));
    }
    let mut ports = HashMap::new();
    if r.mode == "side" {
        for c in r.connections {
            if node_matches(c.node_id.as_ref(), r.path[0])
                || node_matches(c.node_id.as_ref(), *r.path.last().unwrap())
            {
                let km = c.km.ok_or("missing port km")?;
                if !km.is_finite() {
                    return Err("nonfinite port".into());
                }
                ports.insert(c.role, km);
            }
        }
        if !ports.contains_key(&Some("outlet".into())) || !ports.contains_key(&Some("inlet".into()))
        {
            return Ok(json!({"schema_version":1,"sections":[],"full":false}));
        }
    }
    let selected: HashSet<_> = r.selected_way_ids.into_iter().collect();
    let owned = if prepared.is_none() {
        Some(Prepared::new(
            r.ways
                .into_iter()
                .map(|w| (w.id, tagged(&w.tags, &r.whitespace))),
            r.edges,
            r.whitespace.clone(),
        )?)
    } else {
        None
    };
    let prepared = prepared
        .or(owned.as_ref())
        .ok_or("missing underground context")?;
    let ways = &prepared.ways;
    let edges = &prepared.edges;
    let mut distances = HashMap::new();
    for d in r.distances {
        if !d.distance_m.is_finite() || distances.insert(d.node, d.distance_m).is_some() {
            return Err("invalid underground distance".into());
        }
    }
    let mut sections = vec![];
    let mut main_start = None;
    let mut side_start = None;
    let mut walked = 0.0;
    for pair in r.path.windows(2) {
        let a = pair[0];
        let b = pair[1];
        let (length_m, way_ids) = edges.get([a, b]).ok_or("missing path edge")?;
        let mut underground = false;
        for id in way_ids {
            if selected.contains(id) && *ways.get(id).ok_or("missing underground Way")? {
                underground = true;
                break;
            }
        }
        if r.mode == "main" {
            if underground && main_start.is_none() {
                main_start = Some(a);
            }
            if !underground {
                if let Some(start) = main_start.take() {
                    let start = *distances.get(&start).ok_or("missing start distance")?;
                    let end = *distances.get(&a).ok_or("missing end distance")?;
                    if (end - start) / 1000. >= r.minimum_km {
                        sections.push([start / 1000., end / 1000.]);
                    }
                }
            }
        } else {
            if underground && side_start.is_none() {
                side_start = Some(walked);
            }
            if !underground {
                if let Some(start) = side_start.take() {
                    if walked - start >= r.minimum_km * 1000. {
                        sections.push([start, walked]);
                    }
                }
            }
            walked += length_m;
            if !walked.is_finite() {
                return Err("nonfinite walked distance".into());
            }
        }
    }
    if r.mode == "main" {
        if let Some(start) = main_start {
            let start = *distances.get(&start).ok_or("missing start distance")?;
            let end = *distances
                .get(r.path.last().unwrap())
                .ok_or("missing end distance")?;
            if (end - start) / 1000. >= r.minimum_km {
                sections.push([start / 1000., end / 1000.]);
            }
        }
        return Ok(json!({"schema_version":1,"sections":sections,"full":false}));
    }
    if let Some(start) = side_start {
        if walked - start >= r.minimum_km * 1000. {
            sections.push([start, walked]);
        }
    }
    let total = r.path_length_km.unwrap() * 1000.;
    if !total.is_finite() {
        return Err("nonfinite side total".into());
    }
    let full = sections.len() == 1 && sections[0][0] == 0.0 && (sections[0][1] - total).abs() < 1.;
    let out = ports[&Some("outlet".into())];
    let input = ports[&Some("inlet".into())];
    for section in &mut sections {
        for d in section {
            *d = out + (input - out) * *d / total;
            if !d.is_finite() {
                return Err("nonfinite underground projection".into());
            }
        }
    }
    Ok(json!({"schema_version":1,"sections":sections,"full":full}))
}
pub fn run() -> Result<Value, String> {
    let r = crate::worker_protocol::read_request().map_err(|e| e.to_string())?;
    build(r)
}
#[cfg(test)]
mod tests {
    use super::*;
    fn query(mode: &str, selected: &[i64]) -> Value {
        json!({"schema_version":30,"mode":mode,"path":[1,2,3,4],"selected_way_ids":selected,
            "ways":[],"edges":[],"distances":[{"node":1,"distance_m":0.},{"node":2,"distance_m":100.},
                {"node":3,"distance_m":200.},{"node":4,"distance_m":300.}],
            "path_length_km":0.3,"connections":[{"node_id":1,"role":"outlet","km":10.},
                {"node_id":4,"role":"inlet","km":7.}],"minimum_km":0.05,"whitespace":" "})
    }
    #[test]
    fn native_index_borrows_way_ids_and_checks_undirected_edges() {
        let edge = |nodes| crate::graph::Edge {
            nodes,
            length_m: 2.,
            way_ids: vec![7, 8],
            is_main: false,
        };
        let source = [edge([9, 4]), edge([1, 2])];
        let index = Edges::native(&source).unwrap();
        let (length, ways) = index.get([4, 9]).unwrap();
        assert_eq!(length, 2.);
        assert!(std::ptr::eq(ways, source[0].way_ids.as_slice()));
        assert!(index.get([3, 5]).is_none());
        assert!(Edges::native(&[edge([1, 2]), edge([2, 1])]).is_err());
        assert!(Edges::native(&[crate::graph::Edge {
            length_m: f64::NAN,
            ..edge([1, 2])
        }])
        .is_err());
    }
    fn context(flag: bool) -> Prepared<'static> {
        Prepared::new(
            [(10, flag), (20, false)],
            [(1, 2, 10), (2, 3, 20), (3, 4, 10)].map(|(a, b, way)| Edge {
                a,
                b,
                length_m: 100.,
                way_ids: vec![way],
            }),
            " ".into(),
        )
        .unwrap()
    }
    #[test]
    fn prepared_queries_keep_selection_projection_and_job_isolation() {
        let prepared = context(true);
        assert_eq!(
            prepared.run(query("main", &[10])).unwrap()["sections"],
            json!([[0., 0.1], [0.2, 0.3]])
        );
        assert_eq!(
            prepared.run(query("side", &[10])).unwrap()["sections"],
            json!([[10., 9.], [8., 7.]])
        );
        assert_eq!(
            prepared.run(query("side", &[20])).unwrap()["sections"],
            json!([])
        );
        assert_eq!(
            context(false).run(query("main", &[10])).unwrap()["sections"],
            json!([])
        );
        assert_eq!(
            prepared.run(query("main", &[10])).unwrap()["sections"],
            json!([[0., 0.1], [0.2, 0.3]])
        );
    }
    #[test]
    fn prepared_queries_reject_context_changes_and_missing_topology() {
        let prepared = context(true);
        let mut changed = query("main", &[10]);
        changed["whitespace"] = json!("\t");
        assert!(prepared
            .run(changed)
            .unwrap_err()
            .contains("context mismatch"));
        let mut changed = query("main", &[10]);
        changed["ways"] = json!([{"id":10,"tags":{}}]);
        assert!(prepared
            .run(changed)
            .unwrap_err()
            .contains("context mismatch"));
        let mut changed = query("main", &[10]);
        changed["path"] = json!([1, 5]);
        assert!(prepared
            .run(changed)
            .unwrap_err()
            .contains("missing path edge"));
        assert!(Prepared::new([(10, true), (10, false)], [], " ".into()).is_err());
        assert!(Prepared::new(
            [],
            [Edge {
                a: 1,
                b: 2,
                length_m: f64::NAN,
                way_ids: vec![]
            }],
            " ".into()
        )
        .is_err());
    }
    #[test]
    fn culvert_overrides_covered_and_unicode_spaces_strip() {
        let tags = HashMap::from([
            ("tunnel".into(), "\u{1c}CULVERT\u{a0}".into()),
            ("covered".into(), "yes".into()),
        ]);
        assert!(!tagged(&tags, "\u{1c}\u{a0}"));
        assert!(tagged(
            &HashMap::from([
                ("tunnel".into(), "no".into()),
                ("location".into(), "underground".into())
            ]),
            " "
        ));
    }
}
