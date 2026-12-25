//! Append-only boundary records. Replacements update the location but retain
//! the first occurrence's position in the PBF traversal order.
use super::{Relation, Way};
use crate::raw;
use serde::{de::DeserializeOwned, Serialize};
use std::collections::HashMap;
use std::io::{BufWriter, Read, Seek, SeekFrom, Write};

#[derive(Clone, Copy)]
struct Span {
    start: u64,
    len: usize,
}

pub(crate) struct Archive {
    file: BufWriter<std::fs::File>,
    end: u64,
    ways: HashMap<i64, Span>,
    relations: HashMap<i64, Span>,
    pub(super) way_order: Vec<i64>,
    pub(super) relation_order: Vec<i64>,
}

impl Archive {
    pub(super) fn new() -> Result<Self, String> {
        Ok(Self {
            file: BufWriter::with_capacity(
                256 * 1024,
                tempfile::tempfile().map_err(|e| e.to_string())?,
            ),
            end: 0,
            ways: HashMap::new(),
            relations: HashMap::new(),
            way_order: Vec::new(),
            relation_order: Vec::new(),
        })
    }

    fn append(&mut self, value: &impl Serialize) -> Result<Span, String> {
        let bytes = serde_json::to_vec(value).map_err(|e| e.to_string())?;
        let span = Span {
            start: self.end,
            len: bytes.len(),
        };
        self.file.write_all(&bytes).map_err(|e| e.to_string())?;
        self.end += bytes.len() as u64;
        Ok(span)
    }

    fn read<T: DeserializeOwned>(&self, span: Span) -> Result<T, String> {
        // Reads are confined to the importing thread or the owning GEOS worker.
        let mut file = self.file.get_ref();
        let mut bytes = vec![0; span.len];
        file.seek(SeekFrom::Start(span.start))
            .and_then(|_| file.read_exact(&mut bytes))
            .map_err(|e| e.to_string())?;
        serde_json::from_slice(&bytes).map_err(|e| e.to_string())
    }

    pub(crate) fn push_way(&mut self, record: raw::RawWay, repeated: bool) -> Result<(), String> {
        let mut way = Way::from(record);
        if repeated {
            // Within one extract, merge tags and inherit missing coordinates.
            // Between extracts the later record replaces the entire earlier one.
            self.file.flush().map_err(|e| e.to_string())?;
            let previous = self.way(way.id)?.ok_or("missing previous boundary way")?;
            self.file
                .seek(SeekFrom::Start(self.end))
                .map_err(|e| e.to_string())?;
            if way.nodes.is_empty() {
                way.nodes = previous.nodes;
            }
            let mut tags = previous.tags;
            tags.extend(way.tags);
            way.tags = tags;
        }
        let span = self.append(&way)?;
        if self.ways.insert(way.id, span).is_none() {
            self.way_order.push(way.id);
        }
        Ok(())
    }

    pub(crate) fn push_relation(&mut self, record: raw::Relation) -> Result<(), String> {
        let id = record.id;
        let span = self.append(&Relation::from(record))?;
        if self.relations.insert(id, span).is_none() {
            self.relation_order.push(id);
        }
        Ok(())
    }

    pub(super) fn finish(&mut self) -> Result<(), String> {
        self.file.flush().map_err(|e| e.to_string())?;
        eprintln!(
            "Rust: boundary archive: {} ways, {} relations, {} bytes",
            self.ways.len(),
            self.relations.len(),
            self.end
        );
        Ok(())
    }

    pub(super) fn way(&self, id: i64) -> Result<Option<Way>, String> {
        self.ways.get(&id).map(|&s| self.read(s)).transpose()
    }
    pub(super) fn relation(&self, id: i64) -> Result<Relation, String> {
        self.read(self.relations[&id])
    }
    pub(super) fn estimated_bytes(&self) -> usize {
        self.file.capacity()
            + (self.way_order.capacity() + self.relation_order.capacity()) * 8
            + (self.ways.capacity() + self.relations.capacity())
                * 2
                * (std::mem::size_of::<(i64, Span)>() + 1)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn way(id: i64, nodes: Vec<i64>, key: &str) -> raw::RawWay {
        raw::RawWay {
            id,
            nodes: nodes.into(),
            tags: raw::Tags::from([(key.to_owned(), "yes".to_owned())]).into(),
            name_key: Default::default(),
        }
    }

    #[test]
    fn repeated_records_preserve_order_and_distinct_id_spaces() {
        let mut archive = Archive::new().unwrap();
        archive.push_way(way(7, vec![4, 5], "old"), false).unwrap();
        archive
            .push_way(way(2, vec![1, 2], "other"), false)
            .unwrap();
        archive.push_way(way(7, vec![], "new"), true).unwrap();
        archive.finish().unwrap();
        let merged = archive.way(7).unwrap().unwrap();
        assert_eq!(merged.nodes, [4, 5]);
        assert_eq!(merged.tags.len(), 2);
        // Start another extract. Even a read of an earlier span must not
        // change where the importer appends the next record.
        let mut next = Archive::new().unwrap();
        next.push_way(way(7, vec![4, 5], "old"), false).unwrap();
        next.push_way(way(2, vec![1, 2], "other"), false).unwrap();
        next.push_way(way(7, vec![], "new"), true).unwrap();
        next.push_way(way(7, vec![8, 9], "last"), false).unwrap();
        for name in ["first", "last"] {
            next.push_relation(raw::Relation {
                id: 7,
                tags: [("name".into(), name.into())].into(),
                members: vec![],
            })
            .unwrap();
        }
        next.finish().unwrap();
        assert_eq!(next.way_order, [7, 2]);
        assert_eq!(next.relation_order, [7]);
        assert_eq!(next.relation(7).unwrap().tags["name"], "last");
        assert_eq!(next.way(2).unwrap().unwrap().nodes, [1, 2]);
        let last = next.way(7).unwrap().unwrap();
        assert_eq!(last.nodes, [8, 9]);
        assert_eq!(last.tags.len(), 1);
        assert!(last.tags.contains_key("last"));
        assert!(next.way(99).unwrap().is_none());
    }
}
