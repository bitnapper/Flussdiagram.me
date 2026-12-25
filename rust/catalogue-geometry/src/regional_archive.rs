//! Private per-build spool. Selection runs while the spatial index exists.
//! Batch scheduling subsequently reads only the requested river, in selection order.
use super::*;
use crate::{pbf, raw, regional_subset::Selection};
use std::io::{BufReader, BufWriter, Seek, SeekFrom};

pub(super) struct Archive {
    file: std::fs::File,
    records: Option<memmap2::Mmap>,
    // Fresh archives retain the private file for sequential export.
    shared_file: Option<std::fs::File>,
    layout: Option<Layout>,
    entries: BTreeMap<String, Result<Entry, String>>,
    // Restored archives keep only sorted node IDs and byte ranges.
    node_tags: Vec<(i64, Span)>,
    pub(super) bytes: usize,
}

#[derive(serde::Serialize, serde::Deserialize)]
struct Entry {
    // When nonzero, an aligned array of native i64 IDs immediately
    // precedes the JSON selection. The link range still follows the JSON.
    mapped_bytes: usize,
    start: u64,
    length: u64,
    signature: String,
    link_count: usize,
}

const MAP_IDS: usize = 65_536;

fn write_selection(
    file: &mut impl Write,
    start: u64,
    nodes: &[i64],
    ways: &[Span],
    relations: &[Span],
) -> std::io::Result<(u64, usize)> {
    let (json_start, mapped_bytes, inline) = if nodes.len() >= MAP_IDS {
        let aligned = start.next_multiple_of(8);
        file.write_all(&[0; 8][..(aligned - start) as usize])?;
        let bytes = bytemuck::cast_slice(nodes);
        file.write_all(bytes)?;
        (aligned + bytes.len() as u64, bytes.len(), &[][..])
    } else {
        (start, 0, nodes)
    };
    serde_json::to_writer(file, &(inline, ways, relations))?;
    Ok((json_start, mapped_bytes))
}

#[derive(Debug)]
enum NodeIds {
    Inline(Vec<i64>),
    Mapped(memmap2::Mmap),
}

impl NodeIds {
    fn as_slice(&self) -> &[i64] {
        match self {
            Self::Inline(ids) => ids,
            Self::Mapped(view) => bytemuck::cast_slice(view),
        }
    }

    fn into_vec(self) -> Vec<i64> {
        match self {
            Self::Inline(ids) => ids,
            Self::Mapped(view) => bytemuck::cast_slice(&view).to_vec(),
        }
    }
}

type Span = [usize; 2];
const LINK_BYTES: u64 = std::mem::size_of::<[i64; 2]>() as u64;
#[path = "regional_locations.rs"]
mod locations;
use locations::Locations;

struct Writer {
    file: BufWriter<std::fs::File>,
    position: usize,
    scratch: Vec<u8>,
}
impl Writer {
    fn references<T: serde::Serialize>(
        &mut self,
        ids: &[i64],
        source: &impl for<'a> std::ops::Index<&'a i64, Output = T>,
        locations: &mut Locations,
        originals: &crate::regional_source::Records,
    ) -> Result<Vec<Span>, String> {
        ids.iter()
            .map(|id| {
                locations.reference(*id, || {
                    if !originals.read(*id, &mut self.scratch)? {
                        self.scratch.clear();
                        serde_json::to_writer(&mut self.scratch, &source[id])
                            .map_err(|e| e.to_string())?;
                    }
                    self.file
                        .write_all(&self.scratch)
                        .map_err(|e| e.to_string())?;
                    let start = self.position;
                    self.position = start
                        .checked_add(self.scratch.len())
                        .ok_or("archive size overflow")?;
                    Ok([start, self.position])
                })
            })
            .collect()
    }
}

impl Archive {
    fn read<'a, T: serde::Deserialize<'a>>(&'a self, [start, end]: Span) -> Result<T, String> {
        let bytes = self
            .records
            .as_ref()
            .and_then(|f| f.get(start..end))
            .ok_or("invalid archive offset")?;
        serde_json::from_slice(bytes).map_err(|e| format!("reading regional archive: {e}"))
    }

    fn tag_span(&self, id: i64) -> Option<Span> {
        self.node_tags
            .binary_search_by_key(&id, |row| row.0)
            .ok()
            .map(|i| self.node_tags[i].1)
    }

    pub(super) fn signature(&self, id: &str) -> Option<String> {
        self.entries
            .get(id)?
            .as_ref()
            .ok()
            .map(|e| e.signature.clone())
    }

