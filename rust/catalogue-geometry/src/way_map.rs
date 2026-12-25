//! Spread regional ways across independently growing tables. A resize
//! then copies only one part of the dataset. Keep the wire format a map.
use crate::raw::RawWay;
use serde::{Deserialize, Serialize};
use std::collections::HashMap;

// Nine parts give about 106k entries per table for the 956k-way
// regional dataset, below the 114688-entry growth threshold.
const PARTS: usize = 9;
#[derive(Default)]
pub(crate) struct WayMap([HashMap<i64, RawWay>; PARTS]);

fn part(id: i64) -> usize {
    id.rem_euclid(PARTS as i64) as usize
}

impl WayMap {
    pub(crate) fn len(&self) -> usize {
        self.0.iter().map(HashMap::len).sum()
    }
    pub(crate) fn capacity(&self) -> usize {
        self.0.iter().map(HashMap::capacity).sum()
    }
    pub(crate) fn get(&self, id: &i64) -> Option<&RawWay> {
        self.0[part(*id)].get(id)
    }
    pub(crate) fn contains_key(&self, id: &i64) -> bool {
        self.get(id).is_some()
    }
    pub(crate) fn get_mut(&mut self, id: &i64) -> Option<&mut RawWay> {
        self.0[part(*id)].get_mut(id)
    }
    pub(crate) fn insert(&mut self, id: i64, w: RawWay) -> Option<RawWay> {
        self.0[part(id)].insert(id, w)
    }
    pub(crate) fn remove(&mut self, id: &i64) -> Option<RawWay> {
        self.0[part(*id)].remove(id)
    }
    pub(crate) fn iter(&self) -> impl Iterator<Item = (&i64, &RawWay)> {
        self.0.iter().flatten()
    }
    pub(crate) fn keys(&self) -> impl Iterator<Item = &i64> {
        self.0.iter().flat_map(HashMap::keys)
    }
    pub(crate) fn values(&self) -> impl Iterator<Item = &RawWay> {
        self.0.iter().flat_map(HashMap::values)
    }
    pub(crate) fn values_mut(&mut self) -> impl Iterator<Item = &mut RawWay> {
        self.0.iter_mut().flat_map(HashMap::values_mut)
    }
    pub(crate) fn into_values(self) -> impl Iterator<Item = RawWay> {
        self.0.into_iter().flat_map(HashMap::into_values)
    }
    pub(crate) fn reserve_missing(&mut self, ids: &std::collections::HashSet<i64>) {
        let mut counts = [0; PARTS];
        for id in ids {
            if !self.contains_key(id) {
                counts[part(*id)] += 1;
            }
        }
        for (table, n) in self.0.iter_mut().zip(counts) {
            table.reserve(n);
        }
    }
}
impl std::ops::Index<&i64> for WayMap {
    type Output = RawWay;
    fn index(&self, id: &i64) -> &RawWay {
        &self.0[part(*id)][id]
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
