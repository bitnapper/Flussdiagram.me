//! Native document components assembled from a native render plan and model.
use crate::river_render_plan::{arr, identity, num, present, text, Request};
use serde::Deserialize;
use serde_json::{json, Value};

// Distinct river connections may share one OSM way. Keep the existing
// public ID for its first occurrence and scope subsequent SVG fragments,
// including local clip paths and debug links, to their branch instance.
#[derive(Default)]
struct BranchIds(std::collections::HashMap<String, usize>);

impl BranchIds {
    fn scope(&mut self, way: &str, parts: &mut [String], cards: &mut [String]) {
        let n = self.0.entry(way.to_owned()).or_default();
        *n += 1;
        if *n == 1 {
            return;
        }
        static ATTR: std::sync::LazyLock<regex::Regex> = std::sync::LazyLock::new(|| {
            regex::Regex::new(r##" (?:id="|href="#|clip-path="url\(#)[a-z-]+-way-([0-9]+)"##)
                .unwrap()
        });
        for part in parts.iter_mut().chain(cards) {
            if let std::borrow::Cow::Owned(updated) =
                ATTR.replace_all(part, |c: &regex::Captures| {
                    if &c[1] == way {
                        format!("{}-instance-{n}", &c[0])
                    } else {
                        c[0].to_owned()
                    }
                })
            {
                *part = updated;
            }
        }
    }
}

fn esc(s: &str) -> String {
    s.replace('&', "&amp;")
        .replace('<', "&lt;")
        .replace('>', "&gt;")
        .replace('"', "&quot;")
        .replace('\'', "&#x27;")
}
fn raw(v: &Value) -> String {
    match v {
        Value::String(s) => s.clone(),
        Value::Number(n) => crate::artifact_json::number(n),
        Value::Null => "None".into(),
        _ => v.to_string(),
    }
}
fn truth(v: &Value) -> bool {
    match v {
        Value::Null => false,
        Value::Bool(b) => *b,
        Value::String(s) => !s.is_empty(),
        Value::Array(a) => !a.is_empty(),
        Value::Object(o) => !o.is_empty(),
        Value::Number(n) => n.as_f64() != Some(0.),
    }
}
fn choose<'a>(a: &'a Value, b: &'a Value) -> &'a Value {
    if truth(a) {
        a
    } else {
        b
    }
}
fn branch_title(kind: &str) -> &str {
    crate::shared_data::label("branches", kind)
}
fn water_title(kind: &str) -> &str {
    crate::shared_data::label("passages", kind)
}
fn accessible(kind: &str, name: &str, branch: bool) -> String {
    let base = if branch {
        branch_title(kind)
    } else {
        water_title(kind)
    };
    if name.is_empty() {
        base.to_owned()
    } else {
        format!("{base}: {name}")
    }
}
fn attrs(name: &str, focus: bool) -> String {
    format!(
        "role=\"group\" aria-label=\"{}\"{}",
        esc(name),
        if focus { " tabindex=\"0\"" } else { "" }
    )
}
fn title(name: &str) -> String {
    format!("<title>{}</title>", esc(name))
}
fn trigger(id: &str) -> String {
    format!(" <a class=\"debug-trigger\" href=\"{id}\"><tspan class=\"debug-trigger-text\">ⓘ</tspan></a>").replacen("href=\"", "href=\"#", 1)
}
fn hitbox(id: &str, path: &str, class: &str) -> String {
    format!("<path id=\"{id}\" class=\"interaction-hitbox {class}\" d=\"{path}\" aria-hidden=\"true\"/>")
}
fn leader(id: &str, a: (f64, f64), b: (f64, f64), class: &str) -> Option<String> {
    if (a.1 - b.1).abs() < 0.5 {
        None
    } else {
        Some(format!(
            "<path id=\"{id}\" class=\"label-leader {class}\" d=\"M {:.2} {:.2} L {:.2} {:.2}\"/>",
            a.0, a.1, b.0, b.1
        ))
    }
}
fn link(content: String, id: &Value, mode: &str, name: &str) -> String {
    if !truth(id) || mode == "none" {
        return content;
    }
    let id = esc(&raw(id));
    let attr = if id.starts_with(['R', 'W']) {
        "data-river-id"
    } else {
        "data-wikidata-id"
    };
    let file = format!(
        "{id}{}.svg",
        if mode == "standalone" {
            "-standalone"
        } else {
            ""
        }
    );
    let mut attributes = format!(
        "class=\"waterway-link waterway-link-{mode}\" {attr}=\"{id}\" data-svg-href=\"{file}\""
    );
    if !name.is_empty() {
        attributes.push_str(&format!(" aria-label=\"{}\"", esc(name)));
    }
    if mode == "direct" || mode == "standalone" {
        format!("<a {attributes} href=\"{file}\">{content}</a>")
    } else {
        format!("<g {attributes} role=\"link\" tabindex=\"0\">{content}</g>")
    }
}
fn object_link(kind: &str, id: &Value, label: Option<String>) -> String {
    let id = raw(id);
    let label = label
        .filter(|s| !s.is_empty())
        .unwrap_or_else(|| format!("OSM {kind} {id}"));
    format!("<a class=\"debug-link debug-{kind}-link\" href=\"https://www.openstreetmap.org/{kind}/{id}\" target=\"_blank\"><tspan class=\"debug debug-{kind}-id\">{}</tspan></a>",esc(&label))
}
fn card(id: &str, name: &str, rows: Vec<String>, width: i64) -> String {
    let panel = width - 80;
    let height = 58 + rows.len().max(1) * 19;
    let mut out=format!("<g id=\"{id}\" class=\"debug-card\"><a class=\"debug-card-dismiss\" href=\"#\"><rect class=\"debug-card-backdrop\" width=\"100%\" height=\"100%\"/></a><rect class=\"debug-card-panel\" x=\"40\" y=\"68\" width=\"{panel}\" height=\"{height}\" rx=\"10\"/><text class=\"debug-card-title\" x=\"58\" y=\"96\">{}</text><a class=\"debug-card-close\" href=\"#\"><text class=\"debug-card-close-text\" x=\"{}\" y=\"96\" text-anchor=\"end\">×</text></a>",esc(name),40+panel-18);
    for (i, row) in rows.iter().enumerate() {
        out.push_str(&format!(
            "<text class=\"debug-card-text\" x=\"58\" y=\"{}\">{row}</text>",
            120 + i * 19
        ));
    }
    out.push_str("</g>");
    out
}
fn branch_card(b: &Value, width: i64) -> Result<String, String> {
    let id = format!("debug-card-branch-way-{}", raw(&b["way_id"]));
    let name = accessible(text(b, "kind"), text(b, "label"), true);
    let mut rows = vec![if present(&b["side_distance_km"]) {
        format!(
            "Seitenarm ab Ausleitung: {:.1} km",
            num(b, "side_distance_km")?
        )
    } else {
        format!("Flusskilometer: {:.1} km", num(b, "junction_km")?)
    }];
    let ways = arr(b, "way_ids");
    if ways.is_empty() {
        rows.push(object_link("way", &b["way_id"], None));
    } else {
        rows.extend(ways.iter().map(|id| object_link("way", id, None)));
    }
    if present(&b["relation_id"]) {
        rows.push(object_link("relation", &b["relation_id"], None));
    }
    let connections = arr(b, "connections");
    if connections.is_empty() {
        let id = &b["junction_node_id"];
        rows.push(object_link(
            "node",
            id,
            Some(format!("OSM node {} – Anschluss", raw(id))),
        ));
        if present(&b["rejoin_node_id"]) {
            let id = &b["rejoin_node_id"];
            rows.push(object_link(
                "node",
                id,
                Some(format!("OSM node {} – Wiedereinleitung", raw(id))),
            ));
        }
    } else {
        for c in connections {
            rows.push(object_link(
                "node",
                &c["node_id"],
                Some(format!(
                    "OSM node {} – {}",
                    raw(&c["node_id"]),
                    text(c, "role")
                )),
            ));
        }
    }
    for c in arr(b, "transfer_connections") {
        let role = if text(c, "role") == "destination" {
            "Zielgewässer"
        } else {
            "Quellgewässer"
        };
        let name = if text(c, "name").is_empty() {
            "unbenannt"
        } else {
            text(c, "name")
        };
        let label = format!("{role}: {name}");
        rows.push(
            if ["way", "relation"].contains(&text(c, "object_type")) && present(&c["osm_id"]) {
                object_link(text(c, "object_type"), &c["osm_id"], Some(label))
            } else {
                esc(&label)
            },
        );
    }
    let mut tags = Vec::new();
    for (field, tag) in [
        ("waterway_type", "waterway"),
        ("ref", "ref"),
        ("name_source", "name_source"),
    ] {
        if !text(b, field).is_empty() {
            tags.push(format!("{tag}={}", text(b, field)));
        }
    }
    if !tags.is_empty() {
        rows.push(esc(&tags.join(" · ")));
    }
    let qa = arr(b, "qa_flags");
    if !qa.is_empty() {
        rows.push(esc(&format!(
            "QA: {}",
            qa.iter()
                .map(|v| v.as_str().unwrap_or(""))
                .collect::<Vec<_>>()
                .join(", ")
        )));
    }
    Ok(card(&id, &name, rows, width))
}
fn joined(
    first: &str,
    second: &str,
    x: f64,
    integer: bool,
    anchor: &str,
    width: f64,
) -> (String, bool) {
    let both = format!("{first} — {second}");
    let available = if anchor == "start" {
        width - x - 12.
    } else {
        x - 12.
    };
    if both.chars().count() as f64 * 7.5 <= available.max(140.) {
        (esc(&both), false)
    } else {
        let x = if integer {
            (x as i64).to_string()
        } else {
            format!("{x:.2}")
        };
        (format!("<tspan x=\"{x}\" dy=\"-0.35em\">{} — </tspan><tspan x=\"{x}\" dy=\"1.1em\">{}</tspan>",esc(first),esc(second)),true)
    }
}
fn metro_markup(s: &Value, id: &str, class: &str) -> Result<String, String> {
    let x = num(s, "x")?;
    let y = num(s, "y")?;
    let angle = num(s, "angle")?;
    let lines = arr(s, "lines");
    if lines.is_empty() {
        return Ok(String::new());
    }
    let mut markup = String::new();
    for (i, line) in lines.iter().enumerate() {
        let dy = if i == 0 {
            -((lines.len() as i64 - 1) * 20)
        } else {
            20
        };
        markup.push_str(&format!(
            "<tspan x=\"{x:.2}\" dy=\"{dy}\">{}</tspan>",
            esc(line.as_str().ok_or("invalid metro text")?)
        ));
    }
    Ok(format!("<text id=\"{id}\" class=\"{class} metro-label\" x=\"{x:.2}\" y=\"{y:.2}\" text-anchor=\"{}\" transform=\"rotate({angle:.2} {x:.2} {y:.2})\">{markup}</text>",if num(s,"sign")?<0.{"end"}else{"start"}))
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Input {
    schema_version: u32,
    plan_request: Request,
    waterway_link_mode: String,
    component: String,
    stylesheet: Option<String>,
    stylesheet_reference: Option<String>,
    output_path: Option<String>,
}
struct Document<'a> {
    r: &'a Request,
    p: &'a Value,
    mode: &'a str,
}
impl Document<'_> {
    fn y(&self, km: f64) -> Result<f64, String> {
        arr(self.p, "y_values")
            .iter()
            .find(|p| p[0].as_f64() == Some(km))
            .and_then(|p| p[1].as_f64())
            .ok_or_else(|| format!("missing projected document distance {km}"))
    }
    fn lookup(&self, field: &str, key: &Value) -> Option<Value> {
        arr(self.p, field)
            .iter()
            .find(|p| p[0] == *key)
            .map(|p| p[1].clone())
    }
    fn spec(&self, key: &Value) -> Result<Value, String> {
        arr(self.p, "metro_labels")
            .into_iter()
            .find(|s| s["key"] == *key)
            .cloned()
            .ok_or_else(|| "missing metro document label".into())
    }
    fn width(&self) -> i64 {
        self.p["width"].as_i64().unwrap()
    }
    fn branch_label(
        &self,
        b: &Value,
        x: f64,
        integer: bool,
        y: f64,
        anchor: &str,
        hit: String,
    ) -> Result<String, String> {
        let label = text(b, "label");
        let side = text(b, "kind") == "side_stream";
        if side && label.is_empty() && !self.r.debug {
            return Ok(String::new());
        }
        let km = if side {
            format!(
                "{:.1}–{:.1} km",
                num(b, "junction_km")?,
                num(b, "rejoin_km")?
            )
        } else {
            format!("{:.1} km", num(b, "junction_km")?)
        };
        let (markup, wrapped) = if !side && present(&b["side_distance_km"]) {
            (esc(label), false)
        } else if label.is_empty() {
            (esc(&km), false)
        } else {
            let (a, z) = if anchor == "start" {
                (km.as_str(), label)
            } else {
                (label, km.as_str())
            };
            joined(a, z, x, integer, anchor, self.width() as f64)
        };
        let suffix = if self.r.debug {
            trigger(&format!("debug-card-branch-way-{}", raw(&b["way_id"])))
        } else {
            String::new()
        };
        let xr = if integer {
            (x as i64).to_string()
        } else {
            raw(&json!(x))
        };
        let markup_text=format!("<text id=\"branch-label-way-{}\" class=\"branch-label branch-label-{}{}\" x=\"{xr}\" y=\"{y:.2}\" text-anchor=\"{anchor}\">{markup}{suffix}</text>",raw(&b["way_id"]),text(b,"kind"),if wrapped{" label-wrapped"}else{""});
        Ok(link(
            hit + markup_text.as_str(),
            choose(&b["river_id"], &b["wikidata_id"]),
            self.mode,
            &accessible(text(b, "kind"), label, true),
        ))
    }
}

