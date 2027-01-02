//! Discover build targets on the retained source without exporting a catalogue.
use super::*;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Request {
    #[serde(default)]
    pub(super) region_bbox: Option<[f64; 4]>,
    #[serde(default)]
    exclude_river_ids: Vec<String>,
}

pub(super) fn validate(r: &Request) -> Result<(), String> {
    if r.region_bbox
        .is_some_and(|b| b.iter().any(|v| !v.is_finite()) || b[0] >= b[2] || b[1] >= b[3])
    {
        return Err("invalid selection region_bbox".into());
    }
    let mut seen = HashSet::new();
    if r.exclude_river_ids.len() > 100_000
        || r.exclude_river_ids
            .iter()
            .any(|id| !identity(id) || !seen.insert(id))
    {
        return Err("invalid or duplicate selection exclusion".into());
    }
    Ok(())
}

pub(super) fn intersects(segments: &[Vec<[f64; 2]>], b: [f64; 4]) -> bool {
    segments.iter().any(|s| {
        s.len() == 1 && crate::point_in_bbox(s[0], b)
            || s.windows(2)
                .any(|p| crate::segment_intersects(p[0], p[1], b))
    })
}

pub(super) fn standing_relation(rel: &crate::raw::Relation) -> bool {
    use crate::raw::{flowing, tag};
    let kind = tag(&rel.tags, "waterway");
    tag(&rel.tags, "type") == "multipolygon"
        && (tag(&rel.tags, "natural") == "water" || tag(&rel.tags, "landuse") == "reservoir")
        && !crate::raw::flowing_area(tag(&rel.tags, "water"), kind)
        && !crate::raw::marine(tag(&rel.tags, "natural"), tag(&rel.tags, "water"))
        && !flowing(kind)
}

// Only suppress targets with a known explanation. Ambiguous tags and
// degenerate geometries still go through the normal model diagnostics.
fn skip_reason(group: &crate::Group, data: &crate::pbf::Imported) -> Option<Value> {
    use crate::raw::{flowing, tag, untyped};
    let props = group.properties.as_ref()?;
    let relations = props.get("osm_relation_ids")?.as_array()?;
    let mut missing_ways = 0;
    let mut missing_nodes = false;
    let mut first_way = None;
    let mut standing = !relations.is_empty();
    let mut supply = !relations.is_empty();
    let mut pipeline = false;
    let mut supported = false;

    // Stop at the first usable edge. Never treat a repeated node or an
    // unrecognised waterway alone as evidence of a clipped extract.
    let mut inspect = |id, infer: bool| {
        first_way.get_or_insert(id);
        let Some(way) = data.ways.get(&id) else {
            missing_ways += 1;
            return false;
        };
        let tags = &way.tags;
        let kind = tag(tags, "waterway");
        if flowing(kind) || (infer && untyped(tags)) {
            supported = true;
            let mut ids = way.nodes.read_ids();
            if let Some(mut prev) = ids.next() {
                for next in ids {
                    if prev != next {
                        if data.nodes.contains_key(&prev) && data.nodes.contains_key(&next) {
                            return true;
                        }
                        missing_nodes = true;
                    }
                    prev = next;
                }
            }
        } else {
            let pipe = tag(tags, "man_made") == "pipeline";
            pipeline |= pipe && tag(tags, "substance") == "water";
            supply &= kind.is_empty()
                && matches!(tag(tags, "substance"), "" | "water")
                && (pipe
                    || tag(tags, "bridge") == "aqueduct"
                    || tag(tags, "pipeline") == "substation");
        }
        false
    };
    for rid in relations {
        let rel = data.relations.get(&rid.as_i64()?)?;
        let kind = tag(&rel.tags, "waterway");
        standing &= standing_relation(rel);
        for member in &rel.members {
            let role = member.role.as_deref().unwrap_or("");
            if member.kind == "way"
                && crate::graph::main_member_role(role)
                && inspect(
                    member.r#ref?,
                    matches!(role, "" | "main_stream") && flowing(kind),
                )
            {
                return None;
            }
        }
    }
    // A directly tagged way can supply the main course even when every
    // member of the corresponding relation is outside the extract.
    for &id in &group.way_ids {
        if relations.is_empty() {
            if inspect(id, false) {
                return None;
            }
        } else if data.ways.get(&id).is_some_and(|w| {
            tag(&w.tags, "wikidata") == group.id && flowing(tag(&w.tags, "waterway"))
        }) {
            return None;
        }
    }
    let (kind, id) = match relations.first() {
        Some(id) => ("relation", id.as_i64()?),
        None => ("way", first_way?),
    };
    let (code, reason) = if standing && !supported {
        (
            "skipped_standing_water",
            "Stehendes Gewässer ohne Fließstrecke",
        )
    } else if missing_ways > 0 || missing_nodes {
        (
            "skipped_incomplete_extract",
            "Kein nutzbarer Hauptlauf im Datenausschnitt",
        )
    } else if supply && pipeline && !supported {
        (
            "skipped_water_supply",
            "Wasserversorgungsleitung ohne Fließstrecke",
        )
    } else {
        return None;
    };
    let name = props
        .get("name")
        .and_then(Value::as_str)
        .unwrap_or(&group.id);
    Some(json!({"code":code,"severity":"info","wikidata_id":group.id,
        "message":format!("{name}: {reason}. Bei der automatischen Flussauswahl übersprungen."),
        "object_type":kind,"osm_id":id,
        "details":{"missing_main_ways":missing_ways,"missing_main_nodes":missing_nodes}}))
}

