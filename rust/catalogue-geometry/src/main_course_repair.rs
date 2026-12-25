//! Extend a mapped main course at unambiguous, directed OSM way endpoints.
use super::*;
use geographiclib_rs::{Geodesic, InverseGeodesic};
use std::collections::VecDeque;

const MAX_UNNAMED_GAP_M: f64 = 300.0;

pub(crate) fn usable(way: &raw::RawWay) -> bool {
    let kind = raw::tag(&way.tags, "waterway");
    raw::catalogue(kind) || (kind == "flowline" && way.name_key.is_empty())
}

#[derive(Clone, Serialize, Deserialize)]
pub(crate) struct Repair {
    pub(crate) way_id: i64,
    pub(crate) relation_id: Option<i64>,
    pub(crate) unnamed: bool,
}

fn port(way: &raw::RawWay, downstream: bool) -> Option<(i64, i64)> {
    let (first, last) = way.nodes.endpoints()?;
    if first == last {
        return None;
    }
    Some(if downstream {
        (first, last)
    } else {
        (last, first)
    })
}

fn gap_length(data: &pbf::Imported, way: &raw::RawWay, geod: &Geodesic) -> Option<f64> {
    let mut length = 0.0;
    let mut nodes = way.nodes.read_ids();
    let Some(mut prev) = nodes.next() else {
        return Some(0.0);
    };
    for next in nodes {
        let (Some(a), Some(b)) = (data.nodes.get(&prev), data.nodes.get(&next)) else {
            return None;
        };
        let segment: f64 = geod.inverse(a.lat, a.lon, b.lat, b.lon);
        length += segment;
        prev = next;
    }
    length.is_finite().then_some(length)
}

pub(crate) fn extend(
    data: &pbf::Imported,
    identity: &str,
    main: &BTreeSet<i64>,
    relation_id: Option<i64>,
    neighbors: impl Fn(i64) -> Vec<i64>,
    mapped_member: impl Fn(i64) -> bool,
) -> Vec<Repair> {
    let mut occupied = HashMap::<i64, usize>::new();
    let mut frontier = VecDeque::new();
    let mark = |occupied: &mut HashMap<i64, usize>, way: &raw::RawWay| {
        for node in way.nodes.read_ids() {
            *occupied.entry(node).or_default() += 1;
        }
    };
    for way in main.iter().filter_map(|id| data.ways.get(id)) {
        mark(&mut occupied, way);
        if !way.name_key.is_empty() && raw::catalogue(raw::tag(&way.tags, "waterway")) {
            for downstream in [true, false] {
                if let Some((_, end)) = port(way, downstream) {
                    frontier.push_back((
                        end,
                        downstream,
                        way.name_key.as_str(),
                        relation_id.is_some(),
                    ));
                }
            }
        }
    }

    let geod = Geodesic::wgs84();
    let mut repairs = Vec::new();
    while let Some((node, downstream, name, extend_named)) = frontier.pop_front() {
        if occupied.get(&node) != Some(&1) {
            continue;
        }
        let directed = |start| {
            let ids: BTreeSet<_> = neighbors(start).into_iter().collect();
            ids.into_iter()
                .filter_map(|id| {
                    let way = data.ways.get(&id)?;
                    let (a, b) = port(way, downstream)?;
                    (a == start
                        && usable(way)
                        && (way.name_key.as_str() == name || way.name_key.is_empty()))
                    .then_some((way, b))
                })
                .collect::<Vec<_>>()
        };
        let can_add = |way: &raw::RawWay, start| {
            let qid = raw::tag(&way.tags, "wikidata");
            !mapped_member(way.id)
                && (qid.is_empty() || qid == identity)
                && way.nodes.read_ids().all(|n| {
                    data.nodes.contains_key(&n) && (n == start || !occupied.contains_key(&n))
                })
        };
        let candidates = directed(node);
        let named: Vec<_> = candidates
            .iter()
            .copied()
            .filter(|(way, _)| way.name_key.as_str() == name)
            .collect();
        let extension = if let [(way, end)] = named.as_slice() {
            if !extend_named || !can_add(way, node) {
                continue;
            }
            vec![(*way, *end)]
        } else if named.is_empty() {
            // Search only the directed, short unnamed connection. Competing
            // routes to the same name are left for review.
            let mut queue = vec![(
                node,
                0.0,
                Vec::<(&raw::RawWay, i64)>::new(),
                HashSet::from([node]),
            )];
            let mut solutions = Vec::new();
            let mut explored = 0;
            while let Some((start, length, path, seen)) = queue.pop() {
                explored += 1;
                if explored > 128 || solutions.len() > 1 {
                    break;
                }
                let candidates = directed(start);
                let named: Vec<_> = candidates
                    .iter()
                    .copied()
                    .filter(|(way, _)| way.name_key.as_str() == name)
                    .collect();
                for (way, end) in candidates {
                    if !can_add(way, start)
                        || way
                            .nodes
                            .read_ids()
                            .any(|id| id != start && seen.contains(&id))
                    {
                        continue;
                    }
                    if way.name_key.as_str() == name {
                        if !path.is_empty() {
                            let mut result = path.clone();
                            result.push((way, end));
                            solutions.push(result);
                        }
                    } else if named.is_empty() {
                        if let Some(distance) = gap_length(data, way, &geod)
                            .filter(|distance| length + distance <= MAX_UNNAMED_GAP_M)
                        {
                            let mut extended = path.clone();
                            extended.push((way, end));
                            let mut visited = seen.clone();
                            visited.extend(way.nodes.read_ids());
                            queue.push((end, length + distance, extended, visited));
                        }
                    }
                }
            }
            if explored > 128 || solutions.len() != 1 {
                continue;
            }
            solutions.pop().unwrap()
        } else {
            continue;
        };

        for (way, _) in &extension {
            mark(&mut occupied, way);
            repairs.push(Repair {
                way_id: way.id,
                relation_id,
                unnamed: way.name_key.is_empty(),
            });
        }
        // The shared endpoint of two accepted ways is now occupied twice.
        let (last, end) = extension.last().unwrap();
        frontier.push_back((*end, downstream, last.name_key.as_str(), true));
    }
    repairs
}

