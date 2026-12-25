//! Keep the node sequences of large regional imports in immutable, anonymous
//! file mappings. Small selections and ordinary JSON requests stay on the heap.
#[cfg(test)]
use crate::raw::RawWay;
use memmap2::Mmap;
use serde::{Deserialize, Serialize};
#[cfg(unix)]
use std::fs::File;
use std::{num::NonZeroU32, path::Path, sync::Arc};

pub(crate) struct Block {
    map: Mmap,
    #[cfg(unix)]
    file: Arc<File>,
    #[cfg(unix)]
    offset: u64,
}

#[derive(Clone)]
pub(crate) enum WayNodes {
    // Keep the enum to two words on 64-bit systems. Nonempty block spans
    // leave zero available as the discriminant for the owned pointer.
    // The inner slice has no spare capacity. The outer box keeps its
    // length out of every mapped entry in the regional hash table.
    Owned(Box<Box<[i64]>>),
    // Indices within one block, independent of the file's 64-bit offset.
    Block(Arc<Block>, u32, NonZeroU32),
}

impl WayNodes {
    // A read failure must never expose a partial chunk. The immutable
    // mapping is still available for the same range on every platform.
    fn read_chunk(&self, pos: usize, out: &mut [i64]) {
        #[cfg(unix)]
        if let Self::Block(block, start, _) = self {
            use std::os::unix::fs::FileExt;
            let offset = block.offset + (*start as usize + pos) as u64 * 8;
            if block
                .file
                .read_exact_at(bytemuck::cast_slice_mut(out), offset)
                .is_ok()
            {
                return;
            }
        }
        out.copy_from_slice(&self.as_slice()[pos..pos + out.len()]);
    }

    /// Reading in selection order must not fault all the mapped way blocks.
    /// Keep at most 4 KiB per active iterator, even for long sequences.
    pub(crate) fn read_ids(&self) -> impl ExactSizeIterator<Item = i64> + '_ {
        let len = self.len();
        let mut buf = Vec::new();
        let mut loaded = None;
        (0..len).map(move |pos| {
            if let Self::Owned(ids) = self {
                return ids[pos];
            }
            const CHUNK: usize = 512;
            let start = pos - pos % CHUNK;
            if loaded != Some(start) {
                buf.resize((len - start).min(CHUNK), 0);
                self.read_chunk(start, &mut buf);
                loaded = Some(start);
            }
            buf[pos % CHUNK]
        })
    }

    pub(crate) fn endpoints(&self) -> Option<(i64, i64)> {
        let last = self.len().checked_sub(1)?;
        if let Self::Owned(ids) = self {
            return Some((ids[0], ids[last]));
        }
        // Keep short ways to one positional read and skip the interior
        // of long ways without faulting their mapped pages.
        let mut buf = [0; 32];
        if last < buf.len() {
            self.read_chunk(0, &mut buf[..=last]);
            Some((buf[0], buf[last]))
        } else {
            self.read_chunk(0, &mut buf[..1]);
            self.read_chunk(last, &mut buf[1..2]);
            Some((buf[0], buf[1]))
        }
    }

    pub(crate) fn visit_buffered(&self, scratch: &mut [i64], mut visit: impl FnMut(i64)) {
        if scratch.is_empty() || matches!(self, Self::Owned(_)) {
            self.iter().copied().for_each(visit);
            return;
        }
        for pos in (0..self.len()).step_by(scratch.len()) {
            let n = (self.len() - pos).min(scratch.len());
            self.read_chunk(pos, &mut scratch[..n]);
            scratch[..n].iter().copied().for_each(&mut visit);
        }
    }

    pub(crate) fn into_vec(self) -> Vec<i64> {
        match self {
            Self::Owned(ids) => (*ids).into_vec(),
            Self::Block(..) => self.to_vec(),
        }
    }
    pub(crate) fn as_slice(&self) -> &[i64] {
        match self {
            Self::Owned(ids) => ids,
            Self::Block(map, start, end) => {
                &bytemuck::cast_slice(&map.map[..])[*start as usize..end.get() as usize]
            }
        }
    }
}
impl std::ops::Deref for WayNodes {
    type Target = [i64];
    fn deref(&self) -> &Self::Target {
        self.as_slice()
    }
}
impl<'a> IntoIterator for &'a WayNodes {
    type Item = &'a i64;
    type IntoIter = std::slice::Iter<'a, i64>;
    fn into_iter(self) -> Self::IntoIter {
        self.iter()
    }
}
impl From<Vec<i64>> for WayNodes {
    fn from(ids: Vec<i64>) -> Self {
        Self::Owned(Box::new(ids.into_boxed_slice()))
    }
}
impl FromIterator<i64> for WayNodes {
    fn from_iter<I: IntoIterator<Item = i64>>(ids: I) -> Self {
        Self::Owned(Box::new(ids.into_iter().collect()))
    }
}
impl Serialize for WayNodes {
    fn serialize<S: serde::Serializer>(&self, s: S) -> Result<S::Ok, S::Error> {
        s.collect_seq(self.read_ids())
    }
}
impl<'de> Deserialize<'de> for WayNodes {
    fn deserialize<D: serde::Deserializer<'de>>(d: D) -> Result<Self, D::Error> {
        Box::deserialize(d).map(Self::Owned)
    }
}

