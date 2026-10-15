//! Deterministic compatibility with insertion-only CPython 64-bit ID sets.
//! Specification: CPython Objects/{setobject,tupleobject,longobject}.c.
//! Only integer IDs and pairs are supported; no deletion, randomized strings,
//! object callbacks or Python interpreter is involved.

pub(crate) trait IdHash: Copy + Eq {
    fn id_hash(self) -> u64;
}
impl IdHash for i64 {
    fn id_hash(self) -> u64 {
        let magnitude = (self.unsigned_abs() % ((1u64 << 61) - 1)) as i64;
        let signed = if self < 0 { -magnitude } else { magnitude };
        if signed == -1 {
            -2i64 as u64
        } else {
            signed as u64
        }
    }
}
impl IdHash for [i64; 2] {
    fn id_hash(self) -> u64 {
        const P1: u64 = 11400714785074694791;
        const P2: u64 = 14029467366897019727;
        const P5: u64 = 2870177450012600261;
        let mut hash = P5;
        for id in self {
            hash = hash.wrapping_add(id.id_hash().wrapping_mul(P2));
            hash = hash.rotate_left(31).wrapping_mul(P1);
        }
        hash = hash.wrapping_add(2 ^ (P5 ^ 3527539));
        if hash == u64::MAX {
            1546275796
        } else {
            hash
        }
    }
}

pub(crate) struct IdSet<T: IdHash> {
    slots: Vec<Option<(T, u64)>>,
    used: usize,
}
impl<T: IdHash> Default for IdSet<T> {
    fn default() -> Self {
        Self {
            slots: vec![None; 8],
            used: 0,
        }
    }
}
impl<T: IdHash> IdSet<T> {
    fn slot(&self, key: T, hash: u64) -> (usize, bool) {
        let mask = self.slots.len() - 1;
        let mut index = hash as usize & mask;
        let mut perturb = hash;
        loop {
            let end = if index + 9 <= mask { index + 9 } else { index };
            for position in index..=end {
                match self.slots[position] {
                    None => return (position, false),
                    Some((k, h)) if h == hash && k == key => return (position, true),
                    _ => (),
                }
            }
            perturb >>= 5;
            index = index
                .wrapping_mul(5)
                .wrapping_add(1)
                .wrapping_add(perturb as usize)
                & mask;
        }
    }
    pub(crate) fn insert(&mut self, key: T) {
        let hash = key.id_hash();
        let (position, exists) = self.slot(key, hash);
        if exists {
            return;
        }
        self.slots[position] = Some((key, hash));
        self.used += 1;
        if self.used * 5 >= (self.slots.len() - 1) * 3 {
            let minimum = self.used * if self.used > 50000 { 2 } else { 4 };
            let size = (minimum + 1).next_power_of_two().max(8);
            let old = std::mem::replace(&mut self.slots, vec![None; size]);
            for (key, hash) in old.into_iter().flatten() {
                let (position, _) = self.slot(key, hash);
                self.slots[position] = Some((key, hash));
            }
        }
    }
    pub(crate) fn iter(&self) -> impl Iterator<Item = T> + '_ {
        self.slots.iter().flatten().map(|(key, _)| *key)
    }
    pub(crate) fn from_iter(values: impl IntoIterator<Item = T>) -> Self {
        let mut set = Self::default();
        for value in values {
            set.insert(value);
        }
        set
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn signed_id_hash_contract() {
        assert_eq!((-1i64).id_hash(), (-2i64) as u64);
        assert_eq!((i64::MIN).id_hash(), (-4i64) as u64);
        assert_eq!((i64::MAX).id_hash(), 3);
        assert_eq!((1i64 << 61).id_hash(), 1);
    }
}
