//! Sorted (node, way) pairs in a private file. Only junctions need a temporary set.
use super::*;
#[path = "regional_pages.rs"]
mod pages;
use pages::Pages;
use std::io::{BufWriter, Write};

pub(super) trait Lookup {
    fn neighbors(&self, id: i64) -> impl Iterator<Item = i64> + '_;
    fn node_ids(&self) -> impl Iterator<Item = i64> + '_;
}

impl Lookup for Adjacency {
    fn neighbors(&self, id: i64) -> impl Iterator<Item = i64> + '_ {
        adjacent(self, id)
    }
    fn node_ids(&self) -> impl Iterator<Item = i64> + '_ {
        self.keys().copied()
    }
}

pub(super) enum Table {
    Heap(Adjacency),
    File(Pages<[i64; 2]>, usize),
    Blocks {
        map: Pages<[u8; 5]>,
        directory: Box<[(u64, usize)]>,
        base: i64,
        bits: u32,
        ways: Box<[i64]>,
    },
    Packed {
        map: Pages<u64>,
        base: i64,
        bits: u32,
        ways: Box<[i64]>,
    },
}

// Keep the low 40 bits of each sorted word. All rows for one node must
// stay in a single block, including junctions reordered by Python set order.
const LOW_BITS: u32 = 40;
const LOW_MASK: u64 = (1 << LOW_BITS) - 1;

fn low_word(row: &[u8; 5]) -> u64 {
    let mut bytes = [0; 8];
    bytes[..5].copy_from_slice(row);
    u64::from_le_bytes(bytes)
}

fn block_directory(words: &[u64], bits: u32) -> Option<Box<[(u64, usize)]>> {
    if bits > LOW_BITS || words.is_empty() {
        return None;
    }
    let blocks = words.chunk_by(|a, b| a >> LOW_BITS == b >> LOW_BITS);
    // Sparse IDs can cost more in directory entries than the rows save.
    let limit = words.len() * 3 / std::mem::size_of::<(u64, usize)>();
    let count = blocks.clone().take(limit + 1).count();
    if count > limit {
        return None;
    }
    let mut start = 0;
    let mut directory = Vec::with_capacity(count);
    for block in blocks {
        directory.push((block[0] >> LOW_BITS, start));
        start += block.len();
    }
    Some(directory.into_boxed_slice())
}

fn block_end(len: usize, directory: &[(u64, usize)], i: usize) -> usize {
    directory.get(i + 1).map_or(len, |row| row.1)
}

// The sort key uses the original way position. Junctions must hash by
// actual OSM ID to preserve Python set traversal, even for unsorted inputs.
#[derive(Clone, Copy, Default)]
#[repr(C)]
struct WayPosition {
    id: i64,
    position: u64,
}
// SAFETY: two consecutive 64-bit integers, no padding, all bit patterns valid.
unsafe impl bytemuck::Zeroable for WayPosition {}
unsafe impl bytemuck::Pod for WayPosition {}
impl PartialEq for WayPosition {
    fn eq(&self, other: &Self) -> bool {
        self.id == other.id
    }
}
impl Eq for WayPosition {}
impl crate::id_order::IdHash for WayPosition {
    fn id_hash(self) -> u64 {
        self.id.id_hash()
    }
}

