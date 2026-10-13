//! Boundary polygon assembly and exact GEOS area membership.
use crate::geos::{Context, Geometry};
use serde::Deserialize;
use serde_json::{json, Value};
use std::collections::{HashMap, HashSet};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Node {
    id: i64,
    lon: f64,
    lat: f64,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Way {
    key: i64,
    id: i64,
    nodes: Vec<i64>,
    tags: HashMap<String, String>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Member {
    object_type: Option<String>,
    reference: Option<Value>,
    role: Option<String>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Relation {
    id: i64,
    tags: HashMap<String, String>,
    members: Vec<Member>,
}
fn member_id(member: &Member) -> Result<i64, String> {
    match member.reference.as_ref() {
        Some(Value::Number(n)) => n
            .as_i64()
            .or_else(|| {
                n.as_f64()
                    .filter(|n| n.is_finite() && *n >= i64::MIN as f64 && *n < 9223372036854775808.)
                    .map(|n| n.trunc() as i64)
            })
            .ok_or_else(|| "invalid area member reference".into()),
        Some(Value::String(s)) => s
            .trim()
            .parse()
            .map_err(|_| "invalid area member reference".into()),
        Some(Value::Bool(b)) => Ok(i64::from(*b)),
        _ => Err("missing area member reference".into()),
    }
}
#[derive(Deserialize, PartialEq)]
#[serde(rename_all = "snake_case")]
enum Mode {
    Index,
    Intersect,
    Point,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    schema_version: u32,
    geos_library: String,
    geos_version: String,
    nodes: Vec<Node>,
    ways: Vec<Way>,
    relations: Vec<Relation>,
    mode: Mode,
    coordinates: Vec<[f64; 2]>,
}
fn category(tags: &HashMap<String, String>) -> Option<&'static str> {
    match tags.get("boundary").map(String::as_str) {
        Some("administrative")
            if !matches!(
                tags.get("admin_level").map(String::as_str),
                None | Some("2" | "4")
            ) =>
        {
            Some("administrative")
        }
        Some("national_park" | "protected_area") => Some("protected"),
        _ => None,
    }
}
fn rings<'a>(
    context: &'a Context,
    nodes: &HashMap<i64, [f64; 2]>,
    ways: &[Option<&Way>],
) -> Result<Option<Geometry<'a>>, String> {
    let mut lines = Vec::new();
    for way in ways {
        let Some(way) = way else { return Ok(None) };
        if way.nodes.len() < 2 {
            return Ok(None);
        }
        let Some(coords) = way
            .nodes
            .iter()
            .map(|n| nodes.get(n).copied())
            .collect::<Option<Vec<_>>>()
        else {
            return Ok(None);
        };
        lines.push(context.line(&coords)?);
    }
    Ok(Some(context.polygonize(&lines)?))
}
fn record(kind: &str, id: i64, tags: &HashMap<String, String>, category: &str) -> Value {
    json!({"object_type":kind,"osm_id":id,"category":category,"name":tags.get("name"),
        "wikidata_id":tags.get("wikidata"),"admin_level":tags.get("admin_level"),"boundary":tags.get("boundary")})
}
fn build(r: Request) -> Result<Value, String> {
    if r.schema_version != 44 {
        return Err("invalid area schema".into());
    }
    let context = Context::new(&r.geos_library, &r.geos_version)?;
    let mut nodes = HashMap::new();
    for n in &r.nodes {
        if !n.lon.is_finite() || !n.lat.is_finite() || nodes.insert(n.id, [n.lon, n.lat]).is_some()
        {
            return Err("invalid area node".into());
        }
    }
    let mut ways = HashMap::new();
    for w in &r.ways {
        if ways.insert(w.key, w).is_some() {
            return Err("duplicate area way".into());
        }
    }
    let mut relation_ways = HashSet::new();
    let mut areas = Vec::new();
    for rel in &r.relations {
        let Some(cat) = category(&rel.tags) else {
            continue;
        };
        for m in &rel.members {
            if m.object_type.as_deref() == Some("way") {
                relation_ways.insert(member_id(m)?);
            }
        }
        if rel
            .members
            .iter()
            .any(|m| m.object_type.as_deref() != Some("way"))
        {
            continue;
        }
        let mut outer = Vec::new();
        let mut inner = Vec::new();
        for m in &rel.members {
            let role = m
                .role
                .as_deref()
                .filter(|s| !s.is_empty())
                .unwrap_or("outer");
            let group = match role {
                "outer" => &mut outer,
                "inner" => &mut inner,
                _ => continue,
            };
            group.push(ways.get(&member_id(m)?).copied());
        }
        if outer.is_empty() {
            continue;
        }
        let Some(outer) = rings(&context, &nodes, &outer)? else {
            continue;
        };
        if outer.empty()? {
            continue;
        }
        let Some(inner) = rings(&context, &nodes, &inner)? else {
            continue;
        };
        let mut polygon = outer.union()?;
        if !inner.empty()? {
            polygon = polygon.difference(&inner.union()?)?
        }
        if polygon.valid()? && !polygon.empty()? {
            areas.push((record("relation", rel.id, &rel.tags, cat), polygon));
        }
    }
    for way in &r.ways {
        let Some(cat) = category(&way.tags) else {
            continue;
        };
        if relation_ways.contains(&way.id) {
            continue;
        }
        let Some(rings) = rings(&context, &nodes, &[Some(way)])? else {
            continue;
        };
        if rings.empty()? || way.nodes.first() != way.nodes.last() {
            continue;
        }
        let polygon = rings.union()?;
        if polygon.valid()? && !polygon.empty()? {
            areas.push((record("way", way.id, &way.tags, cat), polygon));
        }
    }
    let mut result = Vec::new();
    let target = match r.mode {
        Mode::Index => None,
        Mode::Intersect if r.coordinates.len() < 2 => {
            return Ok(json!({"schema_version":1,"areas":[]}))
        }
        Mode::Intersect => Some(context.line(&r.coordinates)?),
        Mode::Point if r.coordinates.is_empty() => {
            return Ok(json!({"schema_version":1,"areas":[]}))
        }
        Mode::Point if r.coordinates.len() == 1 => Some(context.point(r.coordinates[0])?),
        Mode::Point => return Err("area point requires one coordinate".into()),
    };
    for (mut area, polygon) in areas {
        if let Some(target) = &target {
            let a = polygon.bounds()?;
            let b = target.bounds()?;
            if a[0] > b[2] || b[0] > a[2] || a[1] > b[3] || b[1] > a[3] {
                continue;
            }
            if r.mode == Mode::Intersect {
                if polygon
                    .intersection(target)?
                    .difference(&polygon.boundary()?)?
                    .length()?
                    <= 0.
                {
                    continue;
                }
            } else {
                if !polygon.covers(target)? {
                    continue;
                }
                area["match"] = json!(if polygon.contains(target)? {
                    "interior"
                } else {
                    "boundary"
                });
            }
        }
        result.push(area);
    }
    if r.mode != Mode::Index {
        result.sort_by(|a, b| {
            for key in ["category", "admin_level", "name", "object_type"] {
                let cmp = a[key]
                    .as_str()
                    .unwrap_or("")
                    .cmp(b[key].as_str().unwrap_or(""));
                if !cmp.is_eq() {
                    return cmp;
                }
            }
            a["osm_id"].as_i64().cmp(&b["osm_id"].as_i64())
        });
    }
    Ok(json!({"schema_version":1,"areas":result}))
}
pub fn run() -> Result<Value, String> {
    let request: Request =
        serde_json::from_reader(std::io::stdin().lock()).map_err(|e| e.to_string())?;
    build(request)
}