pub(super) fn strip(s: &str) -> &str {
    s.trim_matches(|c: char| c.is_whitespace() || matches!(c, '\x1c'..='\x1f'))
}
fn event_card(e: &Value, width: i64, model: Option<&Value>) -> Result<String, String> {
    let id = identity(e);
    let kind = text(e, "kind");
    let obj = id[0].as_str().unwrap_or("node");
    let slug = format!("{}-{}", obj, raw(&id[1]));
    let base = crate::river_svg::event_title(kind);
    let name = if text(e, "label").is_empty() {
        base.to_owned()
    } else {
        format!("{base}: {}", text(e, "label"))
    };
    let side = present(&e["side_distance_km"]);
    let mut rows = vec![if side {
        format!(
            "Seitenarm ab Ausleitung: {:.1} km",
            num(e, "side_distance_km")?
        )
    } else {
        format!("Flusskilometer: {:.1} km", num(e, "km")?)
    }];
    rows.push(object_link(obj, &id[1], None));
    if ["ford", "weir"].contains(&kind)
        && !text(e, "label").is_empty()
        && strip(text(e, "label")).to_lowercase() == base.to_lowercase()
    {
        rows.push(esc(&format!(
            "QA: name={} bezeichnet nur die Objektart; OSM-Benennung prüfen",
            text(e, "label")
        )));
    }
    if truth(&e["match_method"]) {
        rows.push(esc(&format!("Zuordnung: {}", text(e, "match_method"))));
    }
    if truth(&e["boundary_object_type"]) && present(&e["boundary_osm_id"]) {
        let o = text(e, "boundary_object_type");
        rows.push(object_link(
            o,
            &e["boundary_osm_id"],
            Some(format!(
                "Unterer Rand des durchflossenen Gewässers: OSM {o} {}",
                raw(&e["boundary_osm_id"])
            )),
        ));
    }
    let range = arr(e, "matched_km_range");
    if range.len() == 2 {
        rows.push(esc(&format!(
            "Trefferintervall: {:.4}–{:.4} km",
            range[0].as_f64().ok_or("invalid event match start")?,
            range[1].as_f64().ok_or("invalid event match end")?
        )));
    }
    for node in arr(e, "matched_node_ids") {
        rows.push(object_link(
            "node",
            node,
            Some(format!(
                "OSM node {} – {}",
                raw(node),
                if side {
                    "Seitenarmtreffer"
                } else {
                    "Hauptlauftreffer"
                }
            )),
        ));
    }
    if let Some(m) = model {
        for (k, field, label) in [
            ("mouth", "mouth_receiver", "Mündungsgewässer"),
            ("source", "source_waterbody", "Quellgewässer"),
        ] {
            let w = &m[field];
            if kind == k && present(w) {
                let o = text(w, "object_type");
                rows.push(object_link(
                    o,
                    &w["osm_id"],
                    Some(format!("{label}: OSM {o} {}", raw(&w["osm_id"]))),
                ));
                let k = if text(w, "kind").is_empty() {
                    "unknown"
                } else {
                    text(w, "kind")
                };
                rows.push(esc(&format!("Art: {}", water_title(k))));
            }
        }
        if kind == "formation" {
            let branches = arr(m, "source_branches");
            rows.push(esc(&format!(
                "Art: Entstehung aus {} Quellflüssen",
                branches.len()
            )));
            for b in branches {
                let (o, id) = if present(&b["relation_id"]) {
                    ("relation", &b["relation_id"])
                } else {
                    ("way", &b["way_id"])
                };
                rows.push(object_link(
                    o,
                    id,
                    Some(format!(
                        "Quellfluss {}: OSM {o} {}",
                        text(b, "name"),
                        raw(id)
                    )),
                ));
                if truth(&b["wikidata_id"]) {
                    rows.push(esc(&format!("Wikidata: {}", text(b, "wikidata_id"))));
                }
            }
        }
    }
    Ok(card(
        &format!("debug-card-event-{slug}"),
        &name,
        rows,
        width,
    ))
}
fn path_attr(markup: &str) -> Result<String, String> {
    markup
        .split(" d=\"")
        .nth(1)
        .and_then(|s| s.split('"').next())
        .map(str::to_owned)
        .ok_or_else(|| "missing branch interaction geometry".into())
}
impl Document<'_> {
    fn geometry(&self, index: usize) -> Result<Vec<String>, String> {
        let position = arr(self.p, "visible_branches")
            .iter()
            .position(|p| p.as_u64() == Some(index as u64))
            .ok_or("missing visible branch")?;
        let pair = arr(self.p, "branch_geometry")
            .get(position)
            .copied()
            .ok_or("missing branch geometry")?;
        pair[1]
            .as_array()
            .ok_or("invalid branch geometry")?
            .iter()
            .map(|s| {
                s.as_str()
                    .map(str::to_owned)
                    .ok_or_else(|| "invalid branch fragment".into())
            })
            .collect()
    }
    fn details(
        &self,
        bi: usize,
        ids: &mut BranchIds,
        bx: f64,
        sign: f64,
        out: &mut Vec<String>,
        cards: &mut Vec<String>,
    ) -> Result<(), String> {
        let diagonal = self.r.layout["diagonal"] == true;
        let b = &self.r.model["branches"][bi];
        let route = arr(self.p, "side_route_geometry")
            .into_iter()
            .find(|p| p[0].as_u64() == Some(bi as u64))
            .ok_or("missing side routes")?;
        let lines = route[1].as_array().ok_or("invalid side routes")?;
        out.extend(lines.iter().map(|s| s.as_str().unwrap_or("").to_owned()));
        let offsets = route[2].as_array().ok_or("invalid route offsets")?;
        let attachment = |item: &Value| -> Result<(f64, bool), String> {
            if !present(&item["side_route_index"]) {
                return Ok((bx, true));
            }
            let index = item["side_route_index"]
                .as_i64()
                .ok_or("invalid inner route index")?;
            let offset = offsets
                .iter()
                .find(|p| p[0].as_i64() == Some(index))
                .map(|p| p[1].clone())
                .unwrap_or(json!(32 + index * 18));
            Ok((
                bx + sign * offset.as_f64().ok_or("invalid route lane")?,
                offset.is_i64(),
            ))
        };
        for (ci, c) in arr(b, "side_tributaries").into_iter().enumerate() {
            if !crate::river_render_plan::visible(c, self.r) {
                continue;
            }
            let yy = self.y(num(c, "junction_km")?)?;
            let (ax, integer) = attachment(c)?;
            let length = if present(&c["side_route_index"]) {
                32.
            } else {
                58.
            };
            let mut ox = ax + sign * length;
            let lx = ox + sign * 10.;
            let anchor = if sign < 0. { "end" } else { "start" };
            let name = accessible(text(c, "kind"), text(c, "label"), true);
            let id = raw(&c["way_id"]);
            let start = (out.len(), cards.len());
            let rel = if present(&c["relation_id"]) {
                format!(" data-osm-relation-id=\"{}\"", raw(&c["relation_id"]))
            } else {
                String::new()
            };
            let identity = if text(c, "river_id").starts_with('R') {
                format!(" data-river-id=\"{}\"", esc(text(c, "river_id")))
            } else if truth(&c["wikidata_id"]) {
                format!(" data-wikidata-id=\"{}\"", esc(text(c, "wikidata_id")))
            } else {
                String::new()
            };
            out.push(format!("<g id=\"branch-way-{id}\" class=\"branch-object branch-object-tributary side-tributary\" data-osm-way-id=\"{id}\"{rel}{identity} {}>",attrs(&name,!truth(choose(&c["river_id"],&c["wikidata_id"]))||self.mode=="none")));
            out.push(title(&name));
            let geometry = arr(self.p, "side_tributary_geometry")
                .into_iter()
                .find(|p| p[0].as_u64() == Some(bi as u64) && p[1].as_u64() == Some(ci as u64))
                .ok_or("missing child geometry")?;
            out.extend(
                geometry[2]
                    .as_array()
                    .ok_or("invalid child geometry")?
                    .iter()
                    .map(|v| v.as_str().unwrap_or("").to_owned()),
            );
            if diagonal {
                let spec = self.spec(&json!(["side_tributary", b["way_id"], c["way_id"]]))?;
                ox = num(&spec, "outer_x")?;
                let path = format!("M {ax:.2} {yy:.2} L {ox:.2} {:.2}", num(&spec, "outer_y")?);
                out.push(link(
                    hitbox(&format!("branch-hitbox-way-{id}"), &path, "branch-hitbox")
                        + metro_markup(
                            &spec,
                            &format!("branch-label-way-{id}"),
                            "branch-label branch-side-tributary",
                        )?
                        .as_str(),
                    choose(&c["river_id"], &c["wikidata_id"]),
                    self.mode,
                    &name,
                ));
                if self.r.debug {
                    cards.push(branch_card(c, self.width())?);
                    out.push(trigger(&format!("debug-card-branch-way-{id}")));
                }
                out.push("</g>".into());
                ids.scope(&id, &mut out[start.0..], &mut cards[start.1..]);
                continue;
            }
            let ly = self
                .lookup(
                    "label_positions",
                    &json!(["side_tributary", b["way_id"], c["way_id"]]),
                )
                .and_then(|v| v.as_f64())
                .unwrap_or(yy + 5.);
            if let Some(l) = leader(
                &format!("branch-label-leader-way-{id}"),
                (ox, yy),
                (lx - sign * 4., ly - 5.),
                "branch-label-leader",
            ) {
                out.push(l);
            }
            let path = format!(
                "M {ax:.2} {yy:.2} L {ox:.2} {yy:.2} L {lx:.2} {:.2}",
                ly - 5.
            );
            out.push(self.branch_label(
                c,
                lx,
                integer,
                ly,
                anchor,
                hitbox(&format!("branch-hitbox-way-{id}"), &path, "branch-hitbox"),
            )?);
            out.push("</g>".into());
            if self.r.debug {
                cards.push(branch_card(c, self.width())?);
            }
            ids.scope(&id, &mut out[start.0..], &mut cards[start.1..]);
        }
        for (ei, e) in arr(b, "side_events").into_iter().enumerate() {
            if text(e, "kind") == "fish_pass" && !self.r.show_fish_passes {
                continue;
            }
            let yy = self.y(num(e, "km")?)?;
            let (ax, _) = attachment(e)?;
            let id = identity(e);
            let o = id[0].as_str().unwrap_or("node");
            let slug = format!("{o}-{}", raw(&id[1]));
            out.push(format!("<g id=\"event-{slug}\" class=\"event event-object event-object-{} side-event\" data-osm-{o}-id=\"{}\">",text(e,"kind"),raw(&id[1])));
            out.push(format!(
                "<title>{}</title>",
                esc(crate::river_svg::event_title(text(e, "kind")))
            ));
            let symbol = arr(self.p, "side_event_symbols")
                .into_iter()
                .find(|p| p[0].as_u64() == Some(bi as u64) && p[1].as_u64() == Some(ei as u64))
                .ok_or("missing side event symbol")?;
            out.push(
                symbol[2]
                    .as_str()
                    .ok_or("invalid side event symbol")?
                    .to_owned(),
            );
            let label = strip(text(e, "label"));
            let mut parts = if label.is_empty() {
                Vec::new()
            } else {
                vec![esc(label)]
            };
            if self.r.debug {
                parts.push(trigger(&format!("debug-card-event-{slug}")));
                cards.push(event_card(e, self.width(), None)?);
            }
            if parts.is_empty() {
                out.push("</g>".into());
                continue;
            }
            let key = json!(["side_event", b["way_id"], id[0], id[1]]);
            let lx = self
                .lookup("label_x_positions", &key)
                .and_then(|v| v.as_f64())
                .unwrap_or(ax + sign * 18.);
            let ly = self
                .lookup("label_positions", &key)
                .and_then(|v| v.as_f64())
                .unwrap_or(yy + 5.);
            if let Some(l) = leader(
                &format!("event-label-leader-{slug}"),
                (ax + sign * 10., yy),
                (lx - sign * 4., ly - 5.),
                "event-label-leader",
            ) {
                out.push(l);
            }
            out.push(hitbox(
                &format!("event-hitbox-{slug}"),
                &format!("M {ax:.2} {yy:.2} L {lx:.2} {:.2}", ly - 5.),
                "event-hitbox",
            ));
            out.push(format!("<text id=\"event-label-{slug}\" class=\"event-label side-event-label\" x=\"{lx:.2}\" y=\"{ly:.2}\" text-anchor=\"{}\">{}</text>",if sign<0.{"end"}else{"start"},parts.join("")));
            out.push("</g>".into());
        }
        Ok(())
    }
    fn branches(&self) -> Result<(Vec<String>, Vec<String>), String> {
        let mut out = Vec::new();
        let mut cards = Vec::new();
        let mut ids = BranchIds::default();
        let x = num(self.p, "x")?;
        let diagonal = self.r.layout["diagonal"] == true;
        for rawindex in arr(self.p, "visible_branches") {
            let index = rawindex.as_u64().ok_or("invalid visible branch")? as usize;
            let b = &self.r.model["branches"][index];
            let sign = self
                .lookup("branch_signs", &b["way_id"])
                .and_then(|v| v.as_f64())
                .ok_or("missing branch side")?;
            let yy = self.y(num(b, "junction_km")?)?;
            let name = accessible(text(b, "kind"), text(b, "label"), true);
            let side = text(b, "kind") == "side_stream" && present(&b["rejoin_km"]);
            let id = raw(&b["way_id"]);
            let start = (out.len(), cards.len());
            let kind = text(b, "kind");
            let role = if text(b, "transfer_role").is_empty() {
                "unknown"
            } else {
                text(b, "transfer_role")
            };
            let geometry = self.geometry(index)?;
            if diagonal {
                let spec = self.spec(&json!(["branch", b["way_id"]]))?;
                let rel = if truth(&b["relation_id"]) && raw(&b["relation_id"]) != "0" {
                    format!("data-osm-relation-id=\"{}\" ", raw(&b["relation_id"]))
                } else {
                    String::new()
                };
                out.push(format!("<g id=\"branch-way-{id}\" class=\"branch-object branch-object-{kind} transfer-{role} metro-branch render-side-{}\" data-osm-way-id=\"{id}\" {rel}{}>",if sign<0.{"left"}else{"right"},attrs(&name,true)));
                out.push(title(&name));
                out.extend(geometry.clone());
                let bx = if side {
                    x + sign * num(&self.r.layout, "branch_length")?
                } else {
                    num(&spec, "outer_x")?
                };
                if truth(&b["label"]) || kind != "side_stream" || self.r.debug {
                    let path = geometry
                        .iter()
                        .find(|s| s.contains(&format!("id=\"branch-path-way-{id}\"")))
                        .ok_or("missing branch path")?;
                    let path = format!(
                        "{} M {bx:.2} {:.2} L {:.2} {:.2}",
                        path_attr(path)?,
                        num(&spec, "outer_y")?,
                        num(&spec, "x")?,
                        num(&spec, "y")?
                    );
                    out.push(link(
                        hitbox(&format!("branch-hitbox-way-{id}"), &path, "branch-hitbox")
                            + metro_markup(
                                &spec,
                                &format!("branch-label-way-{id}"),
                                &format!("branch-label branch-label-{kind}"),
                            )?
                            .as_str(),
                        choose(&b["river_id"], &b["wikidata_id"]),
                        self.mode,
                        &name,
                    ));
                }
                if side {
                    self.details(index, &mut ids, bx, sign, &mut out, &mut cards)?;
                }
                if self.r.debug {
                    cards.push(branch_card(b, self.width())?);
                    out.push(trigger(&format!("debug-card-branch-way-{id}")));
                }
                out.push("</g>".into());
                ids.scope(&id, &mut out[start.0..], &mut cards[start.1..]);
                continue;
            }
            let mut ys = arr(b, "connections")
                .into_iter()
                .map(|c| self.y(num(c, "km")?))
                .collect::<Result<Vec<_>, _>>()?;
            let span = if !ys.is_empty() {
                let kms = arr(b, "connections")
                    .into_iter()
                    .map(|c| num(c, "km"))
                    .collect::<Result<Vec<_>, _>>()?;
                kms.iter().copied().fold(f64::NEG_INFINITY, f64::max)
                    - kms.iter().copied().fold(f64::INFINITY, f64::min)
            } else if side {
                (num(b, "rejoin_km")? - num(b, "junction_km")?).abs()
            } else {
                0.
            };
            let short = side
                && num(self.p, "proportional_reference_plot")? * span / num(self.p, "max_km")?
                    < 48.;
            let bx = x + sign
                * num(
                    &self.r.layout,
                    if short {
                        "short_side_stream_length"
                    } else {
                        "branch_length"
                    },
                )?;
            let lx = bx + sign * 12.;
            let fish = if text(b, "waterway_type") == "fish_pass" {
                " branch-object-fish-pass"
            } else {
                ""
            };
            let underground = if truth(&b["underground"]) || truth(&b["underground_sections"]) {
                " branch-object-underground"
            } else {
                ""
            };
            let bank = if text(b, "side").is_empty() {
                "unknown"
            } else {
                text(b, "side")
            };
            let rel = if present(&b["relation_id"]) {
                format!(" data-osm-relation-id=\"{}\"", raw(&b["relation_id"]))
            } else {
                String::new()
            };
            let identity = if text(b, "river_id").starts_with(['R', 'W']) {
                format!(" data-river-id=\"{}\"", esc(text(b, "river_id")))
            } else if truth(&b["wikidata_id"]) {
                format!(" data-wikidata-id=\"{}\"", esc(text(b, "wikidata_id")))
            } else {
                String::new()
            };
            out.push(format!("<g id=\"branch-way-{id}\" class=\"branch-object branch-object-{kind} transfer-{role} side-{bank} render-side-{}{fish}{underground}\" data-osm-way-id=\"{id}\"{rel}{identity} {}>",if sign<0.{"left"}else{"right"},attrs(&name,!truth(choose(&b["river_id"],&b["wikidata_id"]))||self.mode=="none")));
            out.push(title(&name));
            out.extend(geometry);
            let (anchor_y, path) = if side {
                if ys.is_empty() {
                    ys = vec![yy, self.y(num(b, "rejoin_km")?)?];
                }
                ys.sort_by(f64::total_cmp);
                ys.dedup();
                let low = ys[0];
                let high = *ys.last().unwrap();
                let mid = (low + high) / 2.;
                let mut paths = vec![format!(
                    "M {} {low:.2} L {} {low:.2} L {} {high:.2} L {} {high:.2}",
                    x as i64, bx as i64, bx as i64, x as i64
                )];
                for py in ys.iter().skip(1).take(ys.len().saturating_sub(2)) {
                    paths.push(format!("M {} {py:.2} L {} {py:.2}", x as i64, bx as i64));
                }
                (mid, paths.join(" "))
            } else {
                let end = if kind == "waterway_contact" {
                    2. * x - bx
                } else {
                    x
                };
                (yy, format!("M {end:.2} {yy:.2} L {bx:.2} {yy:.2}"))
            };
            let ly = self
                .lookup("label_positions", &json!(["branch", b["way_id"]]))
                .and_then(|v| v.as_f64())
                .unwrap_or(anchor_y + 5.);
            if let Some(l) = leader(
                &format!("branch-label-leader-way-{id}"),
                (bx, anchor_y),
                (lx - sign * 4., ly - 5.),
                "branch-label-leader",
            ) {
                out.push(l);
            }
            let path = if side {
                format!("{path} M {bx:.2} {anchor_y:.2} L {lx:.2} {:.2}", ly - 5.)
            } else {
                format!("{path} L {lx:.2} {:.2}", ly - 5.)
            };
            let label = self.branch_label(
                b,
                lx,
                true,
                ly,
                if sign < 0. { "end" } else { "start" },
                hitbox(&format!("branch-hitbox-way-{id}"), &path, "branch-hitbox"),
            )?;
            if !label.is_empty() {
                out.push(label);
            }
            if kind == "side_stream" {
                self.details(index, &mut ids, bx, sign, &mut out, &mut cards)?;
            }
            if self.r.debug {
                cards.push(branch_card(b, self.width())?);
            }
            out.push("</g>".into());
            ids.scope(&id, &mut out[start.0..], &mut cards[start.1..]);
        }
        Ok((out, cards))
    }
}
pub(crate) fn run() -> Result<Value, String> {
    let input: Input = crate::worker_protocol::read_request().map_err(|e| e.to_string())?;
    build(input)
}

