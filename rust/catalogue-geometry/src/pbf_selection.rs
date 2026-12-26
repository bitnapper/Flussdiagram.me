//! Selection for ordinary snapshot PBFs. Keep IDs, never a second object tree.
use osmpbfreader::osmformat::{PrimitiveGroup, Way};
use osmpbfreader::{groups, OsmId, OsmPbfReader, Tags};
use std::collections::{HashMap, HashSet};
use std::fs::File;
use std::io::{Seek, SeekFrom, Write};

// Use an anonymous file for large selections so the last node group
// releases the entire sorted reference table, including sort workspace.
#[derive(Default)]
struct References {
    pending: Vec<i64>,
    file: Option<File>,
}

impl References {
    const CHUNK: usize = 65536;

    fn push(&mut self, id: i64) -> Result<(), String> {
        if self.pending.len() == Self::CHUNK {
            if self.file.is_none() {
                self.file = Some(tempfile::tempfile().map_err(|e| e.to_string())?);
            }
            self.file
                .as_mut()
                .unwrap()
                .write_all(bytemuck::cast_slice(&self.pending))
                .map_err(|e| e.to_string())?;
            self.pending.clear();
        }
        self.pending.push(id);
        Ok(())
    }

    fn sorted(mut self) -> Result<NodeIds, String> {
        let Some(mut file) = self.file else {
            self.pending.sort_unstable();
            self.pending.dedup();
            return Ok(NodeIds::Heap(self.pending));
        };
        file.write_all(bytemuck::cast_slice(&self.pending))
            .map_err(|e| e.to_string())?;
        // SAFETY: the private file has no other readers or writers and is
        // never resized after mapping. Each record is one native i64.
        let mut map = unsafe { memmap2::MmapMut::map_mut(&file) }.map_err(|e| e.to_string())?;
        let ids: &mut [i64] = bytemuck::cast_slice_mut(&mut map);
        ids.sort_unstable();
        let mut len = 0;
        for i in 0..ids.len() {
            if len == 0 || ids[i] != ids[len - 1] {
                ids[len] = ids[i];
                len += 1;
            }
        }
        Ok(NodeIds::Mapped(map, len))
    }
}

enum NodeIds {
    Heap(Vec<i64>),
    Mapped(memmap2::MmapMut, usize),
}

impl std::ops::Deref for NodeIds {
    type Target = [i64];
    fn deref(&self) -> &[i64] {
        match self {
            Self::Heap(ids) => ids,
            Self::Mapped(map, len) => &bytemuck::cast_slice(map)[..*len],
        }
    }
}

fn add_refs(way: &Way, nodes: &mut References) -> Result<(), String> {
    let mut id = 0i64;
    for delta in &way.refs {
        id = id.checked_add(*delta).ok_or("PBF way node ID overflow")?;
        nodes.push(id)?;
    }
    Ok(())
}

struct WayBlock {
    offset: u64,
    min: i64,
    max: i64,
}

fn next_block(file: &mut File) -> Result<Option<osmpbfreader::osmformat::PrimitiveBlock>, String> {
    OsmPbfReader::new(file)
        .primitive_blocks()
        .next()
        .transpose()
        .map_err(|e| format!("PBF selection: {e}"))
}

struct Rule<'a> {
    kinds: &'a str,
    key: &'a str,
    values: Option<&'a str>,
}

impl<'a> Rule<'a> {
    fn parse(text: &'a str) -> Option<Self> {
        let (kinds, test) = text.split_once('/')?;
        let (key, values) = test
            .split_once('=')
            .map_or((test, None), |(k, v)| (k, Some(v)));
        let literal = |s: &str| {
            !s.is_empty()
                && s.bytes()
                    .all(|c| c.is_ascii_alphanumeric() || b"_:-".contains(&c))
        };
        if kinds.is_empty()
            || !kinds.chars().all(|c| "nwr".contains(c))
            || !literal(key)
            || values.is_some_and(|v| !v.split(',').all(literal))
        {
            return None;
        }
        Some(Self { kinds, key, values })
    }
    fn matches(&self, kind: char, tags: &Tags) -> bool {
        self.kinds.contains(kind)
            && tags.get(self.key).is_some_and(|value| {
                self.values
                    .is_none_or(|v| v.split(',').any(|s| s == value.as_str()))
            })
    }
}

