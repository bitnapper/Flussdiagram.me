//! Disk-backed leaves in GEOS traversal order. Queries only prune subtrees,
//! so filtering this order preserves the insertion order of downstream ID sets.
use super::{combine, Bounds};
use crate::geos;
use std::cell::RefCell;
use std::io::{BufWriter, Read, Seek, SeekFrom, Write};
use std::path::Path;

const FANOUT: usize = 10;
const PAGE: usize = FANOUT * FANOUT;
const CACHE: usize = 16;
type Row = [u64; 5]; // ID and the original four f64 bit patterns.

pub(super) enum BoundsIndex {
    Memory(Box<geos::BoundsIndex>, usize),
    Disk(Pages),
}

impl BoundsIndex {
    pub(super) fn new(
        library: &str,
        version: &str,
        entries: Vec<(i64, Bounds)>,
        dir: Option<&Path>,
    ) -> Result<Self, String> {
        let tree = geos::BoundsIndex::new(library, version, &entries)?;
        let Some(root) = dir.filter(|_| entries.len() > PAGE * FANOUT) else {
            return Ok(Self::Memory(Box::new(tree), entries.len()));
        };
        let extent = entries
            .iter()
            .map(|e| Some(e.1))
            .fold(None, combine)
            .unwrap();
        let order = tree.query_positions(extent)?;
        if order.len() != entries.len() {
            return Err("incomplete regional spatial traversal".into());
        }
        drop(tree);
        let pages = Pages::write(root, &entries, &order)
            .map_err(|e| format!("writing regional spatial index: {e}"))?;
        eprintln!(
            "Rust: regional spatial index: {} entries in {} pages",
            entries.len(),
            pages.levels[0].len()
        );
        Ok(Self::Disk(pages))
    }

    // Retention is checked after construction. Only the memory backend
    // still owns the GEOS tree and its envelope geometries at that point.
    pub(super) fn retained_bytes(&self) -> usize {
        match self {
            Self::Memory(_, count) => count.saturating_mul(1024),
            Self::Disk(pages) => pages.retained_bytes(),
        }
    }

    pub(super) fn query(&self, bounds: Bounds) -> Result<Vec<i64>, String> {
        match self {
            Self::Memory(tree, _) => tree.query(bounds),
            Self::Disk(pages) => pages.query(bounds),
        }
    }
}

fn intersects(a: Bounds, b: Bounds) -> bool {
    a[0] <= b[2] && a[2] >= b[0] && a[1] <= b[3] && a[3] >= b[1]
}

struct Cache {
    file: std::fs::File,
    slots: Vec<Option<(usize, Vec<Row>)>>,
}

pub(super) struct Pages {
    levels: Vec<Vec<Bounds>>,
    count: usize,
    cache: RefCell<Cache>,
}

impl Pages {
    fn retained_bytes(&self) -> usize {
        let directory = self.levels.capacity() * size_of::<Vec<Bounds>>()
            + self
                .levels
                .iter()
                .map(|level| level.capacity() * size_of::<Bounds>())
                .sum::<usize>();
        // Reserve every cache slot at full size, even before the first query.
        let cache = self.cache.borrow();
        directory
            + cache.slots.capacity() * size_of::<Option<(usize, Vec<Row>)>>()
            + cache.slots.len() * PAGE * size_of::<Row>()
    }

    fn write(root: &Path, entries: &[(i64, Bounds)], order: &[usize]) -> std::io::Result<Self> {
        let mut writer = BufWriter::new(tempfile::tempfile_in(root)?);
        let mut leaves = Vec::with_capacity(order.len().div_ceil(PAGE));
        for chunk in order.chunks(PAGE) {
            let mut extent = None;
            for &i in chunk {
                let (id, b) = entries[i];
                extent = combine(extent, Some(b));
                let [x, y, u, v] = b.map(f64::to_bits);
                writer.write_all(bytemuck::bytes_of(&[id as u64, x, y, u, v]))?;
            }
            leaves.push(extent.unwrap());
        }
        let mut levels = vec![leaves];
        while levels.last().unwrap().len() > 1 {
            let parents = levels
                .last()
                .unwrap()
                .chunks(FANOUT)
                .map(|chunk| chunk.iter().copied().map(Some).fold(None, combine).unwrap())
                .collect();
            levels.push(parents);
        }
        Ok(Self {
            levels,
            count: order.len(),
            cache: RefCell::new(Cache {
                file: writer.into_inner()?,
                slots: vec![None; CACHE],
            }),
        })
    }