pub(crate) fn retained_file(
    model: &Value,
    river_id: &str,
    request: Value,
) -> Result<Value, String> {
    retained_file_owned(model.clone(), river_id, request)
}

pub(crate) fn retained_file_owned(
    mut model: Value,
    river_id: &str,
    mut request: Value,
) -> Result<Value, String> {
    let schema = request["schema_version"].as_u64().unwrap_or(0);
    if ![96, 121, 122, 125].contains(&schema) {
        return Err("retained SVG file requires schema 96, 121, 122 or 125".into());
    }
    let object = request
        .as_object_mut()
        .ok_or("invalid retained SVG request")?;
    let event_tokens = object.remove("event_tokens");
    let passage_tokens = object.remove("passage_tokens");
    if schema == 125 && (event_tokens.is_some() || passage_tokens.is_some()) {
        return Err("native publication SVG derives object tokens".into());
    }
    if schema != 125 && (event_tokens.is_none() || passage_tokens.is_none()) {
        return Err("missing SVG object tokens".into());
    }
    let m = model.as_object_mut().ok_or("invalid retained SVG model")?;
    m.insert("wikidata_id".into(), json!(river_id));
    m.remove("river_id");
    let sections = m
        .get("metadata")
        .and_then(|v| v.get("underground_main_sections"))
        .cloned()
        .unwrap_or(json!([]));
    m.remove("metadata");
    m.insert("underground_main_sections".into(), sections);
    m.entry("source_kind").or_insert(json!("point"));
    m.get_mut("passages")
        .and_then(Value::as_array_mut)
        .ok_or("invalid retained SVG passages")?
        .retain(|p| p["kind"] != "oxbow");
    for field in ["mouth_receiver", "source_waterbody"] {
        if m.get(field).is_some_and(|v| v["kind"] == "oxbow") {
            m.insert(field.into(), Value::Null);
        }
    }
    fn identifiers(value: &mut Value, id_field: bool) -> Result<(), String> {
        match value {
            Value::Object(map) => {
                for (key, value) in map {
                    identifiers(
                        value,
                        key.ends_with("_id") || key.ends_with("_ids") || key == "main_path",
                    )?;
                }
            }
            Value::Array(rows) => {
                for value in rows {
                    identifiers(value, id_field)?;
                }
            }
            Value::Number(number) if id_field && (number.is_i64() || number.is_u64()) => {
                *value = Value::String(number.to_string());
            }
            Value::Number(_) | Value::Bool(_) if id_field => {
                return Err("retained SVG IDs require integers or decimal strings".into());
            }
            _ => {}
        }
        Ok(())
    }
    let native_queries = if [121, 122, 125].contains(&schema) {
        Some(retained_queries(&model)?)
    } else {
        None
    };
    identifiers(&mut model, false)?;
    let event_tokens = event_tokens.unwrap_or_else(|| {
        json!((0..model["events"].as_array().map_or(0, Vec::len)).collect::<Vec<_>>())
    });
    let passage_tokens = passage_tokens.unwrap_or_else(|| {
        json!((0..model["passages"].as_array().map_or(0, Vec::len)).collect::<Vec<_>>())
    });
    for (field, tokens) in [("events", event_tokens), ("passages", passage_tokens)] {
        let records = model[field]
            .as_array_mut()
            .ok_or("invalid retained SVG objects")?;
        let tokens = tokens.as_array().ok_or("invalid SVG object tokens")?;
        if records.len() != tokens.len() {
            return Err("SVG object token count mismatch".into());
        }
        for (index, (record, token)) in records.iter_mut().zip(tokens).enumerate() {
            let token = token
                .as_u64()
                .filter(|token| *token <= index as u64)
                .ok_or("invalid SVG object token")? as usize;
            if tokens[token].as_u64() != Some(token as u64) {
                return Err("noncanonical SVG object token".into());
            }
            record
                .as_object_mut()
                .ok_or("invalid SVG object")?
                .insert("_object_token".into(), json!(token));
        }
    }
    let plan = object
        .get_mut("plan_request")
        .and_then(Value::as_object_mut)
        .ok_or("invalid retained SVG plan request")?;
    if plan.contains_key("model") {
        return Err("retained SVG request must not contain a model".into());
    }
    if let Some(queries) = native_queries {
        if plan.contains_key("y_queries") {
            return Err("native SVG schema derives queries from the retained model".into());
        }
        plan.insert("y_queries".into(), queries);
    }
    plan.insert("model".into(), model);
    object.insert(
        "schema_version".into(),
        json!(if cfg!(target_arch = "wasm32") { 94 } else { 95 }),
    );
    let mut result = build_output(
        serde_json::from_value(request).map_err(|e| e.to_string())?,
        schema == 122 || schema == 125,
    )?;
    result["schema_version"] = json!(schema);
    Ok(result)
}

