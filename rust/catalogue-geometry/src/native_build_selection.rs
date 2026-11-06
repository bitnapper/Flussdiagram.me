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

fn intersects(segments: &[Vec<[f64; 2]>], b: [f64; 4]) -> bool {
    segments.iter().any(|s| {
        s.len() == 1 && crate::point_in_bbox(s[0], b)
            || s.windows(2)
                .any(|p| crate::segment_intersects(p[0], p[1], b))
    })
}

pub(super) fn resolve(
    groups: Vec<crate::Group>,
    data: &crate::pbf::Imported,
    r: &Request,
) -> Result<(Vec<String>, Value), String> {
    let mut available = Vec::new();
    for group in groups {
        if let Some(b) = r.region_bbox {
            let geometry = crate::group_geometry(
                group,
                |id| data.nodes.get(id).map(|n| [n.lon, n.lat]),
                |id| data.ways.get(id).map(|w| w.nodes.as_slice()),
            )?;
            if intersects(&geometry.segments, b) {
                available.push(geometry.id);
            }
        } else {
            available.push(group.id);
        }
    }
    available.sort();
    available.dedup();
    let excluded: HashSet<_> = r.exclude_river_ids.iter().collect();
    let (skipped, selected): (Vec<_>, Vec<_>) = available
        .iter()
        .cloned()
        .partition(|id| excluded.contains(id));
    // The automatic regional build covers the entire catalogue, just like Python.
    // Model memory is bounded by batch_size, not by an arbitrary target count.
    let report = json!({"mode":"catalogue","region_bbox":r.region_bbox,
        "available":available.len(),"excluded_river_ids":skipped,
        "requested_exclusions":r.exclude_river_ids,"river_ids":selected});
    Ok((selected, report))
}

pub(super) fn filter_catalogue(catalogue: &mut Value, b: [f64; 4]) -> Result<(), String> {
    let features = catalogue["features"]
        .as_array_mut()
        .ok_or("invalid selection catalogue")?;
    let mut filtered = Vec::new();
    for f in features.drain(..) {
        let segments: Vec<Vec<[f64; 2]>> = match f["geometry"]["type"].as_str() {
            Some("LineString") => {
                vec![serde_json::from_value(f["geometry"]["coordinates"].clone())
                    .map_err(|e| e.to_string())?]
            }
            Some("MultiLineString") => serde_json::from_value(f["geometry"]["coordinates"].clone())
                .map_err(|e| e.to_string())?,
            _ => continue,
        };
        if intersects(&segments, b) {
            filtered.push(f);
        }
    }
    *features = filtered;
    catalogue.as_object_mut().unwrap().remove("bbox");
    catalogue["region_bbox"] = json!(b);
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn automatic_selection_keeps_more_than_one_hundred_thousand_targets() {
        let data = crate::pbf::Imported {
            nodes: Default::default(),
            ways: HashMap::new(),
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
        let (ids, report) = resolve(groups, &data, &request).unwrap();
        assert_eq!(ids.len(), 100_002);
        assert!(ids.windows(2).all(|pair| pair[0] < pair[1]));
        assert!(!ids.iter().any(|id| id == "W0"));
        assert!(ids.iter().any(|id| id == "W100002"));
        assert_eq!(report["available"], 100_003);
        assert_eq!(report["excluded_river_ids"], json!(["W0"]));
        assert_eq!(report["river_ids"], json!(ids));
    }
}