    // Each private archive carries the ordered target IDs in its summary.
    // Read only the (way, target position) pairs of scheduled rivers.
    pub(super) fn links<'a>(
        &self,
        id: &str,
        targets: &'a [String],
        selected: &mut BTreeMap<i64, &'a str>,
    ) -> Result<(), String> {
        let Some(Ok(entry)) = self.entries.get(id) else {
            return Ok(());
        };
        if entry.link_count == 0 {
            return Ok(());
        }
        let mut reader = &self.file;
        reader
            .seek(SeekFrom::Start(entry.start + entry.length))
            .map_err(|e| format!("seeking regional links for {id}: {e}"))?;
        let mut reader = BufReader::new(reader.take(entry.link_count as u64 * LINK_BYTES));
        for _ in 0..entry.link_count {
            let mut pair = [0i64; 2];
            reader
                .read_exact(bytemuck::bytes_of_mut(&mut pair))
                .map_err(|e| format!("reading regional links for {id}: {e}"))?;
            let [way, position] = pair;
            let target = usize::try_from(position)
                .ok()
                .and_then(|i| targets.get(i))
                .ok_or_else(|| format!("invalid regional link position for {id}"))?;
            selected.insert(way, target.as_str());
        }
        Ok(())
    }

    fn selection(&self, id: &str) -> Result<(NodeIds, Vec<Span>, Vec<Span>), String> {
        let entry = self
            .entries
            .get(id)
            .ok_or("missing archived selection")?
            .as_ref()
            .map_err(Clone::clone)?;
        // Both the serial and parallel scheduler materialize on the coordinator.
        let mut reader = &self.file;
        reader
            .seek(SeekFrom::Start(entry.start))
            .map_err(|e| e.to_string())?;
        let (inline, ways, relations): (Vec<i64>, _, _) =
            serde_json::from_reader(BufReader::new(reader.take(entry.length)))
                .map_err(|e| format!("reading regional records for {id}: {e}"))?;
        let nodes = if entry.mapped_bytes == 0 {
            NodeIds::Inline(inline)
        } else {
            let offset = entry
                .start
                .checked_sub(entry.mapped_bytes as u64)
                .ok_or("invalid regional node range")?;
            if !inline.is_empty() || offset % 8 != 0 || entry.mapped_bytes % 8 != 0 {
                return Err("invalid regional node range".into());
            }
            // SAFETY: this private archive is complete and immutable. The
            // successful JSON read above also establishes the end of the range.
            let view = unsafe {
                memmap2::MmapOptions::new()
                    .offset(offset)
                    .len(entry.mapped_bytes)
                    .map(&self.file)
            }
            .map_err(|e| format!("mapping regional nodes for {id}: {e}"))?;
            NodeIds::Mapped(view)
        };
        Ok((nodes, ways, relations))
    }

    fn load(&self, id: &str, data: &pbf::Imported) -> Result<pbf::Imported, String> {
        let (nodes, way_refs, relation_refs) = self.selection(id)?;
        let ways: Vec<raw::RawWay> = way_refs
            .into_iter()
            .map(|span| self.read(span))
            .collect::<Result<_, _>>()?;
        let relations: Vec<raw::Relation> = relation_refs
            .into_iter()
            .map(|span| self.read(span))
            .collect::<Result<_, _>>()?;
        let selection = Selection {
            nodes: nodes.into_vec(),
            ways: ways.iter().map(|w| w.id).collect(),
            relations: relations.iter().map(|r| r.id).collect(),
        };
        let mut subset = selection.with_records(
            data,
            ways.into_iter().map(|w| (w.id, w)).collect(),
            relations.into_iter().map(|r| (r.id, r)).collect(),
        );
        for &id in &selection.nodes {
            if let Some(span) = self.tag_span(id) {
                subset.node_tags.insert(id, self.read(span)?);
            }
        }
        Ok(subset)
    }
}

// The isolated worker deserializes Imported. Feed it the original archive
// JSON for ways and relations, and look up coordinates as they are written.
pub(super) struct BatchInput<'a> {
    archive: Option<&'a Archive>,
    data: &'a pbf::Imported,
    nodes: NodeIds,
    way_ids: Vec<i64>,
    relation_ids: Vec<i64>,
    ways: Vec<&'a serde_json::value::RawValue>,
    relations: Vec<&'a serde_json::value::RawValue>,
}

