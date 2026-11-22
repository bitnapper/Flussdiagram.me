//! Final SVG paint compaction; instance identity and validated geometry stay intact.
use regex::{Captures, Regex};
use sha2::{Digest, Sha256};
use std::{
    collections::{BTreeMap, BTreeSet},
    sync::LazyLock,
};

static GROUP: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r#"<g(?P<attrs>[^>]*)>(?P<body>(?:<title>[^<]*</title>|<(?:path|circle|ellipse|polygon|rect)\b[^>]*/>)*)</g>"#).unwrap()
});
static ATTR: LazyLock<Regex> = LazyLock::new(|| Regex::new(r#"([\w:-]+)="([^"]*)""#).unwrap());
static TITLE: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"<title>[^<]*</title>").unwrap());
static CIRCLE: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"<circle(?P<attrs>[^>]*)/>").unwrap());
static CLIP: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r#"<clipPath id="([^"]+)"><rect x="0" y="([^"]+)" width="([^"]+)" height="([^"]+)"/></clipPath>"#).unwrap()
});
static BANDS: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r##"<g clip-path="url\(#([^"]+)\)">((?:<polygon class="flow-chevron" points="[^"]+"/>)+)</g>"##).unwrap()
});
static POLYGON: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r#"<polygon class="flow-chevron" points="([^"]+)"/>"#).unwrap());

fn key(value: &str) -> String {
    format!("{:x}", Sha256::digest(value.as_bytes()))[..16].into()
}
fn symbol(definitions: &mut BTreeMap<String, String>, geometry: &str, css: &str) -> String {
    let id = format!("rfp-symbol-{}", key(&format!("{css}|{geometry}")));
    let style = if css.is_empty() {
        String::new()
    } else {
        format!(" class=\"{css}\"")
    };
    definitions.insert(id.clone(), format!("<symbol id=\"{id}\"{style} viewBox=\"-14 -14 28 28\" overflow=\"visible\">{geometry}</symbol>"));
    format!("<use href=\"#{id}\" x=\"-14\" y=\"-14\" width=\"28\" height=\"28\"/>")
}

