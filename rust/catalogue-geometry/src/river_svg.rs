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
    diagonal_flow_phase(x1, y1, x2, y2, width, id, classes, 0.)
}
#[allow(clippy::too_many_arguments)]
fn diagonal_flow_phase(
    x1: f64, y1: f64, x2: f64, y2: f64, width: f64,
    id: &str, classes: &str, phase: f64,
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
        let position = (index * 20 + 8) as f64 - phase;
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
pub(crate) fn flow_line(x1: f64, y1: f64, x2: f64, y2: f64, width: f64, id: &str) -> String {
    diagonal_flow(x1, y1, x2, y2, width, id, "flow-indicator-radial")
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
fn branch_direction(kind: &str, sign: f64) -> &'static str {
    match (kind, sign < 0.) {
        ("tributary" | "waterway_contact", true) | ("distributary", false) => "right",
        ("tributary" | "waterway_contact", false) | ("distributary", true) => "left",
        _ => "",
    }
}
fn fish_symbol(id: &str, x: f64, y: f64, direction: &str, css: &str) -> String {
    let angle = match direction {
        "down" => 90,
        "left" => 180,
        "up" => -90,
        _ => 0,
    };
    let class = format!("fish-pass-symbol {css}");
    format!("<g id=\"{id}\" class=\"{}\" transform=\"translate({x:.2} {y:.2}) rotate({angle})\"><title>Fischpass</title><path class=\"fish-pass-symbol-tail\" d=\"M -7 0 L -13 -6 L -13 6 Z\"/><ellipse class=\"fish-pass-symbol-body\" cx=\"1\" cy=\"0\" rx=\"9\" ry=\"5\"/><circle class=\"fish-pass-symbol-eye\" cx=\"5\" cy=\"-1.5\" r=\"1\"/></g>",class.trim())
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
    if b["waterway_type"] == "fish_pass" {
        let direction = if side {
            spine(b, connections, y)
        } else {
            branch_direction(kind, sign as f64)
        };
        out.push(fish_symbol(
            &format!("fish-pass-symbol-way-{id}"),
            if side {
                bx as f64
            } else {
                (bx + x) as f64 / 2.
            },
            if side {
                (ys[0] + ys[ys.len() - 1]) / 2.
            } else {
                junction
            },
            direction,
            "",
        ));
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
    label: (f64, f64, f64),
    draw_bus_flow: bool,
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
        // Keep the spine continuous through the connections of parallel routes.
        let (mut start_shift, mut end_shift) = (delta, delta);
        for route in side_routes(b, true, y)? {
            for attachment in [route.start, route.end] {
                if (low..=high).contains(&attachment) {
                    start_shift = start_shift.min(attachment - low);
                    end_shift = end_shift.min(high - attachment);
                }
            }
        }
        first = low + start_shift;
        last = high - end_shift;
        let mut pieces = vec![format!("M {bx:.2} {first:.2} L {bx:.2} {last:.2}")];
        for (p, py) in input.iter().zip(ys) {
            let role = p["role"].as_str().unwrap_or("").to_string();
            let shift = if role == "outlet" {
                start_shift
            } else {
                -end_shift
            };
            let outer_y = (py + shift).min(last).max(first);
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
        let bend = if label.2 != 0. {
            format!(" L {:.2} {yy:.2}", x + label.2)
        } else { String::new() };
        format!("M {x:.2} {yy:.2}{bend} L {bx:.2} {:.2}", label.1)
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
            (x + label.2, yy, bx, label.1)
        } else {
            (bx, label.1, x + label.2, yy)
        };
        let diagonal_length = (bx - x - label.2).hypot(label.1 - yy);
        let phase = if label.2 != 0. || !draw_bus_flow {
            (if outgoing { label.2.abs() } else { -diagonal_length - label.2.abs() }).rem_euclid(20.)
        } else { 0. };
        out.push(diagonal_flow_phase(
            a, c, d, e, 5., &format!("flow-branch-way-{id}"), "flow-indicator-branch", phase,
        ));
        if draw_bus_flow && label.2 != 0. {
            let (start, end) = if outgoing { (x, x + label.2) } else { (x + label.2, x) };
            out.push(diagonal_flow_phase(
                start, yy, end, yy, 5., &format!("flow-branch-bus-way-{id}"),
                "flow-indicator-branch", if outgoing { 0. } else { (-label.2.abs()).rem_euclid(20.) },
            ));
        }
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
    if b["waterway_type"] == "fish_pass" {
        out.push(fish_symbol(
            &format!("fish-pass-symbol-way-{id}"),
            bx,
            if side { (first + last) / 2. } else { label.1 },
            if side {
                "down"
            } else {
                branch_direction(kind, sign)
            },
            "",
        ));
    }
    Ok(out)
}

pub(crate) fn terminals(
    m: &Value,
    layout: &Value,
    x: i64,
    source: f64,
    mouth: f64,
    diagonal: bool,
    source_angle: f64,
) -> Result<Value, String> {
    use crate::river_render_plan::{arr, co_inflow, num, present, text};
    use serde_json::json;
    let half = num(layout, "mouth_receiver_half_width")? as i64;
    let xf = x as f64;
    let hf = half as f64;
    let slope = 30_f64.to_radians().tan();
    let mut out = serde_json::Map::new();
    for key in [
        "mouth-receiver-line",
        "mouth-receiver-shape",
        "flow-mouth-receiver",
        "mouth-co-inflow-path",
        "flow-mouth-co-inflow",
        "source-waterbody-shape",
        "source-donor-line",
        "flow-source-donor",
    ] {
        out.insert(key.into(), json!(""));
    }
    let path = |id: &str, class: &str, a: f64, b: f64, c: f64, d: f64| {
        format!("<path id=\"{id}\" class=\"{class}\" d=\"M {a:.2} {b:.2} L {c:.2} {d:.2}\"/>")
    };
    let line = |id: &str, class: &str, yy: f64| {
        format!("<line id=\"{id}\" class=\"{class}\" x1=\"{}\" y1=\"{yy:.2}\" x2=\"{}\" y2=\"{yy:.2}\"/>",x-half,x+half)
    };
    let arc = |id: &str, class: &str, waterbody: &Value, yy: f64, source: bool| {
        if unnamed_water_area(text(waterbody, "kind"), text(waterbody, "name")) {
            return water_area_event(xf, yy + if source { 0. } else { 17. }, Some(id));
        }
        let rim = yy + if source { -16. } else { 16. };
        let sweep = if source { 0 } else { 1 };
        format!("<path id=\"{id}\" class=\"{class}\" d=\"M {} {rim:.2} A {half} 16 0 0 {sweep} {} {rim:.2}\"/>",x-half,x+half)
    };
    let horizontal8 = |yy: f64, direction: &str, id: &str, class: &str| {
        if !["left", "right"].contains(&direction) {
            return String::new();
        }
        let (a, z) = if direction == "right" {
            (xf - hf, xf + hf)
        } else {
            (xf + hf, xf - hf)
        };
        diagonal_flow(
            a,
            yy,
            z,
            yy,
            8.,
            id,
            &format!("flow-indicator-horizontal flow-{direction} {class}"),
        )
    };
    let rec = &m["mouth_receiver"];
    let area = |v: &Value| {
        ["lake", "pond", "reservoir", "basin", "sea", "water"].contains(&text(v, "kind"))
    };
    let suppressed = area(rec)
        && arr(m, "passages").iter().any(|p| {
            p["object_type"] == rec["object_type"]
                && p["osm_id"] == rec["osm_id"]
                && p["downstream_node_id"] == m["mouth_node_id"]
                && p["downstream_km"].as_f64() == Some(0.)
        });
    if present(rec) && !suppressed {
        if text(rec, "connection_kind") == "continuation" {
            out.insert(
                "mouth-receiver-line".into(),
                json!(path(
                    "mouth-receiver-line",
                    "mouth-receiver-line",
                    xf,
                    mouth,
                    xf,
                    mouth + 36.
                )),
            );
            out.insert(
                "flow-mouth-receiver".into(),
                json!(diagonal_flow(
                    xf,
                    mouth,
                    xf,
                    mouth + 36.,
                    8.,
                    "flow-mouth-receiver",
                    "flow-indicator-mouth-receiver"
                )),
            );
        } else if area(rec) {
            out.insert(
                "mouth-receiver-shape".into(),
                json!(arc(
                    "mouth-receiver-shape",
                    "mouth-receiver-shape receiver-area",
                    rec,
                    mouth,
                    false
                )),
            );
        } else {
            let branches = arr(m, "branches");
            let co = co_inflow(m, &branches).map(|i| branches[i]);
            let direction = match text(rec, "bank") {
                "left" => "right",
                "right" => "left",
                _ => "",
            };
            let sign = if direction == "left" { -1. } else { 1. };
            if diagonal || co.is_some() {
                let (a, b) = if co.is_some() {
                    (xf, mouth)
                } else {
                    (xf - sign * hf, mouth - hf * slope)
                };
                let (c, d) = (
                    xf + sign * hf,
                    mouth + if diagonal { hf * slope } else { 32. },
                );
                out.insert(
                    "mouth-receiver-line".into(),
                    json!(path(
                        "mouth-receiver-line",
                        "mouth-receiver-line",
                        a,
                        b,
                        c,
                        d
                    )),
                );
                if !direction.is_empty() || co.is_some() {
                    out.insert(
                        "flow-mouth-receiver".into(),
                        json!(diagonal_flow(
                            a,
                            b,
                            c,
                            d,
                            8.,
                            "flow-mouth-receiver",
                            "flow-indicator-mouth-receiver"
                        )),
                    );
                }
            } else {
                out.insert(
                    "mouth-receiver-line".into(),
                    json!(line("mouth-receiver-line", "mouth-receiver-line", mouth)),
                );
                out.insert(
                    "flow-mouth-receiver".into(),
                    json!(horizontal8(
                        mouth,
                        direction,
                        "flow-mouth-receiver",
                        "flow-indicator-mouth-receiver"
                    )),
                );
            }
            if let Some(b) = co {
                let id = text(b, "way_id");
                let (a, z) = (
                    xf - sign * hf,
                    mouth - if diagonal { hf * slope } else { 36. },
                );
                out.insert(
                    "mouth-co-inflow-path".into(),
                    json!(path(
                        &format!("mouth-co-inflow-path-way-{id}"),
                        "branch source-branch",
                        a,
                        z,
                        xf,
                        mouth
                    )),
                );
                out.insert(
                    "flow-mouth-co-inflow".into(),
                    json!(diagonal_flow(
                        a,
                        z,
                        xf,
                        mouth,
                        5.,
                        &format!("flow-mouth-co-inflow-way-{id}"),
                        "flow-indicator-branch"
                    )),
                );
            }
        }
    }
    if present(&m["source_waterbody"]) {
        out.insert(
            "source-waterbody-shape".into(),
            json!(arc(
                "source-waterbody-shape",
                "source-waterbody-shape receiver-area",
                &m["source_waterbody"],
                source,
                true
            )),
        );
    }
    let donor = &m["source_donor"];
    if present(donor) {
        let donor_slope = source_angle.to_radians().tan();
        let continuation = text(donor, "connection_kind") == "continuation";
        out.insert(
            "source-donor-line".into(),
            json!(if continuation {
                path(
                    "source-donor-line",
                    "mouth-receiver-line source-donor-line",
                    xf,
                    source - 36.,
                    xf,
                    source,
                )
            } else if diagonal {
                let sign = if text(donor, "flow_direction") == "left" { -1. } else { 1. };
                path("source-donor-line", "mouth-receiver-line source-donor-line",
                    xf - sign * hf, source - hf * donor_slope, xf + sign * hf, source + hf * donor_slope)
            } else {
                line(
                    "source-donor-line",
                    "mouth-receiver-line source-donor-line",
                    source,
                )
            }),
        );
        out.insert(
            "flow-source-donor".into(),
            json!(if continuation {
                diagonal_flow(
                    xf,
                    source - 36.,
                    xf,
                    source,
                    8.,
                    "flow-source-donor",
                    "flow-indicator-source-donor",
                )
            } else if diagonal {
                let direction = text(donor, "flow_direction");
                if !["left", "right"].contains(&direction) { String::new() } else {
                    let sign = if direction == "left" { -1. } else { 1. };
                    diagonal_flow(xf - sign * hf, source - hf * donor_slope,
                        xf + sign * hf, source + hf * donor_slope, 8., "flow-source-donor", "flow-indicator-source-donor")
                }
            } else {
                horizontal8(
                    source,
                    text(donor, "flow_direction"),
                    "flow-source-donor",
                    "flow-indicator-source-donor",
                )
            }),
        );
    }
    let branches = arr(m, "source_branches");
    if branches.len() >= 2 {
        let mut span = num(layout, "branch_length")? + 35.;
        if diagonal {
            let longest = branches
                .iter()
                .map(|b| crate::metro_render_plan::text_width(text(b, "name")))
                .fold(0., f64::max);
            span = span.max((longest + 16.) * (branches.len() - 1) as f64 / 2.);
        }
        let rise = if diagonal { span * slope } else { 58. };
        for (i, b) in branches.iter().enumerate() {
            let offset = if branches.len() == 2 {
                if i == 0 {
                    -span
                } else {
                    span
                }
            } else {
                -span + i as f64 * (span * 2. / (branches.len() - 1) as f64)
            };
            let a = xf + offset;
            let z = source - rise;
            let id = text(b, "way_id");
            out.insert(
                format!("source-branch-path-{i}"),
                json!(path(
                    &format!("source-branch-path-way-{id}"),
                    "branch source-branch",
                    a,
                    z,
                    xf,
                    source
                )),
            );
            out.insert(
                format!("flow-source-branch-{i}"),
                json!(diagonal_flow(
                    a,
                    z,
                    xf,
                    source,
                    5.,
                    &format!("flow-source-branch-way-{id}"),
                    "flow-indicator-branch flow-indicator-source-branch"
                )),
            );
        }
    }
    Ok(Value::Object(out))
}

pub(crate) fn event_title(kind: &str) -> &str {
    match kind {
        "weir" => "Wehr",
        "dam" => "Staudamm",
        "ford" => "Furt",
        "waterfall" => "Wasserfall",
        "rapids" => "Stromschnellen",
        "lock_gate" => "Schleusentor",
        "sluice_gate" => "Schütz",
        "floodgate" => "Fluttor",
        "fish_pass" => "Fischpass",
        "spring" => "Quelle",
        "source" => "Quelle",
        "formation" => "Entstehung",
        "mouth" => "Mündung",
        "named_point" => "Benannter Punkt",
        "waterbody" => "Durchflossenes Gewässer",
        "bridge" => "Brücke",
        "aqueduct" => "Aquädukt",
        "air_shaft" => "Luftschacht",
        "mine_shaft" => "Schacht",
        _ => kind,
    }
}

/// Main-course event pictograms, including identity-preserving fallback circles.
pub(crate) fn event_symbol(event: &Value, x: &Value, y: f64, prefix: &str) -> String {
    use crate::river_render_plan::{identity, text};
    let coordinate = x.as_f64().unwrap();
    let x = crate::artifact_json::number(x.as_number().unwrap());
    let kind = text(event, "kind");
    let identity = identity(event);
    let object = identity[0].as_str().unwrap_or("node");
    let id = identity[1].as_str().unwrap_or("None");
    let symbol_id = format!("{prefix}-symbol-{}-{}", escape(object), escape(id));
    let css = format!("event-symbol event-{} {prefix}-symbol", escape(kind));
    if kind == "fish_pass" {
        return fish_symbol(&symbol_id, coordinate, y, "right", &css);
    }
    let title = event_title(kind);
    let title = escape(title);
    let pictogram = match kind {
        "waterbody" => WATERBODY_PICTOGRAM,
        "waterfall" => "<path class=\"symbol-line\" d=\"M -9 -6 H 9 M -6 -3 V 4 M 0 -3 V 7 M 6 -3 V 4\"/><path class=\"symbol-water\" d=\"M -9 8 H 9\"/>",
        "weir" => "<path class=\"symbol-line\" d=\"M -9 -5 H 9 V -1 L 5 3 L 1 -1 L -3 3 L -7 -1 L -9 1 Z\"/><path class=\"symbol-water\" d=\"M -8 7 H 8\"/>",
        "ford" => "<path class=\"symbol-water\" d=\"M -9 -6 H 9 M -9 6 H 9\"/><circle class=\"symbol-stone\" cx=\"-6\" cy=\"1\" r=\"1.6\"/><circle class=\"symbol-stone\" cx=\"0\" cy=\"-1\" r=\"1.6\"/><circle class=\"symbol-stone\" cx=\"6\" cy=\"1\" r=\"1.6\"/>",
        "bridge" => "<path class=\"symbol-line\" d=\"M -10 -5 H 10 M -9 -5 V 6 M 9 -5 V 6 M -9 6 Q 0 -4 9 6\"/>",
        "dam" => "<path class=\"symbol-solid\" d=\"M -9 -6 H 9 L 7 6 H -7 Z\"/><path class=\"symbol-spill\" d=\"M 0 -4 V 4\"/>",
        "aqueduct" => "<path class=\"symbol-line\" d=\"M -10 -6 V 0 H 10 V -6 M -9 7 Q 0 -4 9 7 M -9 0 V 7 M 9 0 V 7\"/><path class=\"symbol-water\" d=\"M -8 -3 Q -5 -5 -2 -3 T 4 -3 T 10 -3\"/>",
        "air_shaft" => "<path class=\"symbol-line\" d=\"M -6 7 V -3 H 6 V 7 M -9 -3 H 9 M -4 -7 V -11 M 0 -7 V -12 M 4 -7 V -11\"/>",
        "mine_shaft" => "<path class=\"symbol-line\" d=\"M -6 7 V -3 H 6 V 7 M -9 -3 H 9 M -5 -7 H 5\"/>",
        _ => "",
    };
    if !pictogram.is_empty() {
        return format!("<g id=\"{symbol_id}\" class=\"{css}\" transform=\"translate({x} {y:.2})\"><title>{title}</title><circle class=\"symbol-backdrop\" r=\"12\"/>{pictogram}</g>");
    }
    let radius = match kind {
        "mouth" => 9,
        "source" | "formation" => 7,
        _ => 5,
    };
    format!("<title>{title}</title><circle id=\"{symbol_id}\" class=\"{css}\" cx=\"{x}\" cy=\"{y:.2}\" r=\"{radius}\"/>")
}

fn receiver_title(kind: &str) -> &str {
    match kind {
        "river" => "Fluss",
        "stream" => "Bach",
        "canal" => "Kanal",
        "drain" => "Graben",
        "ditch" => "Graben",
        "lake" => "See",
        "pond" => "Teich",
        "reservoir" => "Stausee",
        "basin" => "Becken",
        "sea" => "Meer",
        "water" => "Gewässerfläche",
        _ => kind,
    }
}

/// Serialize the complete legend from native kind ordering and final dimensions.
pub(crate) fn legend(model: &Value, plan: &Value) -> Result<Vec<String>, String> {
    use crate::river_render_plan::{arr, num, present, text};
    use serde_json::json;
    let integer = plan["top"].is_i64() && plan["plot"].is_i64();
    let base = num(plan, "top")? + num(plan, "plot")? + 40.;
    let raw = |v: f64| {
        if integer {
            (v as i64).to_string()
        } else {
            crate::artifact_json::number(json!(v).as_number().unwrap())
        }
    };
    let mut row = 1;
    let mut yy = base + 24.;
    let mut out = vec![format!("<g id=\"legend\" class=\"legend\"><text class=\"legend-title\" x=\"60\" y=\"{}\">Legende</text>",raw(base))];
    out.push(format!(
        "<line class=\"river main-stem\" x1=\"60\" y1=\"{}\" x2=\"60\" y2=\"{}\"/>",
        raw(yy - 12.),
        raw(yy + 12.)
    ));
    out.push(diagonal_flow(
        60.,
        yy - 12.,
        60.,
        yy + 12.,
        10.,
        "legend-flow-main-stem",
        "flow-indicator-vertical flow-down flow-indicator-main-stem legend-flow-indicator",
    ));
    let label = |yy: f64, text: &str| {
        format!(
            "<text class=\"legend-text\" x=\"130\" y=\"{}\">{text}</text>",
            raw(yy + 4.)
        )
    };
    out.push(label(yy, "Hauptlauf"));
    let horizontal_legend = |yy: f64, direction: &str, width: f64, id: &str, classes: &str| {
        if !["left", "right"].contains(&direction) {
            return String::new();
        }
        let (a, z) = if direction == "right" {
            (60., 115.)
        } else {
            (115., 60.)
        };
        diagonal_flow(
            a,
            yy,
            z,
            yy,
            width,
            id,
            &format!("flow-indicator-horizontal flow-{direction} {classes}"),
        )
    };
    for kind in arr(plan, "branch_kinds") {
        row += 1;
        yy = base + row as f64 * 24.;
        let kind = kind.as_str().ok_or("invalid legend branch kind")?;
        match kind {
            "fish_pass" => {
                out.push(format!("<line class=\"branch branch-fish-pass\" x1=\"60\" y1=\"{}\" x2=\"115\" y2=\"{}\"/>",raw(yy),raw(yy)));
                out.push(fish_symbol("legend-fish-pass-symbol", 88., yy, "right", ""));
            }
            "side_stream" => out.push(format!(
                "<path class=\"branch branch-side-stream\" d=\"M 60 {} L 78 {} L 78 {} L 60 {}\"/>",
                raw(yy),
                raw(yy),
                raw(yy + 12.),
                raw(yy + 12.)
            )),
            _ => {
                out.push(format!("<line class=\"branch branch-{kind}\" x1=\"60\" y1=\"{}\" x2=\"115\" y2=\"{}\"/>",raw(yy),raw(yy)));
                let direction = if ["tributary", "waterway_contact"].contains(&kind) {
                    "right"
                } else {
                    "left"
                };
                out.push(horizontal_legend(
                    yy,
                    direction,
                    5.,
                    &format!("legend-flow-{kind}"),
                    &format!("flow-indicator-{kind} legend-flow-indicator"),
                ));
            }
        }
        out.push(label(
            yy,
            match kind {
                "tributary" => "Zufluss",
                "distributary" => "Abfluss",
                "waterway_contact" => "Durchlaufendes Gewässer",
                "side_stream" => "Seitenarm",
                "fish_pass" => "Fischpass",
                _ => kind,
            },
        ));
    }
    for kind in arr(plan, "passage_kinds") {
        row += 1;
        yy = base + row as f64 * 24.;
        let kind = kind.as_str().ok_or("invalid legend passage kind")?;
        let mut area = false;
        let mut event = false;
        for passage in arr(model, "passages").iter().filter(|p| text(p, "kind") == kind) {
            if unnamed_water_area(kind, text(passage, "label")) {
                event = true;
            } else {
                area = true;
            }
        }
        if area {
            let length = if event { 38 } else { 55 };
            out.push(format!("<rect class=\"passage-shape passage-shape-{kind}\" x=\"60\" y=\"{}\" width=\"{length}\" height=\"16\" rx=\"8\"/>",raw(yy-8.)));
        }
        if event {
            out.push(water_area_event(if area { 110. } else { 70. }, yy, None));
        }
        let title = if kind == "rapids" {
            "Stromschnellen"
        } else {
            receiver_title(kind)
        };
        out.push(label(yy, &format!("Durchflossen: {}", escape(title))));
    }
    for kind in arr(plan, "legend_kinds") {
        row += 1;
        yy = base + row as f64 * 24.;
        let kind = kind.as_str().ok_or("invalid legend event kind")?;
        let event = json!({"kind":kind,"node_id":"0"});
        out.push(event_symbol(
            &event,
            &json!(70),
            yy,
            &format!("legend-{kind}"),
        ));
        let title = event_title(kind);
        out.push(label(yy, &escape(title)));
    }
    let receiver = &model["mouth_receiver"];
    if present(receiver) {
        row += 1;
        yy = base + row as f64 * 24.;
        let kind = if text(receiver, "kind").is_empty() {
            "unknown"
        } else {
            text(receiver, "kind")
        };
        if unnamed_water_area(kind, text(receiver, "name")) {
            out.push(water_area_event(70., yy, None));
        } else if ["lake", "pond", "reservoir", "basin", "sea", "water"].contains(&kind) {
            out.push(format!("<rect class=\"mouth-receiver-shape receiver-area\" x=\"60\" y=\"{}\" width=\"55\" height=\"14\" rx=\"7\"/>",raw(yy-7.)));
        } else {
            out.push(format!(
                "<line class=\"mouth-receiver-line\" x1=\"60\" y1=\"{}\" x2=\"115\" y2=\"{}\"/>",
                raw(yy),
                raw(yy)
            ));
            let direction = match text(receiver, "bank") {
                "left" => "right",
                "right" => "left",
                _ => "",
            };
            let flow = horizontal_legend(
                yy,
                direction,
                8.,
                "legend-flow-mouth-receiver",
                "flow-indicator-mouth-receiver legend-flow-indicator",
            );
            if !flow.is_empty() {
                out.push(flow);
            }
        }
        out.push(label(
            yy,
            &format!("Mündungsgewässer ({})", escape(receiver_title(kind))),
        ));
    }
    let waterbody = &model["source_waterbody"];
    if present(waterbody) {
        row += 1;
        yy = base + row as f64 * 24.;
        let kind = if text(waterbody, "kind").is_empty() {
            "unknown"
        } else {
            text(waterbody, "kind")
        };
        if unnamed_water_area(kind, text(waterbody, "name")) {
            out.push(water_area_event(70., yy, None));
        } else {
            let path = format!("M 60 {} A 27.5 7 0 0 0 115 {}", raw(yy-7.), raw(yy-7.));
            out.push(format!("<path class=\"source-waterbody-shape receiver-area\" d=\"{path}\"/>"));
        }
        out.push(label(
            yy,
            &format!("Quellgewässer ({})", escape(receiver_title(kind))),
        ));
    }
    if present(&model["source_donor"]) {
        row += 1;
        yy = base + row as f64 * 24.;
        out.push(format!("<line class=\"mouth-receiver-line source-donor-line\" x1=\"60\" y1=\"{}\" x2=\"115\" y2=\"{}\"/>",raw(yy),raw(yy)));
        out.push(label(yy, "Quellfluss (Ausleitung)"));
    }
    out.push("</g>".into());
    Ok(out)
}

struct SideRoute {
    index: usize,
    start: f64,
    end: f64,
    offset: f64,
    integer: bool,
}
fn side_routes(
    b: &Value,
    diagonal: bool,
    y: &impl Fn(f64) -> f64,
) -> Result<Vec<SideRoute>, String> {
    use crate::river_render_plan::{arr, num, present, text};
    let mut result = Vec::new();
    let routes = arr(b, "side_paths");
    let connections = arr(b, "connections");
    if !routes.is_empty() && !connections.is_empty() {
        let nodes = arr(b, "path_node_ids");
        let first = nodes.first().ok_or("missing side path endpoint")?;
        let last = nodes.last().unwrap();
        let mut ports = std::collections::BTreeMap::new();
        for c in &connections {
            if &c["node_id"] == *first || &c["node_id"] == *last {
                ports.insert(text(c, "role"), num(c, "km")?);
            }
        }
        if let (Some(a), Some(z)) = (ports.get("outlet"), ports.get("inlet")) {
            let length = if present(&b["path_length_km"]) {
                num(b, "path_length_km")?
            } else {
                0.
            };
            if length != 0. {
                for (i, route) in routes.iter().enumerate() {
                    let start = a + (z - a) * num(route, "start_distance_km")? / length;
                    let end = a + (z - a) * num(route, "end_distance_km")? / length;
                    let span = (y(end) - y(start)).abs();
                    let (low, high, step, raw) = if diagonal {
                        (8., 22., 8., span / (2. * 30_f64.to_radians().tan()))
                    } else {
                        (16., 32., 12., span * 0.35)
                    };
                    let offset = raw.max(low).min(high) + i as f64 * step;
                    result.push(SideRoute {
                        index: i,
                        start: y(start),
                        end: y(end),
                        offset,
                        integer: raw <= low || raw >= high,
                    });
                }
            }
        }
    }
    Ok(result)
}

/// Model-indexed glyphs on the parallel spine or its inner routes.
pub(crate) fn side_event_symbols(
    b: &Value,
    bx: i64,
    sign: i64,
    diagonal: bool,
    y: &impl Fn(f64) -> f64,
    show_fish: bool,
) -> Result<Vec<Value>, String> {
    use crate::river_render_plan::{arr, num, present, text};
    use serde_json::json;
    if arr(b, "side_events")
        .iter()
        .all(|e| text(e, "kind") == "fish_pass" && !show_fish)
    {
        return Ok(Vec::new());
    }
    let offsets: std::collections::BTreeMap<_, _> = side_routes(b, diagonal, y)?
        .into_iter()
        .map(|r| (r.index as i64, (r.offset, r.integer)))
        .collect();
    arr(b, "side_events")
        .iter()
        .enumerate()
        .filter(|(_, e)| text(e, "kind") != "fish_pass" || show_fish)
        .map(|(i, e)| {
            let (x, integer) = if present(&e["side_route_index"]) {
                let index = e["side_route_index"]
                    .as_i64()
                    .ok_or("invalid side route index")?;
                let (offset, integer) = offsets
                    .get(&index)
                    .copied()
                    .unwrap_or(((32 + index * 18) as f64, true));
                (bx as f64 + sign as f64 * offset, integer)
            } else {
                (bx as f64, true)
            };
            let x = if integer { json!(x as i64) } else { json!(x) };
            Ok(json!([i, event_symbol(e, &x, y(num(e, "km")?), "event")]))
        })
        .collect()
}

pub(crate) fn side_route_geometry(
    b: &Value,
    bx: i64,
    sign: i64,
    diagonal: bool,
    y: &impl Fn(f64) -> f64,
) -> Result<Value, String> {
    use serde_json::json;
    let routes = side_routes(b, diagonal, y)?;
    let mut lines = Vec::new();
    let mut offsets = Vec::new();
    for r in routes {
        let i = r.index;
        offsets.push(json!([
            i,
            if r.integer {
                json!(r.offset as i64)
            } else {
                json!(r.offset)
            }
        ]));
        let outer = bx as f64 + sign as f64 * r.offset;
        let id = format!(
            "{}-{i}",
            b["way_id"].as_str().ok_or("invalid route parent id")?
        );
        let ids = b["side_paths"][i]["way_ids"]
            .as_array()
            .filter(|a| !a.is_empty())
            .ok_or("missing side route ways")?;
        let ways = ids
            .iter()
            .map(|v| v.as_str().ok_or("invalid side route way"))
            .collect::<Result<Vec<_>, _>>()?;
        let (start, end) = (r.start, r.end);
        let (first, last, path) = if diagonal {
            let delta = ((outer - bx as f64).abs() * 30_f64.to_radians().tan())
                .min((end - start).abs() / 2.);
            let direction = if end >= start { 1. } else { -1. };
            let first = start + direction * delta;
            let last = end - direction * delta;
            (first,last,format!("M {:.2} {start:.2} L {outer:.2} {first:.2} L {outer:.2} {last:.2} L {:.2} {end:.2}",bx as f64,bx as f64))
        } else {
            (start,end,format!("M {:.2} {start:.2} L {outer:.2} {start:.2} L {outer:.2} {end:.2} L {:.2} {end:.2}",bx as f64,bx as f64))
        };
        lines.push(format!("<path id=\"side-route-{id}\" class=\"branch branch-side-stream side-route\" data-osm-way-id=\"{}\" data-osm-way-ids=\"{}\" d=\"{path}\"/>",ways[0],ways.join(",")));
        if diagonal {
            lines.push(diagonal_flow(
                bx as f64,
                start,
                outer,
                first,
                5.,
                &format!("flow-side-route-{id}-outlet"),
                "flow-indicator-branch",
            ));
            lines.push(diagonal_flow(
                outer,
                last,
                bx as f64,
                end,
                5.,
                &format!("flow-side-route-{id}-inlet"),
                "flow-indicator-branch",
            ));
        }
        let direction = if end > start { "down" } else { "up" };
        let (a, z) = if direction == "down" {
            (first.min(last), first.max(last))
        } else {
            (first.max(last), first.min(last))
        };
        let flow = diagonal_flow(outer,a,outer,z,5.,&format!("flow-side-route-{id}"),&format!("flow-indicator-vertical flow-{direction} flow-indicator-branch flow-indicator-side-stream"));
        if !flow.is_empty() {
            lines.push(flow);
        }
    }
    Ok(json!([lines, offsets]))
}

/// Attachment coordinates reuse the typed inner-route offsets.
pub(crate) fn side_child_attachment(
    child: &Value,
    bx: f64,
    sign: f64,
    offsets: &Value,
) -> Result<f64, String> {
    if child["side_route_index"].is_null() {
        return Ok(bx);
    }
    let index = child["side_route_index"]
        .as_i64()
        .ok_or("invalid child route index")?;
    let offset = offsets
        .as_array()
        .ok_or("invalid side lane offsets")?
        .iter()
        .find(|p| p[0].as_i64() == Some(index))
        .and_then(|p| p[1].as_f64())
        .unwrap_or((32 + index * 18) as f64);
    Ok(bx + sign * offset)
}
pub(crate) fn side_tributary_geometry(
    child: &Value,
    attachment: f64,
    sign: i64,
    yy: f64,
    label: Option<(f64, f64)>,
) -> Result<Vec<String>, String> {
    use crate::river_render_plan::text;
    let id = child["way_id"].as_str().ok_or("invalid child way id")?;
    if let Some((outer, ey)) = label {
        let kind = text(child, "kind");
        let outgoing = kind == "distributary"
            || (kind == "transfer" && text(child, "transfer_role") == "source");
        let (a, b, c, d) = if outgoing {
            (attachment, yy, outer, ey)
        } else {
            (outer, ey, attachment, yy)
        };
        Ok(vec![format!("<path id=\"branch-path-way-{id}\" class=\"branch branch-{} branch-side-tributary\" d=\"M {attachment:.2} {yy:.2} L {outer:.2} {ey:.2}\"/>",escape(kind)),
            diagonal_flow(a,b,c,d,5.,&format!("flow-branch-way-{id}"),"flow-indicator-branch")])
    } else {
        let outer = attachment
            + sign as f64
                * if child["side_route_index"].is_null() {
                    58.
                } else {
                    32.
                };
        let path = format!("<path id=\"branch-path-way-{id}\" class=\"branch branch-tributary branch-side-tributary\" d=\"M {outer:.2} {yy:.2} L {attachment:.2} {yy:.2}\"/>");
        let flow = horizontal(
            outer,
            attachment,
            yy,
            if sign < 0 { "right" } else { "left" },
            &format!("flow-branch-way-{id}"),
            "flow-indicator-branch flow-indicator-tributary",
        );
        let mut out = vec![path];
        if !flow.is_empty() {
            out.push(flow);
        }
        Ok(out)
    }
}

pub(crate) fn unnamed_water_area(kind: &str, name: &str) -> bool {
    ["lake", "pond", "reservoir", "basin", "sea", "water"].contains(&kind)
        && name.trim().is_empty()
}

const WATERBODY_PICTOGRAM: &str = "<path class=\"symbol-water\" d=\"M -9 -5 Q -6 -8 -3 -5 T 3 -5 T 9 -5 M -9 1 Q -6 -2 -3 1 T 3 1 T 9 1 M -9 7 Q -6 4 -3 7 T 3 7 T 9 7\"/>";

fn water_area_event(x: f64, y: f64, id: Option<&str>) -> String {
    let id = id.map(|id| format!(" id=\"{id}\"")).unwrap_or_default();
    format!("<g{id} class=\"event-symbol event-waterbody\" transform=\"translate({x:.2} {y:.2})\"><circle class=\"symbol-backdrop\" r=\"12\"/>{WATERBODY_PICTOGRAM}</g>")
}

/// Surface markup follows the ordered native placements, never object IDs.
pub(crate) fn passage_shape(passage: &Value, placement: &Value, x: f64) -> Result<String, String> {
    use crate::river_render_plan::{num, text};
    let width = num(placement, "width")?;
    let top = num(placement, "top_y")?;
    let bottom = num(placement, "bottom_y")?;
    let kind = text(passage, "kind");
    if unnamed_water_area(kind, text(passage, "label")) {
        let symbol = water_area_event(x, (top + bottom) / 2., None);
        return Ok(format!("<g class=\"passage-event\">{symbol}</g>"));
    }
    let height = (bottom - top).max(1.);
    let radius = (height / 2.).min(18.);
    Ok(format!("<rect class=\"passage-shape passage-shape-{}\" x=\"{:.2}\" y=\"{top:.2}\" width=\"{width:.2}\" height=\"{height:.2}\" rx=\"{radius:.2}\"/>",escape(text(passage,"kind")),x-width/2.))
}

fn passage_label_coordinates(plan: &Value, p: &Value) -> Result<(f64, f64, f64), String> {
    use crate::river_render_plan::{arr, num};
    use serde_json::json;
    let lookup = |field: &str, key: &Value| -> Option<f64> {
        arr(plan, field)
            .iter()
            .find(|p| p[0] == *key)
            .and_then(|p| p[1].as_f64())
    };
    let x = num(plan, "x")?;
    let key = json!(["passage", p["key"]]);
    let sign = lookup("flexible_label_sides", &key).ok_or("missing passage label side")?;
    let width = num(p, "width")?;
    let offset = p["label_offset"].as_f64().unwrap_or(width / 2. + 12.);
    let lx = lookup("label_x_positions", &key).unwrap_or(x + sign * offset);
    let ly = lookup("label_positions", &key).unwrap_or(num(p, "desired_label_y")?);
    Ok((sign, lx, ly))
}

/// Passage pointers must be serialized after final label positions and x overrides.
pub(crate) fn passage_interactions(model: &Value, plan: &Value) -> Result<Value, String> {
    use crate::river_render_plan::{arr, num, text};
    use serde_json::json;
    let mut result = Vec::new();
    for p in arr(plan, "passage_placements") {
        let index = p["passage_index"]
            .as_u64()
            .ok_or("invalid passage interaction index")? as usize;
        let passage = &model["passages"][index];
        if unnamed_water_area(text(passage, "kind"), text(passage, "label")) {
            result.push(json!([index, ["", ""]]));
            continue;
        }
        let (sign, lx, ly) = passage_label_coordinates(plan, p)?;
        let x = num(plan, "x")?;
        let width = num(p, "width")?;
        let sx = x + sign * width / 2.;
        let sy = (num(p, "top_y")? + num(p, "bottom_y")?) / 2.;
        let id = format!(
            "{}-{}",
            escape(text(passage, "object_type")),
            escape(
                passage["osm_id"]
                    .as_str()
                    .ok_or("invalid passage identity")?
            )
        );
        let ex = lx - sign * 4.;
        let ey = ly - 4.;
        let leader = if (ey - sy).abs() < 0.5 {
            String::new()
        } else {
            format!("<path id=\"passage-label-leader-{id}\" class=\"label-leader passage-label-leader\" d=\"M {sx:.2} {sy:.2} L {ex:.2} {ey:.2}\"/>")
        };
        let hitbox = format!("<path id=\"passage-hitbox-{id}\" class=\"interaction-hitbox passage-hitbox\" d=\"M {sx:.2} {sy:.2} L {lx:.2} {ey:.2}\" aria-hidden=\"true\"/>");
        result.push(json!([index, [leader, hitbox]]));
    }
    Ok(json!(result))
}

/// Visible text and optional debug link in final passage-placement order.
pub(crate) fn passage_labels(model: &Value, plan: &Value, debug: bool) -> Result<Value, String> {
    use crate::river_render_plan::{arr, text};
    use serde_json::json;
    let mut result = Vec::new();
    for p in arr(plan, "passage_placements") {
        let index = p["passage_index"]
            .as_u64()
            .ok_or("invalid passage label index")? as usize;
        let passage = &model["passages"][index];
        let (sign, lx, ly) = passage_label_coordinates(plan, p)?;
        let kind = text(passage, "kind");
        let title = if kind == "rapids" {
            "Stromschnellen"
        } else {
            receiver_title(kind)
        };
        let unnamed = unnamed_water_area(kind, text(passage, "label"));
        if unnamed && !debug {
            result.push(json!([index, ""]));
            continue;
        }
        let label = if unnamed {
            ""
        } else if text(passage, "label").is_empty() {
            title
        } else {
            text(passage, "label")
        };
        let slug = format!(
            "{}-{}",
            escape(text(passage, "object_type")),
            escape(
                passage["osm_id"]
                    .as_str()
                    .ok_or("invalid passage label identity")?
            )
        );
        let trigger = if debug {
            format!(" <a class=\"debug-trigger\" href=\"#debug-card-passage-{slug}\"><tspan class=\"debug-trigger-text\">ⓘ</tspan></a>")
        } else {
            String::new()
        };
        let anchor = if sign > 0. { "start" } else { "end" };
        result.push(json!([index,format!("<text id=\"passage-label-{slug}\" class=\"passage-label passage-label-{}\" x=\"{lx:.2}\" y=\"{ly:.2}\" text-anchor=\"{anchor}\">{}{trigger}</text>",escape(kind),escape(label))]));
    }
    Ok(json!(result))
}

/// Accessible group boundaries follow final sides and placement depth.
pub(crate) fn passage_containers(model: &Value, plan: &Value) -> Result<Value, String> {
    use crate::river_render_plan::{arr, text};
    use serde_json::json;
    let mut result = Vec::new();
    for p in arr(plan, "passage_placements") {
        let index = p["passage_index"]
            .as_u64()
            .ok_or("invalid passage container index")? as usize;
        let passage = &model["passages"][index];
        let (sign, _, _) = passage_label_coordinates(plan, p)?;
        let kind = text(passage, "kind");
        let base = match kind {
            "rapids" => "Stromschnellen",
            "" => "Gewässer",
            _ => receiver_title(kind),
        };
        let label = text(passage, "label");
        let name = if label.is_empty() {
            base.to_owned()
        } else {
            format!("{base}: {label}")
        };
        let object_type = escape(text(passage, "object_type"));
        let id = escape(
            passage["osm_id"]
                .as_str()
                .ok_or("invalid passage container identity")?,
        );
        let depth = p["depth"]
            .as_u64()
            .ok_or("invalid passage container depth")?;
        let side = if sign > 0. { "right" } else { "left" };
        let opening = format!("<g id=\"passage-{object_type}-{id}\" class=\"passage passage-{} passage-depth-{depth} render-side-{side}\" data-osm-{object_type}-id=\"{id}\" role=\"group\" aria-label=\"{}\" tabindex=\"0\">", escape(kind), escape(&name));
        result.push(json!([
            index,
            [
                opening,
                format!("<title>{}</title>", escape(&name)),
                "</g>".to_owned()
            ]
        ]));
    }
    Ok(json!(result))
}

/// Main-course event text and pointers, serialized after final label planning.
pub(crate) fn event_annotations(
    model: &Value,
    layout: &Value,
    plan: &Value,
    debug: bool,
    y: impl Fn(f64) -> f64,
) -> Result<Value, String> {
    use crate::river_render_plan::{arr, identity, num, present, text};
    use serde_json::json;
    let mut result = Vec::new();
    let lookup = |field: &str, key: &Value| -> Option<Value> {
        arr(plan, field)
            .iter()
            .find(|p| p[0] == *key)
            .map(|p| p[1].clone())
    };
    let x = num(plan, "x")?;
    for raw_index in arr(plan, "visible_events") {
        let index = raw_index.as_u64().ok_or("invalid event annotation index")? as usize;
        let event = &model["events"][index];
        let key = identity(event);
        let slug = format!(
            "{}-{}",
            escape(key[0].as_str().unwrap_or("node")),
            escape(key[1].as_str().unwrap_or("None"))
        );
        let kind = text(event, "kind");
        let label = text(event, "label");
        let sign = lookup("event_label_sides", &key)
            .and_then(|v| v.as_f64())
            .ok_or("missing event annotation side")?;
        let donor = (present(&model["source_donor"]) || present(&model["source_waterbody"]))
            && kind == "source"
            && event["node_id"] == model["source_node_id"];
        let default_offset = if donor {
            layout["mouth_receiver_half_width"]
                .as_i64()
                .ok_or("invalid source label width")?
                + 16
        } else {
            24
        };
        let offset = lookup("event_label_offsets", &key).unwrap_or(json!(default_offset));
        let tx = x + sign * offset.as_f64().ok_or("invalid event annotation offset")?;
        let tx_value = if let Some(offset) = offset.as_i64() {
            json!(plan["x"].as_i64().ok_or("invalid event x")? + sign as i64 * offset)
        } else {
            json!(tx)
        };
        let tx_raw = crate::artifact_json::number(tx_value.as_number().unwrap());
        let yy = y(num(event, "km")?);
        let ty = lookup("label_positions", &json!(["event", key]))
            .and_then(|v| v.as_f64())
            .unwrap_or(yy + 5.);
        let anchor = if sign < 0. { "end" } else { "start" };
        let shared = arr(plan, "shared_event_km").contains(&&key);
        let mut parts = Vec::new();
        if kind != "mouth" && (!shared || !label.is_empty()) && (ty - 5. - yy).abs() >= 0.5 {
            parts.push(format!("<path id=\"event-label-leader-{slug}\" class=\"label-leader event-label-leader\" d=\"M {:.2} {yy:.2} L {:.2} {:.2}\"/>", x + sign * 10., tx - sign * 4., ty - 5.));
        }
        parts.push(format!("<path id=\"event-hitbox-{slug}\" class=\"interaction-hitbox event-hitbox\" d=\"M {x:.2} {yy:.2} L {tx:.2} {:.2}\" aria-hidden=\"true\"/>", ty - 5.));
        let km = format!("{:.1} km", num(event, "km")?);
        let lines = lookup("event_label_lines", &key).unwrap_or(json!([]));
        let lines = lines.as_array().ok_or("invalid event annotation lines")?;
        let (markup, wrapped) = if lines.len() > 1 {
            let mut markup = String::new();
            for (i, line) in lines.iter().enumerate() {
                let dy = if i == 0 {
                    -((lines.len() - 1) as i64) * 20
                } else {
                    20
                };
                markup.push_str(&format!(
                    "<tspan x=\"{tx:.2}\" dy=\"{dy}\">{}</tspan>",
                    escape(line.as_str().ok_or("invalid event label line")?)
                ));
            }
            (markup, true)
        } else if shared {
            (escape(label), false)
        } else if label.is_empty() {
            (escape(&km), false)
        } else {
            let (first, second) = if anchor == "start" {
                (km.as_str(), label)
            } else {
                (label, km.as_str())
            };
            let combined = format!("{first} — {second}");
            let available = if anchor == "start" {
                num(plan, "width")? - tx - 12.
            } else {
                tx - 12.
            };
            if combined.chars().count() as f64 * 7.5 <= available.max(140.) {
                (escape(&combined), false)
            } else {
                let span_x = if tx_value.is_i64() {
                    tx_raw.clone()
                } else {
                    format!("{tx:.2}")
                };
                (format!("<tspan x=\"{span_x}\" dy=\"-0.35em\">{} — </tspan><tspan x=\"{span_x}\" dy=\"1.1em\">{}</tspan>", escape(first), escape(second)), true)
            }
        };
        if !markup.is_empty() || debug {
            let trigger = if debug {
                format!(" <a class=\"debug-trigger\" href=\"#debug-card-event-{slug}\"><tspan class=\"debug-trigger-text\">ⓘ</tspan></a>")
            } else {
                String::new()
            };
            let wrapped = if wrapped { " label-wrapped" } else { "" };
            parts.push(format!("<text id=\"event-label-{slug}\" class=\"event-label event-label-{}{wrapped}\" x=\"{tx_raw}\" y=\"{ty:.2}\" text-anchor=\"{anchor}\">{markup}{trigger}</text>", escape(kind)));
        }
        result.push(json!([index, parts]));
    }
    Ok(json!(result))
}

/// Group boundaries preserve event identity in visible model-index order.
pub(crate) fn event_containers(model: &Value, plan: &Value) -> Result<Value, String> {
    use crate::river_render_plan::{arr, identity, text};
    use serde_json::json;
    let mut result = Vec::new();
    for raw in arr(plan, "visible_events") {
        let index = raw.as_u64().ok_or("invalid event container index")? as usize;
        let event = &model["events"][index];
        let id = identity(event);
        let object = escape(id[0].as_str().unwrap_or("node"));
        let osm_id = escape(id[1].as_str().unwrap_or("None"));
        let opening = format!("<g id=\"event-{object}-{osm_id}\" class=\"event event-object event-object-{}\" data-osm-{object}-id=\"{osm_id}\">", escape(text(event, "kind")));
        result.push(json!([index, [opening, "</g>".to_owned()]]));
    }
    Ok(json!(result))
}
