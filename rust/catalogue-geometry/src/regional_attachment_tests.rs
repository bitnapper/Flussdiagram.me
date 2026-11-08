use super::*;

fn previous_contact(nodes: &[i64], main: &Ids) -> (bool, bool) {
    (
        nodes.iter().any(|n| main.contains(*n)),
        nodes
            .windows(2)
            .any(|p| main.contains(p[0]) && !main.contains(p[1])),
    )
}

#[test]
fn single_pass_matches_every_short_contact_pattern() {
    let main = Ids::from_iter([1, 17, 33]);
    let empty = Ids::default();
    for length in 0..=12 {
        for bits in 0..(1usize << length) {
            let nodes: Vec<_> = (0..length)
                .map(|i| {
                    if bits & (1 << i) != 0 {
                        [1, 17, 33][i % 3]
                    } else {
                        i as i64 * 32 + 2
                    }
                })
                .collect();
            assert_eq!(main_contact(&nodes, &main), previous_contact(&nodes, &main));
            assert_eq!(main_contact(&nodes, &empty), (false, false));
        }
    }
}

#[test]
fn contact_keeps_direction_duplicates_and_signed_extremes() {
    let main = Ids::from_iter([0, -1, i64::MIN, i64::MAX]);
    let cases: &[(&[i64], (bool, bool))] = &[
        (&[], (false, false)),
        (&[8], (false, false)),
        (&[0], (true, false)),
        (&[0, 8], (true, true)),
        (&[8, 0], (true, false)),
        (&[8, 0, 0], (true, false)),
        (&[8, 0, 8], (true, true)),
        (&[0, 0, 8], (true, true)),
        (&[i64::MIN, -1, 0, i64::MAX], (true, false)),
        (&[i64::MIN, -2, i64::MAX], (true, true)),
        (&[-2, i64::MAX], (true, false)),
    ];
    for (nodes, expected) in cases {
        assert_eq!(main_contact(nodes, &main), *expected);
        assert_eq!(main_contact(nodes, &main), previous_contact(nodes, &main));
    }
}

#[test]
fn classified_way_sets_keep_exact_order_and_capacity() {
    let main = Ids::from_iter([0, -1, i64::MIN, i64::MAX]);
    let way_ids = [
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
        56,
    ];
    let classify = |optimized: bool| {
        let mut touching = Ids::default();
        let mut outlets = Ids::default();
        for (i, id) in way_ids.into_iter().enumerate() {
            let nodes: Vec<_> = (0..17)
                .map(|n| {
                    if (n + i).is_multiple_of(7) {
                        [-1, 0, i64::MIN, i64::MAX][i % 4]
                    } else {
                        n as i64 * 8 + 8
                    }
                })
                .collect();
            let (touches, leaves) = if optimized {
                main_contact(&nodes, &main)
            } else {
                previous_contact(&nodes, &main)
            };
            if touches {
                touching.insert(id)
            }
            if leaves {
                outlets.insert(id)
            }
        }
        (touching, outlets)
    };
    let old = classify(false);
    let new = classify(true);
    assert_eq!(
        old.0.iter().collect::<Vec<_>>(),
        new.0.iter().collect::<Vec<_>>()
    );
    assert_eq!(
        old.1.iter().collect::<Vec<_>>(),
        new.1.iter().collect::<Vec<_>>()
    );
    assert_eq!(old.0.estimated_bytes(), new.0.estimated_bytes());
    assert_eq!(old.1.estimated_bytes(), new.1.estimated_bytes());
}

#[test]
#[ignore = "manual release-mode single-pass main-contact comparison"]
fn compare_main_contact() {
    use std::{hint::black_box, time::Instant};
    let main = Ids::from_iter((0..65_536_i64).map(|i| i * 104729));
    for length in [4usize, 32, 1024] {
        for pattern in ["none", "inlet_end", "all_main", "outlet_start"] {
            let mut nodes: Vec<_> = (0..length).map(|i| i as i64 * 104729 + 1).collect();
            match pattern {
                "inlet_end" => nodes[length - 1] = 0,
                "all_main" => {
                    for (i, node) in nodes.iter_mut().enumerate() {
                        *node = i as i64 * 104729;
                    }
                }
                "outlet_start" => nodes[0] = 0,
                _ => (),
            }
            assert_eq!(previous_contact(&nodes, &main), main_contact(&nodes, &main));
            let repeats = if pattern == "outlet_start" {
                500_000
            } else {
                1_000_000 / length
            };
            for round in 0..7 {
                let run = |optimized: bool| {
                    let started = Instant::now();
                    for _ in 0..repeats {
                        black_box(if optimized {
                            main_contact(black_box(&nodes), black_box(&main))
                        } else {
                            previous_contact(black_box(&nodes), black_box(&main))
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
                eprintln!("length={length} pattern={pattern} round={round} previous={old:.6}s single={new:.6}s ratio={:.4}",new/old);
            }
        }
    }
}
