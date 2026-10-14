//! Native serialization of the river's main-stem SVG layer.
use serde_json::Value;

fn vertical_flow(x: f64, y1: f64, y2: f64) -> String {
    let low = y1.min(y2);
    let high = y1.max(y2);
    diagonal_flow(
        x,
        low,
        x,
        high,
        10.,
        "flow-main-stem",
        "flow-indicator-vertical flow-down flow-indicator-main-stem",
    )
}
fn diagonal_flow(
    x1: f64,
    y1: f64,
    x2: f64,
    y2: f64,
    width: f64,
    id: &str,
    classes: &str,
) -> String {
    let length = (x2 - x1).hypot(y2 - y1);
    if length <= 0. {
        return String::new();
    }
    let angle = (y2 - y1).atan2(x2 - x1).to_degrees();
    let half = width / 2.;
    let tip = half * 35_f64.to_radians().tan();
    let clip = format!("{id}-clip");
    let mut bands = String::new();
    for index in -1..=(length / 20.).ceil() as i64 {
        let position = (index * 20 + 8) as f64;
        let points = [
            (position, -half),
            (position + tip, 0.),
            (position, half),
            (position + 4., half),
            (position + tip + 4., 0.),
            (position + 4., -half),
        ];
        let coords = points
            .iter()
            .map(|(x, y)| format!("{x:.2},{y:.2}"))
            .collect::<Vec<_>>()
            .join(" ");
        bands.push_str(&format!(
            "<polygon class=\"flow-chevron\" points=\"{coords}\"/>"
        ));
    }
    format!("<g class=\"flow-indicator-transform\" transform=\"translate({x1:.2} {y1:.2}) rotate({angle:.4})\"><g id=\"{id}\" class=\"flow-indicator {classes} flow-indicator-diagonal\"><clipPath id=\"{clip}\"><rect x=\"0\" y=\"{:.2}\" width=\"{length:.2}\" height=\"{width:.2}\"/></clipPath><g clip-path=\"url(#{clip})\">{bands}</g></g></g>",-half)
}
pub(crate) fn main_stem(
    model: &Value,
    x: i64,
    y: impl Fn(f64) -> f64,
) -> Result<Vec<String>, String> {
    let main = model["main_length_km"]
        .as_f64()
        .filter(|v| v.is_finite())
        .ok_or("invalid main-stem length")?;
    let sections = model["underground_main_sections"]
        .as_array()
        .ok_or("invalid underground main sections")?;
    let mut out = vec!["<g id=\"main-stem-layer\" class=\"svg-layer main-stem-layer\">".into()];
    for (index, section) in sections.iter().enumerate() {
        let pair = section
            .as_array()
            .filter(|s| s.len() == 2)
            .ok_or("invalid underground main interval")?;
        let low = pair[0]
            .as_f64()
            .filter(|v| v.is_finite())
            .ok_or("invalid underground lower distance")?;
        let high = pair[1]
            .as_f64()
            .filter(|v| v.is_finite())
            .ok_or("invalid underground upper distance")?;
        out.push(format!("<line id=\"underground-main-{index}\" class=\"underground-outline underground-main\" x1=\"{x}\" y1=\"{:.2}\" x2=\"{x}\" y2=\"{:.2}\"/>",y(high),y(low)));
    }
    let source_y = y(main);
    let mouth_y = y(0.);
    if !source_y.is_finite() || !mouth_y.is_finite() {
        return Err("non-finite main-stem projection".into());
    }
    out.push(format!("<line id=\"main-stem\" class=\"river main-stem\" x1=\"{x}\" y1=\"{source_y:.2}\" x2=\"{x}\" y2=\"{mouth_y:.2}\"/>"));
    let flow = vertical_flow(x as f64, source_y, mouth_y);
    if !flow.is_empty() {
        out.push(flow);
    }
    out.push("</g>".into());
    Ok(out)
}

