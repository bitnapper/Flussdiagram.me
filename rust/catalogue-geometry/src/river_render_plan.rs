//! Common visibility, kilometre geometry and compact/wide label planning.
//! Input contains the neutral model and rendering options, never Python layout.
use serde::Deserialize;
use serde_json::{json, Value};
use std::collections::BTreeMap;

#[derive(Clone, Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Request {
    pub(crate) schema_version: u32,
    pub(crate) model: Value,
    pub(crate) layout: Value,
    pub(crate) debug: bool,
    pub(crate) embedded: bool,
    pub(crate) legend: bool,
    pub(crate) show_unnamed_tributaries: bool,
    pub(crate) show_fish_passes: bool,
    pub(crate) vertical_scale: String,
    pub(crate) y_queries: Vec<f64>,
}
pub(crate) fn arr<'a>(v: &'a Value, k: &str) -> Vec<&'a Value> {
    v[k].as_array()
        .map(|a| a.iter().collect())
        .unwrap_or_default()
}
pub(crate) fn text<'a>(v: &'a Value, k: &str) -> &'a str {
    v[k].as_str().unwrap_or("")
}
pub(crate) fn num(v: &Value, k: &str) -> Result<f64, String> {
    v[k].as_f64()
        .filter(|n| n.is_finite())
        .ok_or_else(|| format!("invalid render-plan number: {k}"))
}
pub(crate) fn present(v: &Value) -> bool {
    !v.is_null()
}
pub(crate) fn visible(b: &Value, r: &Request) -> bool {
    if text(b, "waterway_type") == "fish_pass" {
        r.show_fish_passes
    } else {
        text(b, "kind") != "tributary" || !text(b, "label").is_empty() || r.show_unnamed_tributaries
    }
}
pub(crate) fn identity(e: &Value) -> Value {
    json!([
        if text(e, "object_type").is_empty() {
            "node"
        } else {
            text(e, "object_type")
        },
        if present(&e["osm_id"]) {
            &e["osm_id"]
        } else {
            &e["node_id"]
        }
    ])
}
fn contains_way(b: &Value, id: &Value) -> bool {
    let ways = arr(b, "way_ids");
    if ways.is_empty() {
        &b["way_id"] == id
    } else {
        ways.contains(&id)
    }
}
fn receiver_branch(m: &Value, b: &Value) -> bool {
    let receiver = &m["mouth_receiver"];
    present(receiver)
        && text(receiver, "object_type") == "way"
        && text(b, "kind") == "transfer"
        && text(b, "transfer_role") == "source"
        && b["junction_node_id"] == m["mouth_node_id"]
        && arr(b, "path_node_ids").first() == Some(&&m["mouth_node_id"])
        && contains_way(b, &receiver["osm_id"])
}
fn donor_branch(m: &Value, b: &Value) -> bool {
    let donor = &m["source_donor"];
    present(donor)
        && text(donor, "connection_kind") == "continuation"
        && text(donor, "object_type") == "way"
        && b["junction_node_id"] == m["source_node_id"]
        && contains_way(b, &donor["osm_id"])
}
pub(crate) fn co_inflow(m: &Value, branches: &[&Value]) -> Option<usize> {
    let rec = &m["mouth_receiver"];
    if !present(rec)
        || text(rec, "object_type") != "way"
        || ["lake", "pond", "reservoir", "basin", "sea", "water"].contains(&text(rec, "kind"))
    {
        return None;
    }
    let out = branches.iter().filter(|b| receiver_branch(m, b)).count();
    let incoming: Vec<_> = branches
        .iter()
        .enumerate()
        .filter(|(_, b)| {
            text(b, "kind") == "transfer"
                && text(b, "transfer_role") == "destination"
                && b["junction_node_id"] == m["mouth_node_id"]
                && arr(b, "path_node_ids").last() == Some(&&m["mouth_node_id"])
                && !text(b, "label").is_empty()
        })
        .map(|(i, _)| i)
        .collect();
    if out == 1 && incoming.len() == 1 {
        Some(incoming[0])
    } else {
        None
    }
}
fn sign(b: &Value, fallback: i32) -> i32 {
    match text(b, "side") {
        "left" => -1,
        "right" => 1,
        _ => fallback,
    }
}
fn unique_kinds(items: &[&Value], branches: bool) -> Vec<String> {
    let mut out = Vec::new();
    for item in items {
        let k = if branches && text(item, "waterway_type") == "fish_pass" {
            "fish_pass"
        } else {
            text(item, "kind")
        };
        if !out.iter().any(|s| s == k) {
            out.push(k.to_string());
        }
    }
    out
}
// The keys consist of model IDs, object types and fixed role names. Preserve
// Python's tuple repr for its documented lexicographic tie ordering.
pub(crate) fn py_repr(v: &Value) -> String {
    match v {
        Value::Array(a) => format!(
            "({}{})",
            a.iter().map(py_repr).collect::<Vec<_>>().join(", "),
            if a.len() == 1 { "," } else { "" }
        ),
        Value::String(s) => {
            if !s.is_empty()
                && s.trim_start_matches('-')
                    .bytes()
                    .all(|c| c.is_ascii_digit())
            {
                return s.clone();
            }
            let quote = if s.contains('\'') && !s.contains('"') {
                '"'
            } else {
                '\''
            };
            let mut result = quote.to_string();
            for c in s.chars() {
                if c == quote || c == '\\' {
                    result.push('\\');
                    result.push(c);
                } else {
                    match c {
                        '\n' => result.push_str("\\n"),
                        '\r' => result.push_str("\\r"),
                        '\t' => result.push_str("\\t"),
                        _ => result.push(c),
                    }
                }
            }
            result.push(quote);
            result
        }
        Value::Null => "None".into(),
        _ => v.to_string(),
    }
}
fn id_cmp(a: &Value, b: &Value) -> std::cmp::Ordering {
    let a = a.as_str().unwrap_or("");
    let b = b.as_str().unwrap_or("");
    let negative_a = a.starts_with('-');
    let negative_b = b.starts_with('-');
    let aa = a.trim_start_matches('-');
    let bb = b.trim_start_matches('-');
    match (negative_a, negative_b) {
        (true, false) => std::cmp::Ordering::Less,
        (false, true) => std::cmp::Ordering::Greater,
        _ => {
            let order = aa.len().cmp(&bb.len()).then_with(|| aa.cmp(bb));
            if negative_a {
                order.reverse()
            } else {
                order
            }
        }
    }
}
pub(crate) fn key_token(v: &Value) -> String {
    v.to_string()
}
#[derive(Clone)]
struct Candidate {
    key: Value,
    y: f64,
}
struct Flexible {
    y: f64,
    kind: &'static str,
    object: Value,
    preferred: i32,
    allowed: Vec<i32>,
}
fn choose(c: &[Vec<Candidate>; 2], f: &Flexible) -> i32 {
    let score = |sign: i32| {
        let items = &c[usize::from(sign == 1)];
        (
            items
                .iter()
                .map(|c| (54. - (f.y - c.y).abs()).max(0.))
                .sum::<f64>(),
            items.len(),
        )
    };
    if f.allowed.len() == 1 {
        return f.allowed[0];
    }
    let a = score(-1);
    let b = score(1);
    if a == b {
        f.preferred
    } else if a < b {
        -1
    } else {
        1
    }
}
fn spread(c: &[Candidate], low: f64, high: f64) -> Vec<(Value, f64)> {
    if c.is_empty() {
        return Vec::new();
    }
    let mut ordered = c.to_vec();
    ordered.sort_by(|a, b| {
        a.y.total_cmp(&b.y)
            .then_with(|| py_repr(&a.key).cmp(&py_repr(&b.key)))
    });
    let gap = if c.len() > 1 {
        18_f64.min((high - low) / (c.len() - 1) as f64)
    } else {
        18.
    };
    let mut p: Vec<f64> = Vec::new();
    for item in &ordered {
        let mut y = item.y.min(high).max(low);
        if let Some(prev) = p.last() {
            y = y.max(prev + gap);
        }
        p.push(y);
    }
    if p[p.len() - 1] > high {
        let overflow = p[p.len() - 1] - high;
        for y in &mut p {
            *y -= overflow;
        }
    }
    for i in (0..p.len() - 1).rev() {
        p[i] = p[i].min(p[i + 1] - gap);
    }
    if p[0] < low {
        let shift = low - p[0];
        for y in &mut p {
            *y += shift;
        }
    }
    ordered
        .into_iter()
        .zip(p)
        .map(|(c, y)| (c.key, y))
        .collect()
}
fn passage_display_range(p: &Value) -> Result<(f64, f64), String> {
    let downstream = num(p, "downstream_km")?;
    let upstream = num(p, "upstream_km")?;
    if crate::river_svg::unnamed_water_area(text(p, "kind"), text(p, "label")) {
        let midpoint = (downstream + upstream) / 2.;
        Ok((midpoint, midpoint))
    } else {
        Ok((downstream, upstream))
    }
}

