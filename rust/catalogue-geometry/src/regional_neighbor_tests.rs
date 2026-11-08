use super::*;

fn previous_neighbors(map: &Adjacency, nodes: &Ids) -> Ids {
    let mut ids = Ids::default();
    for n in nodes.iter() {
        merge_iter(&mut ids, adjacent(map, n));
    }
    ids
}

fn compare(map: &Adjacency, nodes: &Ids) {
    let old = previous_neighbors(map, nodes);
    let new = at_nodes(map, nodes);
    assert_eq!(
        old.iter().collect::<Vec<_>>(),
        new.iter().collect::<Vec<_>>()
    );
    assert_eq!(old.estimated_bytes(), new.estimated_bytes());
    let extra = Ids::from_iter([i64::MIN, i64::MAX, -1, -2, 17, 33]);
    assert_eq!(
        old.union(&extra).iter().collect::<Vec<_>>(),
        new.union(&extra).iter().collect::<Vec<_>>()
    );
    assert_eq!(
        old.union(&extra).estimated_bytes(),
        new.union(&extra).estimated_bytes()
    );
}

#[test]
fn single_neighbor_runs_keep_order_across_missing_and_multiple_neighbors() {
    let values = [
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
    for run in 1..=16 {
        for size in 0..128 {
            let nodes = Ids::from_iter((0..size).map(|i| i * 104729 - 17));
            let mut map = Adjacency::new();
            for (i, key) in nodes.iter().enumerate() {
                if i.is_multiple_of(13) {
                    continue;
                }
                let value = values[(i / run) % values.len()];
                push(&mut map, key, value);
                if i.is_multiple_of(7) {
                    push(&mut map, key, values[(i + 1) % values.len()]);
                    push(&mut map, key, value);
                }
            }
            order_adjacency(&mut map);
            compare(&map, &nodes);
        }
    }
}

#[test]
fn unique_and_collision_heavy_neighbor_results_keep_growth_and_followup_merges() {
    for count in [0_i64, 1, 4, 5, 16, 32, 64, 128, 4096] {
        let nodes = Ids::from_iter(0..count);
        for stride in [1_i64, 8, 32, 104729] {
            let mut map = Adjacency::new();
            for key in nodes.iter() {
                push(&mut map, key, key * stride);
                if key % 5 == 0 {
                    push(&mut map, key, key * stride - 1);
                }
            }
            order_adjacency(&mut map);
            compare(&map, &nodes);
            compare(&map, &Ids::from_iter(0..count + 3));
        }
    }
}

#[test]
#[ignore = "manual release-mode repeated single-neighbor query comparison"]
fn compare_neighbor_runs() {
    use std::{hint::black_box, time::Instant};
    const COUNT: i64 = 1_000_000;
    for pattern in ["runs", "mixed", "unique", "many", "alternating"] {
        let mut map = Adjacency::new();
        for key in 0..COUNT {
            let value = match pattern {
                "unique" => key,
                "alternating" => key % 2,
                _ => key / 16,
            };
            push(&mut map, key, value);
            if pattern == "many" || pattern == "mixed" && key % 10 == 0 {
                push(&mut map, key, value + COUNT);
            }
        }
        order_adjacency(&mut map);
        for width in [32_i64, 4096, 65536] {
            let nodes = Ids::from_iter(0..width);
            compare(&map, &nodes);
            let repeats = (1_000_000 / width).max(10);
            for round in 0..7 {
                let run = |optimized: bool| {
                    let started = Instant::now();
                    for _ in 0..repeats {
                        black_box(if optimized {
                            at_nodes(black_box(&map), black_box(&nodes))
                        } else {
                            previous_neighbors(black_box(&map), black_box(&nodes))
                        });
                    }
                    started.elapsed().as_secs_f64()
                };
                let (old, new) = if round % 2 == 0 {
                    (run(false), run(true))
                } else {
                    let new = run(true);
                    (run(false), new)
                };
                eprintln!("pattern={pattern} width={width} round={round} previous={old:.6}s skip={new:.6}s ratio={:.4}",new/old);
            }
        }
    }
}
