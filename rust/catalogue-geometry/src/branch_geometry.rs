//! Original local bank calculation, including first-visit and neighbour order.
use serde::Deserialize;
use std::collections::{HashMap, HashSet};
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Node {
    pub id: i64,
    pub lon: f64,
    pub lat: f64,
}
pub fn node_map(nodes: Vec<Node>) -> Result<HashMap<i64, Node>, String> {
    let mut map = HashMap::new();
    for n in nodes {
        if !n.lon.is_finite() || !n.lat.is_finite() {
            return Err("nonfinite coordinates".into());
        }
        if map.insert(n.id, n).is_some() {
            return Err("duplicate node".into());
        }
    }
    Ok(map)
}
pub fn side(
    nodes: &HashMap<i64, Node>,
    path: &[i64],
    junction: i64,
    route: &[i64],
    main: &HashSet<i64>,
) -> Result<Option<&'static str>, String> {
    let Some(i) = route.iter().position(|n| *n == junction) else {
        return Ok(None);
    };
    let outer = i
        .checked_sub(1)
        .map(|k| route[k])
        .into_iter()
        .chain(route.get(i + 1).copied())
        .find(|n| !main.contains(n));
    let Some(o) = outer.and_then(|n| nodes.get(&n)) else {
        return Ok(None);
    };
    let index = path
        .iter()
        .position(|n| *n == junction)
        .ok_or("junction absent from main path")?;
    if path.len() < 2 {
        return Ok(None);
    }
    let (a, b) = if index == 0 {
        (path[0], path[1])
    } else if index == path.len() - 1 {
        (path[index - 1], path[index])
    } else {
        (path[index - 1], path[index + 1])
    };
    let a = nodes.get(&a).ok_or("missing tangent node")?;
    let b = nodes.get(&b).ok_or("missing tangent node")?;
    let j = nodes.get(&junction).ok_or("missing junction node")?;
    let scale = (j.lat * (std::f64::consts::PI / 180.0)).cos();
    let tx = (b.lon - a.lon) * scale;
    let ty = b.lat - a.lat;
    let bx = (o.lon - j.lon) * scale;
    let by = o.lat - j.lat;
    let cross = tx * by - ty * bx;
    Ok(if cross.abs() < 1e-15 {
        None
    } else if cross > 0.0 {
        Some("left")
    } else {
        Some("right")
    })
}
pub fn receiver_bank(
    nodes: &HashMap<i64, Node>,
    mouth: i64,
    upstream: i64,
    route: &[i64],
) -> Result<Option<&'static str>, String> {
    let Some(i) = route.iter().position(|n| *n == mouth) else {
        return Ok(None);
    };
    let Some(down) = route.get(i + 1).and_then(|n| nodes.get(n)) else {
        return Ok(None);
    };
    let Some(up) = nodes.get(&upstream) else {
        return Ok(None);
    };
    let m = nodes.get(&mouth).ok_or("missing mouth node")?;
    let scale = (m.lat * (std::f64::consts::PI / 180.0)).cos();
    let fx = (down.lon - m.lon) * scale;
    let fy = down.lat - m.lat;
    let tx = (up.lon - m.lon) * scale;
    let ty = up.lat - m.lat;
    let cross = fx * ty - fy * tx;
    Ok(if cross.abs() < 1e-15 {
        None
    } else if cross > 0.0 {
        Some("left")
    } else {
        Some("right")
    })
}
