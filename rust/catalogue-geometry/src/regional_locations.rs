//! Build-local lookup of shared archive records. The input IDs are known
//! before selection, so each has a fixed slot. Only dirty evictions need
//! writing back: the entire directory expires after the last selection.
use super::Span;
use std::io::{BufWriter, Read, Seek, SeekFrom, Write};
use std::path::Path;

const PAGE: usize = 128;
const CACHE: usize = 256;
type Row = [u64; 3]; // signed ID bits, start, end (zero until archived)

#[derive(Default)]
struct Slot {
    index: Option<usize>,
    dirty: bool,
    rows: Vec<Row>,
}

pub(super) struct Locations {
    file: std::fs::File,
    first: Vec<i64>,
    slots: Vec<Slot>,
    count: usize,
    pub(super) used: usize,
}

impl Locations {
    pub(super) fn new(root: &Path, ids: impl Iterator<Item = i64>) -> Result<Self, String> {
        Self::build(root, ids).map_err(|e| format!("creating regional archive directory: {e}"))
    }

    fn build(root: &Path, ids: impl Iterator<Item = i64>) -> std::io::Result<Self> {
        let mut ids: Vec<_> = ids.collect();
        ids.sort_unstable();
        let mut file = BufWriter::with_capacity(256 * 1024, tempfile::tempfile_in(root)?);
        let mut first = Vec::with_capacity(ids.len().div_ceil(PAGE));
        for chunk in ids.chunks(PAGE) {
            first.push(chunk[0]);
            for &id in chunk {
                file.write_all(bytemuck::bytes_of(&[id as u64, 0, 0]))?;
            }
        }
        let slots = (0..CACHE.min(first.len()))
            .map(|_| Slot::default())
            .collect();
        Ok(Self {
            file: file.into_inner()?,
            first,
            slots,
            count: ids.len(),
            used: 0,
        })
    }

    pub(super) fn cache_bytes(&self) -> usize {
        self.slots
            .iter()
            .map(|slot| slot.rows.capacity() * std::mem::size_of::<Row>())
            .sum()
    }

    fn page(&mut self, index: usize) -> std::io::Result<&mut Slot> {
        let offset = |i: usize| SeekFrom::Start((i * PAGE * std::mem::size_of::<Row>()) as u64);
        let slot = &mut self.slots[index % CACHE];
        if slot.index != Some(index) {
            if let Some(old) = slot.index.take() {
                if slot.dirty {
                    self.file.seek(offset(old))?;
                    self.file.write_all(bytemuck::cast_slice(&slot.rows))?;
                }
            }
            slot.rows
                .resize(PAGE.min(self.count - index * PAGE), [0; 3]);
            self.file.seek(offset(index))?;
            self.file
                .read_exact(bytemuck::cast_slice_mut(&mut slot.rows))?;
            slot.index = Some(index);
            slot.dirty = false;
        }
        Ok(slot)
    }

    pub(super) fn reference(
        &mut self,
        id: i64,
        write: impl FnOnce() -> Result<Span, String>,
    ) -> Result<Span, String> {
        let missing = || format!("unknown regional archive ID {id}");
        let index = self
            .first
            .partition_point(|&key| key <= id)
            .checked_sub(1)
            .ok_or_else(missing)?;
        let slot = self
            .page(index)
            .map_err(|e| format!("accessing regional archive directory: {e}"))?;
        let i = slot
            .rows
            .binary_search_by_key(&id, |row| row[0] as i64)
            .map_err(|_| missing())?;
        let row = &mut slot.rows[i];
        if row[2] != 0 {
            return Ok([row[1] as usize, row[2] as usize]);
        }
        let span = write()?;
        row[1] = span[0] as u64;
        row[2] = span[1] as u64;
        slot.dirty = true;
        self.used += 1;
        Ok(span)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn dirty_pages_survive_eviction_including_short_last_page() {
        let root = tempfile::tempdir().unwrap();
        // The last page shares the first cache slot.
        let mut ids: Vec<_> = (0..(CACHE * PAGE - 1) as i64).collect();
        ids.extend([i64::MAX, i64::MIN]);
        let mut locations = Locations::new(root.path(), ids.iter().rev().copied()).unwrap();
        for (i, &id) in ids.iter().enumerate() {
            assert_eq!(
                locations.reference(id, || Ok([i, i + 1])).unwrap(),
                [i, i + 1]
            );
        }
        for (i, &id) in ids.iter().enumerate().rev() {
            assert_eq!(
                locations
                    .reference(id, || panic!("duplicate write"))
                    .unwrap(),
                [i, i + 1]
            );
        }
        assert_eq!(locations.used, ids.len());
        assert_eq!(
            locations.cache_bytes(),
            CACHE * PAGE * std::mem::size_of::<Row>()
        );
        assert!(locations.reference(-1, || panic!("unknown ID")).is_err());
    }

    #[test]
    fn failed_write_leaves_slot_unassigned() {
        let root = tempfile::tempdir().unwrap();
        let mut empty = Locations::new(root.path(), std::iter::empty()).unwrap();
        assert!(empty.reference(1, || panic!()).is_err());
        let mut locations = Locations::new(root.path(), [0].into_iter()).unwrap();
        assert!(locations.reference(0, || Err("failed".into())).is_err());
        assert_eq!(locations.used, 0);
        assert_eq!(locations.reference(0, || Ok([0, 5])).unwrap(), [0, 5]);
        assert_eq!(locations.reference(0, || panic!()).unwrap(), [0, 5]);
        assert_eq!(locations.used, 1);
    }
}