// Match the reference query contract on the filtered publication model before
// decimal-string ID conversion. Integer IDs are not layout distances; floats
// and numeric values in distance/section fields are. Metadata is already
// reduced to underground_main_sections by retained_file.
fn retained_queries(model: &Value) -> Result<Value, String> {
    fn visit(value: &Value, distance: bool, out: &mut Vec<f64>) -> Result<(), String> {
        match value {
            Value::Object(map) => {
                for (key, item) in map {
                    visit(item, key.contains("km") || key.contains("sections"), out)?;
                }
            }
            Value::Array(items) => {
                for item in items {
                    visit(item, distance, out)?;
                }
            }
            Value::Number(n) if distance || n.is_f64() => {
                let number = n
                    .as_f64()
                    .filter(|n| n.is_finite())
                    .ok_or("non-finite retained SVG distance")?;
                out.push(number);
            }
            _ => {}
        }
        Ok(())
    }
    let length = model["main_length_km"]
        .as_f64()
        .filter(|n| n.is_finite())
        .ok_or("invalid retained SVG main length")?;
    let mut queries = vec![0., length];
    visit(model, false, &mut queries)?;
    queries.sort_by(f64::total_cmp);
    queries.dedup_by(|a, b| *a == *b);
    Ok(json!(queries))
}

