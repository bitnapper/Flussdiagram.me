//! Original PBF tag-key order, retained only when it differs from sorted tags.
use crate::raw::Tags;
use osmpbfreader::osmformat::{PrimitiveBlock, PrimitiveGroup};
use std::collections::HashMap;

#[derive(Default, serde::Serialize, serde::Deserialize)]
pub(super) struct TagOrders {
    pub(super) nodes: HashMap<i64, Vec<String>>,
    pub(super) ways: HashMap<i64, Vec<String>>,
    pub(super) relations: HashMap<i64, Vec<String>>,
}

impl TagOrders {
    pub(super) fn estimated_bytes(&self) -> usize {
        [&self.nodes, &self.ways, &self.relations]
            .into_iter()
            .fold(0usize, |total, map| {
                map.values().fold(
                    total.saturating_add(map.capacity().saturating_mul(64)),
                    |n, keys| {
                        keys.iter().fold(
                            n.saturating_add(
                                keys.capacity()
                                    .saturating_mul(std::mem::size_of::<String>()),
                            ),
                            |n, key| n.saturating_add(key.capacity()),
                        )
                    },
                )
            })
    }

    pub(super) fn subset(&self, nodes: &[i64], ways: &[i64], relations: &[i64]) -> Self {
        let select = |map: &HashMap<i64, Vec<String>>, ids: &[i64]| {
            ids.iter()
                .filter_map(|id| map.get(id).map(|keys| (*id, keys.clone())))
                .collect()
        };
        Self {
            nodes: select(&self.nodes, nodes),
            ways: select(&self.ways, ways),
            relations: select(&self.relations, relations),
        }
    }
}

/// Within an extract nodes/ways merge tags; the first occurrence replaces the
/// previous extract. Relations always replace. `None` means canonical order.
pub(super) fn update(
    map: &mut HashMap<i64, Vec<String>>,
    id: i64,
    incoming: Option<Vec<String>>,
    tags: &Tags,
    previous: Option<&Tags>,
) {
    let Some(previous) = previous else {
        if let Some(keys) = incoming {
            map.insert(id, keys);
        } else {
            map.remove(&id);
        }
        return;
    };
    let mut keys = map
        .get(&id)
        .cloned()
        .unwrap_or_else(|| previous.keys().map(ToString::to_string).collect());
    for key in incoming.unwrap_or_else(|| tags.keys().map(ToString::to_string).collect()) {
        if !keys.contains(&key) {
            keys.push(key);
        }
    }
    if keys.windows(2).all(|p| p[0] < p[1]) {
        map.remove(&id);
    } else {
        map.insert(id, keys);
    }
}

fn string(block: &PrimitiveBlock, index: usize) -> Result<&str, String> {
    let bytes = block
        .stringtable
        .s
        .get(index)
        .ok_or("invalid PBF tag string index")?;
    std::str::from_utf8(bytes).map_err(|_| "invalid UTF-8 PBF tag string".into())
}

fn exception(keys: Vec<&str>) -> Option<Vec<String>> {
    if keys.windows(2).all(|p| p[0] < p[1]) {
        None
    } else {
        Some(keys.into_iter().map(str::to_string).collect())
    }
}

fn paired(
    keys: &[u32],
    vals: &[u32],
    block: &PrimitiveBlock,
) -> Result<Option<Vec<String>>, String> {
    if keys.len() != vals.len() {
        return Err("mismatched PBF tag keys/values".into());
    }
    let mut order = Vec::new();
    for (&key, &value) in keys.iter().zip(vals) {
        let key = string(block, key as usize)?;
        string(block, value as usize)?;
        if !order.contains(&key) {
            order.push(key);
        }
    }
    Ok(exception(order))
}

/// Match osmpbfreader::groups::iter: simple nodes, dense nodes, ways, relations.
pub(super) fn group_orders(
    group: &PrimitiveGroup,
    block: &PrimitiveBlock,
) -> Result<Vec<Option<Vec<String>>>, String> {
    let mut output = Vec::new();
    for node in &group.nodes {
        output.push(paired(&node.keys, &node.vals, block)?);
    }
    let dense = &group.dense;
    if dense.keys_vals.is_empty() {
        output.extend(std::iter::repeat_with(|| None).take(dense.id.len()));
    } else {
        let mut values = dense.keys_vals.iter();
        for _ in &dense.id {
            let mut keys = Vec::new();
            loop {
                let key = *values.next().ok_or("unterminated dense PBF tags")?;
                if key == 0 {
                    break;
                }
                let value = *values.next().ok_or("unpaired dense PBF tag")?;
                if key < 0 || value < 0 {
                    return Err("negative dense PBF tag index".into());
                }
                let key = string(block, key as usize)?;
                string(block, value as usize)?;
                if !keys.contains(&key) {
                    keys.push(key);
                }
            }
            output.push(exception(keys));
        }
        if values.next().is_some() {
            return Err("excess dense PBF tags".into());
        }
    }
    for way in &group.ways {
        output.push(paired(&way.keys, &way.vals, block)?);
    }
    for rel in &group.relations {
        output.push(paired(&rel.keys, &rel.vals, block)?);
    }
    Ok(output)
}

