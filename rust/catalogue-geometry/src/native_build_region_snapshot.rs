//! Single-build handoff. The supervisor owns the scratch directory until
//! both the model process and catalogue process have exited.
use super::*;
use crate::node_store::Nodes;
use std::io::{BufReader, BufWriter, Read, Seek, SeekFrom, Write};
use std::path::Path;

// The header contains the coordinate byte count and the offset of the
// metadata after the JSON group stream. Copy coordinates before compacting the import.
pub(super) fn coordinates(
    root: &Path,
    data: &crate::pbf::Imported,
) -> Result<BufWriter<fs::File>, String> {
    let (coords, source) = match &data.nodes {
        Nodes::Mapped(map, source) => (&map[..], source.as_ref()),
        Nodes::Heap(h) if h.is_empty() => (&[][..], None),
        _ => return Err("regional snapshot requires mapped nodes".into()),
    };
    let path = root.join("region.bin");
    let file = fs::File::create_new(&path).map_err(|e| e.to_string())?;
    let mut out = BufWriter::new(file);
    out.write_all(&(coords.len() as u64).to_le_bytes())
        .and_then(|_| out.write_all(&[0; 8]))
        .and_then(|_| match source {
            Some(file) => file.copy_to(&mut out).map(|_| ()),
            None => out.write_all(coords),
        })
        .map_err(|e| e.to_string())?;
    Ok(out)
}

struct Ways<'a> {
    data: &'a crate::pbf::Imported,
    ids: &'a [i64],
    polygons: &'a HashSet<i64>,
}

impl serde::Serialize for Ways<'_> {
    fn serialize<S: serde::Serializer>(&self, serializer: S) -> Result<S::Ok, S::Error> {
        use serde::ser::SerializeMap;
        let empty = std::sync::Arc::new(crate::raw::Tags::new());
        let mut map = serializer.serialize_map(Some(self.ids.len()))?;
        for id in self.ids {
            let w = &self.data.ways[id];
            // Group properties already contain the river metadata. Only
            // polygon candidates and their members need original OSM tags.
            let way = crate::raw::RawWay {
                id: w.id,
                nodes: w.nodes.clone(),
                tags: if self.polygons.contains(id) {
                    w.tags.clone()
                } else {
                    empty.clone()
                },
                name_key: Default::default(),
            };
            map.serialize_entry(id, &way)?;
        }
        map.end()
    }
}

pub(super) struct Groups {
    writer: BufWriter<fs::File>,
    ways: HashSet<i64>,
    count: usize,
}

impl Groups {
    pub(super) fn new(writer: BufWriter<fs::File>) -> Self {
        Self {
            writer,
            ways: HashSet::new(),
            count: 0,
        }
    }

    pub(super) fn push(&mut self, group: &crate::Group) -> Result<(), String> {
        serde_json::to_writer(&mut self.writer, group).map_err(|e| e.to_string())?;
        self.writer.write_all(b"\n").map_err(|e| e.to_string())?;
        self.ways.extend(group.way_ids.iter().copied());
        self.count += 1;
        Ok(())
    }
}

