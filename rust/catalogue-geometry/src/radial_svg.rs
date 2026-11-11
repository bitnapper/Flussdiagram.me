//! Radial standing-water layout and SVG serialization, without Python layout data.
use crate::artifact_json;
use serde::Deserialize;
use serde_json::{json, Value};
use std::{collections::VecDeque, path::PathBuf, sync::LazyLock};
const CSS: &str = r##"svg.waterbody-diagram text{font-family:system-ui,sans-serif;fill:#183344}svg.waterbody-diagram .small{font-size:14px;fill:#506678}svg.waterbody-diagram .name{font-size:19px;font-weight:600}svg.waterbody-diagram a:hover .name{text-decoration:underline}svg.waterbody-diagram .inflow{stroke:#21875b}svg.waterbody-diagram .outflow{stroke:#b76814}svg.waterbody-diagram .main-flow{stroke:#087ea0}svg.waterbody-diagram .unknown{stroke:#66737c;stroke-dasharray:5 5}svg.waterbody-diagram .pipe{fill:none;stroke-width:9;stroke-linecap:round}svg.waterbody-diagram .chevron{fill:none;stroke:#fff;stroke-width:3;stroke-linejoin:round}svg.waterbody-diagram .label-guide{fill:none;stroke:#8ca3ae;stroke-width:1}@media(prefers-color-scheme:dark){svg.waterbody-diagram .background{fill:#12232e}svg.waterbody-diagram text{fill:#e7f3f7}svg.waterbody-diagram .small{fill:#b7cad4}svg.waterbody-diagram .lake{fill:#153f52;stroke:#4dc4dd}svg.waterbody-diagram .inflow{stroke:#83dbab}svg.waterbody-diagram .outflow{stroke:#ffc26d}svg.waterbody-diagram .main-flow{stroke:#52cbe7}svg.waterbody-diagram .chevron{stroke:#12232e}}"##;
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    schema_version: u32,
    data: Data,
    primary_outflow: Option<String>,
    allow_unresolved: bool,
    embedded: bool,
    area_decimal: Option<String>,
    output_path: Option<PathBuf>,
}
#[derive(Deserialize)]
struct Data {
    name: String,
    river_id: String,
    center: [f64; 2],
    ports: Vec<Port>,
    waterbody_kind: Option<String>,
}
#[derive(Deserialize)]
struct Port {
    name: String,
    river_id: String,
    direction: String,
    lon: f64,
    lat: f64,
    shore_order: Option<usize>,
}
struct Label {
    port: usize,
    angle: f64,
    end: (f64, f64),
    x: f64,
    y: f64,
    alignment: &'static str,
    lines: Vec<String>,
    height: usize,
}
fn esc(value: &str) -> String {
    value
        .replace('&', "&amp;")
        .replace('<', "&lt;")
        .replace('>', "&gt;")
        .replace('"', "&quot;")
        .replace('\'', "&#x27;")
}
fn py(value: f64) -> String {
    artifact_json::number(&serde_json::Number::from_f64(value).expect("finite layout"))
}
fn word(c: char) -> bool {
    static WORD: LazyLock<regex::Regex> =
        LazyLock::new(|| regex::Regex::new(r"^[\p{L}\p{N}_]$").unwrap());
    WORD.is_match(&c.to_string())
}
fn letter(c: char) -> bool {
    static DECIMAL: LazyLock<regex::Regex> =
        LazyLock::new(|| regex::Regex::new(r"^\p{Nd}$").unwrap());
    word(c) && !DECIMAL.is_match(&c.to_string())
}
fn punct(c: char) -> bool {
    word(c) || "!\"'&.,?".contains(c)
}
fn space(c: char) -> bool {
    c == ' '
}
// Match TextWrapper's default word chunks, including its contextual hyphen rules.
fn chunks(text: &str) -> VecDeque<Vec<char>> {
    let mut chars = Vec::new();
    let mut column = 0;
    for c in text.chars() {
        if c == '\t' {
            let count = 8 - column % 8;
            chars.extend(std::iter::repeat_n(' ', count));
            column += count;
        } else {
            if c == '\n' || c == '\r' {
                column = 0;
            } else {
                column += 1;
            }
            chars.push(if "\n\r\x0b\x0c".contains(c) { ' ' } else { c });
        }
    }
    let mut result = VecDeque::new();
    let mut start = 0;
    while start < chars.len() {
        if space(chars[start]) {
            let mut end = start + 1;
            while end < chars.len() && space(chars[end]) {
                end += 1;
            }
            result.push_back(chars[start..end].to_vec());
            start = end;
            continue;
        }
        if chars[start] == '-' && start > 0 && punct(chars[start - 1]) {
            let mut end = start;
            while end < chars.len() && chars[end] == '-' {
                end += 1;
            }
            if end - start >= 2 && end < chars.len() && word(chars[end]) {
                result.push_back(chars[start..end].to_vec());
                start = end;
                continue;
            }
        }
        let mut end = start + 1;
        loop {
            if end == chars.len() || space(chars[end]) {
                break;
            }
            if chars[end - 1] == '-' {
                let left = (end >= 3 && letter(chars[end - 3]) && letter(chars[end - 2]))
                    || (end >= 4
                        && letter(chars[end - 4])
                        && chars[end - 3] == '-'
                        && letter(chars[end - 2]));
                let mut right = end;
                if right < chars.len() && letter(chars[right]) {
                    right += 1;
                    if right < chars.len() && chars[right] == '-' {
                        right += 1;
                    }
                    if left && right < chars.len() && letter(chars[right]) {
                        break;
                    }
                }
            }
            if punct(chars[end - 1]) && chars[end] == '-' {
                let mut next = end;
                while next < chars.len() && chars[next] == '-' {
                    next += 1;
                }
                if next - end >= 2 && next < chars.len() && word(chars[next]) {
                    break;
                }
            }
            end += 1;
        }
        result.push_back(chars[start..end].to_vec());
        start = end;
    }
    result
}
fn blank(s: &[char]) -> bool {
    s.iter()
        .all(|c| c.is_whitespace() || matches!(*c, '\x1c'..='\x1f'))
}
pub(crate) fn wrap(text: &str, width: usize) -> Vec<String> {
    let mut chunks = chunks(text);
    let mut lines = Vec::new();
    while !chunks.is_empty() {
        if !lines.is_empty() && chunks.front().is_some_and(|c| blank(c)) {
            chunks.pop_front();
        }
        let mut current: Vec<Vec<char>> = Vec::new();
        let mut len = 0;
        while let Some(chunk) = chunks.front() {
            if len + chunk.len() > width {
                break;
            }
            len += chunk.len();
            current.push(chunks.pop_front().unwrap());
        }
        if chunks.front().is_some_and(|c| c.len() > width) {
            let chunk = chunks.front_mut().unwrap();
            let mut end = width - len;
            if let Some(hyphen) = chunk[..end].iter().rposition(|c| *c == '-') {
                if hyphen > 0 && chunk[..hyphen].iter().any(|c| *c != '-') {
                    end = hyphen + 1;
                }
            }
            current.push(chunk.drain(..end).collect());
        }
        if current.last().is_some_and(|c| blank(c)) {
            current.pop();
        }
        if !current.is_empty() {
            lines.push(current.into_iter().flatten().collect());
        }
    }
    lines
}
fn arranged_ports(ports: &[Port], primary: Option<usize>) -> Vec<usize> {
    let stable = |a: usize, b: usize| {
        let (a, b) = (&ports[a], &ports[b]);
        b.lat
            .partial_cmp(&a.lat)
            .unwrap()
            .then_with(|| a.lon.partial_cmp(&b.lon).unwrap())
            .then_with(|| a.river_id.cmp(&b.river_id))
            .then_with(|| a.direction.cmp(&b.direction))
            .then_with(|| a.name.cmp(&b.name))
    };
    let inlets: Vec<_> = (0..ports.len())
        .filter(|&i| ports[i].direction == "inflow")
        .collect();
    let through: Vec<_> = inlets
        .iter()
        .copied()
        .filter(|&i| primary.is_some_and(|j| ports[i].river_id == ports[j].river_id))
        .collect();
    let anchor = match through.as_slice() {
        [inlet] => Some(*inlet),
        _ => inlets
            .iter()
            .copied()
            .min_by(|&a, &b| stable(a, b))
            .or_else(|| (0..ports.len()).min_by(|&a, &b| stable(a, b))),
    };
    let (mut known, mut unknown): (Vec<_>, Vec<_>) =
        (0..ports.len()).partition(|&i| ports[i].shore_order.is_some());
    known.sort_by(|&a, &b| {
        ports[a]
            .shore_order
            .cmp(&ports[b].shore_order)
            .then_with(|| stable(a, b))
    });
    unknown.sort_by(|&a, &b| stable(a, b));
    if let Some(anchor) = anchor {
        if let Some(index) = known.iter().position(|&i| i == anchor) {
            known.rotate_left(index);
        } else {
            known.insert(0, anchor);
            unknown.retain(|&i| i != anchor);
        }
    }
    known.extend(unknown);
    known
}
fn position(angle: f64, distance: f64, cx: f64, cy: f64) -> (f64, f64) {
    let theta = angle * (std::f64::consts::PI / 180.);
    (cx + theta.sin() * distance, cy - theta.cos() * distance)
}
fn role(direction: &str) -> &'static str {
    match direction {
        "inflow" => "Zufluss",
        "outflow" => "Abfluss",
        _ => "Richtung ungeklärt",
    }
}
// ceil(Decimal(shortest input) / 1000000, 2 places), before float display.
fn area_text(decimal: Option<&str>) -> Result<Option<String>, String> {
    let Some(decimal) = decimal else {
        return Ok(None);
    };
    let value: f64 = decimal.parse().map_err(|_| "invalid area decimal")?;
    if !value.is_finite() || value <= 0. {
        return Ok(None);
    }
    let (mantissa, exp) = decimal
        .split_once(['e', 'E'])
        .map_or(Ok((decimal, 0)), |(m, e)| {
            e.parse::<i32>()
                .map(|e| (m, e))
                .map_err(|_| "invalid area exponent")
        })?;
    let point = mantissa.find('.').unwrap_or(mantissa.len()) as i32;
    let mut digits: String = mantissa.chars().filter(|c| c.is_ascii_digit()).collect();
    let cut = point + exp - 4;
    let mut cents = if cut <= 0 {
        "0".to_string()
    } else {
        digits.chars().take(cut as usize).collect()
    };
    if cut > digits.len() as i32 {
        if cut > 30 {
            return Err("area exceeds decimal precision".into());
        }
        cents.push_str(&"0".repeat(cut as usize - digits.len()));
    }
    let tail = if cut <= 0 {
        digits.as_str()
    } else {
        digits.get(cut as usize..).unwrap_or("")
    };
    if tail.bytes().any(|c| c != b'0') {
        let mut carry = true;
        digits.clear();
        for c in cents.bytes().rev() {
            let n = (c - b'0') + u8::from(carry);
            carry = n == 10;
            digits.push((b'0' + n % 10) as char);
        }
        if carry {
            digits.push('1');
        }
        cents = digits.chars().rev().collect();
    }
    cents = cents.trim_start_matches('0').to_string();
    if cents.is_empty() {
        return Ok(None);
    }
    if cents.len() > 28 {
        return Err("area exceeds decimal precision".into());
    }
    while cents.len() < 3 {
        cents.insert(0, '0');
    }
    let split = cents.len() - 2;
    let area: f64 = format!("{}.{}", &cents[..split], &cents[split..])
        .parse()
        .map_err(|_| "invalid quantized area")?;
    Ok(Some(
        format!("{area:.2}")
            .trim_end_matches('0')
            .trim_end_matches('.')
            .replace('.', ","),
    ))
}
fn render(r: &Request) -> Result<String, String> {
    let data = &r.data;
    let ports = &data.ports;
    if data.center.iter().any(|v| !v.is_finite())
        || ports.iter().any(|p| {
            !p.lon.is_finite()
                || !p.lat.is_finite()
                || !matches!(p.direction.as_str(), "inflow" | "outflow" | "unknown")
        })
    {
        return Err("invalid radial coordinates or direction".into());
    }
    let outlets: Vec<_> = ports
        .iter()
        .enumerate()
        .filter(|(_, p)| p.direction == "outflow")
        .map(|(i, _)| i)
        .collect();
    let choices: Vec<_> = outlets
        .iter()
        .copied()
        .filter(|&i| {
            r.primary_outflow
                .as_ref()
                .is_none_or(|id| id.is_empty() || id == &ports[i].river_id)
        })
        .collect();
    if choices.len() != 1 && !r.allow_unresolved {
        return Err(
            "Primären Abfluss eindeutig auswählen; mehrere oder keine belegten Abflüsse".into(),
        );
    }
    let primary = if choices.len() == 1 {
        Some(choices[0])
    } else {
        None
    };
    let arranged = arranged_ports(ports, primary);
    let shore_note = if ports.iter().any(|p| p.shore_order.is_none()) {
        " Die Uferreihenfolge ist für mindestens einen Anschluss ungeklärt."
    } else {
        ""
    };
    let mut body = wrap(&data.name, 22);
    if body.is_empty() {
        body.push(data.river_id.clone());
    }
    let radius = 158
        .max(ports.len() * 14)
        .max(26 * (body.len() - 1) + 48)
        .max(body.iter().map(|s| s.chars().count()).max().unwrap() * 13 + 16);
    let reach = radius + 72;
    let mut cx = reach + 290;
    let mut cy = reach + 190;
    let mut labels = Vec::new();
    for (index, &port) in arranged.iter().enumerate() {
        let mut lines = wrap(&ports[port].name, 26);
        if lines.is_empty() {
            lines.push(ports[port].river_id.clone());
        }
        let angle = (index * 360) as f64 / arranged.len() as f64;
        let end = position(angle, reach as f64, cx as f64, cy as f64);
        let (x, mut y) = end;
        let alignment = if (x - cx as f64).abs() < 25. {
            y += if y < (cy as f64) {
                -17. - (22 * (lines.len() - 1)) as f64
            } else {
                31.
            };
            "middle"
        } else {
            y += 7. - (11 * (lines.len() - 1)) as f64;
            if x > cx as f64 { "start" } else { "end" }
        };
        let height = 22 * (lines.len() - 1) + 24;
        labels.push(Label {
            port,
            angle,
            end,
            x,
            y,
            alignment,
            lines,
            height,
        });
    }
    // Font-size-wide envelopes match the reference, including wide Unicode glyphs.
    let middle_width = labels
        .iter()
        .filter(|l| l.alignment == "middle")
        .map(|l| l.lines.iter().map(|s| s.chars().count()).max().unwrap() * 19)
        .max()
        .unwrap_or(0);
    for alignment in ["start", "end"] {
        let mut side: Vec<_> = (0..labels.len())
            .filter(|&i| labels[i].alignment == alignment)
            .collect();
        side.sort_by(|&a, &b| labels[a].end.1.total_cmp(&labels[b].end.1));
        let mut next_y = f64::NEG_INFINITY;
        for index in side {
            let label = &mut labels[index];
            label.y = label.y.max(next_y);
            next_y = label.y + label.height as f64 + 8.;
            let top = label.y - 19.;
            let distance = (top - cy as f64)
                .max(cy as f64 - (top + label.height as f64))
                .max(0.);
            // Use the widest part of the pipe envelope at the label's height.
            let pipe_edge = ((reach * reach) as f64 - distance * distance).max(0.).sqrt();
            let offset = (label.end.0 - cx as f64)
                .abs()
                .max(pipe_edge)
                .max((middle_width / 2 + 16) as f64)
                + 12.;
            label.x = if alignment == "start" {
                cx as f64 + offset
            } else {
                cx as f64 - offset
            };
        }
    }
    let extent = labels
        .iter()
        .map(|l| {
            let text_width = l.lines.iter().map(|s| s.chars().count()).max().unwrap() * 19;
            (l.x - cx as f64).abs()
                + text_width as f64 / if l.alignment == "middle" { 2. } else { 1. }
                + 16.
        })
        .fold(cx as f64, f64::max);
    let shift = extent.ceil() as usize - cx;
    cx += shift;
    for label in &mut labels {
        label.x += shift as f64;
        label.end.0 += shift as f64;
    }
    let width = 2 * cx;
    let mut top = ((cy - radius) as f64).min(
        labels
            .iter()
            .map(|l| l.y - 24.)
            .fold(f64::INFINITY, f64::min),
    ) - 16.;
    let mut heading_lines = Vec::new();
    if !r.embedded {
        heading_lines = wrap(&data.name, ((width - 120) / 32).max(1));
        if heading_lines.is_empty() {
            heading_lines.push(data.river_id.clone());
        }
        let heading_bottom = 101 + 38 * (heading_lines.len() - 1);
        let vertical_shift = (heading_bottom as f64 + 48. - top).ceil().max(0.) as usize;
        cy += vertical_shift;
        for label in &mut labels {
            label.y += vertical_shift as f64;
            label.end.1 += vertical_shift as f64;
        }
        top = 0.;
    }
    let bottom = ((cy + radius) as f64).max(
        labels
            .iter()
            .map(|l| l.y + l.height as f64)
            .fold(f64::NEG_INFINITY, f64::max),
    ) + 16.;
    let integer_bounds = labels.is_empty() || (!r.embedded && bottom == (cy + radius + 16) as f64);
    let top_s = if !r.embedded || labels.is_empty() {
        format!("{top:.0}")
    } else {
        py(top)
    };
    let height = bottom - top;
    let height_s = if integer_bounds {
        format!("{height:.0}")
    } else {
        py(height)
    };
    let mut out=vec![format!(r##"<svg class="waterbody-diagram" xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height_s}" viewBox="0 {top_s} {width} {height_s}" data-embedded="{}" role="img" aria-labelledby="waterbody-title waterbody-description">"##,r.embedded),
        format!("<title id=\"waterbody-title\">{} – Anschlussdiagramm</title>",esc(&data.name)),
        format!("<desc id=\"waterbody-description\">Schematisches Anschlussdiagramm. Anschlüsse gleichmäßig verteilt und senkrecht zur Kreislinie. Chevrons zeigen belegte Fließrichtungen.{shore_note}</desc>"),
        format!("<style>{CSS}</style>"),
        format!(r##"<rect class="background" y="{top_s}" width="{width}" height="{height_s}" fill="#f6fafc"/>"##),
        format!(r##"<circle class="lake" cx="{cx}" cy="{cy}" r="{radius}" fill="#d9eff5" stroke="#087ea0" stroke-width="6"/>"##)];
    if !r.embedded {
        out.push(r##"<text class="heading" x="60" y="60" font-size="15" letter-spacing="2">STEHENDES GEWÄSSER</text>"##.into());
        for (index, text) in heading_lines.iter().enumerate() {
            out.push(format!(
                r##"<text class="heading" x="60" y="{}" font-size="32" font-weight="650">{}</text>"##,
                101 + 38 * index, esc(text)
            ));
        }
    }
    for (index, text) in body.iter().enumerate() {
        let y = cy as i64 - 10 - 26 * (body.len() as i64 - 1) + 26 * index as i64;
        out.push(format!(r##"<text x="{cx}" y="{y}" text-anchor="middle" font-size="26" font-weight="650">{}</text>"##,esc(text)));
    }
    if let Some(area) = area_text(r.area_decimal.as_deref())? {
        out.push(format!(r##"<text x="{cx}" y="{}" text-anchor="middle" font-size="18">{area} km² Wasserfläche</text>"##,cy+23));
    }
    let kind = match data.waterbody_kind.as_deref() {
        Some("reservoir") => "Stausee",
        Some("lake") => "See",
        Some("pond") => "Teich",
        Some("basin") => "Becken",
        _ => "Wasserfläche",
    };
    out.push(format!(
        r##"<text x="{cx}" y="{}" text-anchor="middle" class="small">{kind}</text>"##,
        cy + 51
    ));
    for label in &labels {
        let port = &ports[label.port];
        let start = position(label.angle, radius as f64, cx as f64, cy as f64);
        let end = label.end;
        let direction = &port.direction;
        let id = &port.river_id;
        let flow = if primary.is_some_and(|p| ports[p].river_id == *id) && direction != "unknown" {
            " main-flow"
        } else {
            ""
        };
        let hash = if id.starts_with('Q') {
            format!("wikidata={id}")
        } else {
            format!(
                "osm={}/{}",
                if id.starts_with('R') {
                    "relation"
                } else {
                    "way"
                },
                id.get(1..).unwrap_or("")
            )
        };
        let shore = if port.shore_order.is_none() {
            " – Uferposition in der Reihenfolge ungeklärt"
        } else {
            ""
        };
        out.push(format!(r##"<a href="https://flussdiagram.me/#{}" data-river-id="{}" role="link" tabindex="0" class="waterway-link waterway-link-hosted"><title>{} – {}{shore}</title>"##,hash,esc(id),esc(&port.name),role(direction)));
        out.push(format!(
            r##"<path class="pipe {direction}{flow}" d="M {:.2} {:.2} L {:.2} {:.2}"/>"##,
            start.0, start.1, end.0, end.1
        ));
        if direction != "unknown" {
            let dx = end.0 - start.0;
            let dy = end.1 - start.1;
            let length = dx.hypot(dy);
            let mut ux = dx / length;
            let mut uy = dy / length;
            if direction == "inflow" {
                ux = -ux;
                uy = -uy;
            }
            for fraction in [0.38, 0.7] {
                let mx = start.0 + dx * fraction;
                let my = start.1 + dy * fraction;
                out.push(format!(
                    r##"<path class="chevron" d="M {:.2} {:.2} L {:.2} {:.2} L {:.2} {:.2}"/>"##,
                    mx - ux * 4. - uy * 4.,
                    my - uy * 4. + ux * 4.,
                    mx + ux * 3.,
                    my + uy * 3.,
                    mx - ux * 4. + uy * 4.,
                    my - uy * 4. - ux * 4.
                ));
            }
        }
        let x = label.x;
        let y = label.y;
        let align = label.alignment;
        if align != "middle" {
            let guide_y = y + (11 * (label.lines.len() - 1)) as f64 - 7.;
            if (x - end.0).abs() > 24. || (guide_y - end.1).abs() > 16. {
                let guide_x = if align == "start" { x - 4. } else { x + 4. };
                out.push(format!(
                    r##"<path class="label-guide" d="M {:.2} {:.2} L {guide_x:.2} {guide_y:.2}"/>"##,
                    end.0, end.1
                ));
            }
        }
        for (i, text) in label.lines.iter().enumerate() {
            out.push(format!(
                r##"<text class="name" x="{x:.2}" y="{:.2}" text-anchor="{align}">{}</text>"##,
                y + (22 * i) as f64,
                esc(text)
            ));
        }
        out.push("</a>".into());
    }
    out.push("</svg>".into());
    Ok(out.join("\n"))
}
pub(super) fn publication_svg(
    data: &Value,
    primary: &Value,
    embedded: bool,
) -> Result<String, String> {
    let area_decimal = data["area_m2"]
        .as_number()
        .filter(|n| n.as_f64().is_some_and(|v| v > 0.0))
        .map(artifact_json::number);
    let request: Request = serde_json::from_value(json!({"schema_version":55,"data":data,
        "primary_outflow":primary,"allow_unresolved":true,"embedded":embedded,
        "area_decimal":area_decimal,"output_path":null}))
    .map_err(|e| e.to_string())?;
    render(&request)
}

pub fn run() -> Result<Value, String> {
    let request: Request = crate::worker_protocol::read_request().map_err(|e| e.to_string())?;
    if request.schema_version != 55 {
        return Err("invalid radial SVG schema".into());
    }
    let svg = render(&request)?;
    if let Some(path) = request.output_path {
        artifact_json::write(&path, &svg)?;
        Ok(json!({"schema_version":1,"bytes":svg.len()}))
    } else {
        Ok(json!({"schema_version":1,"svg":svg}))
    }
}