pub(super) struct Selection<'a> {
    rules: Vec<Rule<'a>>,
    relations: HashSet<i64>,
    ways: HashSet<i64>,
    nodes: NodeIds,
    node_groups: usize,
    cursor: usize,
    last: i64,
}

fn has_nodes(group: &PrimitiveGroup) -> bool {
    !group.nodes.is_empty() || !group.dense.id.is_empty()
}

impl<'a> Selection<'a> {
    pub(super) fn way_ids(&self) -> &HashSet<i64> {
        &self.ways
    }

    pub(super) fn scan(file: &mut File, filters: &'a [String]) -> Result<Option<Self>, String> {
        let Some(mut rules) = filters
            .iter()
            .map(|s| Rule::parse(s))
            .collect::<Option<Vec<_>>>()
        else {
            return Ok(None);
        };
        let mut blocks = Vec::new();
        let mut relations = HashSet::new();
        let mut ways = HashSet::new();
        let mut nodes = References::default();
        let mut node_groups = 0;
        let need_relations = rules.iter().any(|r| r.kinds.contains('r'));
        if need_relations || rules.iter().any(|r| r.kinds.contains('w')) {
            let mut members = HashMap::<i64, Vec<OsmId>>::new();
            loop {
                // A fresh unbuffered reader leaves the file at the next blob.
                let offset = file.stream_position().map_err(|e| e.to_string())?;
                let Some(b) = next_block(file)? else { break };
                let mut min = i64::MAX;
                let mut max = i64::MIN;
                let strings = &b.stringtable.s;
                for g in &b.primitivegroup {
                    if has_nodes(g) {
                        node_groups += 1;
                    }
                    for way in &g.ways {
                        min = min.min(way.id());
                        max = max.max(way.id());
                        // Compare string-table bytes without building tags or
                        // decoding node references for unrelated ways.
                        if way.keys.len() != way.vals.len() {
                            return Err("invalid PBF way tags".into());
                        }
                        for (&k, &v) in way.keys.iter().zip(&way.vals) {
                            let key = strings.get(k as usize).ok_or("invalid PBF key")?;
                            let value = strings.get(v as usize).ok_or("invalid PBF value")?;
                            if rules.iter().any(|r| {
                                r.kinds.contains('w')
                                    && r.key.as_bytes() == key
                                    && r.values.is_none_or(|vs| {
                                        vs.split(',').any(|s| s.as_bytes() == value)
                                    })
                            }) {
                                ways.insert(way.id());
                                add_refs(way, &mut nodes)?;
                                break;
                            }
                        }
                    }
                    if !need_relations {
                        continue;
                    }
                    for rel in groups::relations(g, &b) {
                        if rules.iter().any(|r| r.matches('r', &rel.tags)) {
                            relations.insert(rel.id.0);
                        }
                        members
                            .entry(rel.id.0)
                            .or_default()
                            .extend(rel.refs.into_iter().map(|m| m.member));
                    }
                }
                if min <= max {
                    blocks.push(WayBlock { offset, min, max });
                }
            }
            let mut pending: Vec<_> = relations.iter().copied().collect();
            let mut missing = std::collections::BTreeSet::new();
            while let Some(id) = pending.pop() {
                for member in members.remove(&id).unwrap_or_default() {
                    match member {
                        OsmId::Relation(r) => {
                            if relations.insert(r.0) {
                                pending.push(r.0)
                            }
                        }
                        OsmId::Way(w) => {
                            if ways.insert(w.0) {
                                missing.insert(w.0);
                            }
                        }
                        OsmId::Node(n) => nodes.push(n.0)?,
                    }
                }
            }
            drop(members);
            // Nested relations can reference ways without matching tags.
            // Ranges are inclusive and may overlap for unsorted extracts.
            let mut revisited = 0;
            for index in &blocks {
                if missing.range(index.min..=index.max).next().is_none() {
                    continue;
                }
                file.seek(SeekFrom::Start(index.offset))
                    .map_err(|e| e.to_string())?;
                let block = next_block(file)?.ok_or("missing indexed PBF block")?;
                revisited += 1;
                for group in &block.primitivegroup {
                    for way in &group.ways {
                        if missing.remove(&way.id()) {
                            add_refs(way, &mut nodes)?;
                        }
                    }
                }
            }
            // Missing relation members cannot contribute a way in this input.
            for id in missing {
                ways.remove(&id);
            }
            eprintln!("Rust: revisited {revisited} of {} way blocks", blocks.len());
            file.rewind().map_err(|e| e.to_string())?;
        }
        let nodes = if node_groups == 0 {
            NodeIds::Heap(Vec::new())
        } else {
            nodes.sorted()?
        };
        rules.retain(|r| r.kinds.contains('n'));
        eprintln!(
            "Rust: native PBF selection: {} relations, {} ways, {} referenced nodes",
            relations.len(),
            ways.len(),
            nodes.len()
        );
        Ok(Some(Self {
            rules,
            relations,
            ways,
            nodes,
            node_groups,
            cursor: 0,
            last: i64::MIN,
        }))
    }