// The compact file contract keeps its generated plan inside Rust. Check the
// plan's dimensions and source bindings before writing, rather than relying on
// a round trip through Python's model-bound plan decoder. Detailed independent
// layout equivalence remains exercised by schema 121 / compare mode.
fn validate_retained_plan(plan: &Value, request: &Request) -> Result<(), String> {
    let finite = |value: &Value| {
        value
            .as_f64()
            .filter(|n| n.is_finite())
            .ok_or("invalid compact SVG plan number")
    };
    let diagonal = request.layout["diagonal"] == true;
    for field in [
        "width",
        "x",
        "top",
        "bottom",
        "plot",
        "height",
        "proportional_reference_plot",
    ] {
        if finite(&plan[field])? < 0.
            || ((!diagonal || ["width", "x", "proportional_reference_plot"].contains(&field))
                && plan[field].as_u64().is_none())
        {
            return Err("invalid compact SVG plan dimensions".into());
        }
    }
    let width = finite(&plan["width"])?;
    let x = finite(&plan["x"])?;
    if width < finite(&request.layout["width"])?
        || x < finite(&request.layout["main_x"])?
        || (!diagonal
            && (plan["width"] != request.layout["width"] || plan["x"] != request.layout["main_x"]))
        || finite(&plan["plot"])? < 300.
        || finite(&plan["height"])?
            != finite(&plan["top"])? + finite(&plan["plot"])? + finite(&plan["bottom"])?
        || finite(&plan["max_km"])? <= 0.
    {
        return Err("inconsistent compact SVG plan dimensions".into());
    }
    for (field, source) in [
        ("visible_branches", "branches"),
        ("visible_events", "events"),
    ] {
        let count = request.model[source]
            .as_array()
            .ok_or("missing compact SVG source objects")?
            .len();
        let mut previous = None;
        for index in plan[field]
            .as_array()
            .ok_or("invalid compact SVG visibility")?
        {
            let index = index
                .as_u64()
                .ok_or("invalid compact SVG visibility index")?;
            if index >= count as u64 || previous.is_some_and(|p| index <= p) {
                return Err("invalid compact SVG visibility order".into());
            }
            previous = Some(index);
        }
    }
    let values = plan["y_values"]
        .as_array()
        .ok_or("invalid compact SVG projections")?;
    if values.len() != request.y_queries.len() {
        return Err("invalid compact SVG projection count".into());
    }
    for (value, expected) in values.iter().zip(&request.y_queries) {
        let pair = value
            .as_array()
            .filter(|p| p.len() == 2)
            .ok_or("invalid compact SVG projection")?;
        if finite(&pair[0])? != *expected {
            return Err("invalid compact SVG projection identity".into());
        }
        finite(&pair[1])?;
    }
    let passages = request.model["passages"]
        .as_array()
        .ok_or("missing compact SVG passages")?;
    let placements = plan["passage_placements"]
        .as_array()
        .ok_or("invalid compact SVG placements")?;
    let mut seen = std::collections::HashSet::new();
    if placements.len() != passages.len() {
        return Err("invalid compact SVG passage count".into());
    }
    for placement in placements {
        let index = placement["passage_index"]
            .as_u64()
            .ok_or("invalid compact SVG passage index")?;
        if index >= passages.len() as u64 || !seen.insert(index) {
            return Err("invalid compact SVG passage ownership".into());
        }
        let passage = &passages[index as usize];
        if placement["key"] != json!([passage["object_type"], passage["osm_id"]])
            || placement["depth"].as_u64().is_none()
            || finite(&placement["width"])? < 34.
        {
            return Err("invalid compact SVG passage binding".into());
        }
        for field in ["top_y", "bottom_y", "desired_label_y"] {
            finite(&placement[field])?;
        }
    }
    Ok(())
}

fn build(input: Input) -> Result<Value, String> {
    build_output(input, false)
}

