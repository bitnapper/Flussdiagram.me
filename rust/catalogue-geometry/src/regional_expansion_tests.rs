use super::*;

fn previous_expansion(map: &Adjacency, data: &pbf::Imported, main_nodes: &Ids, ways: &mut Ids) {
    let mut frontier = main_nodes.copied();
    let mut expanded = Ids::default();
    for _ in 0..3 {
        let candidates = at_nodes(map, &frontier);
        let flowing = Ids::from_iter(
            candidates
                .iter()
                .filter(|id| !raw::tag(&data.ways[id].tags, "waterway").is_empty()),
        );
        ways.merge(&flowing);
        let new = flowing.difference(&hashset(&expanded));
        expanded.merge(&new);
        frontier = Ids::from_iter(
            new.iter()
                .flat_map(|id| data.ways[&id].nodes.iter().copied()),
        );
    }
}

fn source(ways: Vec<(i64, Vec<i64>, bool)>) -> (pbf::Imported, Adjacency) {
    let mut data = pbf::Imported {
        nodes: Default::default(),
        ways: Default::default(),
        relations: HashMap::new(),
        node_tags: HashMap::new(),
        tag_orders: None,
        order: None,
    };
    let mut map = Adjacency::new();
    for (id, nodes, flowing) in ways {
        for n in &nodes {
            push(&mut map, *n, id);
        }
        data.ways.insert(
            id,
            raw::RawWay {
                id,
                nodes: nodes.into(),
                tags: if flowing {
                    raw::Tags::from([("waterway".into(), "stream".into())])
                } else {
                    raw::Tags::from([("highway".into(), "path".into())])
                }
                .into(),
                name_key: Default::default(),
            },
        );
    }
    order_adjacency(&mut map);
    (data, map)
}

#[test]
fn expansion_stops_after_three_rounds() {
    let (data, map) = source((1..=8).map(|id| (id, vec![id - 1, id], true)).collect());
    let mut ways = Ids::default();
    let _ = expand_flowing(&map, &data, &Ids::from_iter([0]), &mut ways);
    assert_eq!(
        ways.iter().collect::<Vec<_>>(),
        Ids::from_iter([1, 2, 3]).iter().collect::<Vec<_>>()
    );
    assert!(!ways.contains(4));
}

#[test]
fn cycles_branches_and_nonflowing_ways_preserve_exact_expansion_order() {
    let (data, map) = source(vec![
        (1, vec![0, 1, 2], true),
        (9, vec![2, 3], true),
        (17, vec![3, 0], true),
        (25, vec![1, 4], true),
        (33, vec![4, 5], true),
        (41, vec![5, 6], true),
        (49, vec![6, 7], true),
        (57, vec![2, 10], false),
        (65, vec![10, 11], true),
    ]);
    for seed in [
        vec![],
        vec![0],
        vec![1, 2],
        vec![10],
        vec![0, 10, 0],
        vec![1000],
    ] {
        let nodes = Ids::from_iter(seed);
        let mut baseline = Ids::from_iter([999, -1, 33]);
        let mut candidate = Ids::from_iter([999, -1, 33]);
        previous_expansion(&map, &data, &nodes, &mut baseline);
        let _ = expand_flowing(&map, &data, &nodes, &mut candidate);
        assert_eq!(
            baseline.iter().collect::<Vec<_>>(),
            candidate.iter().collect::<Vec<_>>()
        );
        assert_eq!(baseline.estimated_bytes(), candidate.estimated_bytes());
    }
    let mut ways = Ids::default();
    let _ = expand_flowing(&map, &data, &Ids::from_iter([0]), &mut ways);
    assert!(!ways.contains(57));
    assert!(!ways.contains(65));
}

#[test]
fn collision_heavy_and_signed_ids_preserve_expansion_order() {
    let ids = [
        0,
        -1,
        -2,
        i64::MIN,
        i64::MAX,
        (1_i64 << 61) - 1,
        8,
        16,
        24,
        32,
        40,
        48,
    ];
    let (data, map) = source(
        ids.iter()
            .enumerate()
            .map(|(i, id)| {
                (
                    *id,
                    vec![ids[i], ids[(i + 1) % ids.len()], ids[(i + 3) % ids.len()]],
                    i % 4 != 0,
                )
            })
            .collect(),
    );
    let mut reused = false;
    let mut recomputed = false;
    for length in 0..96 {
        let nodes = Ids::from_iter((0..length).map(|i| ids[i % ids.len()]));
        let mut old = Ids::from_iter([16, -2, 0]);
        let mut new = Ids::from_iter([16, -2, 0]);
        previous_expansion(&map, &data, &nodes, &mut old);
        let candidates = expand_flowing(&map, &data, &nodes, &mut new);
        let expected = at_nodes(&map, &nodes);
        if let Some(candidates) = candidates {
            assert!(candidates.iter().eq(expected.iter()));
            reused = true;
        } else {
            recomputed = true;
        }
        assert_eq!(
            old.iter().collect::<Vec<_>>(),
            new.iter().collect::<Vec<_>>()
        );
        assert_eq!(old.estimated_bytes(), new.estimated_bytes());
    }
    assert!(reused && recomputed);
}