pub(super) fn resolve(
    groups: impl Iterator<Item = Result<crate::Group, String>>,
    data: &crate::pbf::Imported,
    r: &Request,
) -> Result<(Vec<String>, Value, Vec<Value>), String> {
    let excluded: HashSet<_> = r.exclude_river_ids.iter().collect();
    let mut findings = Vec::new();
    let mut available = Vec::new();
    for group in groups {
        let group = group?;
        let skip = if excluded.contains(&group.id) {
            None
        } else {
            skip_reason(&group, data)
        };
        let id = if let Some(b) = r.region_bbox {
            let geometry = crate::group_geometry(
                group,
                |id| data.nodes.get(id).map(|n| [n.lon, n.lat]),
                |id| data.ways.get(id).map(|w| w.nodes.as_slice()),
            )?;
            if !intersects(&geometry.segments, b) {
                continue;
            }
            geometry.id
        } else {
            group.id
        };
        if let Some(finding) = skip {
            findings.push(finding);
        } else {
            available.push(id);
        }
    }
    available.sort();
    available.dedup();
    let count = available.len() + findings.len();
    let (skipped, selected): (Vec<_>, Vec<_>) =
        available.into_iter().partition(|id| excluded.contains(id));
    // Model memory is bounded by batch_size, not by an arbitrary target count.
    let mut report = json!({"mode":"catalogue","region_bbox":r.region_bbox,
        "available":count,"excluded_river_ids":skipped,
        "requested_exclusions":r.exclude_river_ids,"river_ids":selected});
    if !findings.is_empty() {
        report["skipped"] = Value::Array(
            findings
                .iter()
                .map(|finding| json!({"river_id":finding["wikidata_id"],"reason":finding["code"]}))
                .collect(),
        );
    }
    Ok((selected, report, findings))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn automatic_selection_keeps_more_than_one_hundred_thousand_targets() {
        let data = crate::pbf::Imported {
            nodes: Default::default(),
            ways: Default::default(),
            relations: HashMap::new(),
            node_tags: HashMap::new(),
            tag_orders: None,
            order: None,
        };
        let mut groups: Vec<_> = (0..100_003)
            .rev()
            .map(|id| crate::Group {
                id: format!("W{id}"),
                way_ids: vec![],
                properties: None,
            })
            .collect();
        groups.push(crate::Group {
            id: "W42".into(),
            way_ids: vec![],
            properties: None,
        });
        let request = Request {
            region_bbox: None,
            exclude_river_ids: vec!["W0".into(), "W999999".into()],
        };
        let (ids, report, _) = resolve(groups.into_iter().map(Ok), &data, &request).unwrap();
        assert_eq!(ids.len(), 100_002);
        assert!(ids.windows(2).all(|pair| pair[0] < pair[1]));
        assert!(!ids.iter().any(|id| id == "W0"));
        assert!(ids.iter().any(|id| id == "W100002"));
        assert_eq!(report["available"], 100_003);
        assert_eq!(report["excluded_river_ids"], json!(["W0"]));
        assert_eq!(report["river_ids"], json!(ids));
    }
}