impl Table {
    pub(super) fn build(
        root: &std::path::Path,
        data: &pbf::Imported,
        ways: &[i64],
    ) -> std::io::Result<Self> {
        let mut nodes = ways.iter().flat_map(|id| data.ways[id].nodes.read_ids());
        let Some(first) = nodes.next() else {
            return Ok(Self::Heap(Adjacency::new()));
        };
        let (base, last) = nodes.fold((first, first), |(lo, hi), id| (lo.min(id), hi.max(id)));
        let bits = usize::BITS - (ways.len() - 1).leading_zeros();
        if bits < 64 && last.abs_diff(base) <= u64::MAX >> bits {
            return Self::packed(root, data, ways, base, bits);
        }
        // Wide node IDs cannot share a word with the way position.
        let mut writer = BufWriter::with_capacity(256 * 1024, tempfile::tempfile_in(root)?);
        let mut count = 0;
        for (position, id) in ways.iter().enumerate() {
            for node in data.ways[id].nodes.read_ids() {
                writer.write_all(bytemuck::bytes_of(&[node, position as i64]))?;
                count += 1;
            }
        }
        if count == 0 {
            return Ok(Self::Heap(Adjacency::new()));
        }
        let file = writer.into_inner()?;
        // SAFETY: this anonymous file has no other users. No writes or resizing
        // through the file handle occur after mapping.
        let mut map = unsafe { memmap2::MmapMut::map_mut(&file)? };
        let pairs: &mut [[i64; 2]] = bytemuck::cast_slice_mut(&mut map);
        pairs.sort_unstable();
        let mut read = 0;
        let mut used = 0;
        while read < pairs.len() {
            let [node, pos] = pairs[read];
            let mut end = read + 1;
            while end < pairs.len() && pairs[end][0] == node {
                end += 1;
            }
            if pairs[end - 1][1] == pos {
                pairs[used] = [node, ways[pos as usize]];
                used += 1;
            } else {
                // Insertion order, not numeric way ID order, determines set traversal.
                let ids = Ids::from_iter(pairs[read..end].iter().map(|p| ways[p[1] as usize]));
                for id in ids.iter() {
                    pairs[used] = [node, id];
                    used += 1;
                }
            }
            read = end;
        }
        eprintln!(
            "Rust: mapped node-way index: {used} unique pairs, {} bytes",
            map.len()
        );
        Ok(Self::File(Pages::new(file, map.make_read_only()?), used))
    }
    fn packed(
        root: &std::path::Path,
        data: &pbf::Imported,
        ways: &[i64],
        base: i64,
        bits: u32,
    ) -> std::io::Result<Self> {
        let mut writer = BufWriter::with_capacity(256 * 1024, tempfile::tempfile_in(root)?);
        for (position, id) in ways.iter().enumerate() {
            for node in data.ways[id].nodes.read_ids() {
                let word = (node.abs_diff(base) << bits) | position as u64;
                writer.write_all(&word.to_ne_bytes())?;
            }
        }
        let file = writer.into_inner()?;
        // SAFETY: this anonymous file has no other users. Drop the writable
        // mapping before shortening the file to the deduplicated length.
        let mut map = unsafe { memmap2::MmapMut::map_mut(&file)? };
        let words: &mut [u64] = bytemuck::cast_slice_mut(&mut map);
        words.sort_unstable();
        let mask = (1u64 << bits) - 1;
        let mut read = 0;
        let mut used = 0;
        while read < words.len() {
            let first = words[read];
            let node = first & !mask;
            let mut end = read + 1;
            while end < words.len() && words[end] & !mask == node {
                end += 1;
            }
            if words[end - 1] == first {
                words[used] = first;
                used += 1;
            } else {
                let junction =
                    crate::id_order::IdSet::from_iter(words[read..end].iter().map(|word| {
                        let position = word & mask;
                        WayPosition {
                            id: ways[position as usize],
                            position,
                        }
                    }));
                for way in junction.iter() {
                    words[used] = node | way.position;
                    used += 1;
                }
            }
            read = end;
        }
        if let Some(directory) = block_directory(&words[..used], bits) {
            // Compress in place. Copy the current word before overwriting
            // any bytes. The write cursor never reaches the next word.
            for i in 0..used {
                let bytes =
                    u64::from_ne_bytes(map[i * 8..i * 8 + 8].try_into().unwrap()).to_le_bytes();
                map[i * 5..i * 5 + 5].copy_from_slice(&bytes[..5]);
            }
            drop(map);
            file.set_len((used * 5) as u64)?;
            // SAFETY: the anonymous file is complete and has no other users.
            let map = unsafe { memmap2::Mmap::map(&file)? };
            let count = directory.len();
            let table = Self::Blocks {
                map: Pages::new(file, map),
                directory,
                base,
                bits,
                ways: ways.into(),
            };
            eprintln!(
                "Rust: node-way index: {used} unique pairs in {count} blocks, {} bytes",
                table.bytes()
            );
            return Ok(table);
        }
        drop(map);
        file.set_len((used * 8) as u64)?;
        // SAFETY: the private file is now final and has no other users.
        let map = unsafe { memmap2::Mmap::map(&file)? };
        let table = Self::Packed {
            map: Pages::new(file, map),
            base,
            bits,
            ways: ways.into(),
        };
        eprintln!(
            "Rust: packed node-way index: {used} unique pairs, {} bytes",
            table.bytes()
        );
        Ok(table)
    }
    pub(super) fn bytes(&self) -> usize {
        match self {
            Self::Heap(m) => {
                m.capacity() * 64 + m.values().map(Neighbors::heap_bytes).sum::<usize>()
            }
            Self::File(map, _) => map.bytes(),
            Self::Blocks {
                map,
                directory,
                ways,
                ..
            } => map.bytes() + std::mem::size_of_val(&**directory) + ways.len() * 8,
            Self::Packed { map, ways, .. } => map.bytes() + ways.len() * 8,
        }
    }
}

