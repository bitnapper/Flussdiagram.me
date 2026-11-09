use super::*;
use std::collections::HashMap;

fn previous_native_river<'a>(
    data: &pbf::Imported,
    selection: &Selection,
    id: &str,
    context: &str,
    link: impl Fn(i64) -> Option<&'a str>,
) -> Result<String, String> {
    let mut hash = Records::default();
    hash.add(("native-river-v3", id, context))?;
    let orders = data.tag_orders.as_ref();
    // Selection order becomes the model's DatasetOrder. It can affect
    // traversal and serialization, so do not sort these IDs.
    for id in &selection.nodes {
        let node = &data.nodes[id];
        hash.add((
            "node",
            id,
            node.lon.to_bits(),
            node.lat.to_bits(),
            data.node_tags.get(id),
            orders.and_then(|o| o.nodes.get(id)),
        ))?;
    }
    for id in &selection.ways {
        hash.add((
            "way",
            &data.ways[id],
            orders.and_then(|o| o.ways.get(id)),
            link(*id),
        ))?;
    }
    for id in &selection.relations {
        hash.add((
            "relation",
            &data.relations[id],
            orders.and_then(|o| o.relations.get(id)),
        ))?;
    }
    Ok(hash.finish())
}

fn fixture(count: usize, tagged_every: usize) -> (pbf::Imported, Selection) {
    let mut data = pbf::Imported {
        nodes: HashMap::new(),
        ways: HashMap::new(),
        relations: HashMap::new(),
        node_tags: HashMap::new(),
        tag_orders: Some(Default::default()),
        order: None,
    };
    for id in 1..=count as i64 {
        data.nodes.insert(
            id,
            crate::Node {
                id,
                lon: 10.0 + id as f64 / 1e6,
                lat: 51.0,
            },
        );
        if (id as usize).is_multiple_of(tagged_every) {
            data.node_tags.insert(id, raw_tags());
            data.tag_orders
                .as_mut()
                .unwrap()
                .nodes
                .insert(id, vec!["waterway".into(), "name".into()]);
        }
    }
    let way_count = (count / 32).max(1);
    for id in 1..=way_count as i64 {
        data.ways.insert(
            id,
            crate::raw::RawWay {
                id,
                nodes: (id * 16..id * 16 + 32)
                    .map(|n| n % count as i64 + 1)
                    .collect(),
                tags: raw_tags(),
                name_key: format!("bach {id}"),
            },
        );
        if id % 3 == 0 {
            data.tag_orders
                .as_mut()
                .unwrap()
                .ways
                .insert(id, vec!["waterway".into(), "name".into()]);
        }
    }
    for id in 1..=8 {
        data.relations.insert(
            id,
            crate::raw::Relation {
                id,
                tags: BTreeMap::from([
                    ("type".into(), "waterway".into()),
                    ("name".into(), "Öker".into()),
                ]),
                members: (1..=way_count.min(16) as i64)
                    .map(|way| crate::raw::Member {
                        kind: "way".into(),
                        r#ref: Some(way),
                        role: Some("main_stream".into()),
                    })
                    .collect(),
            },
        );
    }
    let selected = Selection {
        nodes: (1..=count as i64).rev().collect(),
        ways: (1..=way_count as i64).rev().collect(),
        relations: (1..=8).rev().collect(),
    };
    (data, selected)
}

fn raw_tags() -> crate::raw::Tags {
    BTreeMap::from([
        ("name".into(), "Wehr \"Öker\"\n\\東".into()),
        ("waterway".into(), "weir".into()),
    ])
}
fn link(id: i64) -> Option<&'static str> {
    if id % 3 == 0 {
        Some("Q123")
    } else {
        None
    }
}

#[test]
fn untagged_record_matches_serde_at_integer_and_coordinate_bit_extremes() {
    let ids = [0, 1, -1, i64::MIN, i64::MAX, (1_i64 << 61) - 1];
    let bits = [
        0,
        1,
        u64::MAX,
        1_u64 << 63,
        1.0_f64.to_bits(),
        f64::INFINITY.to_bits(),
        0x7ff8000000000042,
    ];
    for id in ids {
        for lon in bits {
            for lat in bits {
                let mut old = Records::default();
                let mut new = Records::default();
                old.add("before").unwrap();
                new.add("before").unwrap();
                old.add((
                    "node",
                    id,
                    lon,
                    lat,
                    Option::<crate::raw::Tags>::None,
                    Option::<Vec<String>>::None,
                ))
                .unwrap();
                new.untagged_node(id, lon, lat).unwrap();
                old.add("after").unwrap();
                new.add("after").unwrap();
                assert_eq!(old.finish(), new.finish(), "{id} {lon} {lat}");
            }
        }
    }
}