    fn referenced(&mut self, id: i64) -> bool {
        if id < self.last {
            self.cursor = self.nodes.partition_point(|&x| x < id);
        }
        while self.nodes.get(self.cursor).is_some_and(|&x| x < id) {
            self.cursor += 1;
        }
        self.last = id;
        self.nodes.get(self.cursor) == Some(&id)
    }

    fn node_tag(&self, strings: &[Vec<u8>], key: usize, value: usize) -> Result<bool, String> {
        let k = strings.get(key).ok_or("invalid PBF node key")?;
        let v = strings.get(value).ok_or("invalid PBF node value")?;
        Ok(self.rules.iter().any(|r| {
            r.key.as_bytes() == k
                && r.values
                    .is_none_or(|vs| vs.split(',').any(|s| s.as_bytes() == v))
        }))
    }

    // Keep only selected records before creating owned tags and coordinates.
    pub(super) fn prune(
        &mut self,
        group: &mut PrimitiveGroup,
        strings: &[Vec<u8>],
    ) -> Result<(), String> {
        // Count actual node groups during the scan. A way can precede
        // another node group in an unsorted input.
        let counted = self.node_groups != 0 && has_nodes(group);
        self.prune_objects(group, strings)?;
        if counted {
            self.node_groups -= 1;
            if self.node_groups == 0 {
                self.nodes = NodeIds::Heap(Vec::new());
                self.cursor = 0;
            }
        }
        Ok(())
    }

    fn prune_objects(
        &mut self,
        group: &mut PrimitiveGroup,
        strings: &[Vec<u8>],
    ) -> Result<(), String> {
        group.ways.retain(|w| self.ways.contains(&w.id()));
        group.relations.retain(|r| self.relations.contains(&r.id()));
        let mut kept = 0;
        for i in 0..group.nodes.len() {
            let n = &group.nodes[i];
            if n.keys.len() != n.vals.len() {
                return Err("invalid PBF node tags".into());
            }
            let mut keep = self.referenced(n.id());
            for (&k, &v) in n.keys.iter().zip(&n.vals) {
                keep |= self.node_tag(strings, k as usize, v as usize)?;
            }
            if keep {
                group.nodes.swap(kept, i);
                kept += 1;
            }
        }
        group.nodes.truncate(kept);

        let Some(d) = group.dense.as_mut() else {
            return Ok(());
        };
        if d.id.len() != d.lat.len() || d.id.len() != d.lon.len() {
            return Err("mismatched dense PBF coordinates".into());
        }
        // Deltas are relative to the preceding input node. Accumulate skipped
        // deltas into the next retained record, including across negative steps.
        let (mut id, mut previous, mut lat, mut lon) = (0i64, 0i64, 0i64, 0i64);
        let (mut read, mut written, mut out) = (0, 0, 0);
        for i in 0..d.id.len() {
            id = id.checked_add(d.id[i]).ok_or("dense PBF ID overflow")?;
            lat = lat
                .checked_add(d.lat[i])
                .ok_or("dense PBF latitude overflow")?;
            lon = lon
                .checked_add(d.lon[i])
                .ok_or("dense PBF longitude overflow")?;
            let mut keep = self.referenced(id);
            let start = read;
            if !d.keys_vals.is_empty() {
                loop {
                    let k = *d.keys_vals.get(read).ok_or("unterminated dense PBF tags")?;
                    read += 1;
                    if k == 0 {
                        break;
                    }
                    let v = *d.keys_vals.get(read).ok_or("unpaired dense PBF tag")?;
                    read += 1;
                    keep |= self.node_tag(strings, k as usize, v as usize)?;
                }
            }
            if keep {
                d.id[out] = id
                    .checked_sub(previous)
                    .ok_or("dense PBF ID delta overflow")?;
                previous = id;
                d.lat[out] = std::mem::take(&mut lat);
                d.lon[out] = std::mem::take(&mut lon);
                d.keys_vals.copy_within(start..read, written);
                written += read - start;
                out += 1;
            }
        }
        if read != d.keys_vals.len() {
            return Err("excess dense PBF tags".into());
        }
        d.id.truncate(out);
        d.lat.truncate(out);
        d.lon.truncate(out);
        d.keys_vals.truncate(written);
        // Version metadata is not consumed by the snapshot importer.
        d.denseinfo.clear();
        Ok(())
    }
}

