//! Deterministic compatibility with CPython 64-bit ID-set iteration.
//! Specification: CPython Objects/{setobject,tupleobject,longobject}.c.
//! Integer IDs and pairs support insertion, copying, difference and union.
//! No randomized strings, object callbacks or Python interpreter is involved.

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
    dummy: Vec<bool>,
    used: usize,
    fill: usize,
}
impl<T: IdHash> Default for IdSet<T> {
    fn default() -> Self {
        Self::empty(8)
    }
}
impl<T: IdHash> IdSet<T> {
    fn empty(size: usize) -> Self {
        Self {
            slots: vec![None; size],
            dummy: vec![false; size],
            used: 0,
            fill: 0,
        }
    }
    fn slot(&self, key: T, hash: u64) -> (usize, bool) {
        let mask = self.slots.len() - 1;
        let mut index = hash as usize & mask;
        let mut perturb = hash;
        let mut free = None;
        loop {
            let end = if index + 9 <= mask { index + 9 } else { index };
            for position in index..=end {
                match self.slots[position] {
                    None if self.dummy[position] => free = Some(position),
                    None => return (free.unwrap_or(position), false),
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
    fn resize(&mut self, minimum: usize) {
        let size = (minimum + 1).next_power_of_two().max(8);
        let old = std::mem::replace(self, Self::empty(size));
        for (key, hash) in old.slots.into_iter().flatten() {
            let (position, _) = self.slot(key, hash);
            self.slots[position] = Some((key, hash));
            self.used += 1;
            self.fill += 1;
        }
    }
    pub(crate) fn insert(&mut self, key: T) {
        let hash = key.id_hash();
        let (position, exists) = self.slot(key, hash);
        if exists {
            return;
        }
        let dummy = self.dummy[position];
        self.slots[position] = Some((key, hash));
        self.dummy[position] = false;
        self.used += 1;
        if dummy {
            return;
        }
        self.fill += 1;
        if self.fill * 5 >= (self.slots.len() - 1) * 3 {
            self.resize(self.used * if self.used > 50000 { 2 } else { 4 });
        }
    }
    /// CPython set.copy uses set_merge, with a bulk resize and clean insertion.
    pub(crate) fn copied(&self) -> Self {
        let mut result = Self::default();
        result.merge(self);
        result
    }
    pub(crate) fn merge(&mut self, other: &Self) {
        if other.used == 0 {
            return;
        }
        if (self.fill + other.used) * 5 >= (self.slots.len() - 1) * 3 {
            self.resize((self.used + other.used) * 2);
        }
        if self.fill == 0 {
            if self.slots.len() == other.slots.len() && other.fill == other.used {
                self.slots = other.slots.clone();
                self.dummy = other.dummy.clone();
                self.used = other.used;
                self.fill = other.fill;
                return;
            }
            for (key, hash) in other.slots.iter().flatten() {
                let (position, _) = self.slot(*key, *hash);
                self.slots[position] = Some((*key, *hash));
                self.used += 1;
                self.fill += 1;
            }
        } else {
            for key in other.iter() {
                self.insert(key);
            }
        }
    }
    pub(crate) fn contains(&self, key: T) -> bool {
        self.slot(key, key.id_hash()).1
    }
    pub(crate) fn intersection(&self, other: &Self) -> Self {
        let (small, large) = if other.used <= self.used {
            (other, self)
        } else {
            (self, other)
        };
        Self::from_iter(small.iter().filter(|id| large.contains(*id)))
    }
    pub(crate) fn estimated_bytes(&self) -> usize {
        self.slots.capacity() * std::mem::size_of::<Option<(T, u64)>>() + self.dummy.capacity()
    }
    pub(crate) fn union(&self, other: &Self) -> Self {
        let mut result = self.copied();
        result.merge(other);
        result
    }
    pub(crate) fn difference(&self, other: &std::collections::HashSet<T>) -> Self
    where
        T: std::hash::Hash,
    {
        if (self.used >> 2) <= other.len() {
            return Self::from_iter(self.iter().filter(|key| !other.contains(key)));
        }
        let mut result = self.copied();
        for (index, slot) in result.slots.iter_mut().enumerate() {
            if slot.is_some_and(|(key, _)| other.contains(&key)) {
                *slot = None;
                result.dummy[index] = true;
                result.used -= 1;
            }
        }
        if result.fill - result.used > (result.slots.len() - 1) / 4 {
            result.resize(result.used * if result.used > 50000 { 2 } else { 4 });
        }
        result
    }
    pub(crate) fn difference_order(&self, other: &std::collections::HashSet<T>) -> Vec<T>
    where
        T: std::hash::Hash,
    {
        self.difference(other).iter().collect()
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
    #[test]
    fn cpython_difference_and_union_keep_collision_order() {
        type Case<'a> = (&'a [i64], &'a [i64], &'a [i64], &'a [i64]);
        let cases: &[Case<'_>] = &[
            (
                &[1, 9, 17, 25, 33, 41, 49, 57],
                &[9],
                &[100, 108],
                &[1, 33, 100, 41, 108, 17, 49, 25, 57],
            ),
            (
                &[1, 33, 65, 97, 129, 161, 193, 225, 257, 289, 321, 353],
                &[33, 129],
                &[97, 385],
                &[65, 1, 97, 161, 193, 225, 257, 289, 321, 353, 385],
            ),
            (
                &[-1, -2, 7, 15, 23, 31, 39, 47],
                &[7, 15, 23, 31],
                &[55, 63],
                &[55, -2, 39, 63, -1, 47],
            ),
        ];
        for (source, excluded, added, expected) in cases {
            let source = IdSet::from_iter(source.iter().copied());
            let excluded = excluded.iter().copied().collect();
            let added = IdSet::from_iter(added.iter().copied());
            assert_eq!(
                source
                    .difference(&excluded)
                    .union(&added)
                    .iter()
                    .collect::<Vec<_>>(),
                *expected
            );
        }
    }
}