#[test]
fn complete_native_fingerprints_match_the_previous_serializer() {
    // Cover a full final batch and all three possible remainder lengths.
    for (count, tagged_every) in [(1024, 1), (1023, 3), (1022, 101), (1021, usize::MAX)] {
        let (mut data, mut selected) = fixture(count, tagged_every);
        for variant in 0..4 {
            if variant == 1 {
                selected.nodes.reverse();
                selected.ways.reverse();
                selected.relations.reverse();
            } else if variant == 2 {
                data.tag_orders = None;
            } else if variant == 3 {
                selected.nodes.clear();
                selected.ways.clear();
                selected.relations.clear();
            }
            assert_eq!(
                native_river(&data, &selected, "QTEST", "context", link).unwrap(),
                previous_native_river(&data, &selected, "QTEST", "context", link).unwrap()
            );
        }
    }
}

#[test]
fn absent_and_empty_tags_and_order_stay_distinct() {
    let (mut data, mut selected) = fixture(32, usize::MAX);
    selected.nodes = vec![1];
    selected.ways.clear();
    selected.relations.clear();
    let original = native_river(&data, &selected, "QTEST", "context", link).unwrap();
    data.node_tags.insert(1, BTreeMap::new());
    let empty_tags = native_river(&data, &selected, "QTEST", "context", link).unwrap();
    assert_ne!(original, empty_tags);
    assert_eq!(
        empty_tags,
        previous_native_river(&data, &selected, "QTEST", "context", link).unwrap()
    );
    data.node_tags.remove(&1);
    data.tag_orders.as_mut().unwrap().nodes.insert(1, vec![]);
    let empty_order = native_river(&data, &selected, "QTEST", "context", link).unwrap();
    assert_ne!(original, empty_order);
    assert_ne!(empty_tags, empty_order);
    assert_eq!(
        empty_order,
        previous_native_river(&data, &selected, "QTEST", "context", link).unwrap()
    );
}

#[test]
fn native_fingerprint_keeps_the_independent_golden_digest() {
    let mut data = pbf::Imported {
        nodes: HashMap::new(),
        ways: HashMap::new(),
        relations: HashMap::new(),
        node_tags: HashMap::new(),
        tag_orders: None,
        order: None,
    };
    data.nodes.insert(
        -1,
        crate::Node {
            id: -1,
            lon: -0.0,
            lat: 1.0,
        },
    );
    data.ways.insert(
        17,
        crate::raw::RawWay {
            id: 17,
            nodes: vec![-1],
            tags: BTreeMap::new(),
            name_key: String::new(),
        },
    );
    data.relations.insert(
        9,
        crate::raw::Relation {
            id: 9,
            tags: BTreeMap::from([("type".into(), "waterway".into())]),
            members: vec![crate::raw::Member {
                kind: "way".into(),
                r#ref: Some(17),
                role: None,
            }],
        },
    );
    let selection = Selection {
        nodes: vec![-1],
        ways: vec![17],
        relations: vec![9],
    };
    // Independent Python json.dumps(separators=(',', ':'), ensure_ascii=False)
    // over these four records, each followed by a newline.
    assert_eq!(
        native_river(&data, &selection, "QTEST", "ctx", |_| Some("Q2")).unwrap(),
        "f49a8f93364e98b443e8f6eb1de02f7af1ac9fb4c72d4a6e78850678c706c8d4"
    );
}

#[test]
#[ignore = "manual release-mode complete native fingerprint comparison"]
fn compare_native_fingerprints() {
    use std::{hint::black_box, time::Instant};
    for (count, tagged_every) in [(1024, 101), (8192, 101), (65536, 101), (8192, 1)] {
        let (data, selection) = fixture(count, tagged_every);
        assert_eq!(
            native_river(&data, &selection, "QTEST", "context", link).unwrap(),
            previous_native_river(&data, &selection, "QTEST", "context", link).unwrap()
        );
        let repeats = (1_000_000 / count).max(10);
        for round in 0..7 {
            let run = |optimized: bool| {
                let started = Instant::now();
                for _ in 0..repeats {
                    black_box(
                        if optimized {
                            native_river(
                                black_box(&data),
                                black_box(&selection),
                                "QTEST",
                                "context",
                                link,
                            )
                        } else {
                            previous_native_river(
                                black_box(&data),
                                black_box(&selection),
                                "QTEST",
                                "context",
                                link,
                            )
                        }
                        .unwrap(),
                    );
                }
                started.elapsed().as_secs_f64()
            };
            let (old, new) = if round % 2 == 0 {
                (run(false), run(true))
            } else {
                let new = run(true);
                (run(false), new)
            };
            eprintln!("nodes={count} tagged_every={tagged_every} round={round} previous={old:.6}s fast={new:.6}s ratio={:.4}",new/old);
        }
    }
}
