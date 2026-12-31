//! Spread regional ways across independently growing tables. A resize
//! then copies only one part of the dataset. Keep the wire format a map.
use crate::raw::RawWay;
use serde::{Deserialize, Serialize};
use std::collections::HashMap;

const PARTS: usize = 9;
pub(crate) struct WayMap {
    tables: [HashMap<i64, RawWay>; PARTS],
    active: usize,
}

impl Default for WayMap {
    fn default() -> Self {
        Self {
            tables: Default::default(),
            active: PARTS,
        }
    }
}

// Hash tables grow in powers of two with 7/8 usable buckets. For large
// selections use as few of the nine tables as fit at that bucket size,
// leaving 2% for uneven ID distribution. Each table can still grow.
fn initial_parts(count: usize) -> usize {
    if count < 65536 {
        return PARTS;
    }
    let per_table = count.div_ceil(PARTS);
    let Some(buckets) = per_table.div_ceil(7).checked_next_power_of_two() else {
        return PARTS;
    };
    let usable = buckets * 7;
    count.div_ceil(usable - usable / 50).min(PARTS)
}

impl WayMap {
    fn part(&self, id: i64) -> usize {
        id.rem_euclid(self.active as i64) as usize
    }
    pub(crate) fn table_bytes(&self) -> usize {
        // One control byte per bucket, including empty buckets, plus
        // alignment and the trailing group of control bytes per table.
        self.tables
            .iter()
            .filter(|table| table.capacity() != 0)
            .fold(0usize, |total, table| {
                let buckets = table
                    .capacity()
                    .checked_next_power_of_two()
                    .unwrap_or(usize::MAX);
                total
                    .saturating_add(buckets.saturating_mul(size_of::<(i64, RawWay)>() + 1))
                    .saturating_add(64)
            })
    }
    pub(crate) fn len(&self) -> usize {
        self.tables.iter().map(HashMap::len).sum()
    }
    pub(crate) fn capacity(&self) -> usize {
        self.tables.iter().map(HashMap::capacity).sum()
    }
    pub(crate) fn get(&self, id: &i64) -> Option<&RawWay> {
        self.tables[self.part(*id)].get(id)
    }
    pub(crate) fn contains_key(&self, id: &i64) -> bool {
        self.get(id).is_some()
    }
    pub(crate) fn get_mut(&mut self, id: &i64) -> Option<&mut RawWay> {
        let part = self.part(*id);
        self.tables[part].get_mut(id)
    }
    pub(crate) fn insert(&mut self, id: i64, w: RawWay) -> Option<RawWay> {
        let part = self.part(id);
        self.tables[part].insert(id, w)
    }
    pub(crate) fn remove(&mut self, id: &i64) -> Option<RawWay> {
        let part = self.part(*id);
        self.tables[part].remove(id)
    }
    pub(crate) fn iter(&self) -> impl Iterator<Item = (&i64, &RawWay)> {
        self.tables.iter().flatten()
    }
    pub(crate) fn keys(&self) -> impl Iterator<Item = &i64> {
        self.tables.iter().flat_map(HashMap::keys)
    }
    pub(crate) fn values(&self) -> impl Iterator<Item = &RawWay> {
        self.tables.iter().flat_map(HashMap::values)
    }
    pub(crate) fn values_mut(&mut self) -> impl Iterator<Item = &mut RawWay> {
        self.tables.iter_mut().flat_map(HashMap::values_mut)
    }
    pub(crate) fn into_values(self) -> impl Iterator<Item = RawWay> {
        self.tables.into_iter().flat_map(HashMap::into_values)
    }
    pub(crate) fn reserve_missing(&mut self, ids: &std::collections::HashSet<i64>) {
        // Never repartition a populated map when another extract overlaps it.
        if self.capacity() == 0 {
            self.active = initial_parts(ids.len());
        }
        let mut counts = [0; PARTS];
        for id in ids {
            if !self.contains_key(id) {
                counts[self.part(*id)] += 1;
            }
        }
        for (table, n) in self.tables.iter_mut().zip(counts) {
            table.reserve(n);
        }
    }
}
impl std::ops::Index<&i64> for WayMap {
    type Output = RawWay;
    fn index(&self, id: &i64) -> &RawWay {
        &self.tables[self.part(*id)][id]
    }
}
impl FromIterator<(i64, RawWay)> for WayMap {
    fn from_iter<I: IntoIterator<Item = (i64, RawWay)>>(it: I) -> Self {
        let mut map = Self::default();
        for (id, w) in it {
            map.insert(id, w);
        }
        map
    }
}
impl Serialize for WayMap {
    fn serialize<S: serde::Serializer>(&self, s: S) -> Result<S::Ok, S::Error> {
        s.collect_map(self.iter())
    }
}
impl<'de> Deserialize<'de> for WayMap {
    fn deserialize<D: serde::Deserializer<'de>>(d: D) -> Result<Self, D::Error> {
        struct Ways;
        impl<'de> serde::de::Visitor<'de> for Ways {
            type Value = WayMap;
            fn expecting(&self, f: &mut std::fmt::Formatter) -> std::fmt::Result {
                f.write_str("a map of way IDs to ways")
            }
            fn visit_map<A: serde::de::MapAccess<'de>>(
                self,
                mut input: A,
            ) -> Result<WayMap, A::Error> {
                let mut ways = WayMap::default();
                while let Some((id, w)) = input.next_entry()? {
                    ways.insert(id, w);
                }
                Ok(ways)
            }
        }
        d.deserialize_map(Ways)
    }
}
#[cfg(test)]
impl<const N: usize> From<[(i64, RawWay); N]> for WayMap {
    fn from(rows: [(i64, RawWay); N]) -> Self {
        rows.into_iter().collect()
    }
}