struct Records<'a>(&'a [i64], &'a [&'a serde_json::value::RawValue]);
impl serde::Serialize for Records<'_> {
    fn serialize<S: serde::Serializer>(&self, serializer: S) -> Result<S::Ok, S::Error> {
        serializer.collect_map(self.0.iter().zip(self.1))
    }
}
struct Coordinates<'a>(&'a [i64], &'a crate::node_store::Nodes);
impl serde::Serialize for Coordinates<'_> {
    fn serialize<S: serde::Serializer>(&self, serializer: S) -> Result<S::Ok, S::Error> {
        serializer.collect_map(self.0.iter().map(|id| (id, self.1.at(id))))
    }
}
impl BatchInput<'_> {
    pub(super) fn node_count(&self) -> usize {
        self.nodes.as_slice().len()
    }
}
struct SelectedTags<'a>(&'a BatchInput<'a>);
impl serde::Serialize for SelectedTags<'_> {
    fn serialize<S: serde::Serializer>(&self, serializer: S) -> Result<S::Ok, S::Error> {
        use serde::ser::SerializeMap;
        let mut map = serializer.serialize_map(None)?;
        for &id in self.0.nodes.as_slice() {
            if let Some(archive) = self.0.archive {
                if let Some(span) = archive.tag_span(id) {
                    let tags: &serde_json::value::RawValue =
                        archive.read(span).map_err(serde::ser::Error::custom)?;
                    map.serialize_entry(&id, tags)?;
                }
            } else if let Some(tags) = self.0.data.node_tags.get(&id) {
                map.serialize_entry(&id, tags)?;
            }
        }
        map.end()
    }
}
impl serde::Serialize for BatchInput<'_> {
    fn serialize<S: serde::Serializer>(&self, serializer: S) -> Result<S::Ok, S::Error> {
        use serde::ser::SerializeStruct;
        let mut out = serializer.serialize_struct("Imported", 6)?;
        let nodes = self.nodes.as_slice();
        out.serialize_field("nodes", &Coordinates(nodes, &self.data.nodes))?;
        out.serialize_field("ways", &Records(&self.way_ids, &self.ways))?;
        out.serialize_field("relations", &Records(&self.relation_ids, &self.relations))?;
        out.serialize_field("node_tags", &SelectedTags(self))?;
        out.serialize_field(
            "tag_orders",
            &self
                .data
                .tag_orders
                .as_ref()
                .map(|t| t.subset(nodes, &self.way_ids, &self.relation_ids)),
        )?;
        // Native jobs look up coordinates by ID. The node order was needed
        // above to write coordinates and tags, but only the external JSONL
        // export requires a second copy in the worker.
        #[derive(serde::Serialize)]
        struct NativeOrder<'a> {
            all_nodes_unordered: bool,
            nodes: [i64; 0],
            ways: &'a [i64],
            relations: &'a [i64],
        }
        out.serialize_field(
            "order",
            &NativeOrder {
                all_nodes_unordered: true,
                nodes: [],
                ways: &self.way_ids,
                relations: &self.relation_ids,
            },
        )?;
        out.end()
    }
}
impl Archive {
    pub(super) fn batch_input<'a>(
        &'a self,
        id: &str,
        data: &'a pbf::Imported,
    ) -> Result<BatchInput<'a>, String> {
        #[derive(serde::Deserialize)]
        struct Identity {
            id: i64,
        }
        let (nodes, ways, relations) = self.selection(id)?;
        let records = |spans: Vec<Span>| -> Result<_, String> {
            let mut ids = Vec::with_capacity(spans.len());
            let mut records = Vec::with_capacity(spans.len());
            for span in spans {
                let raw: &serde_json::value::RawValue = self.read(span)?;
                ids.push(
                    serde_json::from_str::<Identity>(raw.get())
                        .map_err(|e| e.to_string())?
                        .id,
                );
                records.push(raw);
            }
            Ok((ids, records))
        };
        let (way_ids, ways) = records(ways)?;
        let (relation_ids, relations) = records(relations)?;
        Ok(BatchInput {
            archive: self.layout.as_ref().map(|_| self),
            data,
            ways,
            relations,
            nodes,
            way_ids,
            relation_ids,
        })
    }
}

impl Store {
    pub(super) fn model_input(&self, key: &str, id: &str) -> Result<pbf::Imported, String> {
        if !self.batch_inputs.is_empty() {
            let input = self
                .batch_inputs
                .get(id)
                .ok_or("missing batch input")?
                .as_ref()
                .map_err(Clone::clone)?;
            let file = std::fs::File::open(&input.path).map_err(|e| e.to_string())?;
            return serde_json::from_reader(BufReader::new(file))
                .map_err(|e| format!("reading batch input for {id}: {e}"));
        }
        if let Some(archive) = self.archive.as_ref().filter(|_| key == "region") {
            return archive.load(id, &self.datasets[key].0);
        }
        let selection = self.regional_select(key, id)?;
        Ok(selection.materialize(&self.datasets[key].0))
    }