pub(super) fn supported(filters: &[String]) -> bool {
    !filters.is_empty() && filters.iter().all(|s| Rule::parse(s).is_some())
}

#[cfg(test)]
mod tests {
    use super::*;
    fn selection() -> Selection<'static> {
        Selection {
            rules: vec![Rule::parse("n/natural=spring").unwrap()],
            relations: HashSet::new(),
            ways: HashSet::new(),
            nodes: NodeIds::Heap(vec![2, 8]),
            node_groups: 1,
            cursor: 0,
            last: i64::MIN,
        }
    }

    #[test]
    fn spilled_references_sort_and_deduplicate_across_chunks() {
        let mut refs = References::default();
        for id in (0..References::CHUNK * 2).rev() {
            refs.push((id % 17) as i64).unwrap();
        }
        refs.push(i64::MIN).unwrap();
        refs.push(i64::MAX).unwrap();
        let ids = refs.sorted().unwrap();
        assert!(matches!(ids, NodeIds::Mapped(..)));
        assert!(ids
            .iter()
            .copied()
            .eq([i64::MIN].into_iter().chain(0..17).chain([i64::MAX])));
    }

    #[test]
    fn release_references_only_after_last_node_group() {
        let mut selected = selection();
        selected.node_groups = 2;
        let mut first = PrimitiveGroup::new();
        let dense = first.dense.mut_or_insert_default();
        dense.id = vec![8];
        dense.lat = vec![1];
        dense.lon = vec![2];
        selected.prune(&mut first, &[]).unwrap();
        assert_eq!(first.dense.id, [8]);

        let mut middle = PrimitiveGroup::new();
        middle.ways.push(Way::new());
        selected.prune(&mut middle, &[]).unwrap();
        assert_eq!(&*selected.nodes, &[2, 8]);

        let mut last = PrimitiveGroup::new();
        let mut node = osmpbfreader::osmformat::Node::new();
        node.set_id(2);
        last.nodes.push(node);
        selected.prune(&mut last, &[]).unwrap();
        assert_eq!(last.nodes.len(), 1);
        assert!(matches!(selected.nodes, NodeIds::Heap(ref ids) if ids.capacity() == 0));
        selected.prune(&mut middle, &[]).unwrap();
    }

    #[test]
    fn dense_pruning_preserves_coordinates_and_tag_only_nodes() {
        let mut group = PrimitiveGroup::new();
        let d = group.dense.mut_or_insert_default();
        // Absolute IDs 1, 8, 9, 10, 2, 4. Only 10 matches the tag filter.
        d.id = vec![1, 7, 1, 1, -8, 2];
        d.lat = vec![20, -3, 5, -10, 4, 1];
        d.lon = vec![-10, 2, 11, 3, -6, 8];
        d.keys_vals = vec![1, 3, 0, 0, 0, 1, 2, 0, 1, 3, 0, 0];
        let strings = ["", "natural", "spring", "rock"].map(|v| v.as_bytes().to_vec());
        selection().prune(&mut group, &strings).unwrap();
        assert_eq!(group.dense.id, [8, 2, -8]);
        assert_eq!(group.dense.lat, [17, -5, 4]);
        assert_eq!(group.dense.lon, [-8, 14, -6]);
        assert_eq!(group.dense.keys_vals, [0, 1, 2, 0, 1, 3, 0]);
    }

    #[test]
    fn dense_nodes_without_tags_and_invalid_lengths() {
        let mut group = PrimitiveGroup::new();
        let d = group.dense.mut_or_insert_default();
        d.id = vec![1, 1, 1];
        d.lat = vec![1, 2, 3];
        d.lon = vec![3, 2, 1];
        selection().prune(&mut group, &[]).unwrap();
        assert_eq!(group.dense.id, [2]);
        assert_eq!(group.dense.lat, [3]);
        assert_eq!(group.dense.lon, [5]);
        group.dense.mut_or_insert_default().lon.clear();
        assert!(selection().prune(&mut group, &[]).is_err());
    }
}
