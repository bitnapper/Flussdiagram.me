//! Direct SVG paint references and an immutable catalogue of shared glyphs.
use regex::Regex;
use sha2::{Digest, Sha256};
use std::{
    collections::{BTreeMap, BTreeSet},
    sync::LazyLock,
};

static REFERENCES: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r##"(?:href="#|fill="url\(#)(rfp-(?:symbol|chevron)-[^"\)]+)"##).unwrap()
});
static PATTERN: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"^rfp-chevron-([0-9]+)p([0-9]{2})$").unwrap());

fn key(value: &str) -> String {
    format!("{:x}", Sha256::digest(value.as_bytes()))[..16].into()
}

const WATERBODY_PICTOGRAM: &str = "<path class=\"symbol-water\" d=\"M -9 -5 Q -6 -8 -3 -5 T 3 -5 T 9 -5 M -9 1 Q -6 -2 -3 1 T 3 1 T 9 1 M -9 7 Q -6 4 -3 7 T 3 7 T 9 7\"/>";

fn pictogram(kind: &str) -> &'static str {
    match kind {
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
    }
}

static SYMBOLS: LazyLock<BTreeMap<&'static str, (String, String)>> = LazyLock::new(|| {
    let mut result = BTreeMap::new();
    for kind in [
        "waterbody",
        "waterfall",
        "weir",
        "ford",
        "bridge",
        "dam",
        "aqueduct",
        "air_shaft",
        "mine_shaft",
        "fish_pass",
        "source",
        "formation",
        "mouth",
        "point",
    ] {
        let (geometry, css) = if kind == "fish_pass" {
            ("<path class=\"fish-pass-symbol-tail\" d=\"M -7 0 L -13 -6 L -13 6 Z\"/><ellipse class=\"fish-pass-symbol-body\" cx=\"1\" cy=\"0\" rx=\"9\" ry=\"5\"/><circle class=\"fish-pass-symbol-eye\" cx=\"5\" cy=\"-1.5\" r=\"1\"/>".to_owned(),"fish-pass-symbol".to_owned())
        } else if !pictogram(kind).is_empty() {
            let mut classes = ["event-symbol".to_owned(), format!("event-{kind}")];
            classes.sort();
            (
                format!(
                    "<circle class=\"symbol-backdrop\" r=\"12\"/>{}",
                    pictogram(kind)
                ),
                classes.join(" "),
            )
        } else {
            let radius = match kind {
                "mouth" => 9,
                "source" | "formation" => 7,
                _ => 5,
            };
            (format!("<circle r=\"{radius}\"/>"), String::new())
        };
        let id = format!("rfp-symbol-{}", key(&format!("{css}|{geometry}")));
        let style = if css.is_empty() {
            String::new()
        } else {
            format!(" class=\"{css}\"")
        };
        let definition = format!("<symbol id=\"{id}\"{style} viewBox=\"-14 -14 28 28\" overflow=\"visible\">{geometry}</symbol>");
        let instance =
            format!("<use href=\"#{id}\" x=\"-14\" y=\"-14\" width=\"28\" height=\"28\"/>");
        result.insert(kind, (instance, definition));
    }
    result
});

pub(crate) fn symbol_use(kind: &str) -> &'static str {
    SYMBOLS.get(kind).unwrap_or(&SYMBOLS["point"]).0.as_str()
}

pub(crate) fn is_pictogram(kind: &str) -> bool {
    !pictogram(kind).is_empty()
}

pub(crate) fn pattern_band(length: f64, width: f64, phase: f64) -> String {
    let height = format!("{width:.2}");
    let id = format!("rfp-chevron-{}", height.replace('.', "p"));
    let first = format!("{:.2}", -12. - phase).parse::<f64>().unwrap();
    let mut phase = (8. - first).rem_euclid(20.);
    if phase.abs() < 0.005 || (phase - 20.).abs() < 0.005 {
        phase = 0.;
    }
    let transform = if phase == 0. {
        String::new()
    } else {
        format!(" transform=\"translate({:.2} 0)\"", -phase)
    };
    format!("<rect class=\"flow-pattern\" x=\"{phase:.2}\" y=\"{:.2}\" width=\"{length:.2}\" height=\"{height}\"{transform} fill=\"url(#{id})\"/>",-width/2.)
}