fn build_output(input: Input, compact: bool) -> Result<Value, String> {
    if ![1, 94, 95].contains(&input.schema_version)
        || (input.schema_version != 1 && input.component != "document")
        || ((input.schema_version == 95) != input.output_path.is_some())
        || !["none", "direct", "host", "standalone"].contains(&input.waterway_link_mode.as_str())
    {
        return Err("invalid river document options".into());
    }
    if input.stylesheet.is_some() && input.stylesheet_reference.is_some() {
        return Err("conflicting document stylesheets".into());
    }
    let r = &input.plan_request;
    let p = if r.layout["diagonal"] == true {
        crate::metro_render_plan::run(r)?
    } else {
        crate::river_render_plan::run_request(r, None)?
    };
    if compact {
        validate_retained_plan(&p, r)?;
    }
    let d = Document {
        r,
        p: &p,
        mode: &input.waterway_link_mode,
    };
    if input.component == "branches" {
        let (parts, cards) = d.branches()?;
        Ok(json!({"schema_version":1,"parts":parts,"debug_cards":cards}))
    } else if input.component == "document" {
        let svg = d.document(
            input.stylesheet.as_deref(),
            input.stylesheet_reference.as_deref(),
        )?;
        if let Some(path) = input.output_path {
            crate::artifact_json::write(std::path::Path::new(&path), &svg)?;
            if compact {
                use sha2::{Digest, Sha256};
                return Ok(
                    json!({"schema_version":122,"river_id":r.model["wikidata_id"],
                    "output_path":path,"bytes":svg.len(),
                    "sha256":format!("{:x}", Sha256::digest(svg.as_bytes())),
                    "dimensions":{"width":p["width"],"height":p["height"]}}),
                );
            }
            Ok(
                json!({"schema_version":95,"plan":p,"river_id":r.model["wikidata_id"],
                "output_path":path,"bytes":svg.len()}),
            )
        } else if input.schema_version == 94 {
            Ok(json!({"schema_version":94,"plan":p,"svg":svg}))
        } else {
            Ok(json!({"schema_version":1,"svg":svg}))
        }
    } else if input.component == "terminals" {
        let mut parts = d.mouth()?;
        parts.extend(d.source_waterbody()?);
        parts.extend(d.source_donor()?);
        parts.extend(d.formation()?);
        Ok(json!({"schema_version":1,"parts":parts}))
    } else {
        Err("unknown river document component".into())
    }
}
fn terminal_spec(
    name: &str,
    sign: f64,
    outgoing: bool,
    length: f64,
    x: f64,
    y: f64,
    line_width: f64,
) -> Value {
    let d = if outgoing { 1. } else { -1. };
    let angle = sign * d * 30.;
    let slope = 30_f64.to_radians().tan();
    let ox = sign * length;
    let oy = d * length * slope;
    let tx = ox + sign * 8. - angle.to_radians().sin() * line_width / 2.;
    let ty = oy + d * 8. * slope + angle.to_radians().cos() * line_width / 2.;
    json!({"x":tx+x,"y":ty+y,"outer_x":ox+x,"outer_y":oy+y,"angle":angle,"sign":sign,"lines":[name]})
}
fn is_area(kind: &str) -> bool {
    ["lake", "pond", "reservoir", "basin", "sea", "water"].contains(&kind)
}
fn passage_card(p: &Value, width: i64) -> Result<String, String> {
    let name = accessible(text(p, "kind"), text(p, "label"), false);
    let mut rows = vec![
        format!(
            "Flusskilometer: {:.1}–{:.1} km",
            num(p, "downstream_km")?,
            num(p, "upstream_km")?
        ),
        object_link(text(p, "object_type"), &p["osm_id"], None),
        esc(&format!("Zuordnung: {}", raw(&p["match_method"]))),
    ];
    for id in arr(p, "matched_node_ids") {
        rows.push(object_link(
            "node",
            id,
            Some(format!("OSM node {} – Hauptlauftreffer", raw(id))),
        ));
    }
    Ok(card(
        &format!(
            "debug-card-passage-{}-{}",
            text(p, "object_type"),
            raw(&p["osm_id"])
        ),
        &name,
        rows,
        width,
    ))
}
impl Document<'_> {
    fn terminal_piece(&self, key: &str) -> Result<String, String> {
        self.p["terminal_geometry"][key]
            .as_str()
            .map(str::to_owned)
            .ok_or_else(|| format!("missing terminal fragment {key}"))
    }
    fn receiver_link(&self) -> Value {
        let m = &self.r.model;
        let r = &m["mouth_receiver"];
        let id = choose(&r["wikidata_id"], &r["river_id"]);
        if truth(id) {
            return id.clone();
        }
        let mut ids = Vec::new();
        for b in arr(m, "branches") {
            let path = arr(b, "path_node_ids");
            let ways = arr(b, "way_ids");
            let member = if ways.is_empty() {
                b["way_id"] == r["osm_id"]
            } else {
                ways.contains(&&r["osm_id"])
            };
            if text(r, "object_type") == "way"
                && text(b, "kind") == "transfer"
                && text(b, "transfer_role") == "source"
                && b["junction_node_id"] == m["mouth_node_id"]
                && path.first() == Some(&&m["mouth_node_id"])
                && member
            {
                let id = choose(&b["river_id"], &b["wikidata_id"]);
                if truth(id) && !ids.contains(id) {
                    ids.push(id.clone());
                }
            }
        }
        if ids.len() == 1 {
            ids.remove(0)
        } else {
            Value::Null
        }
    }
    fn mouth(&self) -> Result<Vec<String>, String> {
        let m = &self.r.model;
        let r = &m["mouth_receiver"];
        if !present(r) {
            return Ok(Vec::new());
        }
        let kind = if text(r, "kind").is_empty() {
            "unknown"
        } else {
            text(r, "kind")
        };
        if kind == "sea" {
            let width = num(self.p, "width")?;
            let y = self.y(0.)?;
            let depth = num(self.p, "height")? - y;
            let name = text(r, "name").trim();
            let label = if name.is_empty() { "Meer" } else { name };
            let obj = text(r, "object_type");
            let id = raw(&r["osm_id"]);
            return Ok(vec![
                format!("<g id=\"mouth-receiver-{obj}-{id}\" class=\"mouth-receiver receiver-sea\" data-osm-{obj}-id=\"{id}\" {}>", attrs(label, true)),
                title(label),
                format!("<rect id=\"mouth-receiver-shape\" class=\"mouth-receiver-shape receiver-area\" x=\"0\" y=\"{y:.2}\" width=\"{width:.2}\" height=\"{depth:.2}\"/>"),
                format!("<text id=\"mouth-receiver-label\" class=\"mouth-receiver-label\" x=\"{:.2}\" y=\"{:.2}\" text-anchor=\"middle\">{}</text>",
                    width / 2., y + 32_f64.min(depth / 2.), esc(label)),
                "</g>".into(),
            ]);
        }
        if is_area(kind)
            && arr(m, "passages").iter().any(|p| {
                p["object_type"] == r["object_type"]
                    && p["osm_id"] == r["osm_id"]
                    && p["downstream_node_id"] == m["mouth_node_id"]
                    && p["downstream_km"].as_f64() == Some(0.)
            })
        {
            return Ok(Vec::new());
        }
        let x = num(self.p, "x")?;
        let yy = self.y(0.)?;
        let half = num(&self.r.layout, "mouth_receiver_half_width")?;
        let id = self.receiver_link();
        let obj = text(r, "object_type");
        let osm = raw(&r["osm_id"]);
        if text(r, "connection_kind") == "continuation" {
            let name = format!(
                "Fortsetzung: {}",
                if text(r, "name").is_empty() {
                    "Gewässer"
                } else {
                    text(r, "name")
                }
            );
            let end = yy + 36.;
            let key = json!(["receiver"]);
            let lx = self
                .lookup("label_x_positions", &key)
                .and_then(|v| v.as_f64())
                .unwrap_or(x + 20.);
            let ly = self
                .lookup("label_positions", &key)
                .and_then(|v| v.as_f64())
                .unwrap_or(end + 2.);
            let sign = if lx < x { -1. } else { 1. };
            let anchor = if sign < 0. { "end" } else { "start" };
            let pointer = if (ly - (end + 2.)).abs() > 0.5 {
                leader(
                    "mouth-receiver-label-leader",
                    (x, end),
                    (lx - sign * 4., ly - 5.),
                    "receiver-label-leader",
                )
                .unwrap_or_default()
            } else {
                String::new()
            };
            let label = if text(r, "name").is_empty() {
                String::new()
            } else {
                format!("<text id=\"mouth-receiver-label\" class=\"mouth-receiver-label\" x=\"{:.2}\" y=\"{:.2}\" text-anchor=\"{anchor}\">{}</text>",lx,ly,esc(text(r,"name")))
            };
            let content=format!("<g id=\"mouth-receiver-{obj}-{osm}\" class=\"mouth-receiver receiver-continuation\" data-osm-{obj}-id=\"{osm}\" {}>{}{}{}{}{pointer}{label}</g>",attrs(&name,!truth(&id)||self.mode=="none"),title(&name),self.terminal_piece("mouth-receiver-line")?,self.terminal_piece("flow-mouth-receiver")?,hitbox("mouth-receiver-hitbox",&format!("M {x:.2} {yy:.2} L {x:.2} {end:.2} L {lx:.2} {ly:.2}"),"receiver-hitbox"));
            return Ok(vec![link(content, &id, self.mode, &name)]);
        }
        let branches = arr(m, "branches");
        let co = crate::river_render_plan::co_inflow(m, &branches).map(|i| branches[i]);
        let sign = if text(r, "bank") == "right" { -1. } else { 1. };
        let name = accessible(kind, text(r, "name"), false);
        let bank = if truth(&r["bank"]) {
            format!(" receiver-bank-{}", text(r, "bank"))
        } else {
            String::new()
        };
        let mut out=vec![format!("<g id=\"mouth-receiver-{obj}-{osm}\" class=\"mouth-receiver receiver-{kind}{bank}\" data-osm-{obj}-id=\"{osm}\" {}>",attrs(&name,!truth(&id)||self.mode=="none")),title(&name)];
        let diagonal = self.r.layout["diagonal"] == true;
        if is_area(kind) {
            out.push(self.terminal_piece("mouth-receiver-shape")?);
        } else {
            out.push(self.terminal_piece("mouth-receiver-line")?);
            let indicator = self.terminal_piece("flow-mouth-receiver")?;
            if diagonal {
                if ["left", "right"].contains(&text(r, "bank")) || co.is_some() {
                    out.push(indicator);
                }
            } else if co.is_some() || !indicator.is_empty() {
                out.push(indicator);
            }
        }
        if !text(r, "name").is_empty() {
            out.push(hitbox(
                "mouth-receiver-hitbox",
                &format!(
                    "M {:.2} {yy:.2} L {:.2} {yy:.2} M {x:.2} {yy:.2} L {x:.2} {:.2}",
                    x - half,
                    x + half,
                    yy + 43.
                ),
                "receiver-hitbox",
            ));
            let lx = if co.is_some() {
                raw(&json!(x + sign * half / 2.))
            } else {
                raw(&self.p["x"])
            };
            let ly = yy + if co.is_some() { 58. } else { 48. };
            out.push(format!("<text id=\"mouth-receiver-label\" class=\"mouth-receiver-label\" x=\"{lx}\" y=\"{ly:.2}\" text-anchor=\"middle\">{}</text>",esc(text(r,"name"))));
            if diagonal && !is_area(kind) {
                let s = terminal_spec(text(r, "name"), sign, true, half, x, yy, 8.);
                let (ex, ey) = (x + sign * half, yy + half * 30_f64.to_radians().tan());
                let (sx, sy) = if co.is_some() {
                    (x, yy)
                } else {
                    (x - sign * half, yy - half * 30_f64.to_radians().tan())
                };
                let n = out.len();
                out[n - 1] = metro_markup(&s, "mouth-receiver-label", "mouth-receiver-label")?;
                out[n - 2] = hitbox(
                    "mouth-receiver-hitbox",
                    &format!(
                        "M {sx:.2} {sy:.2} L {ex:.2} {ey:.2} L {:.2} {:.2}",
                        num(&s, "x")?,
                        num(&s, "y")?
                    ),
                    "receiver-hitbox",
                );
            }
        }
        out.push("</g>".into());
        let mut result = Vec::new();
        if let Some(b) = co {
            let sx = x - sign * half;
            let sy = yy
                - if diagonal {
                    half * 30_f64.to_radians().tan()
                } else {
                    36.
                };
            let name = format!("Zufluss: {}", text(b, "label"));
            let label = if diagonal {
                metro_markup(
                    &terminal_spec(text(b, "label"), -sign, false, half, x, yy, 5.),
                    "mouth-co-inflow-label",
                    "branch-label",
                )?
            } else {
                format!("<text class=\"source-branch-label\" x=\"{sx:.2}\" y=\"{:.2}\" text-anchor=\"middle\">{}</text>",sy-11.,esc(text(b,"label")))
            };
            let bid = raw(&b["way_id"]);
            let content=format!("<g id=\"mouth-co-inflow-way-{bid}\" class=\"mouth-co-inflow\" data-osm-way-id=\"{bid}\">{}{}{}{label}</g>",title(&name),self.terminal_piece("mouth-co-inflow-path")?,self.terminal_piece("flow-mouth-co-inflow")?);
            result.push(link(
                content,
                choose(&b["river_id"], &b["wikidata_id"]),
                self.mode,
                &name,
            ));
        }
        result.push(link(out.join(""), &id, self.mode, &name));
        Ok(result)
    }
    fn source_waterbody(&self) -> Result<Vec<String>, String> {
        let w = &self.r.model["source_waterbody"];
        if !present(w) {
            return Ok(Vec::new());
        }
        let x = num(self.p, "x")?;
        let yy = self.y(num(&self.r.model, "main_length_km")?)?;
        let half = num(&self.r.layout, "mouth_receiver_half_width")?;
        let kind = if text(w, "kind").is_empty() {
            "unknown"
        } else {
            text(w, "kind")
        };
        let name = accessible(kind, text(w, "name"), false);
        let obj = text(w, "object_type");
        let id = raw(&w["osm_id"]);
        let mut out=vec![format!("<g id=\"source-waterbody-{obj}-{id}\" class=\"source-waterbody receiver-{kind}\" data-osm-{obj}-id=\"{id}\" {}>",attrs(&name,!truth(&w["wikidata_id"])||self.mode=="none")),title(&name),self.terminal_piece("source-waterbody-shape")?];
        if !text(w, "name").is_empty() {
            let rim = yy - 16.;
            out.push(hitbox(
                "source-waterbody-hitbox",
                &format!(
                    "M {:.2} {rim:.2} L {:.2} {rim:.2} M {x:.2} {rim:.2} L {x:.2} {:.2}",
                    x - half,
                    x + half,
                    yy - 32.
                ),
                "receiver-hitbox",
            ));
            out.push(format!("<text id=\"source-waterbody-label\" class=\"source-waterbody-label\" x=\"{}\" y=\"{:.2}\" text-anchor=\"middle\">{}</text>",raw(&self.p["x"]),yy-27.,esc(text(w,"name"))));
        }
        out.push("</g>".into());
        Ok(vec![link(
            out.join(""),
            &w["wikidata_id"],
            self.mode,
            &name,
        )])
    }
    fn source_donor(&self) -> Result<Vec<String>, String> {
        let w = &self.r.model["source_donor"];
        if !present(w) {
            return Ok(Vec::new());
        }
        let x = num(self.p, "x")?;
        let yy = self.y(num(&self.r.model, "main_length_km")?)?;
        let half = num(&self.r.layout, "mouth_receiver_half_width")?;
        let obj = text(w, "object_type");
        let id = raw(&w["osm_id"]);
        let name = if text(w, "connection_kind") == "continuation" {
            format!(
                "Fortsetzung aus: {}",
                if text(w, "name").is_empty() {
                    "Quellgewässer"
                } else {
                    text(w, "name")
                }
            )
        } else if text(w, "name").is_empty() {
            "Quellfluss".into()
        } else {
            format!("Quellfluss: {}", text(w, "name"))
        };
        if text(w, "connection_kind") == "continuation" {
            let idlink = choose(&w["wikidata_id"], &w["river_id"]);
            let start = yy - 36.;
            let label = format!(
                "{} — {:.1} km",
                if text(w, "name").is_empty() {
                    "Quellgewässer"
                } else {
                    text(w, "name")
                },
                num(&self.r.model, "main_length_km")?
            );
            let content=format!("<g id=\"source-donor-{obj}-{id}\" class=\"source-donor source-continuation\" data-osm-{obj}-id=\"{id}\" {}>{}{}{}{}<text id=\"source-donor-label\" class=\"mouth-receiver-label source-donor-label\" x=\"{:.2}\" y=\"{:.2}\" text-anchor=\"start\">{}</text></g>",attrs(&name,!truth(idlink)||self.mode=="none"),title(&name),self.terminal_piece("source-donor-line")?,self.terminal_piece("flow-source-donor")?,hitbox("source-donor-hitbox",&format!("M {x:.2} {start:.2} L {x:.2} {yy:.2} L {:.2} {:.2}",x+20.,yy-12.),"receiver-hitbox"),x+20.,yy-12.,esc(&label));
            return Ok(vec![link(content, idlink, self.mode, &name)]);
        }
        let kind = if text(w, "kind").is_empty() {
            "river"
        } else {
            text(w, "kind")
        };
        if self.r.layout["diagonal"].as_bool().unwrap_or(false) {
            let sign = if text(w, "flow_direction") == "left" {
                -1.
            } else {
                1.
            };
            let rise = half * 30_f64.to_radians().tan();
            let (sx, sy, ex, ey) = (x - sign * half, yy - rise, x + sign * half, yy + rise);
            let mut spec = crate::metro_render_plan::source_donor_label(w, half);
            let lx = num(&spec, "x")? + x;
            let ly = num(&spec, "y")? + yy;
            spec["x"] = json!(lx);
            spec["y"] = json!(ly);
            let markup = metro_markup(
                &spec,
                "source-donor-label",
                "mouth-receiver-label source-donor-label",
            )?;
            let content = format!("<g id=\"source-donor-{obj}-{id}\" class=\"source-donor receiver-{}\" data-osm-{obj}-id=\"{id}\" {}>{}{}{}{}{markup}</g>",
                esc(kind), attrs(&name, !truth(&w["wikidata_id"]) || self.mode == "none"), title(&name),
                self.terminal_piece("source-donor-line")?, self.terminal_piece("flow-source-donor")?,
                hitbox("source-donor-hitbox", &format!("M {sx:.2} {sy:.2} L {ex:.2} {ey:.2} M {sx:.2} {sy:.2} L {lx:.2} {ly:.2}"), "receiver-hitbox"));
            return Ok(vec![link(content, &w["wikidata_id"], self.mode, &name)]);
        }
        let out=[format!("<g id=\"source-donor-{obj}-{id}\" class=\"source-donor receiver-{}\" data-osm-{obj}-id=\"{id}\" {}>",esc(kind),attrs(&name,!truth(&w["wikidata_id"])||self.mode=="none")),title(&name),self.terminal_piece("source-donor-line")?,self.terminal_piece("flow-source-donor")?,hitbox("source-donor-hitbox",&format!("M {:.2} {yy:.2} L {:.2} {yy:.2} M {x:.2} {yy:.2} L {x:.2} {:.2}",x-half,x+half,yy-35.),"receiver-hitbox"),format!("<text id=\"source-donor-label\" class=\"mouth-receiver-label source-donor-label\" x=\"{}\" y=\"{:.2}\" text-anchor=\"middle\">{}</text>",raw(&self.p["x"]),yy-39.,esc(if text(w,"name").is_empty(){"Quellfluss"}else{text(w,"name")})),"</g>".into()];
        Ok(vec![link(
            out.join(""),
            &w["wikidata_id"],
            self.mode,
            &name,
        )])
    }
    fn formation(&self) -> Result<Vec<String>, String> {
        let branches = arr(&self.r.model, "source_branches");
        if branches.len() < 2 {
            return Ok(Vec::new());
        }
        let x = num(self.p, "x")?;
        let yy = self.y(num(&self.r.model, "main_length_km")?)?;
        let diagonal = self.r.layout["diagonal"] == true;
        let mut span = num(&self.r.layout, "branch_length")? + 35.;
        if diagonal {
            let width = branches
                .iter()
                .map(|b| crate::metro_render_plan::text_width(text(b, "name")))
                .fold(0., f64::max);
            span = span.max((width + 16.) * (branches.len() - 1) as f64 / 2.);
        }
        let rise = if diagonal {
            span * 30_f64.to_radians().tan()
        } else {
            58.
        };
        let mut out = vec!["<g id=\"source-formation\" class=\"source-formation\">".into()];
        let mut ids = BranchIds::default();
        for (i, b) in branches.iter().enumerate() {
            let start = out.len();
            let offset = if branches.len() == 2 {
                if i == 0 {
                    -span
                } else {
                    span
                }
            } else {
                -span + i as f64 * (span * 2. / (branches.len() - 1) as f64)
            };
            let sx = x + offset;
            let sy = yy - rise;
            let id = raw(&b["way_id"]);
            let name = format!("Quellfluss: {}", text(b, "name"));
            let rel = if present(&b["relation_id"]) {
                format!(" data-osm-relation-id=\"{}\"", raw(&b["relation_id"]))
            } else {
                String::new()
            };
            out.push(format!("<g id=\"source-branch-way-{id}\" class=\"source-branch-object source-branch-{i}\" data-osm-way-id=\"{id}\"{rel} {}>",attrs(&name,!truth(&b["wikidata_id"])||self.mode=="none")));
            out.push(title(&name));
            out.push(self.terminal_piece(&format!("source-branch-path-{i}"))?);
            out.push(self.terminal_piece(&format!("flow-source-branch-{i}"))?);
            let label=format!("<text id=\"source-branch-label-way-{id}\" class=\"source-branch-label\" x=\"{sx:.2}\" y=\"{:.2}\" text-anchor=\"middle\">{}</text>",sy-11.,esc(text(b,"name")));
            let hit = hitbox(
                &format!("source-branch-hitbox-way-{id}"),
                &format!(
                    "M {x:.2} {yy:.2} L {sx:.2} {sy:.2} L {sx:.2} {:.2}",
                    sy - 11.
                ),
                "branch-hitbox",
            );
            out.push(link(
                hit + label.as_str(),
                &b["wikidata_id"],
                self.mode,
                &name,
            ));
            out.push("</g>".into());
            ids.scope(&id, &mut out[start..], &mut []);
        }
        out.push("</g>".into());
        Ok(out)
    }
}
impl Document<'_> {
    fn document(
        &self,
        stylesheet: Option<&str>,
        reference: Option<&str>,
    ) -> Result<String, String> {
        let m = &self.r.model;
        let mut out = vec!["<?xml version=\"1.0\" encoding=\"UTF-8\"?>".into()];
        if let Some(reference) = reference {
            out.push(format!(
                "<?xml-stylesheet type=\"text/css\" href=\"{}\"?>",
                esc(reference)
            ));
        }
        let identity = if text(m, "wikidata_id").starts_with(['R', 'W']) {
            "data-river-id"
        } else {
            "data-wikidata-id"
        };
        out.push(format!("<svg id=\"flussdiagramme\" class=\"flussdiagramme\" {identity}=\"{}\" data-embedded=\"{}\" data-waterway-link-mode=\"{}\" data-vertical-scale=\"{}\" xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 {} {}\">",esc(text(m,"wikidata_id")),self.r.embedded,self.mode,self.r.vertical_scale,raw(&self.p["width"]),raw(&self.p["height"])));
        out.push(format!(
            "<title id=\"document-title\">{}</title>",
            esc(text(m, "name"))
        ));
        out.push(
            "<rect id=\"background\" class=\"background\" width=\"100%\" height=\"100%\"/>".into(),
        );
        if !self.r.embedded {
            out.push(format!("<text id=\"river-title\" class=\"title\" x=\"{}\" y=\"48\" text-anchor=\"middle\">{}</text>",raw(&self.p["x"]),esc(text(m,"name"))));
        }
        out.push("<g id=\"branch-layer\" class=\"svg-layer branch-layer\">".into());
        if reference.is_some_and(|href| href.starts_with("../../diagram-")) {
            out.insert(3, "<!--diagram-style-->".into());
        }
        if let Some(css) = stylesheet {
            out.insert(2, format!("<style>\n{css}\n</style>"));
        }
        out.extend(self.mouth()?);
        let waterbody = &m["source_waterbody"];
        let source_waterbody_events = if crate::river_svg::unnamed_water_area(
            text(waterbody, "kind"),
            text(waterbody, "name"),
        ) {
            self.source_waterbody()?
        } else {
            out.extend(self.source_waterbody()?);
            Vec::new()
        };
        out.extend(self.source_donor()?);
        out.extend(self.formation()?);
        let (branches, mut cards) = self.branches()?;
        out.extend(branches);
        out.push("</g>".into());
        out.push("<g id=\"passage-layer\" class=\"svg-layer passage-layer\">".into());
        let containers = arr(self.p, "passage_containers");
        let shapes = arr(self.p, "passage_shapes");
        let interactions = arr(self.p, "passage_interactions");
        let labels = arr(self.p, "passage_labels");
        let mut passage_events = Vec::new();
        for (i, placement) in arr(self.p, "passage_placements").iter().enumerate() {
            let index = placement["passage_index"]
                .as_u64()
                .ok_or("invalid passage index")? as usize;
            let passage = &m["passages"][index];
            let layer = if crate::river_svg::unnamed_water_area(
                text(passage, "kind"),
                text(passage, "label"),
            ) {
                &mut passage_events
            } else {
                &mut out
            };
            let parts = containers[i][1]
                .as_array()
                .ok_or("invalid passage container")?;
            layer.push(
                parts[0]
                    .as_str()
                    .ok_or("invalid passage opening")?
                    .to_owned(),
            );
            layer.push(parts[1].as_str().ok_or("invalid passage title")?.to_owned());
            layer.push(
                shapes[i][1]
                    .as_str()
                    .ok_or("invalid passage shape")?
                    .to_owned(),
            );
            for s in interactions[i][1]
                .as_array()
                .ok_or("invalid passage pointers")?
            {
                layer.push(s.as_str().ok_or("invalid passage pointer")?.to_owned());
            }
            layer.push(
                labels[i][1]
                    .as_str()
                    .ok_or("invalid passage label")?
                    .to_owned(),
            );
            layer.push(
                parts[2]
                    .as_str()
                    .ok_or("invalid passage closing")?
                    .to_owned(),
            );
            if self.r.debug {
                cards.push(passage_card(passage, self.width())?);
            }
        }
        out.push("</g>".into());
        for s in arr(self.p, "main_stem_layer") {
            out.push(s.as_str().ok_or("invalid main stem layer")?.to_owned());
        }
        out.push("<g id=\"event-layer\" class=\"svg-layer event-layer\">".into());
        out.extend(source_waterbody_events);
        out.extend(passage_events);
        let containers = arr(self.p, "event_containers");
        let symbols = arr(self.p, "event_symbols");
        let annotations = arr(self.p, "event_annotations");
        for (i, index) in arr(self.p, "visible_events").iter().enumerate() {
            let parts = containers[i][1]
                .as_array()
                .ok_or("invalid event container")?;
            out.push(parts[0].as_str().ok_or("invalid event opening")?.to_owned());
            let event = &m["events"][index.as_u64().ok_or("invalid event index")? as usize];
            out.push(format!(
                "<title>{}</title>",
                esc(crate::river_svg::event_title(text(event, "kind")))
            ));
            out.push(
                symbols[i][1]
                    .as_str()
                    .ok_or("invalid event symbol")?
                    .to_owned(),
            );
            for s in annotations[i][1]
                .as_array()
                .ok_or("invalid event annotations")?
            {
                out.push(s.as_str().ok_or("invalid event annotation")?.to_owned());
            }
            if self.r.debug {
                cards.push(event_card(event, self.width(), Some(m))?);
            }
            out.push(parts[1].as_str().ok_or("invalid event closing")?.to_owned());
        }
        out.push("</g>".into());
        if self.r.legend {
            for s in arr(self.p, "legend_layer") {
                out.push(s.as_str().ok_or("invalid legend")?.to_owned());
            }
        }
        if !cards.is_empty() {
            out.push("<g id=\"debug-card-layer\" class=\"debug-card-layer\">".into());
            out.extend(cards);
            out.push("</g>".into());
        }
        out.push("</svg>".into());
        crate::svg_reuse::complete(&out.join("\n"))
    }
}

