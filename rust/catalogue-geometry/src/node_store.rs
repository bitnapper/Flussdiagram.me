//! Private, build-local coordinate table. OSM traversal order stays in DatasetOrder.
use crate::Node;
use memmap2::Mmap;
use std::collections::HashMap;
use std::io::{BufRead, BufReader, BufWriter, Read, Seek, Write};
use std::path::Path;

#[path = "node_deltas.rs"]
mod node_deltas;
use node_deltas::Deltas;

pub(crate) enum Nodes {
    Heap(HashMap<i64, Node>),
    Mapped(Mmap, Option<Source>),
    Packed(Packed),
    Deltas(Deltas),
}

// Keep the handle private so mapped source files cannot be mutated.
pub(crate) struct Source {
    file: std::fs::File,
    offset: u64,
    length: u64,
    membership: Option<Box<Membership>>,
}

// The sorted coordinate file is also the membership table. Keep one key
// per block and a fixed number of recently read blocks, not all node IDs.
const SLOTS: usize = 128;
struct Page {
    number: Option<usize>,
    rows: [[i64; 3]; BLOCK],
}

struct Membership {
    first: Vec<i64>,
    pages: std::sync::Mutex<Box<[Page]>>,
}

impl Membership {
    fn get(&self, source: &Source, map: &Mmap, id: i64) -> Option<Node> {
        let page = self
            .first
            .partition_point(|&first| first <= id)
            .checked_sub(1)?;
        let start = page * BLOCK;
        let count = BLOCK.min(map.len() / 24 - start);
        let mut pages = self.pages.lock().unwrap();
        let slot = &mut pages[page % SLOTS];
        if slot.number != Some(page) {
            slot.number = None;
            // Each native row is the ID followed by two 64-bit coordinates.
            // Positional reads leave the
            // file cursor used for coordinate handoff untouched.
            let bytes = bytemuck::cast_slice_mut(&mut slot.rows[..count]);
            let file = &source.file;
            let offset = source.offset + (start * 24) as u64;
            #[cfg(unix)]
            let read = std::os::unix::fs::FileExt::read_exact_at(file, bytes, offset);
            #[cfg(not(unix))]
            let read = {
                // Use a short-lived independent view on other platforms.
                // SAFETY: the source is immutable for the lifetime of the index.
                unsafe {
                    memmap2::MmapOptions::new()
                        .offset(offset)
                        .len(bytes.len())
                        .map(file)
                }
                .map(|view| bytes.copy_from_slice(&view))
            };
            if read.is_err() {
                // Never use a partially filled page for an infallible lookup.
                let rows = &records(map)[start..start + count];
                return rows
                    .binary_search_by_key(&id, |n| n.id)
                    .ok()
                    .map(|i| rows[i]);
            }
            slot.number = Some(page);
        }
        let i = slot.rows[..count]
            .binary_search_by_key(&id, |row| row[0])
            .ok()?;
        let [id, lon, lat] = slot.rows[i];
        Some(Node {
            id,
            lon: f64::from_bits(lon as u64),
            lat: f64::from_bits(lat as u64),
        })
    }

    fn bytes(&self) -> usize {
        self.first.capacity() * size_of::<i64>() + self.first.len().min(SLOTS) * size_of::<Page>()
    }
}

impl Source {
    pub(crate) fn copy_to(&self, out: &mut impl Write) -> std::io::Result<u64> {
        let mut reader = &self.file;
        reader.seek(std::io::SeekFrom::Start(self.offset))?;
        std::io::copy(&mut reader.take(self.length), out)
    }

    fn membership(&self, bytes: usize) -> std::io::Result<Membership> {
        let mut first = Vec::with_capacity((bytes / 24).div_ceil(BLOCK));
        // Each window starts at a block boundary.
        self.windows(bytes, |nodes| {
            first.extend(nodes.iter().step_by(BLOCK).map(|node| node.id));
            Some(())
        })?;
        let pages = (0..first.len().min(SLOTS))
            .map(|_| Page {
                number: None,
                rows: [[0; 3]; BLOCK],
            })
            .collect();
        Ok(Membership {
            first,
            pages: std::sync::Mutex::new(pages),
        })
    }

    fn pack<T>(
        &self,
        bytes: usize,
        project: impl Fn(&Node) -> Option<T>,
    ) -> std::io::Result<Option<Packed<T>>> {
        let mut packed = Packed::new(bytes / 24);
        let complete = self.windows(bytes, |rows| packed.append(rows, &project))?;
        Ok(complete.then_some(packed))
    }

