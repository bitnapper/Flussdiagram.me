//! Original local bank calculation, including first-visit and neighbour order.
use crate::node_store::Nodes;
pub(crate) use crate::Node;
use std::collections::{HashMap, HashSet};
pub(crate) enum Coordinates<'a> {
    Inline(Nodes),
    Retained(&'a Nodes),
}
impl std::ops::Deref for Coordinates<'_> {
    type Target = Nodes;
    fn deref(&self) -> &Nodes {
        match self {
            Self::Inline(nodes) => nodes,
            Self::Retained(nodes) => nodes,
        }
    }
}

pub(crate) fn coordinates(
    input: Vec<Node>,
    data: Option<&crate::pbf::Imported>,
) -> Result<Coordinates<'_>, String> {
    let Some(data) = data else {
        return node_map(input).map(Coordinates::Inline);
    };
    let order = data
        .order
        .as_ref()
        .ok_or("missing native dataset order")?;
    if order.all_nodes_unordered {
        return Ok(Coordinates::Retained(&data.nodes));
    }
    let ids = &order.nodes;
    // Keep explicit subsets isolated from any additional dataset nodes.
    if ids.len() < data.nodes.len() {
        let subset = ids
            .iter()
            .map(|id| {
                let n = data.nodes.get(id).ok_or("missing branch node")?;
                Ok(Node {
                    id: *id,
                    lon: n.lon,
                    lat: n.lat,
                })
            })
            .collect::<Result<Vec<_>, String>>()?;
        return node_map(subset).map(Coordinates::Inline);
    }
    let mut seen = HashSet::with_capacity(ids.len());
    for id in ids {
        let n = data.nodes.get(id).ok_or("missing branch node")?;
        if !n.lon.is_finite() || !n.lat.is_finite() {
            return Err("nonfinite coordinates".into());
        }
        if !seen.insert(*id) {
            return Err("duplicate node".into());
        }
    }
    Ok(Coordinates::Retained(&data.nodes))
}

pub fn node_map(nodes: Vec<Node>) -> Result<Nodes, String> {
    let mut map = HashMap::new();
    for n in nodes {
        if !n.lon.is_finite() || !n.lat.is_finite() {
            return Err("nonfinite coordinates".into());
        }
        if map.insert(n.id, n).is_some() {
            return Err("duplicate node".into());
        }
    }
    Ok(Nodes::Heap(map))
}
pub fn side(
    nodes: &Nodes,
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
    nodes: &Nodes,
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