#[test]
fn partitions_preserve_ids_replacements_and_map_format() {
    let ids = [i64::MIN, -9, 0, 9, 10, i64::MAX];
    let mut ways = WayMap::default();
    ways.reserve_missing(&ids.into_iter().collect());
    let way = |id| RawWay {
        id,
        nodes: vec![id].into(),
        tags: Default::default(),
        name_key: "".into(),
    };
    for id in ids {
        assert!(ways.insert(id, way(id)).is_none());
        assert_eq!(ways.insert(id, way(id)).unwrap().id, id);
    }
    let bytes = serde_json::to_vec(&ways).unwrap();
    let ordinary: HashMap<i64, RawWay> = serde_json::from_slice(&bytes).unwrap();
    let mut restored: WayMap =
        serde_json::from_slice(&serde_json::to_vec(&ordinary).unwrap()).unwrap();
    assert_eq!(restored.len(), ids.len());
    for id in ids {
        assert_eq!(restored[&id].id, id);
        assert_eq!(restored.remove(&id).unwrap().id, id);
        assert!(!restored.contains_key(&id));
    }
}

#[test]
fn large_selection_reserves_fewer_buckets_and_preserves_overlaps() {
    // Scale the European selection down by a power of two to exercise
    // the same allocation thresholds without allocating gigabytes.
    let count = 22_553_568 / 256;
    assert_eq!(initial_parts(22_553_568), 7);
    assert_eq!(initial_parts(956_000), PARTS);
    let ids = (1..=count).collect();
    let mut ways = WayMap::default();
    ways.reserve_missing(&ids);
    assert_eq!(ways.active, 7);
    let reserved = ways.table_bytes();
    let mut fixed = WayMap::default();
    for table in &mut fixed.tables {
        table.reserve((count as usize).div_ceil(PARTS));
    }
    assert!(reserved < fixed.table_bytes());
    let tags = std::sync::Arc::new(crate::raw::Tags::new());
    for id in ids {
        ways.insert(
            id,
            RawWay {
                id,
                nodes: vec![id].into(),
                tags: tags.clone(),
                name_key: Default::default(),
            },
        );
    }
    assert_eq!(ways.table_bytes(), reserved);
    ways.reserve_missing(&[1, 2, count + 1].into_iter().collect());
    assert_eq!(ways.len(), count as usize);
    assert!((1..=count).all(|id| ways[&id].id == id));
}