    fn windows(
        &self,
        bytes: usize,
        mut append: impl FnMut(&[Node]) -> Option<()>,
    ) -> std::io::Result<bool> {
        // Independent, short-lived windows avoid faulting the whole lookup
        // mapping into RSS while the compact table is growing.
        const WINDOW: usize = 24 * BLOCK * 256;
        for offset in (0..bytes).step_by(WINDOW) {
            // SAFETY: from_source owns the only handle. The file is immutable.
            let window = unsafe {
                memmap2::MmapOptions::new()
                    .offset(self.offset + offset as u64)
                    .len(WINDOW.min(bytes - offset))
                    .map(&self.file)?
            };
            if append(records(&window)).is_none() {
                return Ok(false);
            }
        }
        Ok(true)
    }
}

impl Default for Nodes {
    fn default() -> Self {
        Self::Heap(HashMap::new())
    }
}
impl FromIterator<(i64, Node)> for Nodes {
    fn from_iter<T: IntoIterator<Item = (i64, Node)>>(iter: T) -> Self {
        Self::Heap(iter.into_iter().collect())
    }
}
const SCALE: f64 = 10_000_000.0;
const BLOCK: usize = 256;
pub(crate) struct Packed<T = [i32; 2], D = u32> {
    // (first ID, first row) for each block. Wide gaps start a new block.
    blocks: Vec<(i64, usize)>,
    rows: Vec<(D, T)>,
}
impl<T, D: Copy + Ord + Default + TryFrom<u64>> Packed<T, D> {
    fn bytes(&self) -> usize {
        self.rows.capacity() * size_of::<(D, T)>()
            + self.blocks.capacity() * size_of::<(i64, usize)>()
    }

    fn new(count: usize) -> Self {
        Self {
            blocks: Vec::new(),
            rows: Vec::with_capacity(count),
        }
    }
    fn append(&mut self, nodes: &[Node], project: impl Fn(&Node) -> Option<T>) -> Option<()> {
        let Self { blocks, rows } = self;
        let mut base = blocks.last().map_or(0, |b| b.0);
        for n in nodes {
            let i = rows.len();
            let delta = match D::try_from(n.id.abs_diff(base)) {
                Ok(delta) if i % BLOCK != 0 => delta,
                _ => {
                    base = n.id;
                    blocks.push((base, i));
                    D::default()
                }
            };
            rows.push((delta, project(n)?));
        }
        Some(())
    }
    fn lookup(&self, id: i64) -> Option<&T> {
        let i = self
            .blocks
            .partition_point(|&(base, _)| base <= id)
            .checked_sub(1)?;
        let (base, start) = self.blocks[i];
        let end = self.blocks.get(i + 1).map_or(self.rows.len(), |b| b.1);
        let delta = D::try_from(id.abs_diff(base)).ok()?;
        let rows = &self.rows[start..end];
        Some(&rows[rows.binary_search_by_key(&delta, |r| r.0).ok()?].1)
    }
}

impl Packed {
    fn encode(nodes: &[Node]) -> Option<Self> {
        let mut packed = Self::new(nodes.len());
        packed.append(nodes, Self::coordinates)?;
        Some(packed)
    }
    fn coordinates(n: &Node) -> Option<[i32; 2]> {
        fn exact(x: f64) -> Option<i32> {
            let v = (x * SCALE).round() as i32;
            ((f64::from(v) / SCALE).to_bits() == x.to_bits()).then_some(v)
        }
        Some([exact(n.lon)?, exact(n.lat)?])
    }
    fn get(&self, id: i64) -> Option<Node> {
        let &[x, y] = self.lookup(id)?;
        Some(Node {
            id,
            lon: f64::from(x) / SCALE,
            lat: f64::from(y) / SCALE,
        })
    }
    fn iter(&self) -> impl Iterator<Item = Node> + '_ {
        self.blocks
            .iter()
            .enumerate()
            .flat_map(|(i, &(base, start))| {
                let end = self.blocks.get(i + 1).map_or(self.rows.len(), |b| b.1);
                self.rows[start..end].iter().map(move |&(d, [x, y])| Node {
                    id: base + i64::from(d),
                    lon: f64::from(x) / SCALE,
                    lat: f64::from(y) / SCALE,
                })
            })
    }
}

pub(crate) fn records(map: &Mmap) -> &[Node] {
    const { assert!(std::mem::size_of::<Node>() == 24) };
    assert!(map.as_ptr().cast::<Node>().is_aligned());
    assert_eq!(map.len() % 24, 0);
    // SAFETY: map is aligned, read-only and created below from complete
    // repr(C) records of i64, f64, f64. All bit patterns are valid.
    unsafe { std::slice::from_raw_parts(map.as_ptr().cast(), map.len() / 24) }
}

struct SortedFile {
    writer: BufWriter<std::fs::File>,
    last: Option<i64>,
}