#[derive(Default)]
pub(crate) struct Blocks {
    #[cfg(unix)]
    backing: Option<(Arc<File>, u64)>,
    pending: Vec<i64>,
    count: usize,
}
fn block_span(start: usize, len: usize) -> Option<(u32, NonZeroU32)> {
    let end = u32::try_from(start.checked_add(len)?).ok()?;
    Some((start as u32, NonZeroU32::new(end)?))
}

impl Blocks {
    pub(crate) fn add(
        &mut self,
        dir: &Path,
        ways: &mut crate::way_map::WayMap,
        id: i64,
    ) -> std::io::Result<()> {
        self.pending.push(id);
        self.count += ways[&id].nodes.len();
        if self.count >= 128 * 1024 || self.pending.len() >= 16384 {
            self.flush(dir, ways)?;
        }
        Ok(())
    }
    pub(crate) fn flush(
        &mut self,
        dir: &Path,
        ways: &mut crate::way_map::WayMap,
    ) -> std::io::Result<()> {
        // A later extract can replace an earlier way. Only write the latest
        // owned sequence once, preserving inherited and already mapped lists.
        let mut ids = Vec::with_capacity(if self.count > u32::MAX as usize {
            0
        } else {
            self.count
        });
        let mut spans = Vec::with_capacity(self.pending.len());
        for id in self.pending.drain(..) {
            let nodes = &mut ways.get_mut(&id).unwrap().nodes;
            if let WayNodes::Owned(list) = nodes {
                if !list.is_empty() {
                    // A single oversized way can exceed the normal flush
                    // threshold. Leave it owned rather than truncating its span.
                    let Some((start, end)) = block_span(ids.len(), list.len()) else {
                        continue;
                    };
                    ids.extend_from_slice(list);
                    spans.push((id, start, end));
                    **list = Box::default();
                }
            }
        }
        self.count = 0;
        if ids.is_empty() {
            return Ok(());
        }
        #[cfg(unix)]
        let map = {
            use std::os::unix::fs::FileExt;
            // Keep one descriptor per import, not one per block. Align new
            // extents so extending the file never touches a mapped page.
            if self.backing.is_none() {
                self.backing = Some((Arc::new(tempfile::tempfile_in(dir)?), 0));
            }
            let (file, next) = self.backing.as_mut().unwrap();
            let offset = *next;
            let bytes = bytemuck::cast_slice(&ids);
            file.write_all_at(bytes, offset)?;
            *next = (offset + bytes.len() as u64).next_multiple_of(65536);
            // SAFETY: this anonymous file is append-only. Written ranges
            // remain immutable and each span indexes complete native i64s.
            let map = unsafe {
                memmap2::MmapOptions::new()
                    .offset(offset)
                    .len(bytes.len())
                    .map(&**file)?
            };
            Arc::new(Block {
                map,
                file: file.clone(),
                offset,
            })
        };
        #[cfg(not(unix))]
        let map = {
            use std::io::Write;
            let mut file = tempfile::tempfile_in(dir)?;
            file.write_all(bytemuck::cast_slice(&ids))?;
            // SAFETY: the anonymous file is never modified after mapping.
            Arc::new(Block {
                map: unsafe { Mmap::map(&file)? },
            })
        };
        for (id, start, end) in spans {
            ways.get_mut(&id).unwrap().nodes = WayNodes::Block(map.clone(), start, end);
        }
        Ok(())
    }
}

