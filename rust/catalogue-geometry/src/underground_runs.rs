//! Adjacent main/side tunnel runs and side-spine projection.
use crate::transfer_donor::node_matches;
use serde::Deserialize;
use serde_json::{json, Value};
use std::collections::{HashMap, HashSet};
use std::io::{self, BufReader};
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
    let tunnel = tags
        .get("tunnel")
        .map(|s| s.trim_matches(|c| spaces.contains(c)).to_ascii_lowercase())
        .unwrap_or_default();
    if tunnel == "culvert" {
        return false;
    }
    (!tunnel.is_empty() && !matches!(tunnel.as_str(), "no" | "false" | "0"))
        || tags.get("covered").map(String::as_str) == Some("yes")
        || tags.get("location").map(String::as_str) == Some("underground")
}
fn build(r: Request) -> Result<Value, String> {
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
    let mut ways = HashMap::new();
    for w in r.ways {
        if ways.insert(w.id, w.tags).is_some() {
            return Err("duplicate Way".into());
        }
    }
    let mut edges = HashMap::new();
    for e in r.edges {
        if !e.length_m.is_finite()
            || e.length_m < 0.0
            || edges.insert((e.a.min(e.b), e.a.max(e.b)), e).is_some()
        {
            return Err("invalid underground edge".into());
        }
    }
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
        let e = edges
            .get(&(a.min(b), a.max(b)))
            .ok_or("missing path edge")?;
        let mut underground = false;
        for id in &e.way_ids {
            if selected.contains(id)
                && tagged(
                    ways.get(id).ok_or("missing underground Way")?,
                    &r.whitespace,
                )
            {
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
            walked += e.length_m;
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
    let r = serde_json::from_reader(BufReader::new(io::stdin())).map_err(|e| e.to_string())?;
    build(r)
}
#[cfg(test)]
mod tests {
    use super::*;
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