    pub(super) fn archive_region(
        &mut self,
        root: &Path,
        ids: &[String],
        originals: crate::regional_source::Source,
        fingerprint: impl Fn(
            &str,
            &pbf::Imported,
            &Selection,
            &crate::regional_source::Source,
        ) -> Result<String, String>,
        linked: impl Fn(i64) -> Result<Option<i64>, String>,
    ) -> Result<(), String> {
        let mut file = BufWriter::with_capacity(
            256 * 1024,
            tempfile::tempfile_in(root).map_err(|e| e.to_string())?,
        );
        let mut entries = BTreeMap::new();
        // The index has captured traversal order. From here on each
        // selection supplies its own order, including for fingerprints.
        let (source, previous, _) = self.datasets.get_mut("region").unwrap();
        let data = std::sync::Arc::get_mut(source).ok_or("regional source already shared")?;
        data.order = None;
        self.dataset_bytes -= *previous;
        *previous = Self::estimated_dataset_bytes(data);
        self.dataset_bytes += *previous;
        let data = &self.datasets["region"].0;
        let mut bytes = 0usize;
        let mut start = 0;
        let mut writer = Writer {
            file: BufWriter::with_capacity(
                256 * 1024,
                tempfile::tempfile_in(root).map_err(|e| e.to_string())?,
            ),
            position: 0,
            scratch: Vec::new(),
        };
        let mut way_locations = Locations::new(root, data.ways.keys().copied())?;
        let mut relation_locations = Locations::new(root, data.relations.keys().copied())?;
        let trace = batch::trace::enabled();
        // Keep per-target diagnostics opt-in even when progress tracing is active.
        let trace_count = if trace {
            std::env::var("FLUSSDIAGRAMME_TRACE_ARCHIVE_TARGETS")
                .ok()
                .and_then(|value| value.parse::<usize>().ok())
                .unwrap_or_default()
        } else {
            0
        };
        for (i, id) in ids.iter().enumerate() {
            let checkpoint = |event: &str| {
                if i < trace_count {
                    batch::trace::emit(event, Some(id), json!({"position": i + 1}));
                }
            };
            if trace && i % 1000 == 0 {
                batch::trace::emit(
                    "regional_archive_progress",
                    None,
                    json!({
                        "processed": i, "way_records": way_locations.used,
                        "relation_records": relation_locations.used,
                        "location_cache_bytes": way_locations.cache_bytes() + relation_locations.cache_bytes(),
                        "entry_estimated_bytes": bytes,
                    }),
                );
            }
            checkpoint("regional_selection_begin");
            let selection = match self.regional_select("region", id) {
                Ok(s) => s,
                Err(e) => {
                    checkpoint("regional_selection_failed");
                    entries.insert(id.clone(), Err(e));
                    continue;
                }
            };
            checkpoint("regional_selection_ready");
            let signature = fingerprint(id, data, &selection, &originals)?;
            checkpoint("regional_signature_ready");
            let ways = writer.references(
                &selection.ways,
                &data.ways,
                &mut way_locations,
                &originals.ways,
            )?;
            let relations = writer.references(
                &selection.relations,
                &data.relations,
                &mut relation_locations,
                &originals.relations,
            )?;
            let (json_start, mapped_bytes) =
                write_selection(&mut file, start, &selection.nodes, &ways, &relations)
                    .map_err(|e| format!("archiving regional records for {id}: {e}"))?;
            let end = file.stream_position().map_err(|e| e.to_string())?;
            let mut link_count = 0;
            for way in selection.ways {
                let Some(position) = linked(way)? else {
                    continue;
                };
                file.write_all(bytemuck::bytes_of(&[way, position]))
                    .map_err(|e| e.to_string())?;
                link_count += 1;
            }
            bytes += 160 + id.len() + signature.len();
            entries.insert(
                id.clone(),
                Ok(Entry {
                    start: json_start,
                    mapped_bytes,
                    length: end - json_start,
                    signature,
                    link_count,
                }),
            );
            start = end + link_count as u64 * LINK_BYTES;
            checkpoint("regional_records_written");
        }
        let file = file.into_inner().map_err(|e| e.to_string())?;
        eprintln!(
            "Rust: shared archive records: {} ways, {} relations",
            way_locations.used, relation_locations.used
        );
        self.regional_bytes -= originals.tag_bytes();
        drop((
            way_locations,
            relation_locations,
            writer.scratch,
            originals.ways,
            originals.relations,
        ));
        // Preserve the exact bytes used for fingerprinting. Release each tag
        // map as soon as it has been copied into the shared record range.
        let mut tags = originals.node_tags;
        let mut node_tags: Vec<_> = tags.keys().map(|&id| (id, [0; 2])).collect();
        node_tags.sort_unstable_by_key(|row| row.0);
        for (id, span) in &mut node_tags {
            let raw = tags.remove(id).unwrap();
            let next = writer
                .position
                .checked_add(raw.get().len())
                .ok_or("regional tag offset overflow")?;
            writer
                .file
                .write_all(raw.get().as_bytes())
                .map_err(|e| e.to_string())?;
            *span = [writer.position, next];
            writer.position = next;
        }
        drop(tags);
        self.regional_bytes += node_tags.capacity() * size_of::<(i64, Span)>();
        batch::trace::snapshot("regional_archive_locations_released", None, self);
        let shared = writer.file.into_inner().map_err(|e| e.to_string())?;
        // SAFETY: this private anonymous file is complete and never written again.
        let records = if writer.position == 0 {
            None
        } else {
            Some(unsafe { memmap2::Mmap::map(&shared) }.map_err(|e| e.to_string())?)
        };
        let total = start + writer.position as u64;
        let index = self
            .regional_indices
            .remove("region")
            .ok_or("missing regional index")?;
        self.regional_bytes -= index.bytes;
        drop(index);
        batch::trace::snapshot("regional_archive_index_released", None, self);
        let (source, previous, _) = self.datasets.get_mut("region").unwrap();
        let source = std::sync::Arc::get_mut(source).ok_or("regional source already shared")?;
        source.ways = Default::default();
        source.relations = HashMap::new();
        self.dataset_bytes -= *previous;
        *previous = Self::estimated_dataset_bytes(source);
        self.dataset_bytes += *previous;
        batch::trace::snapshot("regional_archive_objects_released", None, self);
        if bytes
            > self.limit.saturating_sub(
                self.dataset_bytes + self.regional_bytes + self.bytes + self.area_bytes,
            )
        {
            return Err("regional archive index exceeds retained budget".into());
        }
        self.regional_bytes += bytes;
        eprintln!(
            "Rust: regional archive ready: {} targets, {total} disk bytes, {bytes} index bytes",
            entries.len()
        );
        self.archive = Some(Archive {
            file,
            records,
            shared_file: Some(shared),
            layout: None,
            node_tags,
            entries,
            bytes,
        });
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn restored_directory_follows_batch_order_and_releases_entries() {
        let ids = ["Z".to_string(), "A".to_string(), "B".to_string()];
        let selection = b"[[1],[],[]]";
        let entries = BTreeMap::from([
            (
                "Z".into(),
                Ok(Entry {
                    mapped_bytes: 0,
                    start: 0,
                    length: selection.len() as u64,
                    signature: "first".into(),
                    link_count: 0,
                }),
            ),
            ("A".into(), Err("selection failed".into())),
            ("B".into(), Err("last".into())),
        ]);
        let mut file = tempfile::tempfile().unwrap();
        file.write_all(selection).unwrap();
        let start = selection.len() as u64;
        let directory = start.next_multiple_of(8);
        file.write_all(&vec![0; (directory - start) as usize])
            .unwrap();
        let size = write_entries(&mut file, &ids, entries).unwrap();
        file.write_all(b"[null,[],null]").unwrap();
        for offset in [start, start, directory, directory + size] {
            file.write_all(&offset.to_le_bytes()).unwrap();
        }
        let mut store = Store::empty(1024 * 1024);
        store.restore_region::<()>(file).unwrap();
        assert!(store.archive.as_ref().unwrap().entries.is_empty());
        let initial = store.regional_bytes;
        assert!(store.load_archive_entries(&ids[1..], false).is_err());
        assert!(store.load_archive_entries(&ids[..2], true).is_err());
        assert_eq!(store.regional_bytes, initial);
        store.load_archive_entries(&ids[..2], false).unwrap();
        assert!(store.regional_bytes > initial);
        let archive = store.archive.as_ref().unwrap();
        assert_eq!(archive.entries.len(), 2);
        assert_eq!(archive.signature("Z").as_deref(), Some("first"));
        assert_eq!(archive.selection("A").unwrap_err(), "selection failed");
        // Random selection reads reposition the same file before the next batch.
        assert_eq!(archive.selection("Z").unwrap().0.as_slice(), [1]);
        store.release_archive_entries();
        assert_eq!(store.regional_bytes, initial);
        assert!(store
            .load_archive_entries(&["B".into(), "C".into()], true)
            .is_err());
        store.load_archive_entries(&ids[2..], true).unwrap();
        let archive = store.archive.as_ref().unwrap();
        assert_eq!(archive.entries.len(), 1);
        assert_eq!(archive.selection("B").unwrap_err(), "last");
        store.release_archive_entries();
        assert_eq!(store.regional_bytes, initial);
    }

    #[test]
    fn shared_export_rewinds_and_preserves_partial_last_buffer() {
        for len in [0, 1, 256 * 1024, 512 * 1024 + 17] {
            let bytes: Vec<_> = (0..len).map(|i| (i % 251) as u8).collect();
            let mut file = tempfile::tempfile().unwrap();
            file.write_all(&bytes).unwrap();
            let mut output = vec![42];
            copy_shared_records(file, len, &mut output).unwrap();
            assert_eq!(output[0], 42);
            assert_eq!(&output[1..], bytes);
        }
        let file = tempfile::tempfile().unwrap();
        assert!(copy_shared_records(file, 1, &mut Vec::new()).is_err());
    }

    #[test]
    fn large_selection_maps_only_the_ordered_ids_between_adjacent_records() {
        let mut file = tempfile::tempfile().unwrap();
        let mut entries = BTreeMap::new();
        let ids: Vec<_> = (0..MAP_IDS as i64).rev().map(|n| n - 42).collect();
        for (name, nodes) in [
            ("small", &[7i64][..]),
            ("large", ids.as_slice()),
            ("last", &[]),
        ] {
            let pos = file.stream_position().unwrap();
            let (start, mapped_bytes) =
                write_selection(&mut file, pos, nodes, &[[1, 3]], &[]).unwrap();
            let length = file.stream_position().unwrap() - start;
            file.write_all(bytemuck::bytes_of(&[-42i64, 0])).unwrap();
            entries.insert(
                name.to_string(),
                Ok(Entry {
                    start,
                    length,
                    mapped_bytes,
                    signature: String::new(),
                    link_count: 1,
                }),
            );
        }
        let mut archive = Archive {
            file,
            records: None,
            shared_file: None,
            layout: None,
            node_tags: Vec::new(),
            bytes: 0,
            entries,
        };
        let (nodes, ways, _) = archive.selection("large").unwrap();
        assert!(matches!(nodes, NodeIds::Mapped(_)));
        assert_eq!(nodes.as_slice(), ids);
        assert_eq!(ways, [[1, 3]]);
        assert_eq!(archive.selection("small").unwrap().0.as_slice(), [7]);
        assert!(archive.selection("last").unwrap().0.as_slice().is_empty());
        assert_eq!(nodes.into_vec(), ids);
        archive
            .entries
            .get_mut("large")
            .unwrap()
            .as_mut()
            .unwrap()
            .mapped_bytes += 1;
        assert!(archive.selection("large").is_err());
    }

    #[test]
    fn link_ranges_do_not_leak_into_selections() {
        let mut file = tempfile::tempfile().unwrap();
        let selection = b"[[1],[],[]]";
        file.write_all(selection).unwrap();
        file.write_all(bytemuck::bytes_of(&[-42i64, 1])).unwrap();
        file.write_all(selection).unwrap();
        let length = selection.len() as u64;
        let entry = |start, link_count| {
            Ok(Entry {
                mapped_bytes: 0,
                start,
                length,
                signature: String::new(),
                link_count,
            })
        };
        let archive = Archive {
            file,
            records: None,
            shared_file: None,
            layout: None,
            node_tags: Vec::new(),
            bytes: 0,
            entries: BTreeMap::from([
                ("A".into(), entry(0, 1)),
                ("B".into(), entry(length + LINK_BYTES, 0)),
            ]),
        };
        assert_eq!(archive.selection("B").unwrap().0.as_slice(), [1]);
        let targets = ["W3".to_owned(), "Q1".to_owned()];
        let mut selected = BTreeMap::new();
        archive.links("B", &targets, &mut selected).unwrap();
        assert!(selected.is_empty());
        archive.links("A", &targets, &mut selected).unwrap();
        archive.links("A", &targets, &mut selected).unwrap();
        assert_eq!(selected, BTreeMap::from([(-42, "Q1")]));
        assert!(archive.links("A", &targets[..1], &mut selected).is_err());
        assert_eq!(archive.selection("A").unwrap().0.as_slice(), [1]);
    }

    #[test]
    fn native_batch_keeps_way_and_relation_order_without_duplicate_node_ids() {
        let data: pbf::Imported = serde_json::from_value(json!({
            "nodes":{"7":{"id":7,"lon":11.5,"lat":48.0},"2":{"id":2,"lon":11.0,"lat":48.5}},
            "node_tags":{"7":{"name":"Wehr"}}, "ways":{}, "relations":{},
            "tag_orders":{"nodes":{},"ways":{"9":["waterway","name"]},"relations":{}},
            "order":null
        }))
        .unwrap();
        let way = serde_json::value::to_raw_value(&json!({"id":9,"nodes":[7,2],
            "tags":{"name":"Öker","waterway":"stream"},"name_key":"öker"}))
        .unwrap();
        let relation =
            serde_json::value::to_raw_value(&json!({"id":8,"tags":{},"members":[]})).unwrap();
        let input = BatchInput {
            archive: None,
            data: &data,
            nodes: NodeIds::Inline(vec![7, 2]),
            way_ids: vec![9],
            relation_ids: vec![8],
            ways: vec![&way],
            relations: vec![&relation],
        };
        let decoded: pbf::Imported =
            serde_json::from_slice(&serde_json::to_vec(&input).unwrap()).unwrap();
        assert_eq!(decoded.nodes.at(&7).lon, 11.5);
        assert_eq!(decoded.node_tags[&7]["name"], "Wehr");
        assert_eq!(decoded.ways[&9].nodes.as_slice(), [7, 2]);
        assert_eq!(decoded.relations[&8].id, 8);
        assert_eq!(decoded.nodes.at(&2).lat, 48.5);
        assert_eq!(
            crate::branch_geometry::coordinates(vec![], Some(&decoded))
                .unwrap()
                .at(&7)
                .lon,
            11.5
        );
        let order = decoded.order.unwrap();
        assert!(order.all_nodes_unordered);
        assert!(order.nodes.is_empty());
        assert_eq!(order.ways, [9]);
        assert_eq!(order.relations, [8]);
        assert_eq!(decoded.tag_orders.unwrap().ways[&9], ["waterway", "name"]);
    }

    #[test]
    fn archived_tags_follow_selected_nodes_across_page_releases() {
        let selection = b"[[7],[],[]]";
        let tags = br#"{"name":"Wehr"}"#;
        let mut file = tempfile::tempfile().unwrap();
        file.write_all(selection).unwrap();
        file.write_all(tags).unwrap();
        let start = selection.len() as u64;
        let end = start + tags.len() as u64;
        let nodes = end.next_multiple_of(8);
        file.write_all(&vec![0; (nodes - end) as usize]).unwrap();
        file.write_all(&7i64.to_ne_bytes()).unwrap();
        file.write_all(&11.5f64.to_ne_bytes()).unwrap();
        file.write_all(&48.0f64.to_ne_bytes()).unwrap();
        let entries = BTreeMap::from([(
            "A".to_string(),
            Ok::<_, String>(Entry {
                mapped_bytes: 0,
                start: 0,
                length: start,
                signature: String::new(),
                link_count: 0,
            }),
        )]);
        let ids = ["A".to_string()];
        let size = write_entries(&mut file, &ids, entries).unwrap();
        serde_json::to_writer(&mut file, &((), [(7, [0, tags.len()])], ())).unwrap();
        for offset in [start, end, nodes + 24, nodes + 24 + size] {
            file.write_all(&offset.to_le_bytes()).unwrap();
        }
        let mut store = Store::empty(1024 * 1024);
        store.restore_region::<()>(file).unwrap();
        store.load_archive_entries(&ids, true).unwrap();
        for _ in 0..2 {
            let data = &store.datasets["region"].0;
            assert!(data.node_tags.is_empty());
            let archive = store.archive.as_ref().unwrap();
            assert!(archive.tag_span(8).is_none());
            assert_eq!(
                archive.load("A", data).unwrap().node_tags[&7]["name"],
                "Wehr"
            );
            let input = archive.batch_input("A", data).unwrap();
            let decoded: pbf::Imported =
                serde_json::from_slice(&serde_json::to_vec(&input).unwrap()).unwrap();
            assert_eq!(decoded.node_tags[&7]["name"], "Wehr");
            store.release_archive_pages().unwrap();
        }
    }

    #[test]
    fn restored_archive_can_reload_both_tables_after_release() {
        use std::io::Write;
        let mut file = tempfile::tempfile().unwrap();
        file.write_all(b"xxx42\0\0\0").unwrap();
        file.write_all(&7i64.to_ne_bytes()).unwrap();
        file.write_all(&11.5f64.to_ne_bytes()).unwrap();
        file.write_all(&48.0f64.to_ne_bytes()).unwrap();
        file.write_all(b"[null,[],null]").unwrap();
        for offset in [3u64, 5, 32, 32] {
            file.write_all(&offset.to_le_bytes()).unwrap();
        }
        let mut store = Store::empty(1024 * 1024);
        store.restore_region::<()>(file).unwrap();
        for _ in 0..3 {
            assert_eq!(
                store.archive.as_ref().unwrap().read::<i64>([0, 2]).unwrap(),
                42
            );
            assert_eq!(store.datasets["region"].0.nodes.at(&7).lon, 11.5);
            let previous = store
                .archive
                .as_ref()
                .unwrap()
                .records
                .as_ref()
                .unwrap()
                .as_ptr();
            store.release_archive_pages().unwrap();
            assert_ne!(
                previous,
                store
                    .archive
                    .as_ref()
                    .unwrap()
                    .records
                    .as_ref()
                    .unwrap()
                    .as_ptr()
            );
        }
    }

    #[test]
    fn overlapping_selections_store_each_object_once_per_type() {
        let mut writer = Writer {
            file: BufWriter::new(tempfile::tempfile().unwrap()),
            position: 0,
            scratch: Vec::new(),
        };
        let root = tempfile::tempdir().unwrap();
        let mut locations = Locations::new(root.path(), [1, 2].into_iter()).unwrap();
        let originals = crate::regional_source::Records::empty();
        let ways = HashMap::from([(1, "way one"), (2, "way two")]);
        let first = writer
            .references(&[1, 2], &ways, &mut locations, &originals)
            .unwrap();
        let size = writer.position;
        let second = writer
            .references(&[2, 1], &ways, &mut locations, &originals)
            .unwrap();
        assert_eq!(second, [first[1], first[0]]);
        assert_eq!(writer.position, size);
        let relations = HashMap::from([(1, "relation one")]);
        let other = writer
            .references(
                &[1],
                &relations,
                &mut Locations::new(root.path(), [1].into_iter()).unwrap(),
                &originals,
            )
            .unwrap();
        assert_eq!(other[0][0], size);
    }
}

fn copy_shared_records(
    mut file: std::fs::File,
    expected: usize,
    output: &mut impl std::io::Write,
) -> std::io::Result<()> {
    file.rewind()?;
    let mut reader = BufReader::with_capacity(256 * 1024, file);
    if std::io::copy(&mut reader, output)? != expected as u64 {
        return Err(std::io::Error::other("shared record length mismatch"));
    }
    Ok(())
}

// Consecutive JSON arrays are self-delimiting. Follow scheduling order,
// including selection errors, so the reader needs no second ID index.
fn write_entries(
    output: &mut impl std::io::Write,
    ids: &[String],
    mut entries: BTreeMap<String, Result<Entry, String>>,
) -> std::io::Result<u64> {
    let mut buf = Vec::new();
    let mut bytes = 0;
    for id in ids {
        let entry = entries
            .remove(id)
            .ok_or_else(|| std::io::Error::other("missing regional entry"))?;
        buf.clear();
        serde_json::to_writer(&mut buf, &(id, entry))?;
        output.write_all(&buf)?;
        bytes += buf.len() as u64;
    }
    if !entries.is_empty() {
        return Err(std::io::Error::other("unexpected regional entries"));
    }
    Ok(bytes)
}

impl Store {
    pub(super) fn load_archive_entries(
        &mut self,
        ids: &[String],
        last: bool,
    ) -> Result<(), String> {
        let Some(archive) = &mut self.archive else {
            return Ok(());
        };
        let Some(layout) = &mut archive.layout else {
            return Ok(());
        };
        if !archive.entries.is_empty() {
            return Err("previous regional entries still loaded".into());
        }
        let range = &mut layout.remaining;
        // Selection and link reads share the file cursor. Resume at the
        // consumed JSON offset, never at the end of BufReader read-ahead.
        let mut file = &archive.file;
        file.seek(SeekFrom::Start(range.start))
            .map_err(|e| e.to_string())?;
        let reader = BufReader::new(file.take(range.end - range.start));
        let mut rows = serde_json::Deserializer::from_reader(reader)
            .into_iter::<(String, Result<Entry, String>)>();
        let mut entries = BTreeMap::new();
        let mut bytes = 0;
        for expected in ids {
            let (id, result) = rows
                .next()
                .ok_or("missing regional entry")?
                .map_err(|e| format!("reading regional entry for {expected}: {e}"))?;
            if id != *expected {
                return Err(format!("expected regional entry {expected}, found {id}"));
            }
            bytes += 160
                + id.len()
                + match &result {
                    Ok(entry) => entry.signature.len(),
                    Err(e) => e.len(),
                };
            entries.insert(id, result);
        }
        let next = range.start + rows.byte_offset() as u64;
        if last && next != range.end {
            return Err("unexpected trailing regional entries".into());
        }
        if bytes
            > self.limit.saturating_sub(
                self.dataset_bytes + self.regional_bytes + self.bytes + self.area_bytes,
            )
        {
            return Err("regional archive batch exceeds retained budget".into());
        }
        range.start = next;
        layout.loaded_bytes = bytes;
        archive.entries = entries;
        self.regional_bytes += bytes;
        Ok(())
    }