#[cfg(test)]
mod tests {
    use super::*;
    use osmpbfreader::osmformat::{Node, Relation, Way};

    fn block() -> PrimitiveBlock {
        let mut b = PrimitiveBlock::new();
        b.stringtable.mut_or_insert_default().s = ["", "z", "a", "value", "Ä"]
            .into_iter()
            .map(|s| s.as_bytes().to_vec())
            .collect();
        b
    }

    #[test]
    fn mixed_group_order_dense_empty_tags_and_duplicate_keys() {
        let b = block();
        let mut group = PrimitiveGroup::new();
        let mut node = Node::new();
        node.keys = vec![1, 2, 1];
        node.vals = vec![3, 3, 3];
        group.nodes.push(node);
        let dense = group.dense.mut_or_insert_default();
        dense.id = vec![1, 1];
        dense.keys_vals = vec![2, 3, 1, 3, 0, 0];
        let mut way = Way::new();
        way.keys = vec![4, 2];
        way.vals = vec![3, 3];
        group.ways.push(way);
        let mut rel = Relation::new();
        rel.keys = vec![2, 1];
        rel.vals = vec![3, 3];
        group.relations.push(rel);
        assert_eq!(
            group_orders(&group, &b).unwrap(),
            vec![
                Some(vec!["z".into(), "a".into()]),
                None,
                None,
                Some(vec!["Ä".into(), "a".into()]),
                None
            ]
        );
        let mut untagged = PrimitiveGroup::new();
        untagged.dense.mut_or_insert_default().id = vec![1, 1];
        assert_eq!(group_orders(&untagged, &b).unwrap(), vec![None, None]);
    }

    #[test]
    fn malformed_dense_and_paired_tags_are_errors() {
        let b = block();
        for values in [
            vec![1],
            vec![1, 3],
            vec![-1, 3, 0],
            vec![1, -1, 0],
            vec![1, 99, 0],
            vec![99, 3, 0],
            vec![0, 1, 3, 0],
            vec![0, 0],
        ] {
            let mut g = PrimitiveGroup::new();
            let d = g.dense.mut_or_insert_default();
            d.id = vec![1];
            d.keys_vals = values;
            assert!(group_orders(&g, &b).is_err());
        }
        assert!(paired(&[1, 2], &[3], &b).is_err());
        assert!(paired(&[99], &[3], &b).is_err());
        let mut invalid = block();
        invalid
            .stringtable
            .mut_or_insert_default()
            .s
            .push(vec![255]);
        assert!(paired(&[5], &[3], &invalid).is_err());
    }

    #[test]
    fn merge_order_then_cross_extract_replacement() {
        let mut orders = HashMap::new();
        let old = Tags::from([("z".into(), "first".into())]);
        let added = Tags::from([("a".into(), "second".into())]);
        update(&mut orders, 1, None, &old, None);
        assert!(orders.is_empty());
        update(&mut orders, 1, None, &added, Some(&old));
        assert_eq!(orders[&1], vec!["z", "a"]);
        let merged = Tags::from([("a".into(), "second".into()), ("z".into(), "first".into())]);
        update(&mut orders, 1, None, &old, Some(&merged));
        assert_eq!(orders[&1], vec!["z", "a"]);
        update(&mut orders, 1, None, &merged, None);
        assert!(orders.is_empty());
        update(
            &mut orders,
            1,
            Some(vec!["z".into(), "a".into()]),
            &merged,
            None,
        );
        update(&mut orders, 1, None, &Tags::new(), None);
        assert!(orders.is_empty());
    }

    #[test]
    fn subset_and_accounting_include_only_selected_exceptions() {
        let mut orders = TagOrders::default();
        assert_eq!(orders.estimated_bytes(), 0);
        orders.nodes.insert(1, vec!["z".into(), "a".into()]);
        orders.ways.insert(2, vec!["name".into(), "a".into()]);
        orders
            .relations
            .insert(3, vec!["type".into(), "name".into()]);
        let subset = orders.subset(&[1, 99], &[], &[3]);
        assert_eq!(subset.nodes, orders.nodes);
        assert!(subset.ways.is_empty());
        assert_eq!(subset.relations, orders.relations);
        assert!(
            subset.estimated_bytes() > 0 && subset.estimated_bytes() < orders.estimated_bytes()
        );
    }
}