#[cfg(test)]
mod tests {
    use super::*;

    fn dataset(ways: &[(i64, [i64; 2], &str)], relation: Option<(i64, i64)>) -> pbf::Imported {
        let node_ids: BTreeSet<_> = ways.iter().flat_map(|(_, nodes, _)| *nodes).collect();
        pbf::Imported {
            nodes: node_ids
                .iter()
                .enumerate()
                .map(|(index, id)| {
                    (
                        *id,
                        Node {
                            id: *id,
                            lat: 51.0,
                            lon: 11.0 + index as f64 * 0.0001,
                        },
                    )
                })
                .collect(),
            ways: ways
                .iter()
                .map(|(id, nodes, name)| {
                    let mut tags = raw::Tags::from([("waterway".into(), "stream".into())]);
                    if !name.is_empty() {
                        tags.insert("name".into(), (*name).into());
                    }
                    (
                        *id,
                        raw::RawWay {
                            id: *id,
                            nodes: nodes.to_vec().into(),
                            tags: tags.into(),
                            name_key: name.to_lowercase().into(),
                        },
                    )
                })
                .collect(),
            relations: relation
                .into_iter()
                .map(|(id, member)| {
                    (
                        id,
                        raw::Relation {
                            id,
                            tags: raw::Tags::from([
                                ("type".into(), "waterway".into()),
                                ("waterway".into(), "stream".into()),
                                ("name".into(), "Wurmbach".into()),
                            ]),
                            members: vec![raw::Member {
                                kind: "way".into(),
                                r#ref: Some(member),
                                role: None,
                            }],
                        },
                    )
                })
                .collect(),
            order: Some(pbf::DatasetOrder {
                all_nodes_unordered: false,
                nodes: node_ids.into_iter().collect(),
                ways: ways.iter().map(|(id, _, _)| *id).collect(),
                relations: relation.iter().map(|(id, _)| *id).collect(),
            }),
            node_tags: HashMap::new(),
            tag_orders: None,
        }
    }

    fn findings(
        data: &pbf::Imported,
        graph: &graph::GraphResponse,
        identity: &str,
        path: &[i64],
    ) -> Value {
        let model = json!({"main_path": path, "mouth_node_id": path.first(),
                           "branches": [], "source_branches": [], "passages": []});
        crate::model_qa::build_native(
            data,
            &serde_json::to_value(graph).unwrap(),
            &model,
            identity,
            None,
        )
        .unwrap()["findings"]
            .clone()
    }