    pub(super) fn release_archive_entries(&mut self) {
        let Some(archive) = &mut self.archive else {
            return;
        };
        if let Some(layout) = &mut archive.layout {
            archive.entries.clear();
            self.regional_bytes -= std::mem::take(&mut layout.loaded_bytes);
        }
    }
}

// One private file: selections, shared records, aligned coordinates, ordered
// entries, metadata, then four offsets. The parent owns the only handle once the child exits.
impl Store {
    pub(super) fn export_region(
        self,
        summary: impl serde::Serialize,
        ids: &[String],
    ) -> std::io::Result<()> {
        use std::io::{Seek, Write};
        let mut archive = self.archive.unwrap();
        let data = &self.datasets["region"].0;
        let mut output = BufWriter::new(std::io::stdout().lock());
        archive.file.rewind()?;
        let records = std::io::copy(&mut archive.file, &mut output)?;
        // The mapping is for random lookup only. Reading it sequentially
        // here would make the whole shared table resident during export.
        let expected = archive.records.take().map_or(0, |map| map.len());
        let shared = archive
            .shared_file
            .take()
            .ok_or_else(|| std::io::Error::other("expected a freshly built regional archive"))?;
        copy_shared_records(shared, expected, &mut output)?;
        let end = records + expected as u64;
        let nodes = end.next_multiple_of(8);
        output.write_all(&[0; 8][..(nodes - end) as usize])?;
        // Preserve the existing aligned archive format without expanding the
        // full coordinate table in memory.
        data.nodes.write_coordinates(&mut output)?;
        let directory = nodes + data.nodes.len() as u64 * 24;
        let metadata = directory + write_entries(&mut output, ids, archive.entries)?;
        serde_json::to_writer(&mut output, &(summary, archive.node_tags, &data.tag_orders))?;
        for offset in [records, end, directory, metadata] {
            output.write_all(&offset.to_le_bytes())?;
        }
        output.flush()
    }

