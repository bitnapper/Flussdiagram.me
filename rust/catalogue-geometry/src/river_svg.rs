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
    x1: f64,
    y1: f64,
    x2: f64,
    y2: f64,
    width: f64,
    id: &str,
    classes: &str,
    phase: f64,
) -> String {
    let length = (x2 - x1).hypot(y2 - y1);
    if length <= 0. {
        return String::new();
    }
    let angle = (y2 - y1).atan2(x2 - x1).to_degrees();
    let half = width / 2.;
    let clip = format!("{id}-clip");
    let band = crate::svg_reuse::pattern_band(length, width, phase);
    format!("<g class=\"flow-indicator-transform\" transform=\"translate({x1:.2} {y1:.2}) rotate({angle:.4})\"><g id=\"{id}\" class=\"flow-indicator {classes} flow-indicator-diagonal\"><clipPath id=\"{clip}\"><rect x=\"0\" y=\"{:.2}\" width=\"{length:.2}\" height=\"{width:.2}\"/></clipPath><g clip-path=\"url(#{clip})\">{band}</g></g></g>",-half)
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
    let title = escape(crate::shared_data::label("events", "fish_pass"));
    format!("<g id=\"{id}\" class=\"{}\" transform=\"translate({x:.2} {y:.2}) rotate({angle})\"><title>{title}</title>{}</g>",class.trim(),crate::svg_reuse::symbol_use("fish_pass"))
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

type Point = (f64, f64);

fn segment_length(start: Point, end: Point) -> f64 {
    (end.0 - start.0).hypot(end.1 - start.1)
}

fn along(start: Point, end: Point, distance: f64) -> Point {
    if distance == 0. {
        return start;
    }
    let t = distance / segment_length(start, end);
    (
        start.0 + t * (end.0 - start.0),
        start.1 + t * (end.1 - start.1),
    )
}

// Leave a straight section on both sides, including between two close bends.
fn bend_trim(before: Point, corner: Point, after: Point) -> f64 {
    let trim = 9_f64
        .min(segment_length(before, corner) / 3.)
        .min(segment_length(corner, after) / 3.);
    if trim < 0.02 {
        0.
    } else {
        trim
    }
}

fn rounded_bend(before: Point, corner: Point, after: Point, trim: f64) -> String {
    let (x, y) = corner;
    if trim == 0. {
        return format!(" L {x:.2} {y:.2}");
    }
    let (a, b) = along(corner, before, trim);
    let (c, d) = along(corner, after, trim);
    format!(" L {a:.2} {b:.2} Q {x:.2} {y:.2} {c:.2} {d:.2}")
}

fn metro_flow(
    start: Point,
    end: Point,
    (trim_start, trim_end): (f64, f64),
    id: &str,
    classes: &str,
    phase: f64,
) -> String {
    let (x1, y1) = along(start, end, trim_start);
    let (x2, y2) = along(end, start, trim_end);
    diagonal_flow_phase(x1, y1, x2, y2, 5., id, classes, phase + trim_start)
}

#[derive(Clone, Copy)]
struct MetroSegment {
    start: Point,
    end: Point,
    control: Option<Point>,
}

impl MetroSegment {
    fn line(start: Point, end: Point) -> Self {
        Self {
            start,
            end,
            control: None,
        }
    }

    fn at(self, t: f64) -> Point {
        match self.control {
            Some(c) => mix(mix(self.start, c, t), mix(c, self.end, t), t),
            None => mix(self.start, self.end, t),
        }
    }

    fn t_at_y(self, y: f64) -> f64 {
        if self.control.is_none() {
            return ((y - self.start.1) / (self.end.1 - self.start.1)).clamp(0., 1.);
        }
        // Terminal curves are monotone in y, including at their tangents.
        let increasing = self.start.1 < self.end.1;
        let (mut low, mut high) = (0., 1.);
        for _ in 0..40 {
            let middle = (low + high) / 2.;
            if (self.at(middle).1 < y) == increasing {
                low = middle;
            } else {
                high = middle;
            }
        }
        (low + high) / 2.
    }

    fn clip(self, low: f64, high: f64) -> Option<Self> {
        let low = low.max(self.start.1.min(self.end.1));
        let high = high.min(self.start.1.max(self.end.1));
        if low >= high {
            return None;
        }
        let (a, z) = if self.start.1 < self.end.1 {
            (low, high)
        } else {
            (high, low)
        };
        let t0 = if a == self.start.1 {
            0.
        } else {
            self.t_at_y(a)
        };
        let t1 = if z == self.end.1 { 1. } else { self.t_at_y(z) };
        // De Casteljau trimming keeps the outline on the original curve.
        let control = self
            .control
            .map(|c| mix(mix(self.start, c, t0), mix(c, self.end, t0), t1));
        Some(Self {
            start: self.at(t0),
            end: self.at(t1),
            control,
        })
    }
}

fn mix(a: Point, b: Point, t: f64) -> Point {
    (a.0 + (b.0 - a.0) * t, a.1 + (b.1 - a.1) * t)
}

fn metro_path(segments: impl IntoIterator<Item = MetroSegment>) -> String {
    let mut pieces = Vec::new();
    let mut previous = None;
    for MetroSegment {
        start,
        end,
        control,
    } in segments
    {
        if !previous.is_some_and(|p| segment_length(p, start) < 1e-9) {
            pieces.push(format!("M {:.2} {:.2}", start.0, start.1));
        }
        pieces.push(match control {
            Some((x, y)) => format!("Q {x:.2} {y:.2} {:.2} {:.2}", end.0, end.1),
            None => format!("L {:.2} {:.2}", end.0, end.1),
        });
        previous = Some(end);
    }
    pieces.join(" ")
}

// Keep the incoming slope on both ends even when the junction rows are
// farther apart than a single diagonal can span.
fn continuation_points(main: Point, side: Point) -> [Point; 4] {
    let slope = 30_f64.to_radians().tan();
    let half_width = (side.0 - main.0).abs() / 2.;
    let rise = main.1 - side.1;
    let run = if rise > 0. {
        half_width.min(rise / (2. * slope))
    } else {
        half_width
    };
    let dx = run.copysign(side.0 - main.0);
    let dy = run * slope;
    [
        main,
        (main.0 + dx, main.1 - dy),
        (side.0 - dx, side.1 + dy),
        side,
    ]
}

pub(crate) fn metro_branch(
    b: &Value,
    layout: &Value,
    (x, sign): (f64, f64),
    label: (f64, f64, f64),
    continuation: bool,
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
    let mut side_trims = Vec::new();
    let mut side_segments = Vec::new();
    let mut spine_trims = (0., 0.);
    let mut branch_trim = 0.;
    let continuation_path = continuation.then(|| continuation_points((x, yy), (bx, label.1)));
    let path = if let Some([a, b, c, d]) = continuation_path {
        let first = rounded_bend(a, b, c, bend_trim(a, b, c));
        let second = rounded_bend(b, c, d, bend_trim(b, c, d));
        format!(
            "M {:.2} {:.2}{first}{second} L {:.2} {:.2}",
            a.0, a.1, d.0, d.1
        )
    } else if side {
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
        let routes = side_routes(b, true, y)?;
        for route in &routes {
            for attachment in [route.start, route.end] {
                if (low..=high).contains(&attachment) {
                    start_shift = start_shift.min(attachment - low);
                    end_shift = end_shift.min(high - attachment);
                }
            }
        }
        first = low + start_shift;
        last = high - end_shift;
        for (p, py) in input.iter().zip(ys) {
            let role = p["role"].as_str().unwrap_or("").to_string();
            let shift = if role == "outlet" {
                start_shift
            } else {
                -end_shift
            };
            let outer_y = (py + shift).min(last).max(first);
            ports.push(MetroPort {
                role,
                y: py,
                outer_y,
            });
        }
        side_trims.resize(ports.len(), 0.);
        let unique_terminal = |edge: f64, upper: bool| {
            let mut matches = ports
                .iter()
                .enumerate()
                .filter(|(_, p)| (p.outer_y - edge).abs() < 1e-9);
            let (i, port) = matches.next()?;
            (matches.next().is_none() && if upper { port.y < edge } else { port.y > edge })
                .then_some(i)
        };
        let top = unique_terminal(first, true);
        let bottom = unique_terminal(last, false);
        let mut clearance = (last - first, last - first);
        let mut reserve = |position: f64| {
            if (first..=last).contains(&position) {
                clearance.0 = clearance.0.min(position - first);
                clearance.1 = clearance.1.min(last - position);
            }
        };
        for (i, p) in ports.iter().enumerate() {
            if Some(i) != top && Some(i) != bottom {
                reserve(p.outer_y);
            }
        }
        for route in routes {
            reserve(route.start);
            reserve(route.end);
        }
        for (field, distance) in [("side_tributaries", "junction_km"), ("side_events", "km")] {
            for object in crate::river_render_plan::arr(b, field) {
                if object["side_route_index"].is_null() {
                    reserve(y(number(&object[distance])?));
                }
            }
        }
        let corners = ((bx, first), (bx, last));
        let mut spine_start = corners.0;
        let mut spine_end = corners.1;
        if let Some(i) = top {
            let port = (x, ports[i].y);
            let trim = bend_trim(port, corners.0, corners.1).min(clearance.0 / 2.);
            if trim >= 0.02 {
                side_trims[i] = trim;
                spine_trims.0 = trim;
                spine_start = along(corners.0, corners.1, trim);
                let tangent = along(corners.0, port, trim);
                side_segments.push(MetroSegment::line(port, tangent));
                side_segments.push(MetroSegment {
                    start: tangent,
                    end: spine_start,
                    control: Some(corners.0),
                });
            } else {
                side_segments.push(MetroSegment::line(port, corners.0));
            }
        }
        if let Some(i) = bottom {
            let port = (x, ports[i].y);
            let trim = bend_trim(corners.0, corners.1, port).min(clearance.1 / 2.);
            if trim >= 0.02 {
                side_trims[i] = trim;
                spine_trims.1 = trim;
                spine_end = along(corners.1, corners.0, trim);
            }
        }
        side_segments.push(MetroSegment::line(spine_start, spine_end));
        if let Some(i) = bottom {
            let port = (x, ports[i].y);
            let trim = side_trims[i];
            let tangent = along(corners.1, port, trim);
            if trim > 0. {
                side_segments.push(MetroSegment {
                    start: spine_end,
                    end: tangent,
                    control: Some(corners.1),
                });
            }
            side_segments.push(MetroSegment::line(tangent, port));
        }
        side_segments.extend(
            ports
                .iter()
                .enumerate()
                .filter(|(i, _)| Some(*i) != top && Some(*i) != bottom)
                .map(|(_, p)| MetroSegment::line((x, p.y), (bx, p.outer_y))),
        );
        metro_path(side_segments.iter().copied())
    } else if kind == "waterway_contact" {
        format!(
            "M {bx:.2} {:.2} L {:.2} {:.2}",
            label.1,
            2. * x - bx,
            2. * yy - label.1
        )
    } else {
        let bend = if label.2 != 0. {
            let (a, corner, z) = ((x, yy), (x + label.2, yy), (bx, label.1));
            // The shared horizontal segment must still reach the inner branches.
            if draw_bus_flow && (label.1 - yy).abs() > 0.02 {
                branch_trim = bend_trim(a, corner, z);
            }
            rounded_bend(a, corner, z, branch_trim)
        } else {
            String::new()
        };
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
            let a = y(number(&pair[0])?);
            let z = y(number(&pair[1])?);
            let path = metro_path(
                side_segments
                    .iter()
                    .filter_map(|segment| segment.clip(a.min(z), a.max(z))),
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
    if let Some([a, b, c, d]) = continuation_path {
        let first = bend_trim(a, b, c);
        let second = bend_trim(b, c, d);
        let mut phase = 0.;
        for (i, (start, end, trims)) in [
            (d, c, (0., second)),
            (c, b, (second, first)),
            (b, a, (first, 0.)),
        ]
        .into_iter()
        .enumerate()
        {
            if segment_length(start, end) > 0.02 {
                out.push(metro_flow(
                    start,
                    end,
                    trims,
                    &format!("flow-branch-way-{id}-continuation-{i}"),
                    "flow-indicator-branch",
                    phase,
                ));
                phase += segment_length(start, end);
            }
        }
    } else if side {
        for (i, p) in ports.iter().enumerate() {
            if !["inlet", "outlet"].contains(&p.role.as_str()) {
                continue;
            }
            let (a, c, d, e) = if p.role == "outlet" {
                (x, p.y, bx, p.outer_y)
            } else {
                (bx, p.outer_y, x, p.y)
            };
            let trim = side_trims.get(i).copied().unwrap_or(0.);
            out.push(metro_flow(
                (a, c),
                (d, e),
                if p.role == "outlet" {
                    (0., trim)
                } else {
                    (trim, 0.)
                },
                &format!("flow-side-stream-way-{id}-port-{i}"),
                "flow-indicator-branch flow-indicator-side-stream",
                0.,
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
            metro_flow(
                (bx, a),
                (bx, z),
                if direction == "down" {
                    spine_trims
                } else {
                    (spine_trims.1, spine_trims.0)
                },
                &format!("flow-side-stream-way-{id}-spine"),
                &format!("flow-indicator-vertical flow-{direction} flow-indicator-branch"),
                0.,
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
            (if outgoing {
                label.2.abs()
            } else {
                -diagonal_length - label.2.abs()
            })
            .rem_euclid(crate::shared_data::PAINT.pattern.pitch as f64)
        } else {
            0.
        };
        out.push(metro_flow(
            (a, c),
            (d, e),
            if outgoing {
                (branch_trim, 0.)
            } else {
                (0., branch_trim)
            },
            &format!("flow-branch-way-{id}"),
            "flow-indicator-branch",
            phase,
        ));
        if draw_bus_flow && label.2 != 0. {
            let (start, end) = if outgoing {
                (x, x + label.2)
            } else {
                (x + label.2, x)
            };
            out.push(metro_flow(
                (start, yy),
                (end, yy),
                if outgoing {
                    (0., branch_trim)
                } else {
                    (branch_trim, 0.)
                },
                &format!("flow-branch-bus-way-{id}"),
                "flow-indicator-branch",
                if outgoing {
                    0.
                } else {
                    (-label.2.abs()).rem_euclid(crate::shared_data::PAINT.pattern.pitch as f64)
                },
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
                let sign = if text(donor, "flow_direction") == "left" {
                    -1.
                } else {
                    1.
                };
                path(
                    "source-donor-line",
                    "mouth-receiver-line source-donor-line",
                    xf - sign * hf,
                    source - hf * slope,
                    xf + sign * hf,
                    source + hf * slope,
                )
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
                if !["left", "right"].contains(&direction) {
                    String::new()
                } else {
                    let sign = if direction == "left" { -1. } else { 1. };
                    diagonal_flow(
                        xf - sign * hf,
                        source - hf * slope,
                        xf + sign * hf,
                        source + hf * slope,
                        8.,
                        "flow-source-donor",
                        "flow-indicator-source-donor",
                    )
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
    crate::shared_data::label("events", kind)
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
    let instance = crate::svg_reuse::symbol_use(kind);
    if crate::svg_reuse::is_pictogram(kind) {
        return format!("<g id=\"{symbol_id}\" class=\"{css}\" transform=\"translate({x} {y:.2})\"><title>{title}</title>{instance}</g>");
    }
    format!("<title>{title}</title><g id=\"{symbol_id}\" class=\"{css}\" transform=\"translate({x} {y:.2})\">{instance}</g>")
}

fn receiver_title(kind: &str) -> &str {
    crate::shared_data::label("receivers", kind)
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
            crate::shared_data::label("legend_branches", kind),
        ));
    }
    for kind in arr(plan, "passage_kinds") {
        row += 1;
        yy = base + row as f64 * 24.;
        let kind = kind.as_str().ok_or("invalid legend passage kind")?;
        let mut area = false;
        let mut event = false;
        for passage in arr(model, "passages")
            .iter()
            .filter(|p| text(p, "kind") == kind)
        {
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
        let title = crate::shared_data::label("passages", kind);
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
            let path = format!("M 60 {} A 27.5 7 0 0 0 115 {}", raw(yy - 7.), raw(yy - 7.));
            out.push(format!(
                "<path class=\"source-waterbody-shape receiver-area\" d=\"{path}\"/>"
            ));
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
    ["lake", "pond", "reservoir", "basin", "sea", "water"].contains(&kind) && name.trim().is_empty()
}

fn water_area_event(x: f64, y: f64, id: Option<&str>) -> String {
    let id = id.map(|id| format!(" id=\"{id}\"")).unwrap_or_default();
    format!("<g{id} class=\"event-symbol event-waterbody\" transform=\"translate({x:.2} {y:.2})\">{}</g>",crate::svg_reuse::symbol_use("waterbody"))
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
        let title = crate::shared_data::label("passages", kind);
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
        let base = if kind.is_empty() {
            "Gewässer"
        } else {
            crate::shared_data::label("passages", kind)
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

#[cfg(test)]
mod continuation_tests {
    use super::*;

    #[test]
    fn continuation_uses_standard_inflow_angle_on_both_banks() {
        let main = (100., 100.);
        let slope = 30_f64.to_radians().tan();
        for x in [44., 156.] {
            for y in [20., 80., 100., 120.] {
                let side = (x, y);
                let [a, b, c, d] = continuation_points(main, side);
                assert_eq!((a, d), (main, side));
                assert!(((a.1 - b.1) / (b.0 - a.0).abs() - slope).abs() < 1e-12);
                assert!(((c.1 - d.1) / (d.0 - c.0).abs() - slope).abs() < 1e-12);
                assert!((b.0 - c.0).abs() < 1e-12 || (b.1 - c.1).abs() < 1e-12);
            }
        }
    }
}
