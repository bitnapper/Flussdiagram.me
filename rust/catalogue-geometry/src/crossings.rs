//! Grade-separated crossings; exact native WGS84 metrics for raw requests.
use serde::Deserialize;
use serde_json::{json, Value};
use std::collections::{HashMap, HashSet};
use std::io::{self, BufReader};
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
    tags: HashMap<String, String>,
    tunnel_normalized: String,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Segment {
    nodes: [i64; 2],
    length_m: f64,
    start_distance_m: f64,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    schema_version: u32,
    nodes: Vec<Node>,
    ways: Vec<Way>,
    segments: Vec<Segment>,
    main_way_ids: Vec<i64>,
}
pub(crate) fn intersection(
    a: (f64, f64),
    b: (f64, f64),
    c: (f64, f64),
    d: (f64, f64),
) -> Option<f64> {
    let scale = ((a.1 + b.1 + c.1 + d.1) / 4.).to_radians().cos();
    let (ax, ay, bx, by, cx, cy, dx, dy) = (
        a.0 * scale,
        a.1,
        b.0 * scale,
        b.1,
        c.0 * scale,
        c.1,
        d.0 * scale,
        d.1,
    );
    let (rx, ry, sx, sy) = (bx - ax, by - ay, dx - cx, dy - cy);
    let denominator = rx * sy - ry * sx;
    if denominator.abs() < 1e-15 {
        return None;
    }
    let t = ((cx - ax) * sy - (cy - ay) * sx) / denominator;
    let u = ((cx - ax) * ry - (cy - ay) * rx) / denominator;
    if 1e-7 < t && t < 1. - 1e-7 && 1e-7 < u && u < 1. - 1e-7 {
        Some(t)
    } else {
        None
    }
}
fn rounded(km: f64) -> Result<f64, String> {
    // Decimal formatting rounds the exact binary input to five places, unlike
    // multiplication by 100000 followed by binary rounding (double rounding).
    format!("{km:.5}")
        .parse()
        .map_err(|e| format!("invalid rounded kilometre: {e}"))
}
fn build(request: Request) -> Result<Value, String> {
    if request.schema_version != 14 {
        return Err("unsupported crossings schema_version".into());
    }
    let mut nodes = HashMap::new();
    for n in request.nodes {
        if !n.lon.is_finite() || !n.lat.is_finite() || nodes.insert(n.id, n).is_some() {
            return Err("invalid or duplicate crossing node".into());
        }
    }
    let main: HashSet<_> = request.main_way_ids.iter().copied().collect();
    if main.len() != request.main_way_ids.len() {
        return Err("duplicate main way".into());
    }
    for s in &request.segments {
        if s.nodes.iter().any(|id| !nodes.contains_key(id))
            || !s.length_m.is_finite()
            || s.length_m < 0.
            || !s.start_distance_m.is_finite()
        {
            return Err("invalid crossing segment".into());
        }
    }
    let mut ids = HashSet::new();
    let mut events = Vec::new();
    for w in request.ways {
        if !ids.insert(w.id) {
            return Err("duplicate crossing way".into());
        }
        let bridge = w.tags.get("bridge").map_or("", String::as_str);
        if main.contains(&w.id)
            || bridge.is_empty()
            || bridge == "no"
            || w.tunnel_normalized == "culvert"
        {
            continue;
        }
        let kind = if w.tags.get("waterway").is_some_and(|v| !v.is_empty()) || bridge == "aqueduct"
        {
            "aqueduct"
        } else {
            "bridge"
        };
        if kind == "bridge" && !w.tags.contains_key("highway") && !w.tags.contains_key("railway") {
            continue;
        }
        let mut best: Option<f64> = None;
        for s in &request.segments {
            let [a, b] = s.nodes;
            for pair in w.nodes.windows(2) {
                if pair.contains(&a) || pair.contains(&b) {
                    continue;
                }
                let (Some(c), Some(d)) = (nodes.get(&pair[0]), nodes.get(&pair[1])) else {
                    continue;
                };
                if let Some(t) = intersection(
                    (nodes[&a].lon, nodes[&a].lat),
                    (nodes[&b].lon, nodes[&b].lat),
                    (c.lon, c.lat),
                    (d.lon, d.lat),
                ) {
                    let km = (s.start_distance_m + t * s.length_m) / 1000.;
                    if !km.is_finite() {
                        return Err("non-finite crossing kilometre".into());
                    }
                    let km = rounded(km)?;
                    if best.is_none_or(|old| km < old) {
                        best = Some(km);
                    }
                }
            }
        }
        if let Some(km) = best {
            events.push(json!({"osm_id":w.id,"km":km,"kind":kind,"label":w.tags.get("name").map_or("",String::as_str)}));
        }
    }
    Ok(json!({"schema_version":1,"events":events}))
}
pub fn run() -> Result<Value, String> {
    let mut value: Value =
        serde_json::from_reader(BufReader::new(io::stdin().lock())).map_err(|e| e.to_string())?;
    crate::proj_geod::prepare_segments(&mut value, 37, 14)?;
    build(serde_json::from_value(value).map_err(|e| e.to_string())?)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn decimal_rounding_avoids_double_rounding() {
        assert_eq!(rounded(0.000005).unwrap(), 0.00001);
        assert_eq!(rounded(0.000015).unwrap(), 0.00002);
        assert_eq!(rounded(1.234565).unwrap(), 1.23456);
    }
}