    pub(super) fn restore_region<T: serde::de::DeserializeOwned>(
        &mut self,
        mut file: std::fs::File,
    ) -> Result<T, String> {
        use std::io::{Read, Seek};
        let footer = file.seek(SeekFrom::End(-32)).map_err(|e| e.to_string())?;
        let mut offsets = [0u64; 4];
        for offset in &mut offsets {
            let mut bytes = [0; 8];
            file.read_exact(&mut bytes).map_err(|e| e.to_string())?;
            *offset = u64::from_le_bytes(bytes);
        }
        let [start, end, directory, metadata] = offsets;
        if start > end || end > directory || directory > metadata || metadata >= footer {
            return Err("invalid regional archive ranges".into());
        }
        let nodes = end.next_multiple_of(8);
        if nodes > directory || (directory - nodes) % 24 != 0 {
            return Err("invalid regional coordinates".into());
        }
        file.seek(SeekFrom::Start(metadata))
            .map_err(|e| e.to_string())?;
        let (summary, node_tags, tag_orders) =
            serde_json::from_reader(BufReader::new((&file).take(footer - metadata)))
                .map_err(|e| e.to_string())?;
        let layout = Layout {
            start,
            end,
            remaining: directory..metadata,
            loaded_bytes: 0,
        };
        let records = layout.map_records(&file)?;
        let nodes = crate::node_store::Nodes::archived(&file, nodes, (directory - nodes) as usize)?;
        let node_tags: Vec<(i64, Span)> = node_tags;
        if node_tags.windows(2).any(|p| p[0].0 >= p[1].0)
            || node_tags
                .iter()
                .any(|(_, [a, b])| a >= b || *b as u64 > end - start)
        {
            return Err("invalid regional node tag directory".into());
        }
        let bytes = node_tags
            .capacity()
            .saturating_mul(size_of::<(i64, Span)>());
        let entries = BTreeMap::new();
        self.regional_bytes = bytes;
        self.retain_dataset(
            "region".into(),
            pbf::Imported {
                nodes,
                node_tags: HashMap::new(),
                tag_orders,
                order: None,
                ways: Default::default(),
                relations: HashMap::new(),
            },
        )?;
        self.archive = Some(Archive {
            file,
            records,
            shared_file: None,
            layout: Some(layout),
            node_tags,
            entries,
            bytes,
        });
        Ok(summary)
    }
}

// Only restored archives put both immutable tables in the same private file.
struct Layout {
    start: u64,
    end: u64,
    remaining: std::ops::Range<u64>,
    loaded_bytes: usize,
}

impl Layout {
    fn map_records(&self, file: &std::fs::File) -> Result<Option<memmap2::Mmap>, String> {
        if self.start == self.end {
            return Ok(None);
        }
        // SAFETY: the isolated writer has exited. The private file is immutable.
        unsafe {
            memmap2::MmapOptions::new()
                .offset(self.start)
                .len((self.end - self.start) as usize)
                .map(file)
        }
        .map(Some)
        .map_err(|e| e.to_string())
    }
}

impl Store {
    // Drop resident record pages before starting the child. Coordinate
    // lookups already use a bounded cache shared across batches.
    pub(super) fn release_archive_pages(&mut self) -> Result<(), String> {
        let Some(archive) = &mut self.archive else {
            return Ok(());
        };
        let Some(layout) = &archive.layout else {
            return Ok(());
        };
        archive.records = layout.map_records(&archive.file)?;
        if batch::trace::enabled() {
            batch::trace::snapshot("archive_pages_released", None, self);
        }
        Ok(())
    }
}