#[cfg(test)]
mod compact_contract_tests {
    use super::*;

    #[test]
    fn repeated_branches_keep_osm_identity_and_scope_local_references() {
        let mut ids = BranchIds::default();
        for prefix in ["branch", "source-branch"] {
            let mut parts = [format!(
                r##"<g id="{prefix}-way-42" data-osm-way-id="42"><clipPath id="flow-{prefix}-way-42-clip"/><g clip-path="url(#flow-{prefix}-way-42-clip)"/><a href="#debug-card-branch-way-42"/></g>"##
            )];
            let mut cards = [r#"<g id="debug-card-branch-way-42"/>"#.to_string()];
            ids.scope("42", &mut parts, &mut cards);
            assert!(parts[0].contains(&format!(r#"id="{prefix}-way-42""#)));
            ids.scope("42", &mut parts, &mut cards);
            assert!(parts[0].contains(r#"data-osm-way-id="42""#));
            assert!(parts[0].contains(&format!(r#"id="{prefix}-way-42-instance-2""#)));
            assert_eq!(parts[0].matches("42-instance-2-clip").count(), 2);
            assert!(parts[0].contains("#debug-card-branch-way-42-instance-2"));
            assert!(cards[0].contains("debug-card-branch-way-42-instance-2"));
            ids = BranchIds::default();
        }
    }

    #[test]
    fn normalizes_visible_text_in_complete_svg() {
        assert_eq!(
            crate::svg_reuse::complete("<svg>o\u{308}</svg>").unwrap(),
            "<svg>ö</svg>"
        );
    }

    fn fixture() -> (Value, Request) {
        let plan = json!({"width":400,"x":200,"top":20,"bottom":20,"plot":300,
            "height":340,"proportional_reference_plot":300,"max_km":5.,
            "visible_branches":[0],"visible_events":[0,1],"y_values":[[0.,320.],[5.,20.]],
            "passage_placements":[{"passage_index":0,"key":["way","10"],"depth":0,
                "width":34,"top_y":20.,"bottom_y":100.,"desired_label_y":60.}]});
        let request = serde_json::from_value(json!({"schema_version":73,
            "layout":{"diagonal":false,"width":400,"main_x":200},
            "model":{"branches":[{}],"events":[{},{}],"passages":[{"object_type":"way","osm_id":"10"}]},
            "debug":false,"embedded":false,"legend":false,"show_unnamed_tributaries":false,
            "show_fish_passes":false,"vertical_scale":"uniform","y_queries":[0.,5.]})).unwrap();
        (plan, request)
    }

    #[test]
    fn generated_plan_contract_preserves_source_and_plan() {
        let (plan, request) = fixture();
        let original = plan.clone();
        validate_retained_plan(&plan, &request).unwrap();
        assert_eq!(plan, original);
        assert_eq!(request.model["events"].as_array().unwrap().len(), 2);
    }

    #[test]
    fn invalid_dimensions_indices_projections_and_passage_bindings_are_errors() {
        for (pointer, value) in [
            ("/width", json!(-1)),
            ("/width", json!(400.5)),
            ("/x", json!(199)),
            ("/plot", json!(299)),
            ("/height", json!(341)),
            ("/max_km", json!(0)),
            ("/visible_events", json!([2])),
            ("/visible_events", json!([1, 0])),
            ("/visible_events", json!([true])),
            ("/visible_branches", json!([0, 0])),
            ("/y_values", json!([])),
            ("/y_values/0", json!([0.])),
            ("/y_values/0/0", json!(1.)),
            ("/y_values/0/1", Value::Null),
            ("/passage_placements", json!([])),
            ("/passage_placements/0/passage_index", json!(2)),
            ("/passage_placements/0/key", json!(["way", "11"])),
            ("/passage_placements/0/depth", json!(-1)),
            ("/passage_placements/0/width", json!(33)),
            ("/passage_placements/0/top_y", json!("invalid")),
        ] {
            let (mut plan, request) = fixture();
            *plan.pointer_mut(pointer).unwrap() = value;
            assert!(
                validate_retained_plan(&plan, &request).is_err(),
                "{pointer}"
            );
        }
    }
}
