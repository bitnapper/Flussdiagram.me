//! Ordered import of already acquired OSM data without coordinate quantization.
use crate::{pbf, raw, Node};
use serde::Deserialize;
use std::collections::{HashMap, HashSet};
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct InputNode {
    id: i64,
    lon: f64,
    lat: f64,
    tags: raw::Tags,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct InputWay {
    id: i64,
    nodes: Vec<i64>,
    tags: raw::Tags,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Input {
    schema_version: u32,
    nodes: Vec<InputNode>,
    ways: Vec<InputWay>,
    relations: Vec<raw::Relation>,
    casefold: HashMap<char, String>,
    whitespace: String,
}
impl Input {
    pub(crate) fn read(self) -> Result<pbf::Imported, String> {
        if self.schema_version != 82 {
            return Err("dataset import requires schema_version 82".into());
        }
        let mut data = pbf::Imported {
            nodes: Default::default(),
            ways: Default::default(),
            relations: HashMap::new(),
            node_tags: HashMap::new(),
            tag_orders: None,
            order: Some(pbf::DatasetOrder::default()),
        };
        let order = data.order.as_mut().unwrap();
        let spaces: HashSet<_> = self.whitespace.chars().collect();
        for n in self.nodes {
            if !n.lon.is_finite() || !n.lat.is_finite() || data.nodes.contains_key(&n.id) {
                return Err("invalid or duplicate imported node".into());
            }
            order.nodes.push(n.id);
            if !n.tags.is_empty() {
                data.node_tags.insert(n.id, n.tags);
            }
            data.nodes.insert(
                n.id,
                Node {
                    id: n.id,
                    lon: n.lon,
                    lat: n.lat,
                },
            );
        }
        for w in self.ways {
            if data.ways.contains_key(&w.id) {
                return Err("duplicate imported Way".into());
            }
            let name_key = pbf::normalize(raw::tag(&w.tags, "name"), &self.casefold, &spaces);
            order.ways.push(w.id);
            data.ways.insert(
                w.id,
                raw::RawWay {
                    id: w.id,
                    nodes: w.nodes.into(),
                    tags: w.tags.into(),
                    name_key: name_key.into(),
                },
            );
        }
        for r in self.relations {
            if data.relations.contains_key(&r.id) {
                return Err("duplicate imported relation".into());
            }
            order.relations.push(r.id);
            data.relations.insert(r.id, r);
        }
        Ok(data)
    }
}