impl SortedFile {
    fn new(dir: &Path) -> std::io::Result<Self> {
        Ok(Self {
            writer: BufWriter::with_capacity(256 * 1024, tempfile::tempfile_in(dir)?),
            last: None,
        })
    }

    fn append(&mut self, node: &Node) -> std::io::Result<()> {
        self.writer.write_all(&node.id.to_ne_bytes())?;
        self.writer.write_all(&node.lon.to_ne_bytes())?;
        self.writer.write_all(&node.lat.to_ne_bytes())?;
        self.last = Some(node.id);
        Ok(())
    }

    fn finish(mut self) -> std::io::Result<Nodes> {
        if self.last.is_none() {
            return Ok(Nodes::default());
        }
        self.writer.flush()?;
        Nodes::from_source(self.writer.into_inner()?)
    }
}

// A single lookahead suffices to tell the caller whether an ID is new.
// Read the previous table sequentially rather than faulting the whole map in.
struct Previous {
    reader: BufReader<std::fs::File>,
    next: Option<Node>,
}

impl Previous {
    fn open(file: SortedFile) -> std::io::Result<Self> {
        let mut input = file.writer.into_inner()?;
        input.rewind()?;
        let mut previous = Self {
            reader: BufReader::with_capacity(256 * 1024, input),
            next: None,
        };
        previous.advance()?;
        Ok(previous)
    }

    fn advance(&mut self) -> std::io::Result<()> {
        self.next = if self.reader.fill_buf()?.is_empty() {
            None
        } else {
            let mut row = [0; 24];
            self.reader.read_exact(&mut row)?;
            Some(Node {
                id: i64::from_ne_bytes(row[..8].try_into().unwrap()),
                lon: f64::from_ne_bytes(row[8..16].try_into().unwrap()),
                lat: f64::from_ne_bytes(row[16..].try_into().unwrap()),
            })
        };
        Ok(())
    }
}

struct Merge {
    output: SortedFile,
    previous: Option<Previous>,
    // Delay the most recent input so adjacent duplicates only replace it.
    pending: Option<Node>,
}

impl Merge {
    fn push(&mut self, node: Node) -> std::io::Result<bool> {
        if let Some(last) = self.pending.replace(node) {
            if last.id == node.id {
                return Ok(false);
            }
            debug_assert!(last.id < node.id);
            self.output.append(&last)?;
        }
        if let Some(previous) = &mut self.previous {
            while let Some(old) = previous.next {
                if old.id > node.id {
                    break;
                }
                previous.advance()?;
                if old.id == node.id {
                    return Ok(false);
                }
                self.output.append(&old)?;
            }
        }
        Ok(true)
    }

    fn finish(mut self) -> std::io::Result<SortedFile> {
        if let Some(last) = self.pending {
            self.output.append(&last)?;
        }
        if let Some(previous) = &mut self.previous {
            while let Some(old) = previous.next {
                self.output.append(&old)?;
                previous.advance()?;
            }
        }
        Ok(self.output)
    }
}

pub(crate) struct Import<'a> {
    dir: Option<&'a Path>,
    merge: Option<Merge>,
    // Only genuinely unordered input needs random lookup in the sorted prefix.
    prefix: Option<Nodes>,
    heap: HashMap<i64, Node>,
}

impl<'a> Import<'a> {
    pub(crate) fn new(dir: Option<&'a Path>) -> std::io::Result<Self> {
        Ok(Self {
            dir,
            merge: dir.map(SortedFile::new).transpose()?.map(|output| Merge {
                output,
                previous: None,
                pending: None,
            }),
            prefix: None,
            heap: HashMap::new(),
        })
    }

    // Finalize one source and start a fresh sorted input run. The old file
    // is closed as soon as the next merge completes.
    pub(crate) fn next_source(&mut self) -> std::io::Result<()> {
        if let Some(dir) = self.dir {
            let previous = Previous::open(self.sorted(dir)?)?;
            self.merge = Some(Merge {
                output: SortedFile::new(dir)?,
                previous: Some(previous),
                pending: None,
            });
        }
        Ok(())
    }

    pub(crate) fn push(&mut self, node: Node) -> std::io::Result<bool> {
        if let Some(merge) = &mut self.merge {
            if merge.pending.is_none_or(|last| node.id >= last.id) {
                return merge.push(node);
            }
            // Keep the sorted prefix on disk even for disorder within one
            // source. Only buffer the remaining updates until the next merge.
            self.prefix = Some(self.merge.take().unwrap().finish()?.finish()?);
        }
        Ok(self.heap.insert(node.id, node).is_none()
            && !self
                .prefix
                .as_ref()
                .is_some_and(|p| p.contains_key(&node.id)))
    }