fn horizontal(x1: f64, x2: f64, y: f64, direction: &str, id: &str, class: &str) -> String {
    let (low, high) = (x1.min(x2), x1.max(x2));
    let (start, end) = match direction {
        "right" => (low, high),
        "left" => (high, low),
        _ => return String::new(),
    };
    diagonal_flow(
        start,
        y,
        end,
        y,
        5.,
        id,
        &format!("flow-indicator-horizontal flow-{direction} {class}"),
    )
}
fn spine(b: &Value, connections: &[Value], y: &impl Fn(f64) -> f64) -> &'static str {
    let Some(nodes) = b["path_node_ids"].as_array().filter(|a| a.len() >= 2) else {
        return "";
    };
    let position = |id: &Value| {
        connections
            .iter()
            .rev()
            .find(|c| &c["node_id"] == id)
            .and_then(|c| c["km"].as_f64())
            .map(y)
    };
    match (position(&nodes[0]), position(nodes.last().unwrap())) {
        (Some(a), Some(z)) if z > a => "down",
        (Some(a), Some(z)) if z < a => "up",
        _ => "",
    }
}
fn escape(value: &str) -> String {
    value
        .replace('&', "&amp;")
        .replace('<', "&lt;")
        .replace('>', "&gt;")
        .replace('"', "&quot;")
        .replace('\'', "&#x27;")
}
pub(crate) fn flat_branch(
    b: &Value,
    layout: &Value,
    x: i64,
    sign: i64,
    y: &impl Fn(f64) -> f64,
    reference: f64,
    max_km: f64,
) -> Result<Vec<String>, String> {
    let number = |v: &Value| {
        v.as_f64()
            .filter(|n| n.is_finite())
            .ok_or("invalid branch distance")
    };
    let id = b["way_id"].as_str().ok_or("invalid branch id")?;
    let kind = b["kind"].as_str().ok_or("invalid branch kind")?;
    let fish = if b["waterway_type"] == "fish_pass" {
        " branch-fish-pass"
    } else {
        ""
    };
    let empty = Vec::new();
    let connections = b["connections"].as_array().unwrap_or(&empty);
    let sections = b["underground_sections"].as_array().unwrap_or(&empty);
    let junction = y(number(&b["junction_km"])?);
    let side = kind == "side_stream" && !b["rejoin_km"].is_null();
    let mut ys = Vec::new();
    let mut short = false;
    if side {
        let mut kms: Vec<f64> = connections
            .iter()
            .map(|c| number(&c["km"]))
            .collect::<Result<_, _>>()?;
        if kms.is_empty() {
            kms = vec![number(&b["junction_km"])?, number(&b["rejoin_km"])?];
        }
        let min = kms.iter().copied().fold(f64::INFINITY, f64::min);
        let max = kms.iter().copied().fold(f64::NEG_INFINITY, f64::max);
        short = reference * (max - min) / max_km < 48.;
        ys = kms.into_iter().map(y).collect();
        ys.sort_by(f64::total_cmp);
        ys.dedup();
    }
    let offset = number(
        &layout[if short {
            "short_side_stream_length"
        } else {
            "branch_length"
        }],
    )? as i64;
    let bx = x + sign * offset;
    let mut out = Vec::new();
    let underground = b["underground"].as_bool() == Some(true);
    if side {
        let first = ys[0];
        let last = *ys.last().unwrap();
        let mut parts = vec![format!(
            "M {x} {first:.2} L {bx} {first:.2} L {bx} {last:.2} L {x} {last:.2}"
        )];
        if ys.len() > 2 {
            parts.extend(
                ys[1..ys.len() - 1]
                    .iter()
                    .map(|v| format!("M {x} {v:.2} L {bx} {v:.2}")),
            );
        }
        let path = parts.join(" ");
        if underground {
            out.push(format!("<path id=\"underground-branch-way-{id}\" class=\"underground-outline underground-branch\" d=\"{path}\"/>"));
        } else {
            for (i, pair) in sections.iter().enumerate() {
                let pair = pair
                    .as_array()
                    .filter(|a| a.len() == 2)
                    .ok_or("invalid branch underground interval")?;
                let start = y(number(&pair[0])?);
                let end = y(number(&pair[1])?);
                out.push(format!("<path id=\"underground-branch-way-{id}-{i}\" class=\"underground-outline underground-branch\" d=\"M {:.2} {start:.2} L {:.2} {end:.2}\"/>",bx as f64,bx as f64));
            }
        }
        let short_class = if short && ys.len() == 2 {
            "branch-side-stream-short"
        } else {
            "branch-side-stream-long"
        };
        out.push(format!("<path id=\"branch-path-way-{id}\" class=\"branch branch-side-stream {short_class} branch-side-network{fish}\" d=\"{path}\"/>"));
        for (i, c) in connections.iter().enumerate() {
            let cy = connections
                .iter()
                .rev()
                .find(|v| v["node_id"] == c["node_id"])
                .unwrap();
            let role = c
                .get("role")
                .map_or("unknown", |v| v.as_str().unwrap_or("None"));
            let direction = match (role, sign) {
                ("outlet", -1) | ("inlet", 1) => "left",
                ("outlet", 1) | ("inlet", -1) => "right",
                _ => "",
            };
            let flow=horizontal(x as f64,bx as f64,y(number(&cy["km"])?),direction,&format!("flow-side-stream-way-{id}-port-{i}"),&format!("flow-indicator-branch flow-indicator-side-stream flow-indicator-side-stream-{}",escape(role)));
            if !flow.is_empty() {
                out.push(flow);
            }
        }
        let direction = spine(b, connections, y);
        if !direction.is_empty() {
            let (a, z) = if direction == "down" {
                (first, last)
            } else {
                (last, first)
            };
            let flow=diagonal_flow(bx as f64,a,bx as f64,z,5.,&format!("flow-side-stream-way-{id}-spine"),&format!("flow-indicator-vertical flow-{direction} flow-indicator-branch flow-indicator-side-stream flow-indicator-side-stream-spine"));
            if !flow.is_empty() {
                out.push(flow);
            }
        }
    } else {
        let end = if kind == "waterway_contact" {
            2 * x - bx
        } else {
            x
        };
        let path = format!("M {bx} {junction:.2} L {end} {junction:.2}");
        if underground {
            out.push(format!("<path id=\"underground-branch-way-{id}\" class=\"underground-outline underground-branch\" d=\"{path}\"/>"));
        }
        out.push(format!(
            "<path id=\"branch-path-way-{id}\" class=\"branch branch-{}{fish}\" d=\"{path}\"/>",
            escape(kind)
        ));
        let direction = match (kind, sign) {
            ("tributary" | "waterway_contact", -1) | ("distributary", 1) => "right",
            ("tributary" | "waterway_contact", 1) | ("distributary", -1) => "left",
            _ => "",
        };
        let flow = horizontal(
            bx as f64,
            end as f64,
            junction,
            direction,
            &format!("flow-branch-way-{id}"),
            &format!("flow-indicator-branch flow-indicator-{}", escape(kind)),
        );
        if !flow.is_empty() {
            out.push(flow);
        }
    }
    Ok(out)
}

