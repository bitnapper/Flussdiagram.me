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

pub(crate) fn stylesheet_name(css: &str) -> String {
    format!("diagram-{}.css", key(css))
}

static SYMBOLS: LazyLock<BTreeMap<String, (String, String)>> = LazyLock::new(|| {
    let mut result = BTreeMap::new();
    let origin = crate::shared_data::PAINT.symbol_origin;
    let size = crate::shared_data::PAINT.symbol_size;
    let kinds = crate::shared_data::PICTOGRAMS
        .keys()
        .chain(crate::shared_data::PAINT.circle_radii.keys())
        .map(String::as_str)
        .chain(std::iter::once("fish_pass"));
    for kind in kinds {
        let (geometry, css) = if kind == "fish_pass" {
            (
                format!(
                    "{}{}",
                    crate::shared_data::PAINT.symbol_backdrop,
                    crate::shared_data::PAINT.fish
                ),
                "event-symbol fish-pass-symbol".to_owned(),
            )
        } else if !crate::shared_data::pictogram(kind).is_empty() {
            let mut classes = ["event-symbol".to_owned(), format!("event-{kind}")];
            classes.sort();
            (
                format!(
                    "{}{}",
                    crate::shared_data::PAINT.symbol_backdrop,
                    crate::shared_data::pictogram(kind)
                ),
                classes.join(" "),
            )
        } else {
            let radius = crate::shared_data::PAINT.circle_radii[kind];
            (format!("<circle r=\"{radius}\"/>"), String::new())
        };
        let id = format!("rfp-symbol-{}", key(&format!("{css}|{geometry}")));
        let style = if css.is_empty() {
            String::new()
        } else {
            format!(" class=\"{css}\"")
        };
        let definition = format!("<symbol id=\"{id}\"{style} viewBox=\"{origin} {origin} {size} {size}\" overflow=\"visible\">{geometry}</symbol>");
        let instance =
            format!("<use href=\"#{id}\" x=\"{origin}\" y=\"{origin}\" width=\"{size}\" height=\"{size}\"/>");
        result.insert(kind.to_owned(), (instance, definition));
    }
    result
});

pub(crate) fn symbol_use(kind: &str) -> &'static str {
    SYMBOLS.get(kind).unwrap_or(&SYMBOLS["point"]).0.as_str()
}

pub(crate) fn is_pictogram(kind: &str) -> bool {
    !crate::shared_data::pictogram(kind).is_empty()
}

pub(crate) fn pattern_band(length: f64, width: f64, phase: f64) -> String {
    let pattern = &crate::shared_data::PAINT.pattern;
    let height = format!("{width:.2}");
    let id = format!("rfp-chevron-{}", height.replace('.', "p"));
    let first = format!("{:.2}", pattern.start - pattern.pitch as f64 - phase)
        .parse::<f64>()
        .unwrap();
    let mut phase = (pattern.start - first).rem_euclid(pattern.pitch as f64);
    if phase.abs() < 0.005 || (phase - pattern.pitch as f64).abs() < 0.005 {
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
    let pattern = &crate::shared_data::PAINT.pattern;
    let half = width / 2.;
    let y = format!("{:.2}", -half);
    let tip = half * pattern.angle_degrees.to_radians().tan();
    let points = [
        (pattern.start, -half),
        (pattern.start + tip, 0.),
        (pattern.start, half),
        (pattern.start + pattern.thickness, half),
        (pattern.start + pattern.thickness + tip, 0.),
        (pattern.start + pattern.thickness, -half),
    ]
    .iter()
    .map(|(x, y)| format!("{x:.2},{y:.2}"))
    .collect::<Vec<_>>()
    .join(" ");
    let pitch = pattern.pitch;
    Ok(format!("<pattern id=\"{id}\" patternUnits=\"userSpaceOnUse\" x=\"0\" y=\"{y}\" width=\"{pitch}\" height=\"{height}\" viewBox=\"0 {y} {pitch} {height}\"><polygon class=\"flow-chevron\" points=\"{points}\"/></pattern>"))
}

/// Include referenced catalogue definitions; fragment geometry is never rewritten.
pub(crate) fn complete(document: &str) -> Result<String, String> {
    use unicode_normalization::{is_nfc, UnicodeNormalization};
    let normalized;
    let document = if document.is_ascii() || is_nfc(document) {
        document
    } else {
        normalized = document.nfc().collect::<String>();
        &normalized
    };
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