pub(crate) fn compact(document: &str) -> Result<String, String> {
    let mut definitions = BTreeMap::new();
    let result = GROUP.replace_all(document, |c: &Captures<'_>| {
        let attrs = &c["attrs"];
        let classes = ATTR
            .captures_iter(attrs)
            .find(|a| &a[1] == "class")
            .map(|a| a[2].to_owned())
            .unwrap_or_default();
        let classes: BTreeSet<_> = classes.split_whitespace().collect();
        if !classes.contains("event-symbol") && !classes.contains("fish-pass-symbol") {
            return c[0].to_owned();
        }
        let geometry = TITLE.replace_all(&c["body"], "");
        if geometry.is_empty() {
            return c[0].to_owned();
        }
        let css = if classes.contains("fish-pass-symbol") {
            "fish-pass-symbol".into()
        } else {
            classes
                .iter()
                .filter(|s| **s == "event-symbol" || s.starts_with("event-"))
                .copied()
                .collect::<Vec<_>>()
                .join(" ")
        };
        let titles = TITLE
            .find_iter(&c["body"])
            .map(|m| m.as_str())
            .collect::<String>();
        format!(
            "<g{attrs}>{titles}{}</g>",
            symbol(&mut definitions, &geometry, &css)
        )
    });
    let result = CIRCLE.replace_all(&result, |c: &Captures<'_>| {
        let attrs: Vec<_> = ATTR
            .captures_iter(&c["attrs"])
            .map(|a| (a[1].to_owned(), a[2].to_owned()))
            .collect();
        let get = |name: &str| {
            attrs
                .iter()
                .find(|(key, _)| key == name)
                .map(|(_, v)| v.as_str())
        };
        if !get("class")
            .unwrap_or("")
            .split_whitespace()
            .any(|v| v == "event-symbol")
        {
            return c[0].to_owned();
        }
        let (Some(x), Some(y), Some(radius)) = (get("cx"), get("cy"), get("r")) else {
            return c[0].to_owned();
        };
        let retained = attrs
            .iter()
            .filter(|(key, _)| !["cx", "cy", "r"].contains(&key.as_str()))
            .map(|(key, value)| format!(" {key}=\"{value}\""))
            .collect::<String>();
        let geometry = format!("<circle r=\"{radius}\"/>");
        format!(
            "<g{retained} transform=\"translate({x} {y})\">{}</g>",
            symbol(&mut definitions, &geometry, "")
        )
    });
    let clips: BTreeMap<_, _> = CLIP
        .captures_iter(&result)
        .map(|c| {
            (
                c[1].to_owned(),
                (c[2].to_owned(), c[3].to_owned(), c[4].to_owned()),
            )
        })
        .collect();
    let result = BANDS.replace_all(&result, |c: &Captures<'_>| {
        let Some((y,width,height)) = clips.get(&c[1]) else { return c[0].to_owned(); };
        let polygon = POLYGON.captures(&c[2]).unwrap();
        let numbers: Vec<f64> = polygon[1].split(|v: char| v == ',' || v.is_whitespace())
            .filter(|v| !v.is_empty()).filter_map(|v| v.parse().ok()).collect();
        if numbers.len() != 12 { return c[0].to_owned(); }
        let first = numbers[0];
        let half = height.parse::<f64>().unwrap() / 2.;
        let tip = half * 35_f64.to_radians().tan();
        let unit = [(8., -half), (8. + tip, 0.), (8., half), (12., half), (12. + tip, 0.), (12., -half)];
        let points = unit.iter().map(|(x,y)| format!("{x:.2},{y:.2}"))
            .collect::<Vec<_>>().join(" ");
        let geometry = format!("<polygon class=\"flow-chevron\" points=\"{points}\"/>");
        let id = format!("rfp-chevron-{}", key(&format!("{height}|{geometry}")));
        definitions.insert(id.clone(), format!("<pattern id=\"{id}\" patternUnits=\"userSpaceOnUse\" x=\"0\" y=\"{y}\" width=\"20\" height=\"{height}\" viewBox=\"0 {y} 20 {height}\">{geometry}</pattern>"));
        let mut phase = (8. - first).rem_euclid(20.);
        if phase.abs() < 0.005 || (phase - 20.).abs() < 0.005 { phase = 0.; }
        let transform = if phase != 0. { format!(" transform=\"translate({:.2} 0)\"", -phase) } else { String::new() };
        format!("<g clip-path=\"url(#{})\"><rect class=\"flow-pattern\" x=\"{phase:.2}\" y=\"{y}\" width=\"{width}\" height=\"{height}\"{transform} fill=\"url(#{id})\"/></g>", &c[1])
    });
    if definitions.is_empty() {
        return Ok(result.into_owned());
    }
    let start = result
        .find("<svg ")
        .ok_or("Reusable SVG definitions require a document root")?;
    let end = start
        + result[start..]
            .find('>')
            .ok_or("Invalid SVG document root")?
        + 1;
    let content = definitions.into_values().collect::<String>();
    Ok(format!(
        "{}<defs>{content}</defs>{}",
        &result[..end],
        &result[end..]
    ))
}

#[cfg(test)]
mod tests {
    use super::compact;
    use serde_json::json;

    #[test]
    fn repeated_events_have_one_definition_and_keep_their_instances() {
        let a = crate::river_svg::event_symbol(
            &json!({"kind":"weir","object_type":"node","osm_id":"1"}),
            &json!(20),
            20.,
            "event",
        );
        let b = crate::river_svg::event_symbol(
            &json!({"kind":"weir","object_type":"node","osm_id":"2"}),
            &json!(50),
            20.,
            "event",
        );
        let result = compact(&format!(
            "<svg xmlns=\"http://www.w3.org/2000/svg\">{a}{b}</svg>"
        ))
        .unwrap();
        assert_eq!(result.matches("<symbol ").count(), 1);
        assert_eq!(result.matches("<use ").count(), 2);
        assert!(result.contains("id=\"event-symbol-node-1\""));
        assert!(result.contains("id=\"event-symbol-node-2\""));
        assert_eq!(compact(&result).unwrap(), result);
    }

    #[test]
    fn long_flow_is_one_pattern_cell_without_per_chevron_markup() {
        let a = crate::river_svg::flow_line(0., 0., 10000., 0., 5., "first");
        let b = crate::river_svg::flow_line(0., 20., 300., 20., 5., "second");
        let result = compact(&format!(
            "<svg xmlns=\"http://www.w3.org/2000/svg\">{a}{b}</svg>"
        ))
        .unwrap();
        assert_eq!(result.matches("<pattern ").count(), 1);
        assert_eq!(result.matches("<polygon ").count(), 1);
        assert_eq!(result.matches("class=\"flow-pattern\"").count(), 2);
        assert!(result.len() < 2000);
        assert_eq!(compact(&result).unwrap(), result);
    }
}