    fn sorted(&mut self, dir: &Path) -> std::io::Result<SortedFile> {
        if let Some(merge) = self.merge.take() {
            return merge.finish();
        }
        let prefix = self.prefix.take().unwrap();
        let mut rows = prefix.iter().peekable();
        let mut updates: Vec<_> = std::mem::take(&mut self.heap).into_values().collect();
        updates.sort_unstable_by_key(|n| n.id);
        let mut output = SortedFile::new(dir)?;
        for node in updates {
            while let Some((id, old)) = rows.next_if(|(id, _)| *id <= node.id) {
                if id != node.id {
                    output.append(&old)?;
                }
            }
            output.append(&node)?;
        }
        for (_, node) in rows {
            output.append(&node)?;
        }
        Ok(output)
    }

    pub(crate) fn finish(mut self) -> std::io::Result<Nodes> {
        match self.dir {
            Some(dir) => self.sorted(dir)?.finish(),
            None => Ok(Nodes::Heap(self.heap)),
        }
    }
}

impl Nodes {
    /// Caller supplies an anonymous, completed coordinate file with no other handles.
    pub(crate) fn from_source(file: std::fs::File) -> std::io::Result<Self> {
        // SAFETY: only Source retains the file and exposes read operations.
        let map = unsafe { Mmap::map(&file)? };
        Ok(Self::mapped_range(file, map, 0))
    }

    // The regional archive also contains records before the coordinates
    // and a directory after them. All reads must stay within this view.
    fn mapped_range(file: std::fs::File, map: Mmap, offset: u64) -> Self {
        let length = map.len() as u64;
        Self::Mapped(
            map,
            Some(Source {
                file,
                offset,
                length,
                membership: None,
            }),
        )
    }

    pub(crate) fn archived(
        file: &std::fs::File,
        offset: u64,
        length: usize,
    ) -> Result<Self, String> {
        if length == 0 {
            return Ok(Self::default());
        }
        // SAFETY: the isolated writer has exited and the private archive
        // is immutable. Page reads use positional I/O on the same file.
        let map = unsafe {
            memmap2::MmapOptions::new()
                .offset(offset)
                .len(length)
                .map(file)
        }
        .map_err(|e| e.to_string())?;
        let mut nodes =
            Self::mapped_range(file.try_clone().map_err(|e| e.to_string())?, map, offset);
        nodes.index_membership()?;
        Ok(nodes)
    }

    pub(crate) fn write_coordinates(&self, output: &mut impl Write) -> std::io::Result<()> {
        match self {
            Self::Mapped(_, Some(source)) => {
                source.copy_to(output)?;
            }
            Self::Mapped(map, None) => output.write_all(map)?,
            Self::Packed(_) | Self::Deltas(_) => {
                for (_, n) in self.iter() {
                    output.write_all(&n.id.to_ne_bytes())?;
                    output.write_all(&n.lon.to_ne_bytes())?;
                    output.write_all(&n.lat.to_ne_bytes())?;
                }
            }
            Self::Heap(h) if h.is_empty() => (),
            _ => return Err(std::io::Error::other("expected mapped coordinates")),
        }
        Ok(())
    }

    // Index sorted IDs in small windows. The bounded cache serves both
    // membership checks and exact coordinate lookups.
    pub(crate) fn index_membership(&mut self) -> Result<(), String> {
        if let Self::Mapped(map, Some(source)) = self {
            let index = source
                .membership(map.len())
                .map_err(|e| format!("indexing node IDs: {e}"))?;
            eprintln!(
                "Rust: regional node membership: {} records, {} bytes",
                map.len() / 24,
                index.bytes()
            );
            source.membership = Some(Box::new(index));
        }
        Ok(())
    }

    pub(crate) fn release_membership(&mut self) {
        if let Self::Mapped(_, Some(source)) = self {
            source.membership = None;
        }
    }