#[test]
#[ignore = "manual release-mode three-round expansion benchmark"]
fn compare_last_frontier() {
    use std::{hint::black_box, time::Instant};
    const POINTS: usize = 16;
    let (data, map) = source(
        (0..20_000_i64)
            .map(|i| {
                (
                    i * 8,
                    (i * POINTS as i64..=(i + 1) * POINTS as i64).collect(),
                    i % 11 != 0,
                )
            })
            .collect(),
    );
    for width in [1usize, 16, 256] {
        let main = Ids::from_iter((0..width).map(|i| {
            let mut index = (i * 37 + 1) % 20_000;
            if index.is_multiple_of(11) {
                index += 1;
            }
            index as i64 * 8
        }));
        let nodes = Ids::from_iter(
            main.iter()
                .flat_map(|id| data.ways[&id].nodes.iter().copied()),
        );
        let mut old = main.copied();
        let mut new = main.copied();
        previous_expansion(&map, &data, &nodes, &mut old);
        let _ = expand_flowing(&map, &data, &nodes, &mut new);
        assert_eq!(
            old.iter().collect::<Vec<_>>(),
            new.iter().collect::<Vec<_>>()
        );
        let repeats = (1_000_000 / (width * POINTS)).max(10);
        for round in 0..7 {
            let run = |optimized: bool| {
                let started = Instant::now();
                for _ in 0..repeats {
                    let mut ways = black_box(&main).copied();
                    if optimized {
                        let _ = expand_flowing(
                            black_box(&map),
                            black_box(&data),
                            black_box(&nodes),
                            &mut ways,
                        );
                    } else {
                        previous_expansion(
                            black_box(&map),
                            black_box(&data),
                            black_box(&nodes),
                            &mut ways,
                        )
                    }
                    black_box(ways);
                }
                started.elapsed().as_secs_f64()
            };
            let (old, new) = if round % 2 == 0 {
                (run(false), run(true))
            } else {
                let new = run(true);
                (run(false), new)
            };
            eprintln!(
                "main_ways={width} round={round} previous={old:.6}s pruned={new:.6}s ratio={:.4}",
                new / old
            );
        }
    }
}

#[test]
fn mapped_junctions_match_heap_order_with_repeated_and_missing_nodes() {
    let dir = tempfile::tempdir().unwrap();
    let order = [65, 1, 129, 9, 17, -7, 33, 25, 41, 49, 57];
    let (data, heap) = source(
        order
            .iter()
            .map(|&id| (id, vec![id, 0, id, 0, 1000], true))
            .collect(),
    );
    let disk = Table::build(dir.path(), &data, &order).unwrap();
    for key in order.into_iter().chain([0, 1000, 999]) {
        assert!(disk.neighbors(key).eq(heap.neighbors(key)));
    }
    let nodes = Ids::from_iter([0, 1, 999, -7, 1000]);
    assert!(at_nodes(&disk, &nodes)
        .iter()
        .eq(at_nodes(&heap, &nodes).iter()));
    assert_eq!(disk.node_ids().count(), heap.len());
    assert_eq!(
        Table::build(dir.path(), &data, &[])
            .unwrap()
            .node_ids()
            .count(),
        0
    );
}

#[test]
fn mapped_index_preserves_extreme_ids_and_wide_fallback() {
    let dir = tempfile::tempdir().unwrap();
    for order in [vec![i64::MAX], vec![i64::MAX, i64::MIN]] {
        let (data, heap) = source(
            order
                .iter()
                .map(|&id| (id, vec![i64::MIN, -1, i64::MAX], true))
                .collect(),
        );
        let disk = Table::build(dir.path(), &data, &order).unwrap();
        assert_eq!(matches!(disk, Table::Packed { .. }), order.len() == 1);
        assert!(disk.node_ids().eq([i64::MIN, -1, i64::MAX]));
        for key in [i64::MIN, -1, 0, i64::MAX] {
            assert!(disk.neighbors(key).eq(heap.neighbors(key)));
        }
    }
}

#[test]
fn packed_sort_preserves_junction_order_at_bit_boundary() {
    let dir = tempfile::tempdir().unwrap();
    // Five entries need three position bits. Exercise the last encodable
    // delta and the first one requiring the wide representation.
    let order = [i64::MAX, -1, 257, 1, i64::MIN];
    let base = -123;
    let limit = base + (u64::MAX >> 3) as i64;
    for last in [limit, limit + 1] {
        let (data, heap) = source(
            order
                .iter()
                .map(|&id| (id, vec![last, base, last, 0, base], true))
                .collect(),
        );
        let index = Table::build(dir.path(), &data, &order).unwrap();
        if last == limit {
            assert!(matches!(index, Table::Blocks { .. }));
        } else {
            assert!(matches!(index, Table::File(..)));
        }
        assert!(index.node_ids().eq([base, 0, last]));
        for node in [base - 1, base, 0, last, last + 1] {
            assert!(index.neighbors(node).eq(heap.neighbors(node)));
        }
    }
}

#[test]
fn compact_blocks_preserve_junctions_across_prefix_gaps() {
    let dir = tempfile::tempdir().unwrap();
    let order = [65, 1, 129, 9, 17];
    let base = -100;
    // Three position bits leave 37 bits for the node delta in each row.
    let width = 1i64 << 37;
    let mut nodes: Vec<_> = (base..base + 24).collect();
    nodes.extend([
        base + width - 1,
        base + width,
        base + width,
        base + 3 * width,
    ]);
    let (data, heap) = source(order.iter().map(|&id| (id, nodes.clone(), true)).collect());
    let disk = Table::build(dir.path(), &data, &order).unwrap();
    assert!(matches!(disk, Table::Blocks { .. }));
    nodes.dedup();
    assert!(disk.node_ids().eq(nodes.iter().copied()));
    for id in nodes
        .into_iter()
        .chain([base - 1, base + 24, base + 2 * width, i64::MAX])
    {
        assert!(disk.neighbors(id).eq(heap.neighbors(id)), "node {id}");
    }
}
