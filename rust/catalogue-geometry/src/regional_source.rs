//! Full JSON records for the archive, kept separately from the fields read
//! by regional_subset::Index and graph::repair. Only used after structural QA.
use crate::pbf;
use std::collections::HashMap;
use std::fs::File;
use std::io::{BufWriter, Read, Seek, SeekFrom, Write};
use std::path::Path;

pub(crate) struct Source {
    pub(crate) ways: Records,
    pub(crate) relations: Records,
    // Isolated indexing only hashes and copies these serialized tag maps.
    pub(crate) node_tags: HashMap<i64, Box<serde_json::value::RawValue>>,
}

pub(crate) struct Records {
    file: File,
    offsets: Vec<(i64, u64)>,
    end: u64,
}

impl Records {
    #[cfg(test)]
    pub(crate) fn empty() -> Self {
        Self {
            file: tempfile::tempfile().unwrap(),
            offsets: Vec::new(),
            end: 0,
        }
    }

    fn build<T: serde::Serialize, M>(
        root: &Path,
        entries: &mut M,
        mut lookup: impl for<'a> FnMut(&'a mut M, &i64) -> Option<&'a mut T>,
        kind: &str,
        mut offsets: Vec<(i64, u64)>,
        mut reduce: impl FnMut(&mut T),
    ) -> std::io::Result<Self> {
        let mut out = BufWriter::with_capacity(256 * 1024, tempfile::tempfile_in(root)?);
        // In ID order the next offset also gives the end of each record.
        offsets.sort_unstable_by_key(|row| row.0);
        crate::worker_protocol::regional_checkpoint("regional_source_offsets_ready", || {
            serde_json::json!({
                "kind": kind,
                "records": offsets.len(),
                "offset_capacity_bytes": offsets.capacity() * std::mem::size_of::<(i64, u64)>(),
            })
        });
        let mut scratch = Vec::new();
        let mut start = 0u64;
        for (id, offset) in &mut offsets {
            let record = lookup(entries, id).unwrap();
            *offset = start;
            scratch.clear();
            serde_json::to_writer(&mut scratch, &record)?;
            out.write_all(&scratch)?;
            start += scratch.len() as u64;
            reduce(record);
        }
        crate::worker_protocol::regional_checkpoint(
            "regional_source_records_written",
            || serde_json::json!({"kind": kind, "bytes": start}),
        );
        Ok(Self {
            file: out.into_inner()?,
            offsets,
            end: start,
        })
    }

    // The coordinator reads records serially. Reuse one buffer even for
    // selections containing many thousands of objects.
    pub(crate) fn read(&self, id: i64, buf: &mut Vec<u8>) -> Result<bool, String> {
        let Ok(i) = self.offsets.binary_search_by_key(&id, |row| row.0) else {
            return Ok(false);
        };
        let offset = self.offsets[i].1;
        let end = self.offsets.get(i + 1).map_or(self.end, |row| row.1);
        let len = (end - offset) as usize;
        let mut reader = &self.file;
        buf.resize(len, 0);
        reader
            .seek(SeekFrom::Start(offset))
            .and_then(|_| reader.read_exact(buf))
            .map_err(|e| format!("reading regional source {id}: {e}"))?;
        Ok(true)
    }

    pub(crate) fn json<'a>(
        &self,
        id: i64,
        buf: &'a mut Vec<u8>,
    ) -> Result<Option<&'a serde_json::value::RawValue>, String> {
        if self.read(id, buf)? {
            serde_json::from_slice(buf)
                .map(Some)
                .map_err(|e| e.to_string())
        } else {
            Ok(None)
        }
    }
}

fn indexed(key: &str) -> bool {
    matches!(
        key,
        "waterway" | "wikidata" | "water" | "natural" | "barrier" | "bridge"
    )
}

impl Source {
    pub(crate) fn tag_bytes(&self) -> usize {
        self.node_tags.capacity() * 32
            + self
                .node_tags
                .values()
                .map(|tags| tags.get().len() + 16)
                .sum::<usize>()
    }

