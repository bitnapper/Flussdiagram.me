//! Rotated metro footprints and collision search, computed from the model.
use crate::radial_svg::wrap;
use crate::river_render_plan::{
    self as common, arr, co_inflow, identity, num, present, py_repr, text, visible, Request,
};
use serde::Serialize;
use serde_json::{json, Value};

type Box4 = [f64; 4];
fn slope() -> f64 {
    30_f64.to_radians().tan()
}
pub(crate) fn text_width(s: &str) -> f64 {
    s.chars()
        .map(|c| {
            if "MW@%".contains(c) || c as u32 > 0x2fff {
                15.
            } else {
                10.
            }
        })
        .sum()
}
fn text_box(x: f64, y: f64, angle: f64, sign: i32, lines: &[String]) -> Box4 {
    let length = lines.iter().map(|s| text_width(s)).fold(0., f64::max);
    let (u0, u1) = if sign < 0 {
        (-length, 0.)
    } else {
        (0., length)
    };
    let v0 = -((lines.len() as i64 - 1) * 20) as f64 - 18.;
    let cosine = angle.to_radians().cos();
    let sine = angle.to_radians().sin();
    let corners = [(u0, v0), (u0, 6.), (u1, v0), (u1, 6.)]
        .map(|(u, v)| (x + u * cosine - v * sine, y + u * sine + v * cosine));
    [
        corners.iter().map(|p| p.0).fold(f64::INFINITY, f64::min),
        corners.iter().map(|p| p.1).fold(f64::INFINITY, f64::min),
        corners
            .iter()
            .map(|p| p.0)
            .fold(f64::NEG_INFINITY, f64::max),
        corners
            .iter()
            .map(|p| p.1)
            .fold(f64::NEG_INFINITY, f64::max),
    ]
}
fn overlaps(a: Box4, b: Box4) -> bool {
    !(a[2] + 8. <= b[0] || b[2] + 8. <= a[0] || a[3] + 8. <= b[1] || b[3] + 8. <= a[1])
}
fn line_obstacle(line: Box4, bbox: Box4) -> Option<Box4> {
    let [x1, y1, x2, y2] = line;
    let low = bbox[1] - 12.;
    let high = bbox[3] + 12.;
    let (start, end) = if y1 == y2 {
        if y1 < low || y1 > high {
            return None;
        }
        (0., 1.)
    } else {
        let a = (low - y1) / (y2 - y1);
        let b = (high - y1) / (y2 - y1);
        let start = a.min(b).max(0.);
        let end = a.max(b).min(1.);
        if start > end {
            return None;
        }
        (start, end)
    };
    let a = (x1 + (x2 - x1) * start, y1 + (y2 - y1) * start);
    let b = (x1 + (x2 - x1) * end, y1 + (y2 - y1) * end);
    Some([
        a.0.min(b.0) - 4.,
        a.1.min(b.1) - 4.,
        a.0.max(b.0) + 4.,
        a.1.max(b.1) + 4.,
    ])
}
fn label_conflicts(
    bbox: Box4,
    occupied: &[Box4],
    integer: &[bool],
    lines: &[Box4],
) -> Vec<(Box4, bool)> {
    let mut result: Vec<_> = occupied
        .iter()
        .zip(integer)
        .filter(|(b, _)| overlaps(bbox, **b))
        .map(|(b, i)| (*b, *i))
        .collect();
    for line in lines {
        if let Some(other) = line_obstacle(*line, bbox) {
            if overlaps(bbox, other) {
                result.push((other, false));
            }
        }
    }
    result
}
fn outgoing(b: &Value) -> bool {
    text(b, "kind") == "distributary"
        || (text(b, "kind") == "transfer" && text(b, "transfer_role") == "source")
}
fn source_through_owner(b: &Value, branches: &[&Value], source: &Value) -> Option<Value> {
    let eligible = |branch: &Value| {
        &branch["junction_node_id"] == source
            && !text(branch, "label").is_empty()
            && (["tributary", "distributary"].contains(&text(branch, "kind"))
                || (text(branch, "kind") == "transfer"
                    && ["source", "destination"].contains(&text(branch, "transfer_role"))))
    };
    let identity = |branch: &Value| {
        if present(&branch["relation_id"]) {
            Some(json!(["relation", branch["relation_id"]]))
        } else {
            let id = if !text(branch, "river_id").is_empty() {
                text(branch, "river_id")
            } else {
                text(branch, "wikidata_id")
            };
            if id.is_empty() {
                None
            } else {
                Some(json!(["river", id]))
            }
        }
    };
    if !eligible(b) {
        return None;
    }
    let id = identity(b)?;
    let group: Vec<_> = branches
        .iter()
        .copied()
        .filter(|branch| {
            eligible(branch)
                && identity(branch).as_ref() == Some(&id)
                && text(branch, "label") == text(b, "label")
        })
        .collect();
    let owner = group.iter().find(|branch| !outgoing(branch))?;
    let incoming_side = text(owner, "side");
    let outgoing_side = match incoming_side {
        "left" => "right",
        "right" => "left",
        _ => return None,
    };
    if !group.iter().any(|branch| outgoing(branch))
        || group.iter().any(|branch| {
            text(branch, "side")
                != if outgoing(branch) {
                    outgoing_side
                } else {
                    incoming_side
                }
        })
    {
        return None;
    }
    Some(owner["way_id"].clone())
}
fn lines(b: &Value, sign: i32) -> Result<Vec<String>, String> {
    let name = text(b, "label");
    if present(&b["side_distance_km"]) {
        return Ok(wrap(name, 36));
    }
    let km = if text(b, "kind") == "side_stream" && present(&b["rejoin_km"]) {
        format!(
            "{:.1}–{:.1} km",
            num(b, "junction_km")?,
            num(b, "rejoin_km")?
        )
    } else {
        format!("{:.1} km", num(b, "junction_km")?)
    };
    if name.chars().count() > 36 {
        let mut out = wrap(name, 36);
        out.push(km);
        Ok(out)
    } else if name.is_empty() {
        Ok(vec![km])
    } else {
        Ok(vec![if sign > 0 {
            format!("{km} — {name}")
        } else {
            format!("{name} — {km}")
        }])
    }
}
#[derive(Clone, Serialize)]
struct Label {
    key: Value,
    km: f64,
    sign: i32,
    origin_x: f64,
    length: f64,
    outgoing: bool,
    lines: Vec<String>,
    horizontal: bool,
    line_width: f64,
    outer_x: f64,
    outer_y: f64,
    x: f64,
    y: f64,
    angle: f64,
    r#box: Box4,
}
impl Label {
    fn new(
        key: Value,
        km: f64,
        sign: i32,
        origin_x: f64,
        length: f64,
        outgoing: bool,
        lines: Vec<String>,
    ) -> Self {
        Self {
            key,
            km,
            sign,
            origin_x,
            length,
            outgoing,
            lines,
            horizontal: false,
            line_width: 5.,
            outer_x: 0.,
            outer_y: 0.,
            x: 0.,
            y: 0.,
            angle: 0.,
            r#box: [0.; 4],
        }
    }
    fn position(&mut self) {
        let mut d = if self.outgoing { 1. } else { -1. };
        self.angle = if self.horizontal {
            0.
        } else if self.angle != 0. {
            self.angle
        } else {
            self.sign as f64 * d * 30.
        };
        if !self.horizontal {
            d = if self.angle * self.sign as f64 > 0. {
                1.
            } else {
                -1.
            };
        }
        let slope = self.angle.abs().to_radians().tan();
        self.outer_x = self.origin_x + self.sign as f64 * self.length;
        self.outer_y = if self.horizontal {
            0.
        } else {
            d * self.length * slope
        };
        self.x = self.outer_x + self.sign as f64 * 8.;
        self.y = self.outer_y + if self.horizontal { 0. } else { d * 8. * slope };
        self.x -= self.angle.to_radians().sin() * self.line_width / 2.;
        self.y += self.angle.to_radians().cos() * self.line_width / 2.;
        if self.horizontal && self.key[0] == "branch" {
            self.y += 26. + (self.lines.len().saturating_sub(1) * 20) as f64;
        }
        self.r#box = text_box(self.x, self.y, self.angle, self.sign, &self.lines);
    }
}
fn labels_overlap(first: &Label, second: &Label) -> bool {
    if !(first.key[0] == "branch"
        && second.key[0] == "branch"
        && first.km == second.km
        && first.sign == second.sign
        && first.outgoing == second.outgoing
        && first.origin_x != second.origin_x
        && first.angle == second.angle)
    {
        return overlaps(first.r#box, second.r#box);
    }
    let (sine, cosine) = first.angle.to_radians().sin_cos();
    let (dx, dy) = (second.x - first.x, second.y - first.y);
    let (du, dv) = (dx * cosine + dy * sine, -dx * sine + dy * cosine);
    let bounds = |label: &Label, u: f64, v: f64| {
        let width = label
            .lines
            .iter()
            .map(|line| text_width(line))
            .fold(0., f64::max);
        [
            if label.sign < 0 { u - width } else { u },
            v - (label.lines.len() as f64 - 1.) * 20. - 18.,
            if label.sign < 0 { u } else { u + width },
            v + 6.,
        ]
    };
    overlaps(bounds(first, 0., 0.), bounds(second, du, dv))
}
fn source_inflow_horizontal(model: &Value, branch: &Value, sign: i32) -> bool {
    let donor = &model["source_donor"];
    let upstream_side = if text(donor, "flow_direction") == "left" {
        1
    } else {
        -1
    };
    present(donor)
        && text(donor, "connection_kind") != "continuation"
        && branch["junction_node_id"] == model["source_node_id"]
        && ["tributary", "transfer"].contains(&text(branch, "kind"))
        && !outgoing(branch)
        && sign == upstream_side
}
pub(crate) fn source_donor_label(donor: &Value, half: f64) -> Value {
    let sign = if text(donor, "flow_direction") == "left" {
        1
    } else {
        -1
    };
    let name = if text(donor, "name").is_empty() {
        "Quellfluss"
    } else {
        text(donor, "name")
    };
    let mut label = Label::new(
        json!(["donor"]),
        0.,
        sign,
        0.,
        half,
        false,
        vec![name.into()],
    );
    label.line_width = 8.;
    label.position();
    json!(label)
}
pub(crate) struct Geometry {
    pub width: f64,
    pub x: f64,
    pub top: f64,
    pub bottom: f64,
    pub plot: f64,
    pub top_int: bool,
    pub bottom_int: bool,
    pub plot_int: bool,
    ordered: Vec<f64>,
    positions: Vec<f64>,
    prepared_top: f64,
    shift: Option<f64>,
}
impl Geometry {
    pub fn y(&self, km: f64) -> f64 {
        let result = if self.ordered.len() == 1 {
            self.prepared_top + self.plot / 2.
        } else {
            let upper = self
                .ordered
                .iter()
                .rev()
                .take_while(|&&a| a < km)
                .count()
                .max(1)
                .min(self.ordered.len() - 1);
            let index = self.ordered.len() - 1 - upper;
            let low = self.ordered[index + 1];
            let high = self.ordered[index];
            let fraction = (km - low) / (high - low);
            self.positions[index + 1]
                + fraction * (self.positions[index] - self.positions[index + 1])
        };
        self.shift.map_or(result, |s| result + s)
    }
}
fn side(b: &Value, fallback: i32) -> i32 {
    match text(b, "side") {
        "left" => -1,
        "right" => 1,
        _ => fallback,
    }
}
fn mapping(v: &Value) -> Vec<(Value, Value)> {
    v.as_array()
        .unwrap()
        .iter()
        .map(|p| (p[0].clone(), p[1].clone()))
        .collect()
}
fn get_number(map: &[(Value, Value)], key: &Value) -> Result<f64, String> {
    map.iter()
        .find(|(k, _)| k == key)
        .and_then(|(_, v)| v.as_f64())
        .ok_or_else(|| format!("missing metro label key {key}"))
}
fn set(map: &mut Vec<(Value, Value)>, key: Value, value: Value) {
    if let Some((_, v)) = map.iter_mut().find(|(k, _)| *k == key) {
        *v = value;
    } else {
        map.push((key, value));
    }
}
fn passage_title(kind: &str) -> &str {
    crate::shared_data::label("passages", kind)
}
pub(crate) fn run(r: &Request) -> Result<Value, String> {
    let mut base_r = r.clone();
    base_r.layout["diagonal"] = json!(false);
    let base = common::run_request(&base_r, None)?;
    let m = &r.model;
    let all_b = arr(m, "branches");
    let all_e = arr(m, "events");
    let passages = arr(m, "passages");
    let vb: Vec<_> = base["visible_branches"]
        .as_array()
        .unwrap()
        .iter()
        .map(|i| all_b[i.as_u64().unwrap() as usize])
        .collect();
    let ve: Vec<_> = base["visible_events"]
        .as_array()
        .unwrap()
        .iter()
        .map(|i| all_e[i.as_u64().unwrap() as usize])
        .collect();
    let continuations: Vec<_> = vb
        .iter()
        .map(|branch| {
            let relation = &branch["relation_id"];
            let upstream = arr(branch, "path_node_ids").first().copied();
            if text(branch, "kind") != "tributary" || relation.is_null() || upstream.is_none() {
                return None;
            }
            let mut matches = vb
                .iter()
                .enumerate()
                .filter(|(_, parent)| {
                    text(parent, "kind") == "side_stream" && present(&parent["rejoin_km"])
                })
                .flat_map(|(index, parent)| {
                    arr(parent, "side_tributaries")
                        .into_iter()
                        .map(move |child| (index, child))
                })
                .filter(|(_, child)| {
                    text(child, "kind") == "tributary"
                        && &child["relation_id"] == relation
                        && upstream == Some(&child["junction_node_id"])
                        && child["side_route_index"].is_null()
                        && visible(child, r)
                });
            let target = matches.next();
            target.filter(|_| matches.next().is_none())
        })
        .collect();
    let main = num(m, "main_length_km")?;
    let branch_length = num(&r.layout, "branch_length")?;
    let half = num(&r.layout, "mouth_receiver_half_width")?;
    let mut water_spans = Vec::new();
    for placement in arr(&base, "passage_placements") {
        let passage = passages[placement["passage_index"].as_u64().unwrap() as usize];
        let kind = text(passage, "kind");
        if ["lake", "pond", "reservoir", "basin", "sea", "water"].contains(&kind)
            && !crate::river_svg::unnamed_water_area(kind, text(passage, "label"))
        {
            water_spans.push((
                num(passage, "downstream_km")?,
                num(passage, "upstream_km")?,
                num(placement, "width")? / 2.,
            ));
        }
    }
    let mut labels = Vec::<Label>::new();
    let mut coincident_connections =
        std::collections::BTreeMap::<(String, i32, bool), Vec<usize>>::new();
    let mut side_stream_ports = std::collections::BTreeSet::new();
    for (index, b) in vb.iter().enumerate() {
        if text(b, "kind") != "side_stream" || !present(&b["rejoin_km"]) {
            continue;
        }
        let sign = side(b, if index % 2 == 0 { -1 } else { 1 });
        let ports = arr(b, "connections");
        if ports.is_empty() {
            if num(b, "junction_km")? > num(b, "rejoin_km")? {
                side_stream_ports.insert((b["junction_node_id"].to_string(), sign, true));
                side_stream_ports.insert((b["rejoin_node_id"].to_string(), sign, false));
            }
            continue;
        }
        for port in ports {
            let role = text(port, "role");
            if present(&port["node_id"]) && matches!(role, "outlet" | "inlet") {
                side_stream_ports.insert((port["node_id"].to_string(), sign, role == "outlet"));
            }
        }
    }
    let mut fallback = -1;
    for (index, b) in vb.iter().enumerate() {
        let sign = side(b, fallback);
        fallback *= -1;
        let side_stream = text(b, "kind") == "side_stream" && present(&b["rejoin_km"]);
        let mut km = num(b, "junction_km")?;
        if side_stream {
            km = km.max(num(b, "rejoin_km")?);
            for c in arr(b, "connections") {
                km = km.max(num(c, "km")?);
            }
        }
        let owner = source_through_owner(b, &vb, &m["source_node_id"]);
        let through = owner.is_some();
        let source = b["junction_node_id"] == m["source_node_id"]
            && !side_stream
            && !outgoing(b)
            && !through;
        let mut length = if source {
            branch_length.min(28.)
        } else {
            branch_length
        };
        if !source && !side_stream {
            let water_half_width = water_spans
                .iter()
                .filter(|(low, high, _)| *low <= km && km <= *high)
                .map(|(_, _, half)| *half)
                .fold(0., f64::max);
            if water_half_width > 0. {
                length = (length * 1.5).max(water_half_width + length / 2.);
            }
        }
        let mut label = Label::new(
            json!(["branch", b["way_id"]]),
            km,
            sign,
            0.,
            length,
            side_stream || outgoing(b),
            if (text(b, "kind") == "side_stream" && text(b, "label").is_empty() && !r.debug)
                || (through && owner.as_ref() != Some(&b["way_id"]))
                || continuations[index].is_some()
            {
                Vec::new()
            } else {
                lines(b, sign)?
            },
        );
        if source {
            label.horizontal = source_inflow_horizontal(m, b, sign);
        }
        // Lead a separate branch past the spine before turning it. Giving both
        // branches the same diagonal otherwise paints one on top of the other.
        if !side_stream
            && !through
            && text(b, "kind") != "waterway_contact"
            && side_stream_ports.contains(&(b["junction_node_id"].to_string(), sign, outgoing(b)))
        {
            label.origin_x = sign as f64 * (branch_length + 12.);
        }
        if !side_stream
            && !through
            && text(b, "kind") != "waterway_contact"
            && !label.lines.is_empty()
        {
            coincident_connections
                .entry((
                    format!("{}:{km:?}", b["junction_node_id"]),
                    sign,
                    outgoing(b),
                ))
                .or_default()
                .push(labels.len());
        }
        labels.push(label);
        for child in arr(b, "side_tributaries") {
            if !visible(child, r) {
                continue;
            }
            let offset = if present(&child["side_route_index"]) {
                22. + num(child, "side_route_index")? * 8.
            } else {
                0.
            };
            labels.push(Label::new(
                json!(["side_tributary", b["way_id"], child["way_id"]]),
                num(child, "junction_km")?,
                sign,
                sign as f64 * (branch_length + offset),
                if present(&child["side_route_index"]) {
                    20.
                } else {
                    30.
                },
                outgoing(child),
                lines(child, sign)?,
            ));
        }
    }
    for group in coincident_connections
        .values()
        .filter(|group| group.len() > 1)
    {
        let height = group
            .iter()
            .map(|&i| (labels[i].lines.len() as f64 - 1.) * 20. + 24.)
            .fold(0., f64::max);
        let step = (height + 8.) / 30_f64.to_radians().sin();
        for (index, &i) in group.iter().enumerate().skip(1) {
            labels[i].origin_x += labels[i].sign as f64 * index as f64 * step;
        }
    }
    for l in &mut labels {
        l.position();
    }
    let padding = labels
        .iter()
        .filter(|l| !l.lines.is_empty() && l.km >= main)
        .map(|l| -l.r#box[1])
        .fold(0., f64::max);
    let original_top = num(&base, "top")? + padding;
    let original_plot = num(&base, "plot")?;
    let anchors = common::anchors(r, &vb, &ve, &passages, main)?;
    let original_y = |km| {
        common::original_y(
            km,
            original_top,
            original_plot,
            main.max(0.001),
            &anchors,
            &r.vertical_scale,
        )
    };
    for i in 0..labels.len() {
        labels[i].position();
        if labels[i].lines.is_empty() {
            continue;
        }
        while labels[..i].iter().any(|other| {
            !other.lines.is_empty() && other.km == labels[i].km && labels_overlap(&labels[i], other)
        }) {
            labels[i].length += 12.;
            labels[i].position();
        }
    }
    let mut ordered = anchors.clone();
    ordered.extend(labels.iter().map(|l| l.km));
    ordered.sort_by(|a, b| b.total_cmp(a));
    ordered.dedup_by(|a, b| *a == *b);
    let extent = |km: f64| {
        let row: Vec<_> = labels
            .iter()
            .filter(|l| !l.lines.is_empty() && l.km == km)
            .collect();
        if row.is_empty() {
            (18., 18., true, true)
        } else {
            let up = -row.iter().map(|l| l.r#box[1]).fold(f64::INFINITY, f64::min);
            let down = row
                .iter()
                .map(|l| l.r#box[3])
                .fold(f64::NEG_INFINITY, f64::max);
            (18_f64.max(up), 18_f64.max(down), up <= 18., down <= 18.)
        }
    };
    let (up, _, up_int, _) = extent(ordered[0]);
    let mut top = original_top;
    let mut top_int = padding == 0.;
    if up + 24. > top {
        top = up + 24.;
        top_int = up_int;
    }
    let mut positions = vec![top];
    let mut positions_int = top_int;
    for pair in ordered.windows(2) {
        let original_gap = original_y(pair[1]) - original_y(pair[0]);
        let upper = extent(pair[0]);
        let lower = extent(pair[1]);
        let footprint_gap = upper.1 + lower.0 + 24.;
        let gap = original_gap.max(54.).max(footprint_gap);
        // Python max retains the first equal operand and its int/float type.
        let gap_int = if original_gap >= 54. && original_gap >= footprint_gap {
            false
        } else if 54. >= footprint_gap {
            true
        } else {
            upper.3 && lower.2
        };
        positions_int &= gap_int;
        positions.push(positions.last().unwrap() + gap);
    }
    let span = positions.last().unwrap() - top;
    let plot = original_plot.max(span);
    let plot_int = original_plot >= span || (positions_int && top_int);
    if positions.len() > 1 && span < plot {
        let factor = plot / span;
        for p in &mut positions {
            *p = top + (*p - top) * factor;
        }
    }
    let prepared_top = top;
    let mut terminals = Vec::<(Box4, f64, bool)>::new();
    let receiver = &m["mouth_receiver"];
    if present(receiver)
        && !text(receiver, "name").is_empty()
        && (text(receiver, "connection_kind") == "continuation"
            || !["lake", "pond", "reservoir", "basin", "sea", "water"]
                .contains(&text(receiver, "kind")))
    {
        let sign = if text(receiver, "bank") == "right" {
            -1
        } else {
            1
        };
        let mut l = Label::new(
            json!(["receiver"]),
            0.,
            sign,
            0.,
            half,
            true,
            vec![text(receiver, "name").into()],
        );
        l.line_width = 8.;
        l.position();
        terminals.push((
            if text(receiver, "connection_kind") == "continuation" {
                [0., 0., 20. + text_width(text(receiver, "name")), 50.]
            } else {
                l.r#box
            },
            0.,
            text(receiver, "connection_kind") == "continuation",
        ));
        if let Some(i) = co_inflow(m, &all_b) {
            let mut l = Label::new(
                json!(["co_inflow"]),
                0.,
                -sign,
                0.,
                half,
                false,
                vec![text(all_b[i], "label").into()],
            );
            l.position();
            terminals.push((l.r#box, 0., false));
        }
    }
    let source_branches = arr(m, "source_branches");
    let mut shift = None;
    if !source_branches.is_empty() {
        let longest = source_branches
            .iter()
            .map(|b| text_width(text(b, "name")))
            .fold(0., f64::max);
        let span =
            (branch_length + 35.).max((longest + 16.) * (source_branches.len() - 1) as f64 / 2.);
        let radius = span + longest / 2.;
        terminals.push(([-radius, -span * slope() - 30., radius, 0.], main, false));
        let amount = (span * slope() + 25. - 80.).max(0.);
        top += amount;
        if amount > 0. {
            top_int = false;
        }
        shift = Some(amount);
    }
    if present(&m["source_waterbody"]) {
        let radius = (half + 6.).max(text_width(text(&m["source_waterbody"], "name")) / 2.);
        terminals.push(([-radius, -48., radius, 12.], main, radius == half + 6.));
    }
    let donor = &m["source_donor"];
    if present(donor) {
        let bbox = if text(donor, "connection_kind") == "continuation" {
            let name = if text(donor, "name").is_empty() {
                "Quellgewässer"
            } else {
                text(donor, "name")
            };
            [
                0.,
                -40.,
                20. + text_width(&format!("{name} — {main:.1} km")),
                0.,
            ]
        } else {
            serde_json::from_value::<Box4>(source_donor_label(donor, half)["box"].clone())
                .map_err(|e| e.to_string())?
        };
        let x_int = text(donor, "connection_kind") == "continuation";
        terminals.push((bbox, main, x_int));
        if !x_int {
            let extra = (-bbox[1] + 24. - top).max(0.);
            top += extra;
            if extra > 0. {
                top_int = false;
            }
            shift = Some(shift.unwrap_or(0.) + extra);
        }
    }
    let all_boxes: Vec<_> = labels
        .iter()
        .filter(|l| !l.lines.is_empty())
        .map(|l| l.r#box)
        .chain(terminals.iter().map(|(b, _, _)| *b))
        .collect();
    let left = all_boxes
        .iter()
        .map(|b| -b[0] + 24.)
        .fold(num(&r.layout, "main_x")?, f64::max);
    let right = all_boxes.iter().map(|b| b[2] + 24.).fold(
        num(&r.layout, "width")? - num(&r.layout, "main_x")?,
        f64::max,
    );
    let x = left.ceil();
    let width = (left + right).ceil();
    let mut bottom = num(&base, "bottom")?;
    let mut bottom_int = true;
    for value in labels
        .iter()
        .filter(|l| !l.lines.is_empty() && l.km <= 0.)
        .map(|l| l.r#box[3] + 24.)
        .chain(
            terminals
                .iter()
                .filter(|(_, km, _)| *km == 0.)
                .map(|(b, _, _)| b[3] + 24.),
        )
    {
        if value > bottom {
            bottom = value;
            bottom_int = false;
        }
    }
    let mut geometry = Geometry {
        width,
        x,
        top,
        bottom,
        plot,
        top_int,
        bottom_int,
        plot_int,
        ordered,
        positions,
        prepared_top,
        shift,
    };
    for l in &mut labels {
        let y = geometry.y(l.km);
        l.outer_x += x;
        l.outer_y += y;
        l.x += x;
        l.y += y;
        l.r#box = text_box(l.x, l.y, l.angle, l.sign, &l.lines);
    }
    // Python dictionaries retain first insertion order but the last value.
    let mut finalized = Vec::<Label>::new();
    for l in labels {
        if let Some(i) = finalized.iter().position(|a| a.key == l.key) {
            finalized[i] = l;
        } else {
            finalized.push(l);
        }
    }
    let mut result = common::run_request(&base_r, Some(&geometry))?;
    let signs = mapping(&result["branch_signs"]);
    let mut event_sides = mapping(&result["event_label_sides"]);
    let water_offsets = mapping(&result["event_label_offsets"]);
    let mut flex = mapping(&result["flexible_label_sides"]);
    let mut label_positions = mapping(&result["label_positions"]);
    let mut occupied: Vec<_> = finalized
        .iter()
        .filter(|l| !l.lines.is_empty())
        .map(|l| l.r#box)
        .collect();
    let mut occupied_int = vec![false; occupied.len()];
    for p in result["passage_placements"].as_array().unwrap() {
        let passage = passages[p["passage_index"].as_u64().unwrap() as usize];
        if ["lake", "pond", "reservoir", "basin", "sea", "water"].contains(&text(passage, "kind"))
            && !crate::river_svg::unnamed_water_area(text(passage, "kind"), text(passage, "label"))
        {
            let half = num(p, "width")? / 2.;
            occupied.push([x - half, num(p, "top_y")?, x + half, num(p, "bottom_y")?]);
            occupied_int.push(false);
        }
    }
    let movable_receiver = present(receiver)
        && !text(receiver, "name").is_empty()
        && text(receiver, "connection_kind") == "continuation";
    for (index, (b, km, x_int)) in terminals.iter().enumerate() {
        if index == 0 && movable_receiver {
            continue;
        }
        let y = geometry.y(*km);
        occupied.push([b[0] + x, b[1] + y, b[2] + x, b[3] + y]);
        occupied_int.push(*x_int);
    }
    for b in &vb {
        if text(b, "kind") == "side_stream" && present(&b["rejoin_km"]) {
            let sign = get_number(&signs, &b["way_id"])?;
            let bx = x + sign * branch_length;
            let a = geometry.y(num(b, "junction_km")?);
            let z = geometry.y(num(b, "rejoin_km")?);
            let low = a.min(z);
            let high = a.max(z);
            occupied.push([bx - 6., low, bx + 6., high]);
            occupied_int.push(true);
            for i in 0..arr(b, "side_paths").len() {
                let rx = bx + sign * (22. + i as f64 * 8.);
                occupied.push([rx - 6., low, rx + 6., high]);
                occupied_int.push(true);
            }
        }
    }
    let mut line_obstacles = Vec::<Box4>::new();
    for l in &finalized {
        let ox = x + l.origin_x;
        let oy = geometry.y(l.km);
        if l.key[0] == "branch" && ox != x {
            line_obstacles.push([x, oy, ox, oy]);
        }
        line_obstacles.push([ox, oy, l.outer_x, l.outer_y]);
    }
    let mut offsets = Vec::<(Value, Value)>::new();
    let mut event_lines = Vec::<(Value, Value)>::new();
    let mut label_xs = Vec::<(Value, Value)>::new();
    let mut flat = Vec::<(Value, f64, i32, Vec<String>, bool)>::new();
    let mut flat_alternatives = Vec::<(Value, f64, i32, Vec<String>)>::new();
    for e in &ve {
        let id = identity(e);
        let key = json!(["event", id]);
        let mut sign = get_number(&event_sides, &id)? as i32;
        let km = num(e, "km")?;
        let mut offset = if (present(&m["source_donor"]) || present(&m["source_waterbody"]))
            && text(e, "kind") == "source"
        {
            half + 16.
        } else {
            24.
        };
        if let Ok(water_offset) = get_number(&water_offsets, &id) {
            offset = offset.max(water_offset);
        }
        let (mut blocked, mut alternate_blocked) = (false, false);
        let mut alternate_offset = offset;
        for b in &vb {
            if text(b, "kind") != "side_stream" || !present(&b["rejoin_km"]) {
                continue;
            }
            let a = num(b, "junction_km")?;
            let z = num(b, "rejoin_km")?;
            let (mut low, mut high) = (a.min(z), a.max(z));
            for port in arr(b, "connections") {
                let port_km = num(port, "km")?;
                low = low.min(port_km);
                high = high.max(port_km);
            }
            if low <= km && km <= high {
                let paths = arr(b, "side_paths").len();
                let branch_offset = branch_length
                    + 18.
                    + if paths > 0 {
                        22. + (paths - 1) as f64 * 8.
                    } else {
                        0.
                    };
                if get_number(&signs, &b["way_id"])? == sign as f64 {
                    blocked = true;
                    offset = offset.max(branch_offset);
                } else {
                    alternate_blocked = true;
                    alternate_offset = alternate_offset.max(branch_offset);
                }
            }
        }
        // Prefer the side without a parallel route, even when the far side
        // of the route has enough room for the label.
        if text(e, "kind") != "mouth" && blocked && !alternate_blocked {
            sign = -sign;
            std::mem::swap(&mut offset, &mut alternate_offset);
            set(&mut event_sides, id.clone(), json!(sign));
        }
        set(&mut offsets, id.clone(), json!(offset as i64));
        let name = text(e, "label");
        let mut line = if name.is_empty() {
            format!("{km:.1} km")
        } else if sign < 0 {
            format!("{name} — {km:.1} km")
        } else {
            format!("{km:.1} km — {name}")
        };
        if result["shared_event_km"].as_array().unwrap().contains(&id) {
            line = name.into();
            if line.is_empty() {
                continue;
            }
        }
        set(
            &mut label_positions,
            key.clone(),
            json!(geometry.y(km) + 5.),
        );
        if text(e, "kind") != "mouth"
            && !result["shared_event_km"].as_array().unwrap().contains(&id)
        {
            let alternate_line = if name.is_empty() {
                line.clone()
            } else if sign < 0 {
                format!("{km:.1} km — {name}")
            } else {
                format!("{name} — {km:.1} km")
            };
            flat_alternatives.push((
                key.clone(),
                x - sign as f64 * alternate_offset,
                -sign,
                vec![alternate_line],
            ));
        }
        flat.push((key, x + sign as f64 * offset, sign, vec![line], true));
    }
    if movable_receiver {
        let key = json!(["receiver"]);
        let lines = vec![text(receiver, "name").to_owned()];
        set(
            &mut label_positions,
            key.clone(),
            json!(geometry.y(0.) + 38.),
        );
        flat.push((key.clone(), x + 20., 1, lines.clone(), true));
        flat_alternatives.push((key, x - 20., -1, lines));
    }
    for p in result["passage_placements"].as_array().unwrap() {
        let passage = passages[p["passage_index"].as_u64().unwrap() as usize];
        if crate::river_svg::unnamed_water_area(text(passage, "kind"), text(passage, "label")) {
            continue;
        }
        let key = json!(["passage", p["key"]]);
        let mut sign = get_number(&flex, &key)? as i32;
        let standard_offset = num(p, "width")? / 2. + 12.;
        let mut offset = if present(&p["label_offset"]) {
            num(p, "label_offset")?
        } else {
            standard_offset
        };
        let mut integer_offset = p["label_offset"].as_i64().is_some();
        let name = if text(passage, "label").is_empty() {
            passage_title(text(passage, "kind"))
        } else {
            text(passage, "label")
        };
        let lines = vec![name.into()];
        if ["lake", "pond", "reservoir", "basin", "sea", "water"].contains(&text(passage, "kind")) {
            let desired = num(p, "desired_label_y")?;
            set(&mut label_positions, key.clone(), json!(desired));
            let preferred = text_box(x + sign as f64 * offset, desired, 0., sign, &lines);
            let alternate = text_box(
                x - sign as f64 * standard_offset,
                desired,
                0.,
                -sign,
                &lines,
            );
            if !label_conflicts(preferred, &occupied, &occupied_int, &line_obstacles).is_empty()
                && alternate[0] >= 16.
                && alternate[2] <= width - 16.
                && label_conflicts(alternate, &occupied, &occupied_int, &line_obstacles).is_empty()
            {
                sign = -sign;
                offset = standard_offset;
                integer_offset = false;
                set(&mut flex, key.clone(), json!(sign));
            }
        }
        if ["lake", "pond", "reservoir", "basin", "sea", "water"].contains(&text(passage, "kind")) {
            flat_alternatives.push((
                key.clone(),
                x - sign as f64 * standard_offset,
                -sign,
                lines.clone(),
            ));
        }
        flat.push((key, x + sign as f64 * offset, sign, lines, integer_offset));
    }
    for b in &vb {
        let sign = get_number(&signs, &b["way_id"])? as i32;
        for e in arr(b, "side_events") {
            let id = identity(e);
            let key = json!(["side_event", b["way_id"], id[0], id[1]]);
            if !label_positions.iter().any(|(k, _)| *k == key) {
                continue;
            }
            let offset = if present(&e["side_route_index"]) {
                22. + num(e, "side_route_index")? * 8.
            } else {
                0.
            };
            let name = crate::river_document::strip(text(e, "label"));
            set(
                &mut label_positions,
                key.clone(),
                json!(geometry.y(num(e, "km")?) + 5.),
            );
            flat.push((
                key,
                x + sign as f64 * (branch_length + offset + 18.),
                sign,
                vec![name.into()],
                true,
            ));
        }
    }
    flat.sort_by(|a, b| {
        get_number(&label_positions, &a.0)
            .unwrap_or(top)
            .total_cmp(&get_number(&label_positions, &b.0).unwrap_or(top))
            .then_with(|| py_repr(&a.0).cmp(&py_repr(&b.0)))
    });
    for (key, mut label_x, mut sign, mut lines, mut initial_int) in flat {
        let desired = get_number(&label_positions, &key)?;
        if let Some((_, alternate_x, alternate_sign, alternate_lines)) = flat_alternatives
            .iter()
            .find(|(label_key, _, _, _)| *label_key == key)
        {
            let preferred_box = text_box(label_x, desired, 0., sign, &lines);
            let alternate_box =
                text_box(*alternate_x, desired, 0., *alternate_sign, alternate_lines);
            if !label_conflicts(preferred_box, &occupied, &occupied_int, &line_obstacles).is_empty()
                && 16. <= alternate_box[0]
                && alternate_box[2] <= width - 16.
                && label_conflicts(alternate_box, &occupied, &occupied_int, &line_obstacles)
                    .is_empty()
            {
                label_x = *alternate_x;
                sign = *alternate_sign;
                lines = alternate_lines.clone();
                if key[0] == "event" {
                    set(&mut event_sides, key[1].clone(), json!(sign));
                } else if key[0] == "passage" {
                    set(&mut flex, key.clone(), json!(sign));
                    initial_int = false;
                }
            }
        }
        let mut distance = 0.;
        loop {
            let candidates = if distance == 0. {
                vec![desired]
            } else {
                vec![desired + distance, desired - distance]
            };
            let mut found = false;
            for baseline in candidates {
                if baseline < top - 16. || baseline > top + plot + geometry.bottom - 24. {
                    continue;
                }
                let mut candidate_x = label_x;
                let mut candidate_int = initial_int;
                let mut actual_lines = lines.clone();
                let mut bbox = [0.; 4];
                let mut conflicts = Vec::new();
                for _ in 0..=occupied.len() + line_obstacles.len() {
                    actual_lines = lines.clone();
                    if key[0] == "event" {
                        let available = if sign < 0 {
                            candidate_x - 16.
                        } else {
                            width - candidate_x - 16.
                        };
                        let mut characters = ((available / 10.) as isize).max(8) as usize;
                        loop {
                            actual_lines.clear();
                            for line in &lines {
                                if let Some((first, second)) = line.split_once(" — ") {
                                    if text_width(line) > available {
                                        actual_lines
                                            .extend(wrap(&format!("{first} —"), characters));
                                        actual_lines.extend(wrap(second, characters));
                                        continue;
                                    }
                                }
                                actual_lines.extend(wrap(line, characters));
                            }
                            if characters == 8
                                || actual_lines
                                    .iter()
                                    .all(|line| text_width(line) <= available)
                            {
                                break;
                            }
                            characters -= 1;
                        }
                    }
                    bbox = text_box(candidate_x, baseline, 0., sign, &actual_lines);
                    conflicts = label_conflicts(bbox, &occupied, &occupied_int, &line_obstacles);
                    if conflicts.is_empty() {
                        break;
                    }
                    let edge_index = if sign > 0 { 2 } else { 0 };
                    let mut selected = conflicts[0];
                    for other in &conflicts[1..] {
                        if (sign > 0 && other.0[edge_index] > selected.0[edge_index])
                            || (sign < 0 && other.0[edge_index] < selected.0[edge_index])
                        {
                            selected = *other;
                        }
                    }
                    candidate_int = selected.1;
                    candidate_x = selected.0[edge_index] + if sign > 0 { 9. } else { -9. };
                }
                if bbox[0] >= 16. && bbox[2] <= width - 16. && conflicts.is_empty() {
                    set(&mut label_positions, key.clone(), json!(baseline));
                    set(
                        &mut label_xs,
                        key.clone(),
                        if candidate_int {
                            json!(candidate_x as i64)
                        } else {
                            json!(candidate_x)
                        },
                    );
                    if key[0] == "event" {
                        set(
                            &mut offsets,
                            key[1].clone(),
                            if candidate_int {
                                json!((candidate_x - x).abs() as i64)
                            } else {
                                json!((candidate_x - x).abs())
                            },
                        );
                        set(&mut event_lines, key[1].clone(), json!(actual_lines));
                    }
                    occupied.push(bbox);
                    occupied_int.push(false);
                    found = true;
                    break;
                }
            }
            if found {
                break;
            }
            distance += 18.;
            if distance > plot + geometry.bottom + 100. {
                let baseline = occupied.iter().map(|b| b[3]).fold(top + plot, f64::max) + 26.;
                set(&mut label_positions, key.clone(), json!(baseline));
                occupied.push(text_box(label_x, baseline, 0., sign, &lines));
                occupied_int.push(false);
                let bottom = baseline - top - plot + 40.;
                if bottom > geometry.bottom {
                    geometry.bottom = bottom;
                    geometry.bottom_int = false;
                }
                break;
            }
        }
    }
    let dimension = |v: f64, int: bool| if int { json!(v as i64) } else { json!(v) };
    result["bottom"] = dimension(geometry.bottom, geometry.bottom_int);
    result["height"] = dimension(
        top + plot + geometry.bottom,
        geometry.top_int && geometry.plot_int && geometry.bottom_int,
    );
    result["branch_geometry"] = json!(vb
        .iter()
        .zip(&continuations)
        .map(|(b, continuation)| {
            let label = finalized
                .iter()
                .find(|l| l.key == json!(["branch", b["way_id"]]))
                .ok_or("missing native branch label")?;
            let endpoint = if let Some((parent, child)) = continuation {
                let sign = get_number(&signs, &vb[*parent]["way_id"])?;
                (
                    x + sign * branch_length,
                    geometry.y(num(child, "junction_km")?),
                    0.,
                )
            } else {
                (label.outer_x, label.outer_y, label.origin_x)
            };
            let lines = crate::river_svg::metro_branch(
                b,
                &r.layout,
                (x, get_number(&signs, &b["way_id"])?),
                endpoint,
                continuation.is_some(),
                !finalized.iter().any(|other| {
                    other.key[0] == "branch"
                        && other.km == label.km
                        && other.sign == label.sign
                        && other.outgoing == label.outgoing
                        && other.origin_x.abs() > label.origin_x.abs()
                }),
                &|km| geometry.y(km),
            )?;
            Ok(json!([b["way_id"], lines]))
        })
        .collect::<Result<Vec<_>, String>>()?);
    result["label_positions"] = json!(label_positions);
    result["flexible_label_sides"] = json!(flex);
    let mut children = Vec::new();
    for parent in result["side_route_geometry"].as_array().unwrap() {
        let index = parent[0].as_u64().unwrap() as usize;
        let b = &r.model["branches"][index];
        let sign = get_number(&signs, &b["way_id"])? as i64;
        let bx = x + sign as f64 * num(&r.layout, "branch_length")?;
        for (ci, child) in arr(b, "side_tributaries").iter().enumerate() {
            if !visible(child, r) {
                continue;
            }
            let label = finalized
                .iter()
                .find(|l| l.key == json!(["side_tributary", b["way_id"], child["way_id"]]))
                .ok_or("missing native child label")?;
            let attachment =
                crate::river_svg::side_child_attachment(child, bx, sign as f64, &parent[2])?;
            let lines = crate::river_svg::side_tributary_geometry(
                child,
                attachment,
                sign,
                geometry.y(num(child, "junction_km")?),
                Some((label.outer_x, label.outer_y)),
            )?;
            children.push(json!([index, ci, lines]));
        }
    }
    result["side_tributary_geometry"] = json!(children);
    result["metro_labels"] = json!(finalized);
    result["event_label_sides"] = json!(event_sides);
    result["event_label_offsets"] = json!(offsets);
    result["event_label_lines"] = json!(event_lines);
    result["label_x_positions"] = json!(label_xs);
    result["passage_interactions"] = crate::river_svg::passage_interactions(&r.model, &result)?;
    result["passage_labels"] = crate::river_svg::passage_labels(&r.model, &result, r.debug)?;
    result["passage_containers"] = crate::river_svg::passage_containers(&r.model, &result)?;
    result["event_annotations"] =
        crate::river_svg::event_annotations(&r.model, &r.layout, &result, r.debug, |km| {
            geometry.y(km)
        })?;
    result["event_containers"] = crate::river_svg::event_containers(&r.model, &result)?;
    Ok(result)
}