    pub(crate) fn compact(&mut self) -> Result<(), String> {
        if let Self::Mapped(map, source) = self {
            if let Some(file) = source.as_ref().filter(|_| map.len() >= 24 * 16_384) {
                let mut deltas = Deltas::new(map.len() / 24);
                if file
                    .windows(map.len(), |rows| deltas.append(rows))
                    .map_err(|e| format!("packing regional coordinate deltas: {e}"))?
                {
                    eprintln!(
                        "Rust: regional coordinate deltas: {} records, {} bytes",
                        deltas.len(),
                        deltas.bytes()
                    );
                    *self = Self::Deltas(deltas);
                    return Ok(());
                }
            }
            let packed = match source {
                Some(file) => file
                    .pack(map.len(), Packed::coordinates)
                    .map_err(|e| format!("packing coordinates: {e}"))?,
                None => Packed::encode(records(map)),
            };
            if let Some(packed) = packed {
                *self = Self::Packed(packed);
            }
        }
        Ok(())
    }
    pub(crate) fn get(&self, id: &i64) -> Option<Node> {
        match self {
            Self::Heap(nodes) => nodes.get(id).copied(),
            Self::Mapped(map, source) => {
                if let Some(source) = source {
                    if let Some(index) = &source.membership {
                        return index.get(source, map, *id);
                    }
                }
                let rows = records(map);
                rows.binary_search_by_key(id, |n| n.id)
                    .ok()
                    .map(|i| rows[i])
            }
            Self::Packed(p) => p.get(*id),
            Self::Deltas(p) => p.get(*id),
        }
    }
    pub(crate) fn at(&self, id: &i64) -> Node {
        self.get(id).expect("missing dataset node")
    }
    pub(crate) fn contains_key(&self, id: &i64) -> bool {
        self.get(id).is_some()
    }
    pub(crate) fn iter(&self) -> Box<dyn Iterator<Item = (i64, Node)> + '_> {
        match self {
            Self::Heap(nodes) => Box::new(nodes.iter().map(|(&id, &n)| (id, n))),
            Self::Mapped(map, _) => Box::new(records(map).iter().map(|&n| (n.id, n))),
            Self::Packed(p) => Box::new(p.iter().map(|n| (n.id, n))),
            Self::Deltas(p) => Box::new(p.iter().map(|n| (n.id, n))),
        }
    }
    pub(crate) fn len(&self) -> usize {
        match self {
            Self::Heap(nodes) => nodes.len(),
            Self::Mapped(map, _) => records(map).len(),
            Self::Packed(p) => p.rows.len(),
            Self::Deltas(p) => p.len(),
        }
    }
    // Only indexed, file-backed coordinates use bounded positional reads.
    // Keep counting a plain mapping in full: lookups can touch every page.
    pub(crate) fn retained_bytes(&self) -> usize {
        if let Self::Mapped(_, Some(source)) = self {
            if let Some(index) = &source.membership {
                return index.bytes().saturating_add(size_of::<Membership>());
            }
        }
        self.estimated_bytes()
    }

    pub(crate) fn estimated_bytes(&self) -> usize {
        match self {
            Self::Heap(nodes) => nodes.capacity().saturating_mul(64),
            Self::Mapped(map, source) => {
                map.len()
                    + source
                        .as_ref()
                        .and_then(|s| s.membership.as_ref())
                        .map_or(0, |p| p.bytes())
            }
            Self::Deltas(p) => p.bytes(),
            Self::Packed(p) => p.bytes(),
        }
    }
    fn heap_mut(&mut self) -> &mut HashMap<i64, Node> {
        let Self::Heap(nodes) = self else {
            unreachable!("regional snapshot is immutable")
        };
        nodes
    }
    #[cfg(test)]
    pub(crate) fn get_mut(&mut self, id: &i64) -> Option<&mut Node> {
        self.heap_mut().get_mut(id)
    }
    pub(crate) fn insert(&mut self, id: i64, node: Node) -> Option<Node> {
        self.heap_mut().insert(id, node)
    }
    pub(crate) fn into_values(self) -> impl Iterator<Item = Node> {
        let Self::Heap(nodes) = self else {
            unreachable!("catalogue imports are heap-only")
        };
        nodes.into_values()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn membership_bounds_pages_for_dense_and_sparse_ids() {
        let dir = tempfile::tempdir().unwrap();
        for sparse in [false, true] {
            let ids: Vec<_> = (0..(BLOCK * SLOTS + 3) as i64)
                .map(|i| {
                    if sparse {
                        i * 65536
                    } else if i < 128 {
                        i
                    } else {
                        i + 65407
                    }
                })
                .collect();
            let mut input = Import::new(Some(dir.path())).unwrap();
            for &id in &ids {
                input
                    .push(Node {
                        id,
                        lon: 0.,
                        lat: 0.,
                    })
                    .unwrap();
            }
            let mut nodes = input.finish().unwrap();
            let before = nodes.estimated_bytes();
            nodes.index_membership().unwrap();
            let Nodes::Mapped(_, Some(source)) = &nodes else {
                panic!("expected mapped source")
            };
            let index = source.membership.as_deref().unwrap();
            assert_eq!(index.pages.lock().unwrap().len(), SLOTS);
            assert_eq!(index.first.len(), SLOTS + 1);
            assert_eq!(
                nodes.estimated_bytes() - before,
                (SLOTS + 1) * size_of::<i64>() + SLOTS * size_of::<Page>()
            );
            // First and short final block compete for the same slot.
            for i in [1, BLOCK * SLOTS + 2, 1, BLOCK * SLOTS + 1] {
                assert!(nodes.contains_key(&ids[i]));
            }
            for id in ids
                .iter()
                .copied()
                .chain([-1, 128, 65534, 65535, 65536, 65537, i64::MAX])
            {
                assert_eq!(nodes.contains_key(&id), ids.binary_search(&id).is_ok());
            }
            nodes.release_membership();
            assert_eq!(nodes.estimated_bytes(), before);
        }
    }

    #[test]
    fn paged_lookup_preserves_coordinate_bits_and_handoff() {
        let dir = tempfile::tempdir().unwrap();
        let mut input = Import::new(Some(dir.path())).unwrap();
        let ids = std::iter::once(i64::MIN)
            .chain((0..65538).map(|id| id * 2))
            .chain(std::iter::once(i64::MAX));
        let mut expected = Vec::new();
        for id in ids.clone() {
            let node = Node {
                id,
                lon: -0.0,
                lat: 1e-12,
            };
            input.push(node).unwrap();
            expected.extend(id.to_ne_bytes());
            expected.extend((-0.0f64).to_ne_bytes());
            expected.extend(1e-12f64.to_ne_bytes());
        }
        let mut nodes = input.finish().unwrap();
        let before = nodes.estimated_bytes();
        let mut snapshot = Vec::new();
        nodes.write_coordinates(&mut snapshot).unwrap();
        assert_eq!(snapshot, expected);
        nodes.index_membership().unwrap();
        assert!(nodes.estimated_bytes() > before);
        for id in ids {
            let node = nodes.get(&id).unwrap();
            assert_eq!(node.id, id);
            assert_eq!(node.lon.to_bits(), (-0.0f64).to_bits());
            assert_eq!(node.lat.to_bits(), 1e-12f64.to_bits());
        }
        for id in [i64::MIN + 1, -1, 1, 511, 131071, i64::MAX - 1] {
            assert!(!nodes.contains_key(&id));
        }
        nodes.release_membership();
        assert_eq!(nodes.estimated_bytes(), before);
        let mut handoff = Vec::new();
        nodes.write_coordinates(&mut handoff).unwrap();
        assert_eq!(handoff, expected);

        let mut file = tempfile::tempfile().unwrap();
        file.write_all(&[0xff; 40]).unwrap();
        file.write_all(&expected).unwrap();
        file.write_all(&[0xee; 48]).unwrap();
        let archived = Nodes::archived(&file, 40, expected.len()).unwrap();
        for id in [i64::MAX, 0, 131074, i64::MIN, 512, i64::MAX] {
            let node = archived.at(&id);
            assert_eq!(node.id, id);
            assert_eq!(node.lon.to_bits(), (-0.0f64).to_bits());
            assert_eq!(node.lat.to_bits(), 1e-12f64.to_bits());
        }
        handoff.clear();
        archived.write_coordinates(&mut handoff).unwrap();
        assert_eq!(handoff, expected);
    }

    #[test]
    fn large_batch_roundtrip_preserves_coordinates_and_falls_back_losslessly() {
        #[derive(serde::Serialize, serde::Deserialize)]
        struct Batch(#[serde(with = "super::batch_nodes")] Nodes);
        let mut nodes: Nodes = (0..16_384)
            .map(|id| {
                (
                    id,
                    Node {
                        id,
                        lon: id as f64 / SCALE,
                        lat: 1.0,
                    },
                )
            })
            .collect();
        for lon in [2.0, -0.0] {
            nodes.get_mut(&1).unwrap().lon = lon;
            let bytes = serde_json::to_vec(&Batch(nodes)).unwrap();
            let Batch(decoded) = serde_json::from_slice(&bytes).unwrap();
            assert_eq!(matches!(decoded, Nodes::Packed(_)), lon == 2.0);
            assert_eq!(decoded.at(&1).lon.to_bits(), lon.to_bits());
            assert_eq!(decoded.at(&16383).lon, 16383.0 / SCALE);
            let bytes = serde_json::to_vec(&Batch(decoded)).unwrap();
            nodes = serde_json::from_slice::<HashMap<i64, Node>>(&bytes)
                .map(Nodes::Heap)
                .unwrap();
        }
    }

    #[test]
    fn scattered_coordinates_keep_the_ordinary_packed_table() {
        let dir = tempfile::tempdir().unwrap();
        let mut input = Import::new(Some(dir.path())).unwrap();
        for id in 0..16_384 {
            input
                .push(Node {
                    id,
                    lon: (id % 2) as f64,
                    lat: -2.0,
                })
                .unwrap();
        }
        let mut nodes = input.finish().unwrap();
        let mut expected = Vec::new();
        nodes.write_coordinates(&mut expected).unwrap();
        nodes.compact().unwrap();
        assert!(matches!(nodes, Nodes::Packed(_)));
        let mut actual = Vec::new();
        nodes.write_coordinates(&mut actual).unwrap();
        assert_eq!(actual, expected);
    }

    #[test]
    fn packing_across_windows_preserves_order_and_falls_back_on_last_row() {
        let dir = tempfile::tempdir().unwrap();
        for last in [1.0, -0.0] {
            let mut input = Import::new(Some(dir.path())).unwrap();
            for id in 0..=65537 {
                input
                    .push(Node {
                        id,
                        lon: if id == 65537 { last } else { id as f64 / SCALE },
                        lat: -2.0,
                    })
                    .unwrap();
            }
            let mut nodes = input.finish().unwrap();
            nodes.compact().unwrap();
            assert_eq!(matches!(nodes, Nodes::Deltas(_)), last == 1.0);
            assert_eq!(nodes.at(&65537).lon.to_bits(), last.to_bits());
            assert_eq!(nodes.at(&65536).lon, 65536.0 / SCALE);
            assert_eq!(nodes.iter().count(), 65538);
        }
    }

    #[test]
    fn compact_coordinates_preserve_bits_and_wide_id_gaps() {
        let mut rows: Vec<_> = (0..520)
            .map(|id| Node {
                id,
                lon: 11.1234567,
                lat: -48.1234567,
            })
            .collect();
        rows[0].id = i64::MIN;
        rows[519].id = i64::MAX;
        let packed = Packed::encode(&rows).unwrap();
        assert_eq!(packed.iter().count(), rows.len());
        for (original, expanded) in rows.iter().zip(packed.iter()) {
            assert_eq!(expanded.id, original.id);
            let n = packed.get(original.id).unwrap();
            assert_eq!(n.lon.to_bits(), original.lon.to_bits());
            assert_eq!(n.lat.to_bits(), original.lat.to_bits());
        }
        assert!(packed.get(0).is_none());
        for x in [-0.0, 1e-12, f64::INFINITY] {
            rows[1].lon = x;
            assert!(Packed::encode(&rows).is_none());
        }
    }

    #[test]
    fn mapped_records_preserve_ids_and_float_bits() {
        let root = tempfile::tempdir().unwrap();
        let mut input = Import::new(Some(root.path())).unwrap();
        for id in [i64::MIN, -7, 42, i64::MAX] {
            assert!(input
                .push(Node {
                    id,
                    lon: -0.0,
                    lat: f64::from_bits(1)
                })
                .unwrap());
        }
        assert!(input.heap.is_empty());
        let nodes = input.finish().unwrap();
        assert_eq!(nodes.estimated_bytes(), 96);
        assert_eq!(nodes.len(), 4);
        assert!(!nodes.contains_key(&0));
        for id in [42, i64::MAX, i64::MIN, -7] {
            assert_eq!(nodes.at(&id).id, id);
            assert_eq!(nodes.at(&id).lon.to_bits(), (-0.0f64).to_bits());
            assert_eq!(nodes.at(&id).lat.to_bits(), 1);
        }
        drop(nodes);
        assert_eq!(root.path().read_dir().unwrap().count(), 0);
    }

    #[test]
    fn mapped_input_preserves_first_order_and_last_coordinates() {
        let root = tempfile::tempdir().unwrap();
        let mut input = Import::new(Some(root.path())).unwrap();
        let mut order = Vec::new();
        for (id, lon) in [(2, 1.), (4, 2.), (4, 3.), (1, 4.), (2, 5.)] {
            if input.push(Node { id, lon, lat: 0. }).unwrap() {
                order.push(id);
            }
        }
        let nodes = input.finish().unwrap();
        assert_eq!(order, [2, 4, 1]);
        assert_eq!(nodes.len(), 3);
        assert_eq!(nodes.at(&2).lon, 5.);
        assert_eq!(nodes.at(&4).lon, 3.);
        assert_eq!(nodes.at(&1).lon, 4.);
    }

    #[test]
    fn sorted_sources_stream_across_buffer_boundaries() {
        let root = tempfile::tempdir().unwrap();
        let mut input = Import::new(Some(root.path())).unwrap();
        input.next_source().unwrap(); // Empty first extract.
        for id in (0..60_000).step_by(2) {
            assert!(input
                .push(Node {
                    id,
                    lon: 1.,
                    lat: -0.
                })
                .unwrap());
        }
        input.next_source().unwrap();
        for id in 10_000..50_000 {
            assert_eq!(
                input
                    .push(Node {
                        id,
                        lon: 2.,
                        lat: 0.
                    })
                    .unwrap(),
                id % 2 == 1
            );
        }
        assert!(!input
            .push(Node {
                id: 49_999,
                lon: 3.,
                lat: -0.
            })
            .unwrap());
        input.next_source().unwrap();
        input.next_source().unwrap(); // Empty intermediate extract.
        for id in [i64::MIN, 2, 20_001, i64::MAX] {
            assert_eq!(
                input
                    .push(Node {
                        id,
                        lon: 4.,
                        lat: 1.
                    })
                    .unwrap(),
                id == i64::MIN || id == i64::MAX
            );
        }
        assert!(input.heap.is_empty() && input.prefix.is_none());
        let nodes = input.finish().unwrap();
        assert_eq!(nodes.len(), 50_002);
        assert!(nodes.iter().map(|(id, _)| id).is_sorted());
        for (id, lon) in [
            (i64::MIN, 4.),
            (0, 1.),
            (2, 4.),
            (10_000, 2.),
            (20_001, 4.),
            (49_999, 3.),
            (59_998, 1.),
            (i64::MAX, 4.),
        ] {
            assert_eq!(nodes.at(&id).lon, lon);
        }
        assert_eq!(nodes.at(&49_999).lat.to_bits(), (-0.0f64).to_bits());
        assert_eq!(nodes.at(&59_998).lat.to_bits(), (-0.0f64).to_bits());
        drop(nodes);
        assert_eq!(root.path().read_dir().unwrap().count(), 0);
    }

    #[test]
    fn mixed_sources_match_heap_order_and_last_writes() {
        let root = tempfile::tempdir().unwrap();
        let mut input = Import::new(Some(root.path())).unwrap();
        let mut reference = Import::new(None).unwrap();
        let mut version = 0;
        for source in [
            &[1, 3, 5, 9][..],
            &[2, 5, 5, 1, 7, 9, 7],
            &[0, 1, 8],
            &[3, 2, 1],
        ] {
            input.next_source().unwrap();
            reference.next_source().unwrap();
            for &id in source {
                version += 1;
                let node = Node {
                    id,
                    lon: version as f64,
                    lat: -0.,
                };
                assert_eq!(input.push(node).unwrap(), reference.push(node).unwrap());
            }
        }
        let nodes = input.finish().unwrap();
        let expected = reference.finish().unwrap();
        assert_eq!(nodes.len(), expected.len());
        for (id, node) in expected.iter() {
            assert_eq!(nodes.at(&id).lon, node.lon);
        }
    }

    #[test]
    fn empty_input_and_missing_directory() {
        let root = tempfile::tempdir().unwrap();
        assert_eq!(
            Import::new(Some(root.path()))
                .unwrap()
                .finish()
                .unwrap()
                .len(),
            0
        );
        assert!(Import::new(Some(&root.path().join("missing"))).is_err());
    }
}

// Only materialized river subsets cross the process boundary.
pub(crate) mod batch_nodes {
    use super::*;
    use serde::Serialize;
    pub(crate) fn serialize<S: serde::Serializer>(
        nodes: &Nodes,
        out: S,
    ) -> Result<S::Ok, S::Error> {
        match nodes {
            Nodes::Heap(table) => table.serialize(out),
            Nodes::Deltas(p) => out.collect_map(p.iter().map(|n| (n.id, n))),
            Nodes::Packed(p) => out.collect_map(p.iter().map(|n| (n.id, n))),
            Nodes::Mapped(..) => Err(serde::ser::Error::custom(
                "expected materialized batch nodes",
            )),
        }
    }
    pub(crate) fn deserialize<'de, D: serde::Deserializer<'de>>(
        input: D,
    ) -> Result<Nodes, D::Error> {
        // The private spool carries traversal order separately. Avoid building
        // a large hash table before packing the coordinates of a large river.
        struct Coordinates;
        impl<'de> serde::de::Visitor<'de> for Coordinates {
            type Value = Nodes;
            fn expecting(&self, f: &mut std::fmt::Formatter) -> std::fmt::Result {
                f.write_str("batch coordinates keyed by node ID")
            }
            fn visit_map<A: serde::de::MapAccess<'de>>(
                self,
                mut map: A,
            ) -> Result<Nodes, A::Error> {
                let mut nodes = Vec::new();
                while let Some((id, node)) = map.next_entry::<i64, Node>()? {
                    if id != node.id {
                        return Err(serde::de::Error::custom("batch node ID mismatch"));
                    }
                    nodes.push(node);
                }
                if nodes.len() >= 16_384 {
                    // Preserve last-value-wins for repeated keys.
                    nodes.reverse();
                    nodes.sort_by_key(|n| n.id);
                    nodes.dedup_by_key(|n| n.id);
                    if let Some(packed) = Packed::encode(&nodes) {
                        return Ok(Nodes::Packed(packed));
                    }
                }
                Ok(nodes.into_iter().map(|n| (n.id, n)).collect())
            }
        }
        input.deserialize_map(Coordinates)
    }
}