    #[test]
    fn barschenkulk_uses_one_identity_and_reports_only_partial_tags() {
        let mut data = dataset(
            &[
                (1134062277, [1, 2], "Barschenkulk"),
                (1148626803, [2, 3], "Barschenkulk"),
                (1148626802, [3, 4], "Barschenkulk"),
            ],
            None,
        );
        let qid = "Q142776010";
        let check = |data: &pbf::Imported, identity: &str, count: usize| {
            let graph = graph::build(data, identity, None).unwrap();
            assert_eq!(graph.main_way_ids.len(), 3);
            let qa = findings(data, &graph, identity, &[4, 3, 2, 1]);
            let errors: Vec<_> = qa
                .as_array()
                .unwrap()
                .iter()
                .filter(|f| f["code"] == "incomplete_waterway_wikidata")
                .collect();
            assert_eq!(errors.len(), count);
            if count > 0 {
                assert_eq!(
                    errors[0]["details"]["missing_way_ids"],
                    json!([1134062277, 1148626803])
                );
                assert_eq!(errors[0]["severity"], "error");
            }
        };
        check(&data, "W1134062277", 0);
        std::sync::Arc::make_mut(&mut data.ways.get_mut(&1148626802).unwrap().tags)
            .insert("wikidata".into(), qid.into());
        check(&data, qid, 1);
        let (groups, links) = raw::groups(
            |id| data.nodes.contains_key(id),
            &data.ways,
            &data.relations,
            None,
            true,
        );
        let groups: Vec<_> = groups.collect();
        assert_eq!(groups.len(), 1);
        assert_eq!(groups[0].id, qid);
        assert!(links
            .iter()
            .any(|(id, target)| *id == 1134062277 && target.as_ref() == qid));
        std::sync::Arc::make_mut(&mut data.ways.get_mut(&1134062277).unwrap().tags)
            .insert("wikidata".into(), "Q99".into());
        assert_eq!(
            graph::build(&data, qid, None).unwrap().main_way_ids.len(),
            1
        );
        for way in data.ways.values_mut() {
            std::sync::Arc::make_mut(&mut way.tags).insert("wikidata".into(), qid.into());
        }
        check(&data, qid, 0);
    }

    #[test]
    fn wurmbach_relation_recovers_omitted_ways_as_part_of_the_main_course() {
        let relation = 3860013;
        let data = dataset(
            &[
                (157538745, [690857109, 2392988559], "Wurmbach"),
                (697350903, [6549529303, 690857109], "Wurmbach"),
                (697350902, [6549529331, 6549529303], "Wurmbach"),
                (800000000, [2392988559, 1], "Bode"),
            ],
            Some((relation, 157538745)),
        );
        let graph = graph::build(&data, "R3860013", None).unwrap();
        assert_eq!(
            graph.main_way_ids,
            BTreeSet::from([157538745, 697350902, 697350903])
        );
        assert!(graph.main_edge_keys.contains(&[690857109, 6549529303]));
        let qa = findings(
            &data,
            &graph,
            "R3860013",
            &[2392988559, 690857109, 6549529303, 6549529331],
        );
        let incomplete: Vec<_> = qa
            .as_array()
            .unwrap()
            .iter()
            .filter(|f| f["code"] == "incomplete_waterway_relation")
            .collect();
        assert_eq!(incomplete.len(), 1);
        let finding = incomplete[0];
        assert_eq!(finding["severity"], "error");
        assert_eq!(finding["object_type"], "relation");
        assert_eq!(finding["osm_id"], relation);
        assert_eq!(finding["details"]["relation_ids"], json!([relation]));
        assert_eq!(finding["details"]["way_ids"], json!([697350902, 697350903]));
    }

    #[test]
    fn nesselbruch_like_gap_requires_a_unique_short_directed_route_back_to_the_name() {
        let ways = [
            (
                191621274,
                [2022042171, 2022042180],
                "Bach aus dem Nesselbruch",
            ),
            (
                257241245,
                [2628370442, 2022042171],
                "Bach aus dem Nesselbruch",
            ),
            (257241252, [2628370440, 2628370442], ""),
            (257241253, [2628370434, 2628370440], ""),
            (
                1165120364,
                [10837392656, 2628370434],
                "Bach aus dem Nesselbruch",
            ),
            (1165120363, [20, 10837392656], "Bach aus dem Nesselbruch"),
            (257241251, [10837392662, 2628370434], ""),
        ];
        let identity = "W191621274";
        let data = dataset(&ways, None);
        let graph = graph::build(&data, identity, None).unwrap();
        assert_eq!(
            graph.main_way_ids,
            BTreeSet::from([191621274, 257241245, 257241252, 257241253, 1165120364, 1165120363])
        );
        let qa = findings(
            &data,
            &graph,
            identity,
            &[
                2022042180,
                2022042171,
                2628370442,
                2628370440,
                2628370434,
                10837392656,
                20,
            ],
        );
        assert_eq!(
            qa.as_array()
                .unwrap()
                .iter()
                .filter(|f| f["code"] == "unnamed_waterway_gap")
                .count(),
            2
        );

        let mut ambiguous = ways.to_vec();
        ambiguous.push((1165120365, [30, 2628370434], "Bach aus dem Nesselbruch"));
        let mut far = dataset(&ways, None);
        far.nodes.get_mut(&2628370440).unwrap().lon += 0.01;
        let mut reversed = ways;
        reversed[3].1.reverse();
        for data in [dataset(&ambiguous, None), far, dataset(&reversed, None)] {
            let graph = graph::build(&data, identity, None).unwrap();
            assert_eq!(graph.main_way_ids, BTreeSet::from([191621274, 257241245]));
        }
    }
}
