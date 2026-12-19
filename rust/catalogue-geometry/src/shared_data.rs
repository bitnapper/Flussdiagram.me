//! Declarative package resources shared with Python, embedded at compile time.
use serde::Deserialize;
use std::{
    collections::{BTreeMap, BTreeSet},
    sync::LazyLock,
};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Pattern {
    pub pitch: i64,
    pub start: f64,
    pub thickness: f64,
    pub angle_degrees: f64,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Paint {
    schema_version: u32,
    pub events: BTreeMap<String, String>,
    pub receivers: BTreeMap<String, String>,
    pub branches: BTreeMap<String, String>,
    pub legend_branches: BTreeMap<String, String>,
    pub radial_directions: BTreeMap<String, String>,
    pub passage_extras: BTreeMap<String, String>,
    pub radial_water_kinds: BTreeSet<String>,
    pub radial_surface: BTreeMap<String, String>,
    pub waterbody_path: String,
    pictograms: BTreeMap<String, String>,
    pub fish: String,
    pub symbol_backdrop: String,
    pub symbol_origin: i64,
    pub symbol_size: i64,
    pub circle_radii: BTreeMap<String, i64>,
    pub pattern: Pattern,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct WaterRules {
    schema_version: u32,
    pub flowing: BTreeSet<String>,
    pub main_connectors: BTreeSet<String>,
    pub catalogue_excluded: BTreeSet<String>,
    pub non_waterway_keys: BTreeSet<String>,
    pub flowing_areas: BTreeSet<String>,
    pub riverbank: String,
    pub area_events: BTreeMap<String, String>,
    // Used by the portable model configuration; raw selection needs relation rules.
    #[serde(rename = "way_events")]
    _way_events: Vec<[String; 3]>,
    pub structure_events: Vec<[String; 3]>,
}
pub(crate) static PAINT: LazyLock<Paint> = LazyLock::new(|| {
    let data: Paint = serde_json::from_str(include_str!(
        "../../../src/flussdiagramme/resources/diagram-paint.json"
    ))
    .expect("invalid bundled diagram paint");
    assert_eq!(data.schema_version, 1, "unsupported diagram paint schema");
    data
});
pub(crate) static WATER_RULES: LazyLock<WaterRules> = LazyLock::new(|| {
    let data: WaterRules = serde_json::from_str(include_str!(
        "../../../src/flussdiagramme/resources/water-feature-rules.json"
    ))
    .expect("invalid bundled water feature rules");
    assert_eq!(data.schema_version, 1, "unsupported water feature schema");
    data
});
pub(crate) const RADIAL_CSS: &str = include_str!("../../../src/flussdiagramme/styles/radial.css");

pub(crate) static PICTOGRAMS: LazyLock<BTreeMap<String, String>> = LazyLock::new(|| {
    let mut result = PAINT.pictograms.clone();
    result.insert(
        "waterbody".into(),
        format!(
            "<path class=\"symbol-water\" d=\"{}\"/>",
            PAINT.waterbody_path
        ),
    );
    result
});
pub(crate) fn pictogram(kind: &str) -> &'static str {
    PICTOGRAMS.get(kind).map(String::as_str).unwrap_or("")
}
pub(crate) fn label<'a>(group: &str, kind: &'a str) -> &'a str {
    let labels = match group {
        "events" => &PAINT.events,
        "branches" => &PAINT.branches,
        "legend_branches" => &PAINT.legend_branches,
        "receivers" | "passages" => &PAINT.receivers,
        _ => panic!("unknown shared label group"),
    };
    if group == "passages" {
        if let Some(label) = PAINT.passage_extras.get(kind) {
            return label;
        }
    }
    labels.get(kind).map(String::as_str).unwrap_or(kind)
}

/// The sole flowing-type table, with connector admission explicit per context.
pub(crate) fn flowing_kind(value: &str, main: bool) -> bool {
    WATER_RULES.flowing.contains(value) || (main && WATER_RULES.main_connectors.contains(value))
}

#[cfg(test)]
mod tests {
    #[test]
    fn shared_data_keeps_context_specific_classification_and_names() {
        use super::*;
        assert!(flowing_kind("fish_pass", false));
        assert!(!crate::raw::catalogue("fish_pass"));
        assert!(!flowing_kind("pressurised", false));
        assert!(flowing_kind("pressurised", true));
        assert!(crate::raw::catalogue("pressurised"));
        assert!(!flowing_kind("unknown", true));
        assert!(crate::raw::flowing_area("canal", ""));
        assert!(!crate::raw::flowing_area("fish_pass", ""));
        assert_eq!(crate::raw::area_event_kind("fish_pass"), Some("fish_pass"));
        assert_eq!(label("branches", "side_stream"), "Seitennetz");
        assert_eq!(label("legend_branches", "side_stream"), "Seitenarm");
        assert_eq!(label("passages", "rapids"), "Stromschnellen");
        assert_eq!(label("receivers", "rapids"), "rapids");
        assert_eq!(label("events", "unknown"), "unknown");
    }
}
