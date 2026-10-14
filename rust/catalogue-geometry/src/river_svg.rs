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