pub(crate) fn anchors(
    r: &Request,
    vb: &[&Value],
    ve: &[&Value],
    passages: &[&Value],
    main: f64,
) -> Result<Vec<f64>, String> {
    let mut anchors = vec![0., main];
    for e in ve {
        anchors.push(num(e, "km")?);
    }
    for p in passages {
        let (downstream, upstream) = passage_display_range(p)?;
        anchors.extend([downstream, upstream]);
    }
    for b in vb {
        anchors.push(num(b, "junction_km")?);
        if present(&b["rejoin_km"]) {
            anchors.push(num(b, "rejoin_km")?);
        }
        for child in arr(b, "side_tributaries") {
            if visible(child, r) {
                anchors.push(num(child, "junction_km")?);
            }
        }
        for e in arr(b, "side_events") {
            if r.show_fish_passes || text(e, "kind") != "fish_pass" {
                anchors.push(num(e, "km")?);
            }
        }
        for c in arr(b, "connections") {
            if present(&c["km"]) {
                anchors.push(num(c, "km")?);
            }
        }
    }
    anchors.sort_by(f64::total_cmp);
    anchors.dedup_by(|a, b| *a == *b);
    Ok(anchors)
}
pub(crate) fn original_y(
    km: f64,
    top: f64,
    plot: f64,
    max_km: f64,
    anchors: &[f64],
    scale: &str,
) -> f64 {
    if scale == "proportional" {
        return top + plot * (1. - km / max_km);
    }
    if anchors.len() == 1 {
        return top + plot / 2.;
    }
    let rank = if let Some(index) = anchors.iter().position(|a| *a == km) {
        index as f64
    } else {
        let upper = anchors
            .partition_point(|a| *a < km)
            .max(1)
            .min(anchors.len() - 1);
        let lower = upper - 1;
        lower as f64 + (km - anchors[lower]) / (anchors[upper] - anchors[lower])
    };
    top + plot * (1. - rank / (anchors.len() - 1) as f64)
}
fn dimension(v: f64, integer: bool) -> Value {
    if integer {
        json!(v as i64)
    } else {
        json!(v)
    }
}
pub(crate) fn run_request(
    r: &Request,
    geometry: Option<&crate::metro_render_plan::Geometry>,
) -> Result<Value, String> {
    if r.schema_version != 73 || r.layout["diagonal"].as_bool() != Some(false) {
        return Err("invalid non-diagonal render-plan schema/layout".into());
    }
    if !["uniform", "proportional"].contains(&r.vertical_scale.as_str()) {
        return Err("unknown vertical scale".into());
    }
    if r.y_queries.iter().any(|v| !v.is_finite()) {
        return Err("invalid y query".into());
    }
    let m = &r.model;
    let branches = arr(m, "branches");
    let events = arr(m, "events");
    let passages = arr(m, "passages");
    let co = co_inflow(m, &branches);
    let visible_branches: Vec<_> = branches
        .iter()
        .enumerate()
        .filter(|(i, b)| {
            visible(b, r) && !receiver_branch(m, b) && !donor_branch(m, b) && Some(*i) != co
        })
        .map(|(i, _)| i)
        .collect();
    let visible_events: Vec<_> = events
        .iter()
        .enumerate()
        .filter(|(_, e)| r.show_fish_passes || text(e, "kind") != "fish_pass")
        .map(|(i, _)| i)
        .collect();
    let vb: Vec<_> = visible_branches.iter().map(|&i| branches[i]).collect();
    let ve: Vec<_> = visible_events.iter().map(|&i| events[i]).collect();
    let branch_kinds = unique_kinds(&vb, true);
    let legend_kinds = unique_kinds(&ve, false);
    let passage_kinds = unique_kinds(&passages, false);
    let width = num(&r.layout, "width")?;
    let x = num(&r.layout, "main_x")?;
    let mut top = if r.embedded {
        52.
    } else {
        num(&r.layout, "top")?
    };
    top += if !arr(m, "source_branches").is_empty() {
        80.
    } else if present(&m["source_donor"]) {
        55.
    } else if present(&m["source_waterbody"]) {
        25.
    } else {
        0.
    };
    let bottom = if r.legend {
        let rows = 1
            + branch_kinds.len()
            + legend_kinds.len()
            + passage_kinds.len()
            + usize::from(present(&m["mouth_receiver"]))
            + usize::from(present(&m["source_waterbody"]))
            + usize::from(present(&m["source_donor"]));
        150_f64.max(70. + rows as f64 * 24.)
    } else {
        110.
    };
    let main = num(m, "main_length_km")?;
    let max_km = main.max(0.001);
    let water_events = passages
        .iter()
        .filter(|p| crate::river_svg::unnamed_water_area(text(p, "kind"), text(p, "label")))
        .count();
    let event_count = ve.len() + water_events;
    let reference_plot = 900_f64.max(300. + event_count as f64 * 34. + vb.len() as f64 * 16.);
    let anchors = anchors(r, &vb, &ve, &passages, main)?;
    let plot = if r.vertical_scale == "proportional" {
        reference_plot
    } else {
        300_f64.max((anchors.len() - 1) as f64 * 54.)
    };
    let (width, x, top, bottom, plot) = geometry.map_or((width, x, top, bottom, plot), |g| {
        (g.width, g.x, g.top, g.bottom, g.plot)
    });
    let y = |km: f64| {
        geometry.map_or_else(
            || original_y(km, top, plot, max_km, &anchors, &r.vertical_scale),
            |g| g.y(km),
        )
    };
    let mut candidates: [Vec<Candidate>; 2] = [Vec::new(), Vec::new()];
    let mut signs = BTreeMap::new();
    let mut fallback = -1;
    for b in &vb {
        let side = sign(b, fallback);
        fallback *= -1;
        signs.insert(key_token(&b["way_id"]), side);
        if text(b, "kind") == "side_stream" && text(b, "label").is_empty() && !r.debug {
            continue;
        }
        let mut anchor = y(num(b, "junction_km")?);
        if text(b, "kind") == "side_stream" && present(&b["rejoin_km"]) {
            anchor = (anchor + y(num(b, "rejoin_km")?)) / 2.;
        }
        candidates[usize::from(side == 1)].push(Candidate {
            key: json!(["branch", b["way_id"]]),
            y: anchor + 5.,
        });
    }
    for b in &vb {
        if text(b, "kind") != "side_stream" {
            continue;
        }
        let side = signs[&key_token(&b["way_id"])];
        let c = &mut candidates[usize::from(side == 1)];
        for child in arr(b, "side_tributaries") {
            if visible(child, r) {
                c.push(Candidate {
                    key: json!(["side_tributary", b["way_id"], child["way_id"]]),
                    y: y(num(child, "junction_km")?) + 5.,
                });
            }
        }
        for e in arr(b, "side_events") {
            if (text(e, "kind") != "fish_pass" || r.show_fish_passes)
                && (!crate::river_document::strip(text(e, "label")).is_empty() || r.debug)
            {
                let id = identity(e);
                c.push(Candidate {
                    key: json!(["side_event", b["way_id"], id[0], id[1]]),
                    y: y(num(e, "km")?) + 5.,
                });
            }
        }
    }
    let mut passage_order: Vec<_> = (0..passages.len()).collect();
    passage_order.sort_by(|&a, &b| {
        let pa = passages[a];
        let pb = passages[b];
        let span = |p: &Value| {
            num(p, "upstream_km").unwrap_or(f64::NAN) - num(p, "downstream_km").unwrap_or(f64::NAN)
        };
        span(pb)
            .total_cmp(&span(pa))
            .then_with(|| text(pa, "object_type").cmp(text(pb, "object_type")))
            .then_with(|| id_cmp(&pa["osm_id"], &pb["osm_id"]))
    });
    let mut placements = Vec::new();
    let mut flexible = Vec::new();
    let mut flex_sides = BTreeMap::new();
    for i in passage_order {
        let p = passages[i];
        let lo = num(p, "downstream_km")?;
        let hi = num(p, "upstream_km")?;
        let mut depth = 0;
        for other in &passages {
            if other["_object_token"] != p["_object_token"] {
                let a = num(other, "downstream_km")?;
                let b = num(other, "upstream_km")?;
                if a <= lo && b >= hi && (a < lo || b > hi) {
                    depth += 1;
                }
            }
        }
        let pw = 34.max(74 - 14 * depth);
        let (downstream, upstream) = passage_display_range(p)?;
        let top_y = y(upstream);
        let bottom_y = y(downstream);
        let desired = (top_y + bottom_y) / 2. + 4.;
        let key = json!([p["object_type"], p["osm_id"]]);
        let mut blocked = Vec::new();
        for b in &vb {
            let mut kms = vec![num(b, "junction_km")?];
            if present(&b["rejoin_km"]) {
                kms.push(num(b, "rejoin_km")?);
            }
            for c in arr(b, "connections") {
                if present(&c["km"]) {
                    kms.push(num(c, "km")?);
                }
            }
            let low = kms.iter().copied().fold(f64::INFINITY, f64::min);
            let high = kms.iter().copied().fold(f64::NEG_INFINITY, f64::max);
            let side = signs[&key_token(&b["way_id"])];
            if low <= hi && high >= lo && !blocked.contains(&side) {
                blocked.push(side);
            }
        }
        let mut allowed: Vec<_> = [-1, 1]
            .into_iter()
            .filter(|s| !blocked.contains(s))
            .collect();
        if allowed.is_empty() {
            allowed = vec![-1, 1];
        }
        let preferred = if depth % 2 == 0 { 1 } else { -1 };
        if !r.debug && crate::river_svg::unnamed_water_area(text(p, "kind"), text(p, "label")) {
            let label_key = json!(["passage", key]);
            flex_sides.insert(key_token(&label_key), (label_key, preferred));
        } else {
            flexible.push(Flexible {
                y: desired,
                kind: "passage",
                object: key.clone(),
                preferred,
                allowed,
            });
        }
        placements.push(json!({"passage_index":i,"key":key,"depth":depth,"width":pw,"top_y":top_y,"bottom_y":bottom_y,"desired_label_y":desired,"blocked_sides":blocked}));
    }
    let water_placements: Vec<_> = placements
        .iter()
        .filter(|placement| {
            let passage = passages[placement["passage_index"].as_u64().unwrap() as usize];
            let kind = text(passage, "kind");
            ["lake", "pond", "reservoir", "basin", "sea", "water"].contains(&kind)
                && !crate::river_svg::unnamed_water_area(kind, text(passage, "label"))
        })
        .collect();
    let mut event_label_offsets = Vec::new();
    if !water_placements.is_empty() {
        for event in &ve {
            let event_y = y(num(event, "km")?);
            let half_width = water_placements
                .iter()
                .filter(|p| {
                    p["top_y"].as_f64().unwrap() <= event_y
                        && event_y <= p["bottom_y"].as_f64().unwrap()
                })
                .map(|p| p["width"].as_i64().unwrap() / 2)
                .max();
            if let Some(half_width) = half_width {
                let mut offset = half_width + 24;
                if (present(&m["source_donor"]) || present(&m["source_waterbody"]))
                    && text(event, "kind") == "source"
                    && event["node_id"] == m["source_node_id"]
                {
                    offset = offset.max(num(&r.layout, "mouth_receiver_half_width")? as i64 + 16);
                }
                event_label_offsets.push((identity(event), offset));
            }
        }
    }
    let mut preferred = -1;
    for e in &ve {
        let mouth = text(e, "kind") == "mouth";
        flexible.push(Flexible {
            y: y(num(e, "km")?) + 5.,
            kind: "event",
            object: identity(e),
            preferred: if mouth { -1 } else { preferred },
            allowed: if mouth { vec![-1] } else { vec![-1, 1] },
        });
        if !mouth {
            preferred *= -1;
        }
    }
    flexible.sort_by(|a, b| {
        a.y.total_cmp(&b.y)
            .then_with(|| a.kind.cmp(b.kind))
            .then_with(|| py_repr(&a.object).cmp(&py_repr(&b.object)))
    });
    let mut event_sides = BTreeMap::new();
    for f in &flexible {
        let side = choose(&candidates, f);
        let key = json!([f.kind, f.object]);
        flex_sides.insert(key_token(&key), (key.clone(), side));
        candidates[usize::from(side == 1)].push(Candidate { key, y: f.y });
        if f.kind == "event" {
            event_sides.insert(key_token(&f.object), (f.object.clone(), side));
        } else if let Some(p) = placements.iter_mut().rev().find(|p| p["key"] == f.object) {
            if p["blocked_sides"]
                .as_array()
                .unwrap()
                .contains(&json!(side))
            {
                let half = num(p, "width")? / 2. + 12.;
                let branch = num(&r.layout, "branch_length")? + 12.;
                p["label_offset"] = if branch > half {
                    json!(branch as i64)
                } else {
                    json!(half)
                };
            }
        }
    }
    let mut positions = BTreeMap::new();
    for c in &candidates {
        for (key, y) in spread(c, top + 5., top + plot - 22.) {
            positions.insert(key_token(&key), (key, y));
        }
    }
    let mut shared = BTreeMap::new();
    let mut groups: BTreeMap<String, Vec<&Value>> = BTreeMap::new();
    for e in &ve {
        let shared_source = text(e, "kind") == "source"
            && e["node_id"] == m["source_node_id"]
            && ((present(&m["source_donor"])
                && text(&m["source_donor"], "connection_kind") == "continuation")
                || vb.iter().any(|b| {
                    !text(b, "label").is_empty()
                        && b["junction_node_id"] == e["node_id"]
                        && (text(b, "kind") == "tributary"
                            || (text(b, "kind") == "transfer"
                                && text(b, "transfer_role") == "destination"))
                }));
        let shared_weir = text(e, "kind") == "weir"
            && vb.iter().any(|b| {
                text(b, "kind") == "waterway_contact" && b["junction_node_id"] == e["node_id"]
            });
        let id = identity(e);
        if shared_source || shared_weir {
            shared.insert(key_token(&id), id);
        }
        let rounded = format!("{:.9}", num(e, "km")?)
            .parse::<f64>()
            .map_err(|e| e.to_string())?;
        groups
            .entry(if rounded == 0. {
                "0".into()
            } else {
                rounded.to_string()
            })
            .or_default()
            .push(e);
    }
    for group in groups.values() {
        let all = group
            .iter()
            .any(|e| shared.contains_key(&key_token(&identity(e))));
        let owner = group
            .iter()
            .enumerate()
            .min_by_key(|(_, e)| {
                let id = identity(e);
                let side = event_sides.get(&key_token(&id)).map_or(-1, |(_, s)| *s);
                (
                    side != -1,
                    format!(
                        "{}-{}",
                        id[0].as_str().unwrap(),
                        if id[1].is_null() {
                            "None".into()
                        } else {
                            id[1].as_str().unwrap_or("").to_string()
                        }
                    ),
                )
            })
            .map(|(i, _)| i)
            .unwrap();
        for e in group {
            if all || e["_object_token"] != group[owner]["_object_token"] {
                let id = identity(e);
                shared.insert(key_token(&id), id);
            }
        }
    }
    let event_symbols = visible_events
        .iter()
        .zip(&ve)
        .map(|(index, e)| {
            Ok(json!([
                index,
                if text(e, "kind") == "source"
                    && e["node_id"] == m["source_node_id"]
                    && crate::river_svg::unnamed_water_area(
                        text(&m["source_waterbody"], "kind"),
                        text(&m["source_waterbody"], "name")
                    )
                {
                    String::new()
                } else {
                    crate::river_svg::event_symbol(e, &json!(x as i64), y(num(e, "km")?), "event")
                }
            ]))
        })
        .collect::<Result<Vec<_>, String>>()?;
    let mut side_event_symbols = Vec::new();
    let mut side_route_geometry = Vec::new();
    let mut side_tributary_geometry = Vec::new();
    for (&index, b) in visible_branches.iter().zip(&vb) {
        if text(b, "kind") != "side_stream" || (geometry.is_some() && !present(&b["rejoin_km"])) {
            continue;
        }
        let sign = signs[&key_token(&b["way_id"])] as i64;
        let mut offset = num(&r.layout, "branch_length")? as i64;
        if geometry.is_none() && present(&b["rejoin_km"]) {
            let kms = arr(b, "connections")
                .iter()
                .map(|c| num(c, "km"))
                .collect::<Result<Vec<_>, _>>()?;
            let span = if kms.is_empty() {
                (num(b, "rejoin_km")? - num(b, "junction_km")?).abs()
            } else {
                kms.iter().copied().fold(f64::NEG_INFINITY, f64::max)
                    - kms.iter().copied().fold(f64::INFINITY, f64::min)
            };
            if reference_plot * span / max_km < 48. {
                offset = num(&r.layout, "short_side_stream_length")? as i64;
            }
        }
        let routes = crate::river_svg::side_route_geometry(
            b,
            x as i64 + sign * offset,
            sign,
            geometry.is_some(),
            &y,
        )?;
        if geometry.is_none() {
            for (ci, child) in arr(b, "side_tributaries").iter().enumerate() {
                if visible(child, r) {
                    let attachment = crate::river_svg::side_child_attachment(
                        child,
                        x + sign as f64 * offset as f64,
                        sign as f64,
                        &routes[1],
                    )?;
                    side_tributary_geometry.push(json!([
                        index,
                        ci,
                        crate::river_svg::side_tributary_geometry(
                            child,
                            attachment,
                            sign,
                            y(num(child, "junction_km")?),
                            None
                        )?
                    ]));
                }
            }
        }
        side_route_geometry.push(json!([index, routes[0], routes[1]]));
        for pair in crate::river_svg::side_event_symbols(
            b,
            x as i64 + sign * offset,
            sign,
            geometry.is_some(),
            &y,
            r.show_fish_passes,
        )? {
            side_event_symbols.push(json!([index, pair[0], pair[1]]));
        }
    }
    let passage_shapes = placements
        .iter()
        .map(|p| {
            let index = p["passage_index"]
                .as_u64()
                .ok_or("invalid passage placement index")? as usize;
            Ok(json!([
                index,
                crate::river_svg::passage_shape(&m["passages"][index], p, x)?
            ]))
        })
        .collect::<Result<Vec<_>, String>>()?;
    let terminal_geometry =
        crate::river_svg::terminals(m, &r.layout, x as i64, y(main), y(0.), geometry.is_some(),
            crate::metro_render_plan::source_donor_angle(m, &vb, num(&r.layout, "mouth_receiver_half_width")?)?)?;
    let main_stem_layer = crate::river_svg::main_stem(m, x as i64, y)?;
    let branch_geometry = if geometry.is_none() {
        Some(
            vb.iter()
                .map(|b| {
                    let lines = crate::river_svg::flat_branch(
                        b,
                        &r.layout,
                        x as i64,
                        signs[&key_token(&b["way_id"])] as i64,
                        &y,
                        reference_plot,
                        max_km,
                    )?;
                    Ok(json!([b["way_id"], lines]))
                })
                .collect::<Result<Vec<_>, String>>()?,
        )
    } else {
        None
    };
    let mut result = json!({"schema_version":1,"width":width as i64,"x":x as i64,"top":dimension(top,geometry.is_none_or(|g|g.top_int)),"bottom":dimension(bottom,geometry.is_none_or(|g|g.bottom_int)),"plot":dimension(plot,geometry.is_none_or(|g|g.plot_int)),"height":dimension(top+plot+bottom,geometry.is_none_or(|g|g.top_int&&g.plot_int&&g.bottom_int)),"proportional_reference_plot":reference_plot as i64,"max_km":max_km,
        "visible_branches":visible_branches,"visible_events":visible_events,"legend_kinds":legend_kinds,"branch_kinds":branch_kinds,"passage_kinds":passage_kinds,
        "branch_signs":vb.iter().map(|b|json!([b["way_id"],signs[&key_token(&b["way_id"])]] )).collect::<Vec<_>>(),
        "passage_placements":placements,"flexible_label_sides":flex_sides.values().collect::<Vec<_>>(),"event_label_sides":event_sides.values().collect::<Vec<_>>(),"label_positions":positions.values().collect::<Vec<_>>(),"shared_event_km":shared.values().collect::<Vec<_>>(),
        "passage_shapes":passage_shapes,"side_tributary_geometry":side_tributary_geometry,"side_route_geometry":side_route_geometry,"side_event_symbols":side_event_symbols,"event_symbols":event_symbols,"terminal_geometry":terminal_geometry,"branch_geometry":branch_geometry,"main_stem_layer":main_stem_layer,"metro_labels":[],"event_label_offsets":event_label_offsets,"event_label_lines":[],"label_x_positions":[],
        "y_values":r.y_queries.iter().map(|&km|json!([km,y(km)])).collect::<Vec<_>>() });
    result["legend_layer"] = if r.legend {
        json!(crate::river_svg::legend(m, &result)?)
    } else {
        json!([])
    };
    result["passage_interactions"] = crate::river_svg::passage_interactions(m, &result)?;
    result["passage_labels"] = crate::river_svg::passage_labels(m, &result, r.debug)?;
    result["passage_containers"] = crate::river_svg::passage_containers(m, &result)?;
    result["event_annotations"] =
        crate::river_svg::event_annotations(m, &r.layout, &result, r.debug, y)?;
    result["event_containers"] = crate::river_svg::event_containers(m, &result)?;
    Ok(result)
}
pub fn run() -> Result<Value, String> {
    let r: Request = crate::worker_protocol::read_request().map_err(|e| e.to_string())?;
    if r.layout["diagonal"].as_bool() == Some(true) {
        crate::metro_render_plan::run(&r)
    } else {
        run_request(&r, None)
    }
}