    pub(crate) fn partition(root: &Path, data: &mut pbf::Imported) -> std::io::Result<Self> {
        let mut pool = pbf::WayTags::new();
        let selected = || {
            data.ways
                .iter()
                .filter(|(_, w)| !w.tags.keys().all(|key| indexed(key)))
        };
        let mut offsets = Vec::with_capacity(selected().count());
        offsets.extend(selected().map(|(&id, _)| (id, 0)));
        let ways = Records::build(
            root,
            &mut data.ways,
            crate::way_map::WayMap::get_mut,
            "ways",
            offsets,
            |w| {
                w.tags = pool.share(
                    w.tags
                        .iter()
                        .filter(|(k, _)| indexed(k))
                        .map(|(k, v)| (k.clone(), v.clone()))
                        .collect(),
                );
            },
        )?;
        let offsets = data.relations.keys().map(|&id| (id, 0)).collect();
        let relations = Records::build(
            root,
            &mut data.relations,
            HashMap::get_mut,
            "relations",
            offsets,
            |r| {
                // raw::waterway also consults the configured structure rules.
                r.tags = std::mem::take(&mut r.tags)
                    .into_iter()
                    .filter(|(key, _)| {
                        indexed(key)
                            || matches!(key.as_str(), "type" | "destination")
                            || crate::shared_data::WATER_RULES
                                .structure_events
                                .iter()
                                .any(|rule| rule[0] == *key)
                    })
                    .collect();
                for m in &mut r.members {
                    if !matches!(
                        m.role.as_deref(),
                        Some("side_stream" | "anabranch" | "tributary")
                    ) {
                        m.role = None;
                    }
                }
            },
        )?;
        eprintln!(
            "Rust: regional source partitioned: {} ways, {} relations, {} bytes",
            ways.offsets.len(),
            relations.offsets.len(),
            ways.file.metadata()?.len() + relations.file.metadata()?.len()
        );
        Ok(Self {
            ways,
            relations,
            node_tags: HashMap::new(),
        })
    }
}

// Private handoff between two processes of the same executable. Preserve
// original JSON bytes, including member roles and tags removed for indexing.
impl Records {
    pub(crate) fn export(mut self, out: &mut impl Write) -> std::io::Result<()> {
        out.write_all(&self.end.to_le_bytes())?;
        self.file.rewind()?;
        if std::io::copy(&mut self.file, out)? != self.end {
            return Err(std::io::Error::other("regional source size changed"));
        }
        out.write_all(&(self.offsets.len() as u64).to_le_bytes())?;
        for (id, offset) in self.offsets {
            out.write_all(&id.to_le_bytes())?;
            out.write_all(&offset.to_le_bytes())?;
        }
        Ok(())
    }

    pub(crate) fn restore(root: &Path, input: &mut impl Read) -> std::io::Result<Self> {
        let mut bytes = [0; 8];
        input.read_exact(&mut bytes)?;
        let end = u64::from_le_bytes(bytes);
        let mut file = tempfile::tempfile_in(root)?;
        if std::io::copy(&mut input.take(end), &mut file)? != end {
            return Err(std::io::Error::other("truncated regional source"));
        }
        input.read_exact(&mut bytes)?;
        let count = u64::from_le_bytes(bytes);
        let mut offsets = Vec::new();
        for i in 0..count {
            input.read_exact(&mut bytes)?;
            let id = i64::from_le_bytes(bytes);
            input.read_exact(&mut bytes)?;
            let offset = u64::from_le_bytes(bytes);
            if offset >= end
                || (i == 0 && offset != 0)
                || offsets
                    .last()
                    .is_some_and(|&(prev, start)| prev >= id || start >= offset)
            {
                return Err(std::io::Error::other("invalid regional source offsets"));
            }
            offsets.push((id, offset));
        }
        if offsets.is_empty() && end != 0 {
            return Err(std::io::Error::other("missing regional source offsets"));
        }
        Ok(Self { file, offsets, end })
    }
}