impl Lookup for Table {
    fn neighbors(&self, id: i64) -> impl Iterator<Item = i64> + '_ {
        let heap = match self {
            Self::Heap(map) => map.get(&id).map(Neighbors::as_slice).unwrap_or_default(),
            _ => &[],
        };
        let wide = match self {
            Self::File(map, len) => {
                let start = map.lower_bound(0, *len, |p| p[0] < id);
                Some(
                    (start..*len)
                        .map(|i| map.get(i))
                        .take_while(move |p| p[0] == id)
                        .map(|p| p[1]),
                )
            }
            _ => None,
        };
        let compact = match self {
            Self::Blocks {
                map,
                directory,
                base,
                bits,
                ways,
            } if id >= *base && id.abs_diff(*base) <= u64::MAX >> bits => {
                let key = id.abs_diff(*base) << bits;
                directory
                    .binary_search_by_key(&(key >> LOW_BITS), |row| row.0)
                    .ok()
                    .map(|i| {
                        let end = block_end(map.len(), directory, i);
                        let low = key & LOW_MASK;
                        let offset =
                            map.lower_bound(directory[i].1, end, |row| low_word(&row) < low);
                        (offset..end)
                            .map(|j| map.get(j))
                            .take_while(move |row| low_word(row) >> bits == low >> bits)
                            .map(move |row| ways[(low_word(&row) & ((1u64 << bits) - 1)) as usize])
                    })
            }
            _ => None,
        };
        let packed = match self {
            Self::Packed {
                map,
                base,
                bits,
                ways,
            } if id >= *base => {
                let delta = id.abs_diff(*base);
                let offset = map.lower_bound(0, map.len(), |word| word >> bits < delta);
                Some(
                    (offset..map.len())
                        .map(|i| map.get(i))
                        .take_while(move |word| *word >> bits == delta)
                        .map(move |word| ways[(word & ((1u64 << bits) - 1)) as usize]),
                )
            }
            _ => None,
        };
        compact
            .into_iter()
            .flatten()
            .chain(packed.into_iter().flatten())
            .chain(heap.iter().copied())
            .chain(wide.into_iter().flatten())
    }
    fn node_ids(&self) -> impl Iterator<Item = i64> + '_ {
        let heap = match self {
            Self::Heap(map) => Some(map.keys()),
            _ => None,
        };
        let wide = match self {
            Self::File(map, len) => Some((0..*len).filter_map(|i| {
                let node = map.get(i)[0];
                (i == 0 || map.get(i - 1)[0] != node).then_some(node)
            })),
            _ => None,
        };
        let compact = match self {
            Self::Blocks {
                map,
                directory,
                base,
                bits,
                ..
            } => Some(
                directory
                    .iter()
                    .enumerate()
                    .flat_map(move |(i, &(prefix, _))| {
                        let start = directory[i].1;
                        (start..block_end(map.len(), directory, i)).filter_map(move |j| {
                            let delta = low_word(&map.get(j)) >> bits;
                            (j == start || low_word(&map.get(j - 1)) >> bits != delta).then(|| {
                                base.wrapping_add_unsigned(((prefix << LOW_BITS) >> bits) | delta)
                            })
                        })
                    }),
            ),
            _ => None,
        };
        let packed = match self {
            Self::Packed {
                map, base, bits, ..
            } => Some((0..map.len()).filter_map(move |i| {
                let delta = map.get(i) >> bits;
                (i == 0 || map.get(i - 1) >> bits != delta)
                    .then(|| base.wrapping_add_unsigned(delta))
            })),
            _ => None,
        };
        compact
            .into_iter()
            .flatten()
            .chain(packed.into_iter().flatten())
            .chain(heap.into_iter().flatten().copied())
            .chain(wide.into_iter().flatten())
    }
}