#[test]
fn block_spans_never_wrap() {
    let limit = u32::MAX as usize;
    assert_eq!(
        block_span(limit - 1, 1),
        Some((u32::MAX - 1, NonZeroU32::MAX))
    );
    assert_eq!(block_span(limit, 1), None);
    assert_eq!(block_span(usize::MAX, 1), None);
    #[cfg(target_pointer_width = "64")]
    assert_eq!(std::mem::size_of::<WayNodes>(), 16);
}

#[test]
fn blocks_keep_latest_sequences_and_release_with_last_reference() {
    let dir = tempfile::tempdir().unwrap();
    let mut ways = crate::way_map::WayMap::default();
    let mut blocks = Blocks::default();
    for (id, nodes) in [
        (1, vec![1, 2]),
        (2, vec![]),
        (1, vec![-7, i64::MAX]),
        (3, vec![3]),
    ] {
        ways.insert(
            id,
            RawWay {
                id,
                nodes: nodes.into(),
                tags: Default::default(),
                name_key: Default::default(),
            },
        );
        blocks.add(dir.path(), &mut ways, id).unwrap();
    }
    blocks.flush(dir.path(), &mut ways).unwrap();
    let WayNodes::Block(map, ..) = &ways[&1].nodes else {
        panic!("expected mapped way")
    };
    let weak = Arc::downgrade(map);
    let retained = ways[&3].nodes.clone();
    assert_eq!(ways[&1].nodes.as_slice(), [-7, i64::MAX]);
    assert!(ways[&2].nodes.is_empty());
    assert_eq!(ways[&2].nodes.endpoints(), None);
    assert_eq!(ways[&1].nodes.endpoints(), Some((-7, i64::MAX)));
    assert_eq!(retained.endpoints(), Some((3, 3)));
    blocks.add(dir.path(), &mut ways, 1).unwrap();
    blocks.flush(dir.path(), &mut ways).unwrap();
    let decoded: RawWay = serde_json::from_slice(&serde_json::to_vec(&ways[&1]).unwrap()).unwrap();
    assert_eq!(decoded.nodes.as_slice(), [-7, i64::MAX]);
    drop(ways);
    assert_eq!(retained.as_slice(), [3]);
    assert!(weak.upgrade().is_some());
    drop(retained);
    assert!(weak.upgrade().is_none());
}

#[test]
fn buffered_reads_preserve_spans_across_blocks_and_short_final_chunks() {
    let dir = tempfile::tempdir().unwrap();
    let mut ways = crate::way_map::WayMap::default();
    let mut blocks = Blocks::default();
    let lengths = [32, 33, 1539, 2052];
    for id in 1..=4 {
        let ids = (0..lengths[id as usize - 1])
            .map(|n| id * 10000 - n)
            .collect();
        ways.insert(
            id,
            RawWay {
                id,
                nodes: ids,
                tags: Default::default(),
                name_key: Default::default(),
            },
        );
        blocks.add(dir.path(), &mut ways, id).unwrap();
        if id % 2 == 0 {
            blocks.flush(dir.path(), &mut ways).unwrap();
        }
    }
    drop(blocks);
    let mut scratch = [0; 512];
    for id in [4, 1, 3, 2] {
        let mut actual = Vec::new();
        ways[&id]
            .nodes
            .visit_buffered(&mut scratch, |n| actual.push(n));
        let expected: Vec<_> = (0..lengths[id as usize - 1])
            .map(|n| id * 10000 - n)
            .collect();
        assert_eq!(actual, expected);
        let nodes = &ways[&id].nodes;
        assert!(nodes.read_ids().eq(expected.iter().copied()));
        assert_eq!(nodes.read_ids().nth(515), expected.get(515).copied());
        assert_eq!(
            nodes.endpoints(),
            Some((expected[0], *expected.last().unwrap()))
        );
        assert_eq!(
            serde_json::to_vec(nodes).unwrap(),
            serde_json::to_vec(&expected).unwrap()
        );
        assert_eq!(ways[&id].nodes.as_slice(), expected);
    }
}