    fn query(&self, bounds: Bounds) -> Result<Vec<i64>, String> {
        if bounds.iter().any(|v| !v.is_finite()) {
            return Err("non-finite GEOS coordinate".into());
        }
        let mut ids = Vec::new();
        self.visit(self.levels.len() - 1, 0, bounds, &mut ids)
            .map_err(|e| format!("reading regional spatial index: {e}"))?;
        Ok(ids)
    }

    fn visit(
        &self,
        level: usize,
        first: usize,
        bounds: Bounds,
        ids: &mut Vec<i64>,
    ) -> std::io::Result<()> {
        let boxes = &self.levels[level];
        for i in first..(first + FANOUT).min(boxes.len()) {
            if !intersects(boxes[i], bounds) {
                continue;
            }
            if level > 0 {
                self.visit(level - 1, i * FANOUT, bounds, ids)?;
                continue;
            }
            let Cache { file, slots } = &mut *self.cache.borrow_mut();
            let slot = &mut slots[i % CACHE];
            if slot.as_ref().is_none_or(|(page, _)| *page != i) {
                let mut rows = slot
                    .take()
                    .map(|(_, rows)| rows)
                    .unwrap_or_else(|| Vec::with_capacity(PAGE));
                rows.resize((self.count - i * PAGE).min(PAGE), [0; 5]);
                file.seek(SeekFrom::Start(
                    (i * PAGE * std::mem::size_of::<Row>()) as u64,
                ))?;
                file.read_exact(bytemuck::cast_slice_mut(&mut rows))?;
                *slot = Some((i, rows));
            }
            for &[id, x, y, u, v] in &slot.as_ref().unwrap().1 {
                if intersects([x, y, u, v].map(f64::from_bits), bounds) {
                    ids.push(id as i64);
                }
            }
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn disk_budget_includes_directory_and_full_cache_but_not_discarded_tree() {
        let root = tempfile::tempdir().unwrap();
        let entries = vec![(1, [0., 0., 1., 1.]); 10_001];
        let order: Vec<_> = (0..entries.len()).collect();
        let index = BoundsIndex::Disk(Pages::write(root.path(), &entries, &order).unwrap());
        let bytes = index.retained_bytes();
        let levels = 101 + 11 + 2 + 1;
        assert!(bytes >= levels * size_of::<Bounds>() + CACHE * PAGE * size_of::<Row>());
        assert!(bytes < entries.len() * size_of::<Row>());
        assert_eq!(index.query([0., 0., 1., 1.]).unwrap().len(), entries.len());
        assert_eq!(index.retained_bytes(), bytes);
    }

    #[test]
    fn spanning_object_is_returned_once_even_when_its_center_is_outside() {
        let root = tempfile::tempdir().unwrap();
        let mut entries = vec![(0, [0., 0., 1., 1.]); PAGE * 2 + 1];
        entries[PAGE] = (i64::MIN, [-170., 0., 170., 0.]);
        let order: Vec<_> = (0..entries.len()).collect();
        let index = Pages::write(root.path(), &entries, &order).unwrap();
        for x in [-170., -100., 100., 170.] {
            assert_eq!(index.query([x, 0., x, 0.]).unwrap(), [i64::MIN]);
        }
        assert_eq!(
            index
                .query([-180., 0., 180., 0.])
                .unwrap()
                .iter()
                .filter(|&&id| id == i64::MIN)
                .count(),
            1
        );
    }

    #[test]
    fn paged_queries_preserve_order_across_edges_and_eviction() {
        let root = tempfile::tempdir().unwrap();
        let entries: Vec<_> = (0..10_231)
            .map(|i| {
                let x = i as f64;
                (i - 17, [x, -1., x + 1., 1.])
            })
            .collect();
        let order: Vec<_> = (0..entries.len()).rev().collect();
        let index = Pages::write(root.path(), &entries, &order).unwrap();
        for b in [
            [100., 1., 100., 1.],
            [0., -1., 11000., 1.],
            [0., 0., 0., 0.],
            [10230., 0., 10231., 0.],
            [100., 1., 100., 1.],
            [0., 2., 11000., 3.],
        ] {
            let expected: Vec<_> = order
                .iter()
                .map(|&i| entries[i])
                .filter(|(_, r)| intersects(*r, b))
                .map(|(id, _)| id)
                .collect();
            assert_eq!(index.query(b).unwrap(), expected);
        }
        assert_eq!(index.query([100., 1., 100., 1.]).unwrap(), [83, 82]);
        assert!(index.query([f64::NAN; 4]).is_err());
    }
}
