//! Ordered transitive overlap grouping, with an auditable merge plan.
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::collections::HashSet;
use std::io::{self, BufReader};
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    schema_version: u32,
    candidate_nodes: Vec<Vec<i64>>,
}
#[derive(Serialize)]
struct Step {
    target: Option<usize>,
    merged: Vec<usize>,
}
#[derive(Serialize)]
struct Group {
    candidate_indices: Vec<usize>,
    node_ids: Vec<i64>,
}
#[derive(Serialize)]
struct Response {
    schema_version: u32,
    steps: Vec<Step>,
    groups: Vec<Group>,
}
fn build(r: Request) -> Result<Response, String> {
    if r.schema_version != 27 {
        return Err("invalid side grouping schema".into());
    }
    let mut groups: Vec<(Vec<usize>, HashSet<i64>)> = vec![];
    let mut steps = vec![];
    for (position, nodes) in r.candidate_nodes.into_iter().enumerate() {
        let nodes: HashSet<_> = nodes.into_iter().collect();
        let matches: Vec<_> = groups
            .iter()
            .enumerate()
            .filter(|(_, g)| !nodes.is_disjoint(&g.1))
            .map(|(i, _)| i)
            .collect();
        if let Some(&target) = matches.first() {
            let merged: Vec<_> = matches[1..].iter().rev().copied().collect();
            groups[target].0.push(position);
            groups[target].1.extend(nodes);
            for &index in &merged {
                let removed = groups.remove(index);
                groups[target].0.extend(removed.0);
                groups[target].1.extend(removed.1);
            }
            steps.push(Step {
                target: Some(target),
                merged,
            });
        } else {
            groups.push((vec![position], nodes));
            steps.push(Step {
                target: None,
                merged: vec![],
            });
        }
    }
    let groups = groups
        .into_iter()
        .map(|(candidate_indices, nodes)| {
            let mut node_ids: Vec<_> = nodes.into_iter().collect();
            node_ids.sort_unstable();
            Group {
                candidate_indices,
                node_ids,
            }
        })
        .collect();
    Ok(Response {
        schema_version: 1,
        steps,
        groups,
    })
}
pub fn run() -> Result<Value, String> {
    let r = serde_json::from_reader(BufReader::new(io::stdin())).map_err(|e| e.to_string())?;
    serde_json::to_value(build(r)?).map_err(|e| e.to_string())
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn bridge_merges_in_reverse_group_order() {
        let result = build(Request {
            schema_version: 27,
            candidate_nodes: vec![vec![1], vec![2], vec![3], vec![1, 2, 3]],
        })
        .unwrap();
        assert_eq!(result.groups.len(), 1);
        assert_eq!(result.groups[0].candidate_indices, vec![0, 3, 2, 1]);
        assert_eq!(result.steps[3].merged, vec![2, 1]);
    }
    #[test]
    fn empty_and_duplicate_candidates_keep_their_positions() {
        let result = build(Request {
            schema_version: 27,
            candidate_nodes: vec![vec![], vec![], vec![1, 1], vec![1]],
        })
        .unwrap();
        assert_eq!(
            result
                .groups
                .iter()
                .map(|g| g.candidate_indices.clone())
                .collect::<Vec<_>>(),
            vec![vec![0], vec![1], vec![2, 3]]
        );
    }
}