fn pattern_definition(id: &str) -> Result<String, String> {
    let c = PATTERN
        .captures(id)
        .ok_or("unknown SVG pattern reference")?;
    let height = format!("{}.{}", &c[1], &c[2]);
    let width = height
        .parse::<f64>()
        .map_err(|_| "invalid SVG pattern width")?;
    if !width.is_finite() || width <= 0. {
        return Err("invalid SVG pattern width".into());
    }
    let half = width / 2.;
    let y = format!("{:.2}", -half);
    let tip = half * 35_f64.to_radians().tan();
    let points = [
        (8., -half),
        (8. + tip, 0.),
        (8., half),
        (12., half),
        (12. + tip, 0.),
        (12., -half),
    ]
    .iter()
    .map(|(x, y)| format!("{x:.2},{y:.2}"))
    .collect::<Vec<_>>()
    .join(" ");
    Ok(format!("<pattern id=\"{id}\" patternUnits=\"userSpaceOnUse\" x=\"0\" y=\"{y}\" width=\"20\" height=\"{height}\" viewBox=\"0 {y} 20 {height}\"><polygon class=\"flow-chevron\" points=\"{points}\"/></pattern>"))
}

/// Include referenced catalogue definitions; fragment geometry is never rewritten.
pub(crate) fn complete(document: &str) -> Result<String, String> {
    let ids: BTreeSet<_> = REFERENCES
        .captures_iter(document)
        .map(|c| c[1].to_owned())
        .collect();
    let mut definitions = String::new();
    for id in ids {
        if document.contains(&format!("id=\"{id}\"")) {
            continue;
        }
        if id.starts_with("rfp-chevron-") {
            definitions.push_str(&pattern_definition(&id)?);
        } else {
            let definition = SYMBOLS
                .values()
                .find(|(_, d)| d.starts_with(&format!("<symbol id=\"{id}\"")))
                .ok_or("unknown SVG symbol reference")?;
            definitions.push_str(&definition.1);
        }
    }
    if definitions.is_empty() {
        return Ok(document.to_owned());
    }
    let start = document
        .find("<svg ")
        .ok_or("reusable SVG definitions require a document root")?;
    let end = start
        + document[start..]
            .find('>')
            .ok_or("invalid SVG document root")?
        + 1;
    Ok(format!(
        "{}<defs>{definitions}</defs>{}",
        &document[..end],
        &document[end..]
    ))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn direct_bands_have_constant_size_and_one_definition() {
        let short = pattern_band(42., 5., 3.25);
        let long = pattern_band(1e12, 5., 3.25);
        assert!(!long.contains("polygon"));
        assert!(long.len() < short.len() + 20);
        let doc = complete(&format!(
            "<svg xmlns=\"http://www.w3.org/2000/svg\">{short}{long}</svg>"
        ))
        .unwrap();
        assert_eq!(doc.matches("<pattern ").count(), 1);
        assert_eq!(doc.matches("<polygon ").count(), 1);
        assert_eq!(complete(&doc).unwrap(), doc);
    }
    #[test]
    fn direct_glyphs_have_no_geometry_and_definitions_are_local() {
        let instance = symbol_use("weir");
        assert!(!instance.contains("path"));
        let doc = complete(&format!(
            "<svg xmlns=\"http://www.w3.org/2000/svg\">{instance}{instance}</svg>"
        ))
        .unwrap();
        assert_eq!(doc.matches("<symbol ").count(), 1);
        assert_eq!(doc.matches("<use ").count(), 2);
        assert!(
            !complete("<svg xmlns=\"http://www.w3.org/2000/svg\"></svg>")
                .unwrap()
                .contains("<defs>")
        );
        assert!(complete(
            "<svg xmlns=\"http://www.w3.org/2000/svg\"><use href=\"#rfp-symbol-missing\"/></svg>"
        )
        .is_err());
    }
}
