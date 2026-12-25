//! Assign directly mapped point features using the shared ordered rule table.
use serde::{Deserialize, Serialize};
use std::collections::{HashMap, HashSet};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Variant {
    kind: String,
    tags: Vec<(String, String)>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Spec {
    kind: String,
    tags: Vec<(String, String)>,
    present_tags: Vec<String>,
    variants: Vec<Variant>,
}
impl Spec {
    pub(crate) fn classify(&self, tags: &HashMap<String, String>) -> Option<&str> {
        self.classify_by(|key| tags.get(key).map(String::as_str))
    }

    pub(crate) fn classify_by<'a>(&self, get: impl Fn(&str) -> Option<&'a str>) -> Option<&str> {
        let matches =
            |exact: &[(String, String)]| exact.iter().all(|(key, value)| get(key) == Some(value));
        if !matches(&self.tags) || !self.present_tags.iter().all(|key| get(key).is_some()) {
            return None;
        }
        Some(
            self.variants
                .iter()
                .find(|variant| matches(&variant.tags))
                .map_or(self.kind.as_str(), |variant| variant.kind.as_str()),
        )
    }
}
pub(crate) fn validate_specs(specs: &[Spec]) -> Result<(), String> {
    if specs
        .iter()
        .any(|spec| spec.kind.is_empty() || spec.variants.iter().any(|v| v.kind.is_empty()))
    {
        return Err("empty feature kind".into());
    }
    Ok(())
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Node {
    id: i64,
    distance_m: f64,
    tags: HashMap<String, String>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    schema_version: u32,
    nodes: Vec<Node>,
    feature_specs: Vec<Spec>,
}
#[derive(Serialize, Debug, PartialEq)]
struct Event {
    node_id: i64,
    km: f64,
    kind: String,
    label: String,
}
#[derive(Serialize)]
struct Response {
    schema_version: u32,
    events: Vec<Event>,
}
fn add(
    events: &mut Vec<Event>,
    positions: &mut HashMap<i64, usize>,
    node: &Node,
    kind: &str,
    label: &str,
) {
    if let Some(&index) = positions.get(&node.id) {
        let event = &mut events[index];
        if !label.is_empty() && !event.label.contains(label) {
            if !event.label.is_empty() {
                event.label.push_str(" · ");
            }
            event.label.push_str(label);
        }
    } else {
        positions.insert(node.id, events.len());
        events.push(Event {
            node_id: node.id,
            km: node.distance_m / 1000.,
            kind: kind.into(),
            label: label.into(),
        });
    }
}
fn build(request: Request) -> Result<Response, String> {
    let terminals = match request.schema_version {
        12 => true,
        36 => false,
        _ => return Err("unsupported path events schema_version".into()),
    };
    if terminals && (request.nodes.is_empty() || request.nodes[0].distance_m != 0.) {
        return Err("path events require a mouth at zero metres".into());
    }
    let mut seen = HashSet::new();
    for node in &request.nodes {
        if !seen.insert(node.id) || !node.distance_m.is_finite() || node.distance_m < 0. {
            return Err("invalid path event node".into());
        }
    }
    if terminals
        && request
            .nodes
            .windows(2)
            .any(|p| p[0].distance_m > p[1].distance_m)
    {
        return Err("path event distances are not ordered".into());
    }
    validate_specs(&request.feature_specs)?;
    let mut events = Vec::new();
    let mut positions = HashMap::new();
    if terminals {
        add(&mut events, &mut positions, &request.nodes[0], "mouth", "");
        add(
            &mut events,
            &mut positions,
            request.nodes.last().unwrap(),
            "source",
            "",
        );
    }
    for node in &request.nodes {
        if let Some(kind) = request
            .feature_specs
            .iter()
            .find_map(|spec| spec.classify(&node.tags))
        {
            add(
                &mut events,
                &mut positions,
                node,
                kind,
                node.tags.get("name").map_or("", String::as_str),
            );
        }
    }
    Ok(Response {
        schema_version: 1,
        events,
    })
}
pub fn run() -> Result<serde_json::Value, String> {
    let request = crate::worker_protocol::read_request()
        .map_err(|e| format!("invalid path events request: {e}"))?;
    serde_json::to_value(build(request)?).map_err(|e| e.to_string())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn terminals_keep_first_kind_and_merge_only_new_label_text() {
        let node = Node {
            id: 9007199254740993,
            distance_m: 0.,
            tags: HashMap::new(),
        };
        let mut events = Vec::new();
        let mut positions = HashMap::new();
        for (kind, label) in [
            ("mouth", ""),
            ("source", ""),
            ("weir", "Große Söse"),
            ("ford", "Söse"),
            ("dam", "Wehr"),
        ] {
            add(&mut events, &mut positions, &node, kind, label);
        }
        assert_eq!(
            events,
            vec![Event {
                node_id: node.id,
                km: 0.,
                kind: "mouth".into(),
                label: "Große Söse · Wehr".into()
            }]
        );
    }
}