pub(super) fn finish(
    root: &Path,
    groups: Groups,
    data: &crate::pbf::Imported,
) -> Result<(), String> {
    let started = Instant::now();
    let path = root.join("region.bin");
    let source = data.order.as_ref().ok_or("missing catalogue order")?;
    let mut polygons = HashSet::new();
    let mut relations = std::collections::HashMap::new();
    let mut order = crate::pbf::DatasetOrder::default();
    for id in &source.relations {
        let r = &data.relations[id];
        if crate::regional_records::standing(&r.tags)
            && crate::raw::tag(&r.tags, "type") == "multipolygon"
        {
            order.relations.push(*id);
            relations.insert(*id, r);
            polygons.extend(
                r.members
                    .iter()
                    .filter(|m| m.kind == "way")
                    .filter_map(|m| m.r#ref),
            );
        }
    }
    let Groups {
        writer: mut out,
        ways: river_ways,
        count,
    } = groups;
    let offset = out.stream_position().map_err(|e| e.to_string())?;
    for id in &source.ways {
        let w = &data.ways[id];
        // Connected river ways can themselves be area candidates even if
        // standing() excludes their water subtype. Keep the broader test.
        if w.nodes.len() >= 4
            && (crate::raw::tag(&w.tags, "natural") == "water"
                || crate::raw::tag(&w.tags, "landuse") == "reservoir")
            && w.nodes
                .endpoints()
                .is_some_and(|(first, last)| first == last)
        {
            polygons.insert(*id);
        }
        if polygons.contains(id) || river_ways.contains(id) {
            order.ways.push(*id);
        }
    }
    drop(river_ways);
    let tag_orders = data.tag_orders.as_ref().map(|tags| {
        let mut selected = tags.subset(&[], &[], &order.relations);
        selected.ways = tags
            .ways
            .iter()
            .filter(|(id, _)| polygons.contains(*id))
            .map(|(&id, keys)| (id, keys.clone()))
            .collect();
        selected
    });
    let ways = Ways {
        data,
        ids: &order.ways,
        polygons: &polygons,
    };
    serde_json::to_writer(
        &mut out,
        &(data.counts(), ways, relations, tag_orders, &order),
    )
    .map_err(|e| e.to_string())?;
    out.seek(SeekFrom::Start(8))
        .and_then(|_| out.write_all(&offset.to_le_bytes()))
        .and_then(|_| out.flush())
        .map_err(|e| e.to_string())?;
    eprintln!(
        "Rust: catalogue snapshot: {} groups, {} ways, {} relations",
        count,
        order.ways.len(),
        order.relations.len()
    );
    let bytes = out.get_ref().metadata().map_err(|e| e.to_string())?.len();
    drop(out);
    let digest = cache::digest(&path)?;
    fs::File::create_new(root.join("sha256"))
        .and_then(|mut f| f.write_all(digest.as_bytes()))
        .map_err(|e| e.to_string())?;
    eprintln!(
        "Rust: regional snapshot saved ({bytes} bytes) in {:.3}s",
        started.elapsed().as_secs_f64()
    );
    Ok(())
}

pub(super) fn load(
    root: &Path,
    staging: &Path,
    store: &mut Store,
) -> Result<(Value, crate::raw::SavedGroups), String> {
    let path = root.join("region.bin");
    let expected = fs::read_to_string(root.join("sha256")).map_err(|e| e.to_string())?;
    if cache::digest(&path)? != expected {
        return Err("regional snapshot checksum mismatch".into());
    }
    let mut file = fs::File::open(&path).map_err(|e| e.to_string())?;
    let mut header = [0; 8];
    file.read_exact(&mut header).map_err(|e| e.to_string())?;
    let len = u64::from_le_bytes(header);
    file.read_exact(&mut header).map_err(|e| e.to_string())?;
    let offset = u64::from_le_bytes(header);
    if len % 24 != 0
        || offset > file.metadata().map_err(|e| e.to_string())?.len()
        || offset.checked_sub(16).is_none_or(|n| n < len)
    {
        return Err("invalid regional snapshot coordinates".into());
    }
    let nodes = if len == 0 {
        Nodes::default()
    } else {
        let mut coords = tempfile::tempfile_in(staging).map_err(|e| e.to_string())?;
        if std::io::copy(&mut (&mut file).take(len), &mut coords).map_err(|e| e.to_string())? != len
        {
            return Err("truncated regional snapshot".into());
        }
        Nodes::from_source(coords).map_err(|e| e.to_string())?
    };
    file.seek(SeekFrom::Start(offset))
        .map_err(|e| e.to_string())?;
    let (counts, crate::pbf::SnapshotWays(ways), relations, tag_orders, order) =
        serde_json::from_reader(BufReader::new(&mut file)).map_err(|e| e.to_string())?;
    let mut data = crate::pbf::Imported {
        nodes,
        ways,
        relations,
        node_tags: Default::default(),
        tag_orders,
        order,
    };
    data.nodes.index_membership()?;
    let mut imported = store.retain_dataset("region".into(), data)?;
    // The supervisor compares the original input counts across processes.
    imported["dataset_counts"] = counts;
    eprintln!("Rust: regional snapshot restored; second PBF import skipped");
    Ok((
        imported,
        crate::raw::SavedGroups {
            file,
            offset: 16 + len,
            length: offset - 16 - len,
        },
    ))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn replay_groups_twice_with_only_polygon_provenance_and_required_ways() {
        let root = tempfile::tempdir().unwrap();
        let mut data: crate::pbf::Imported = serde_json::from_value(json!({
            "nodes": {}, "node_tags": {"1":{"name":"marker"}},
            "ways": {
                "1":{"id":1,"nodes":[1,2],"tags":{"waterway":"stream","name":"Äsche","wikidata":"Q1"},"name_key":"äsche"},
                "2":{"id":2,"nodes":[1,3],"tags":{"bridge":"yes"},"name_key":""},
                "3":{"id":3,"nodes":[2,3],"tags":{"name":"bank"},"name_key":"bank"},
                "4":{"id":4,"nodes":[1,2,3,1],"tags":{"natural":"water","water":"lake"},"name_key":""}
            },
            "relations": {
                "5":{"id":5,"tags":{"type":"multipolygon","natural":"water"},"members":[{"type":"way","ref":3,"role":"outer"},{"type":"way","ref":99,"role":"outer"}]},
                "6":{"id":6,"tags":{"type":"route"},"members":[]}
            },
            "order":{"ways":[4,3,2,1],"relations":[6,5],"nodes":[1,2,3]},
            "tag_orders":{"ways":{"4":["water","natural"],"1":["wikidata","name","waterway"]},"nodes":{},"relations":{}}
        })).unwrap();
        let mut nodes = crate::node_store::Import::new(Some(root.path())).unwrap();
        for id in 1..=3 {
            nodes
                .push(crate::Node {
                    id,
                    lon: id as f64,
                    lat: 1.0,
                })
                .unwrap();
        }
        data.nodes = nodes.finish().unwrap();
        let (groups, _) = crate::raw::groups(
            |id| data.nodes.contains_key(id),
            &data.ways,
            &data.relations,
            None,
            true,
        );
        let collect = |source: &crate::pbf::Imported, saved: Option<&crate::raw::SavedGroups>| {
            let mut rows = Vec::new();
            crate::raw::visit_publication(
                source,
                saved,
                |_| true,
                |_| true,
                |f| {
                    rows.push(f);
                    Ok(())
                },
            )
            .unwrap();
            rows
        };
        let expected = collect(&data, None);
        assert_eq!(expected.len(), 1);
        let output = coordinates(root.path(), &data).unwrap();
        let mut writer = Groups::new(output);
        for group in groups {
            writer.push(&group).unwrap();
        }
        finish(root.path(), writer, &data).unwrap();
        let mut store = Store::empty(1024 * 1024);
        let (imported, saved) = load(root.path(), root.path(), &mut store).unwrap();
        assert_eq!(imported["dataset_counts"], data.counts());
        let restored = &store.datasets["region"].0;
        assert!(restored.node_tags.is_empty());
        assert_eq!(restored.order.as_ref().unwrap().ways, [4, 3, 1]);
        assert_eq!(restored.order.as_ref().unwrap().relations, [5]);
        assert!(restored.ways[&1].tags.is_empty());
        assert_eq!(restored.ways[&3].tags["name"], "bank");
        assert_eq!(
            restored.tag_orders.as_ref().unwrap().ways[&4],
            ["water", "natural"]
        );
        for _ in 0..2 {
            assert_eq!(collect(restored, Some(&saved)), expected);
        }
    }

    #[test]
    fn rejects_changed_archive_before_restoring_dataset() {
        let root = tempfile::tempdir().unwrap();
        let data = crate::pbf::Imported {
            nodes: Default::default(),
            ways: Default::default(),
            relations: Default::default(),
            node_tags: Default::default(),
            tag_orders: Some(Default::default()),
            order: Some(Default::default()),
        };
        finish(
            root.path(),
            Groups::new(coordinates(root.path(), &data).unwrap()),
            &data,
        )
        .unwrap();
        let mut store = Store::empty(1024 * 1024);
        fs::write(root.path().join("region.bin"), b"broken").unwrap();
        assert!(load(root.path(), root.path(), &mut store)
            .unwrap_err()
            .contains("checksum mismatch"));
        assert!(store.datasets.is_empty());
    }
}