struct MetroPort {
    role: String,
    y: f64,
    outer_y: f64,
}
fn metro_tunnel(x: f64, bx: f64, span: (f64, f64), ports: &[MetroPort], a: f64, z: f64) -> String {
    let (first, last) = span;
    let (low, high) = (a.min(z), a.max(z));
    let mut segments = vec![(bx, first, bx, last)];
    segments.extend(ports.iter().map(|p| (x, p.y, bx, p.outer_y)));
    if ports.len() == 2 {
        let (p, q) = if ports[0].outer_y <= ports[1].outer_y {
            (&ports[0], &ports[1])
        } else {
            (&ports[1], &ports[0])
        };
        if (p.outer_y - first).abs() < 1e-9 && (q.outer_y - last).abs() < 1e-9 {
            segments = vec![
                (x, p.y, bx, p.outer_y),
                (bx, first, bx, last),
                (bx, q.outer_y, x, q.y),
            ];
        }
    }
    let mut pieces = Vec::new();
    let mut previous: Option<(f64, f64)> = None;
    for (x1, y1, x2, y2) in segments {
        if y1 == y2 {
            continue;
        }
        let (a, z) = ((low - y1) / (y2 - y1), (high - y1) / (y2 - y1));
        let (t1, t2) = (a.min(z).max(0.), a.max(z).min(1.));
        if t1 >= t2 {
            continue;
        }
        let start = (x1 + (x2 - x1) * t1, y1 + (y2 - y1) * t1);
        let end = (x1 + (x2 - x1) * t2, y1 + (y2 - y1) * t2);
        if !previous.is_some_and(|p| (p.0 - start.0).abs() < 1e-9 && (p.1 - start.1).abs() < 1e-9) {
            pieces.push(format!("M {:.2} {:.2}", start.0, start.1));
        }
        pieces.push(format!("L {:.2} {:.2}", end.0, end.1));
        previous = Some(end);
    }
    pieces.join(" ")
}
pub(crate) fn metro_branch(
    b: &Value,
    layout: &Value,
    x: f64,
    sign: f64,
    label: (f64, f64),
    y: &impl Fn(f64) -> f64,
) -> Result<Vec<String>, String> {
    let number = |v: &Value| {
        v.as_f64()
            .filter(|v| v.is_finite())
            .ok_or("invalid metro branch distance")
    };
    let id = b["way_id"].as_str().ok_or("invalid metro branch id")?;
    let kind = b["kind"].as_str().ok_or("invalid metro branch kind")?;
    let side = kind == "side_stream" && !b["rejoin_km"].is_null();
    let empty = Vec::new();
    let connections = b["connections"].as_array().unwrap_or(&empty);
    let yy = y(number(&b["junction_km"])?);
    let bx = if side {
        x + sign * number(&layout["branch_length"])?
    } else {
        label.0
    };
    let (mut first, mut last) = (0., 0.);
    let mut ports = Vec::new();
    let path = if side {
        let fallback = vec![
            serde_json::json!({"km":b["junction_km"],"role":"outlet"}),
            serde_json::json!({"km":b["rejoin_km"],"role":"inlet"}),
        ];
        let input = if connections.is_empty() {
            &fallback
        } else {
            connections
        };
        let ys: Vec<f64> = input
            .iter()
            .map(|p| number(&p["km"]).map(y))
            .collect::<Result<_, _>>()?;
        let low = ys.iter().copied().fold(f64::INFINITY, f64::min);
        let high = ys.iter().copied().fold(f64::NEG_INFINITY, f64::max);
        let delta = ((bx - x).abs() * 30_f64.to_radians().tan()).min((high - low) / 2.);
        first = low + delta;
        last = high - delta;
        let mut pieces = vec![format!("M {bx:.2} {first:.2} L {bx:.2} {last:.2}")];
        for (p, py) in input.iter().zip(ys) {
            let role = p["role"].as_str().unwrap_or("").to_string();
            let outer_y = (py + if role == "outlet" { delta } else { -delta })
                .min(last)
                .max(first);
            pieces.push(format!("M {x:.2} {py:.2} L {bx:.2} {outer_y:.2}"));
            ports.push(MetroPort {
                role,
                y: py,
                outer_y,
            });
        }
        if ports.len() == 2
            && b["side_paths"].as_array().is_none_or(|a| a.is_empty())
            && b["side_tributaries"]
                .as_array()
                .is_none_or(|a| a.is_empty())
        {
            let (p, q) = if ports[0].outer_y <= ports[1].outer_y {
                (&ports[0], &ports[1])
            } else {
                (&ports[1], &ports[0])
            };
            if (p.outer_y - first).abs() < 1e-9 && (q.outer_y - last).abs() < 1e-9 {
                pieces = vec![format!(
                    "M {x:.2} {:.2} L {bx:.2} {:.2} L {bx:.2} {:.2} L {x:.2} {:.2}",
                    p.y, p.outer_y, q.outer_y, q.y
                )];
            }
        }
        pieces.join(" ")
    } else if kind == "waterway_contact" {
        format!(
            "M {bx:.2} {:.2} L {:.2} {:.2}",
            label.1,
            2. * x - bx,
            2. * yy - label.1
        )
    } else {
        format!("M {x:.2} {yy:.2} L {bx:.2} {:.2}", label.1)
    };
    let mut out = Vec::new();
    if b["underground"].as_bool() == Some(true) {
        out.push(format!("<path id=\"underground-branch-way-{id}\" class=\"underground-outline underground-branch\" d=\"{path}\"/>"));
    } else if side {
        for (i, pair) in b["underground_sections"]
            .as_array()
            .unwrap_or(&empty)
            .iter()
            .enumerate()
        {
            let pair = pair
                .as_array()
                .filter(|a| a.len() == 2)
                .ok_or("invalid metro tunnel interval")?;
            let path = metro_tunnel(
                x,
                bx,
                (first, last),
                &ports,
                y(number(&pair[0])?),
                y(number(&pair[1])?),
            );
            out.push(format!("<path id=\"underground-branch-way-{id}-{i}\" class=\"underground-outline underground-branch\" d=\"{path}\"/>"));
        }
    }
    let network = if side { "branch-side-network" } else { "" };
    let fish = if b["waterway_type"] == "fish_pass" {
        "branch-fish-pass"
    } else {
        ""
    };
    out.push(format!("<path id=\"branch-path-way-{id}\" class=\"branch branch-{} {network} {fish}\" d=\"{path}\"/>",escape(kind)));
    if side {
        for (i, p) in ports.iter().enumerate() {
            if !["inlet", "outlet"].contains(&p.role.as_str()) {
                continue;
            }
            let (a, c, d, e) = if p.role == "outlet" {
                (x, p.y, bx, p.outer_y)
            } else {
                (bx, p.outer_y, x, p.y)
            };
            out.push(diagonal_flow(
                a,
                c,
                d,
                e,
                5.,
                &format!("flow-side-stream-way-{id}-port-{i}"),
                "flow-indicator-branch flow-indicator-side-stream",
            ));
        }
        let direction = spine(b, connections, y);
        let flow = if direction.is_empty() {
            String::new()
        } else {
            let (a, z) = if direction == "down" {
                (first, last)
            } else {
                (last, first)
            };
            diagonal_flow(
                bx,
                a,
                bx,
                z,
                5.,
                &format!("flow-side-stream-way-{id}-spine"),
                &format!("flow-indicator-vertical flow-{direction} flow-indicator-branch"),
            )
        };
        out.push(flow);
    } else {
        let outgoing =
            kind == "distributary" || (kind == "transfer" && b["transfer_role"] == "source");
        let (a, c, d, e) = if outgoing {
            (x, yy, bx, label.1)
        } else {
            (bx, label.1, x, yy)
        };
        out.push(diagonal_flow(
            a,
            c,
            d,
            e,
            5.,
            &format!("flow-branch-way-{id}"),
            "flow-indicator-branch",
        ));
        if kind == "waterway_contact" {
            out.push(diagonal_flow(
                x,
                yy,
                2. * x - bx,
                2. * yy - label.1,
                5.,
                &format!("flow-through-way-{id}"),
                "flow-indicator-branch",
            ));
        }
    }
    Ok(out)
}
