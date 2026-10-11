//! One versioned catalogue-geometry request per process; diagnostics on stderr.
use serde::{Deserialize, Serialize};
use std::collections::{BTreeSet, HashMap, HashSet};
use std::io::{self, BufReader, BufWriter, Write};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Node {
    id: i64,
    lon: f64,
    lat: f64,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Way {
    id: i64,
    nodes: Vec<i64>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Group {
    id: String,
    way_ids: Vec<i64>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    schema_version: u32,
    nodes: Vec<Node>,
    ways: Vec<Way>,
    groups: Vec<Group>,
}
#[derive(Serialize, Debug, PartialEq)]
struct Geometry {
    id: String,
    segments: Vec<Vec<[f64; 2]>>,
    missing_way_ids: Vec<i64>,
    missing_node_ids: Vec<i64>,
    bbox: Option<[f64; 4]>,
}
#[derive(Serialize)]
struct Response {
    schema_version: u32,
    groups: Vec<Geometry>,
}

fn build(request: Request) -> Result<Response, String> {
    if request.schema_version != 1 {
        return Err("unsupported schema_version".into());
    }
    let mut nodes = HashMap::new();
    for n in request.nodes {
        if !n.lon.is_finite() || !n.lat.is_finite() {
            return Err("non-finite coordinate".into());
        }
        if nodes.insert(n.id, [n.lon, n.lat]).is_some() {
            return Err("duplicate node ID".into());
        }
    }
    let mut ways = HashMap::new();
    for w in request.ways {
        if ways.insert(w.id, w.nodes).is_some() {
            return Err("duplicate way ID".into());
        }
    }
    let mut seen = HashSet::new();
    let mut groups = Vec::new();
    for group in request.groups {
        if !seen.insert(group.id.clone()) {
            return Err("duplicate group ID".into());
        }
        if group.way_ids.windows(2).any(|pair| pair[0] >= pair[1]) {
            return Err("way IDs must be sorted and unique".into());
        }
        let mut segments = Vec::new();
        let mut missing_way_ids = Vec::new();
        let mut missing_node_ids = BTreeSet::new();
        for way_id in group.way_ids {
            let Some(node_ids) = ways.get(&way_id) else {
                missing_way_ids.push(way_id);
                continue;
            };
            let mut current = Vec::new();
            for node_id in node_ids {
                if let Some(point) = nodes.get(node_id) {
                    current.push(*point);
                } else {
                    missing_node_ids.insert(*node_id);
                    if current.len() >= 2 {
                        segments.push(std::mem::take(&mut current));
                    }
                    current.clear();
                }
            }
            if current.len() >= 2 {
                segments.push(current);
            }
        }
        let mut bbox: Option<[f64; 4]> = None;
        for p in segments.iter().flatten() {
            match &mut bbox {
                None => bbox = Some([p[0], p[1], p[0], p[1]]),
                Some(b) => {
                    // Strict comparisons preserve the first occurrence on ties,
                    // including signed zero, as Python min/max do.
                    if p[0] < b[0] {
                        b[0] = p[0];
                    }
                    if p[1] < b[1] {
                        b[1] = p[1];
                    }
                    if p[0] > b[2] {
                        b[2] = p[0];
                    }
                    if p[1] > b[3] {
                        b[3] = p[1];
                    }
                }
            }
        }
        groups.push(Geometry {
            id: group.id,
            segments,
            missing_way_ids,
            missing_node_ids: missing_node_ids.into_iter().collect(),
            bbox,
        });
    }
    Ok(Response {
        schema_version: 1,
        groups,
    })
}

fn main() {
    let result = (|| -> Result<(), String> {
        let request = serde_json::from_reader(BufReader::new(io::stdin().lock()))
            .map_err(|e| format!("invalid request: {e}"))?;
        let response = build(request)?;
        let mut output = BufWriter::new(io::stdout().lock());
        serde_json::to_writer(&mut output, &response).map_err(|e| e.to_string())?;
        output.write_all(b"\n").map_err(|e| e.to_string())?;
        output.flush().map_err(|e| e.to_string())
    })();
    if let Err(error) = result {
        eprintln!("catalogue geometry: {error}");
        std::process::exit(1);
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn gaps_order_and_large_ids_are_preserved() {
        let request: Request = serde_json::from_str(
            r#"{"schema_version":1,"nodes":[
            {"id":9007199254740993,"lon":-0.0,"lat":2.0},
            {"id":2,"lon":1.0,"lat":3.0}],"ways":[
            {"id":10,"nodes":[9007199254740993,2,999,2,9007199254740993]},
            {"id":11,"nodes":[2,2]}],"groups":[{"id":"R1","way_ids":[10,11,12]}]}"#,
        )
        .unwrap();
        let output = build(request).unwrap();
        let g = &output.groups[0];
        assert_eq!(g.segments.len(), 3);
        assert_eq!(g.segments[0], vec![[-0.0, 2.0], [1.0, 3.0]]);
        assert_eq!(g.segments[1], vec![[1.0, 3.0], [-0.0, 2.0]]);
        assert_eq!(g.missing_way_ids, vec![12]);
        assert_eq!(g.missing_node_ids, vec![999]);
        assert_eq!(g.bbox.unwrap(), [-0.0, 2.0, 1.0, 3.0]);
        assert!(g.bbox.unwrap()[0].is_sign_negative());
    }
    #[test]
    fn rejects_wrong_version_duplicates_and_unsorted_ways() {
        for text in [
            r#"{"schema_version":2,"nodes":[],"ways":[],"groups":[]}"#,
            r#"{"schema_version":1,"nodes":[{"id":1,"lon":0,"lat":0},{"id":1,"lon":0,"lat":0}],"ways":[],"groups":[]}"#,
            r#"{"schema_version":1,"nodes":[],"ways":[],"groups":[{"id":"R1","way_ids":[2,1]}]}"#,
        ] {
            assert!(build(serde_json::from_str(text).unwrap()).is_err());
        }
    }
}
