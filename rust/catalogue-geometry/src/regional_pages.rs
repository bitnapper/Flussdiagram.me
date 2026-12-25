//! Bounded, direct-mapped cache for the immutable node-to-way table.
//! Copy individual rows out so nested lookups never hold a cache borrow.
use std::cell::RefCell;
use std::fs::File;

// Keep at most 4 MiB of adjacency rows resident during large selections.
const SLOTS: usize = 512;
const PAGE_BYTES: usize = 8192;

struct Slot<T> {
    page: Option<usize>,
    rows: Vec<T>,
}

pub(in super::super) struct Pages<T> {
    file: File,
    fallback: memmap2::Mmap,
    slots: RefCell<Vec<Slot<T>>>,
}

impl<T: bytemuck::Pod> Pages<T> {
    const ROWS: usize = PAGE_BYTES / std::mem::size_of::<T>();

    pub(super) fn new(file: File, fallback: memmap2::Mmap) -> Self {
        let pages = fallback
            .len()
            .div_ceil(Self::ROWS * std::mem::size_of::<T>());
        let slots = (0..pages.min(SLOTS))
            .map(|_| Slot {
                page: None,
                rows: Vec::new(),
            })
            .collect();
        Self {
            file,
            fallback,
            slots: RefCell::new(slots),
        }
    }

    pub(super) fn len(&self) -> usize {
        self.fallback.len() / std::mem::size_of::<T>()
    }

    pub(super) fn bytes(&self) -> usize {
        self.fallback.len() + self.slots.borrow().len() * PAGE_BYTES
    }

    pub(super) fn get(&self, index: usize) -> T {
        let page = index / Self::ROWS;
        let mut slots = self.slots.borrow_mut();
        let count = slots.len();
        let slot = &mut slots[page % count];
        if slot.page != Some(page) {
            let start = page * Self::ROWS;
            let len = Self::ROWS.min(self.len() - start);
            slot.page = None;
            // The final page may be read first. Avoid geometric growth when
            // it is later replaced by a full page in the same slot.
            slot.rows.clear();
            slot.rows.reserve_exact(len);
            slot.rows.resize(len, T::zeroed());
            let bytes = bytemuck::cast_slice_mut(&mut slot.rows);
            let offset = (start * std::mem::size_of::<T>()) as u64;
            #[cfg(unix)]
            let read = std::os::unix::fs::FileExt::read_exact_at(&self.file, bytes, offset);
            #[cfg(not(unix))]
            let read = {
                use std::io::{Read, Seek, SeekFrom};
                let mut file = &self.file;
                file.seek(SeekFrom::Start(offset))
                    .and_then(|_| file.read_exact(bytes))
            };
            // Lookup is infallible. On an I/O error the original immutable
            // mapping remains valid. Never publish a partially read page.
            if read.is_err() {
                return bytemuck::cast_slice::<u8, T>(&self.fallback)[index];
            }
            slot.page = Some(page);
        }
        slot.rows[index % Self::ROWS]
    }

    pub(super) fn lower_bound(
        &self,
        mut start: usize,
        mut end: usize,
        before: impl Fn(T) -> bool,
    ) -> usize {
        while start < end {
            let mid = start + (end - start) / 2;
            if before(self.get(mid)) {
                start = mid + 1;
            } else {
                end = mid;
            }
        }
        start
    }
}

#[test]
fn short_last_page_and_full_page_share_a_slot_without_stale_reads() {
    use std::io::{Seek, SeekFrom, Write};
    let mut file = tempfile::tempfile().unwrap();
    let rows = Pages::<u64>::ROWS;
    let last = SLOTS * rows;
    file.write_all(bytemuck::bytes_of(&17u64)).unwrap();
    file.seek(SeekFrom::Start((last * 8) as u64)).unwrap();
    file.write_all(bytemuck::bytes_of(&29u64)).unwrap();
    // SAFETY: this private file is complete and no longer written.
    let map = unsafe { memmap2::Mmap::map(&file).unwrap() };
    let pages = Pages::<u64>::new(file, map);
    for _ in 0..3 {
        assert_eq!(pages.get(last), 29);
        assert_eq!(pages.get(0), 17);
        assert_eq!(pages.get(rows - 1), 0);
        assert_eq!(pages.lower_bound(last - 1, last + 1, |x| x < 29), last);
    }
    assert_eq!(pages.slots.borrow().len(), SLOTS);
    assert!(pages.slots.borrow()[0].rows.capacity() <= rows);
}
