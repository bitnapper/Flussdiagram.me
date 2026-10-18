//! Patch the published model file without transferring its complete contents.
use serde::de::{MapAccess, Visitor};
use serde::Deserialize;
use serde_json::{json, value::RawValue, Value};
use std::io::Read;

struct RawObject<'a>(Vec<(String, &'a RawValue)>);
impl<'de> Deserialize<'de> for RawObject<'de> {
    fn deserialize<D: serde::Deserializer<'de>>(d: D) -> Result<Self, D::Error> {
        struct ObjectVisitor;
        impl<'de> Visitor<'de> for ObjectVisitor {
            type Value = RawObject<'de>;
            fn expecting(&self, f: &mut std::fmt::Formatter) -> std::fmt::Result {
                f.write_str("a JSON object")
            }
            fn visit_map<A: MapAccess<'de>>(self, mut map: A) -> Result<Self::Value, A::Error> {
                let mut fields = Vec::new();
                while let Some(pair) = map.next_entry()? {
                    fields.push(pair);
                }
                Ok(RawObject(fields))
            }
        }
        d.deserialize_map(ObjectVisitor)
    }
}
#[derive(Clone)]
enum Node {
    Object(Vec<(String, Node)>),
    Array(Vec<Node>),
    Scalar(String),
}
impl Node {
    fn parse(raw: &RawValue) -> Result<Self, String> {
        let text = raw.get();
        Ok(match text.as_bytes()[0] {
            b'{' => {
                let raw: RawObject<'_> = serde_json::from_str(text).map_err(|e| e.to_string())?;
                let mut node = Self::Object(Vec::new());
                for (key, value) in raw.0 {
                    node.set(key, Self::parse(value)?)?;
                }
                node
            }
            b'[' => {
                let values: Vec<&RawValue> =
                    serde_json::from_str(text).map_err(|e| e.to_string())?;
                Self::Array(
                    values
                        .into_iter()
                        .map(Self::parse)
                        .collect::<Result<_, _>>()?,
                )
            }
            _ => {
                let mut encoded = String::new();
                crate::artifact_json::encode_raw(raw, &mut encoded)?;
                Self::Scalar(encoded)
            }
        })
    }
    fn get(&self, key: &str) -> Option<&Self> {
        match self {
            Self::Object(fields) => fields.iter().find(|(k, _)| k == key).map(|(_, v)| v),
            _ => None,
        }
    }
    fn get_mut(&mut self, key: &str) -> Option<&mut Self> {
        match self {
            Self::Object(fields) => fields.iter_mut().find(|(k, _)| k == key).map(|(_, v)| v),
            _ => None,
        }
    }
    fn set(&mut self, key: String, value: Self) -> Result<(), String> {
        let Self::Object(fields) = self else {
            return Err("area JSON requires an object".into());
        };
        if let Some((_, old)) = fields.iter_mut().find(|(k, _)| *k == key) {
            *old = value;
        } else {
            fields.push((key, value));
        }
        Ok(())
    }
    fn array(&self) -> Result<&[Self], String> {
        match self {
            Self::Array(values) => Ok(values),
            _ => Err("area JSON requires an array".into()),
        }
    }
    fn encode(&self) -> String {
        match self {
            Self::Object(fields) => crate::artifact_json::named_raw(
                fields.iter().map(|(k, v)| (k.as_str(), v.encode())),
            ),
            Self::Array(values) => format!(
                "[{}]",
                values
                    .iter()
                    .map(Self::encode)
                    .collect::<Vec<_>>()
                    .join(",")
            ),
            Self::Scalar(text) => text.clone(),
        }
    }
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    schema_version: u32,
    river_id: String,
    input_path: std::path::PathBuf,
    output_path: std::path::PathBuf,
    input_limit_bytes: u64,
    areas_json: String,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Areas<'a> {
    #[serde(borrow)]
    traversed_areas: &'a RawValue,
    #[serde(borrow)]
    junction_areas: Vec<&'a RawValue>,
}
pub fn run() -> Result<Value, String> {
    let r: Request = crate::worker_protocol::read_request().map_err(|e| e.to_string())?;
    if r.schema_version != 98
        || r.river_id.is_empty()
        || r.river_id.len() > 256
        || r.input_limit_bytes == 0
        || r.input_limit_bytes == u64::MAX
        || r.input_path == r.output_path
    {
        return Err("invalid area JSON request".into());
    }
    let mut content = String::new();
    std::fs::File::open(&r.input_path)
        .map_err(|e| e.to_string())?
        .take(r.input_limit_bytes + 1)
        .read_to_string(&mut content)
        .map_err(|e| e.to_string())?;
    if content.len() as u64 > r.input_limit_bytes {
        return Err("area JSON input byte limit exceeded".into());
    }
    let raw: &RawValue = serde_json::from_str(&content).map_err(|e| e.to_string())?;
    let mut model = Node::parse(raw)?;
    let id = if r.river_id.starts_with(['R', 'W']) {
        "river_id"
    } else {
        "wikidata_id"
    };
    let expected = Node::Scalar(serde_json::to_string(&r.river_id).map_err(|e| e.to_string())?);
    if model.get(id).map(Node::encode) != Some(expected.encode())
        || (id == "river_id" && model.get("wikidata_id").map(Node::encode) != Some("null".into()))
    {
        return Err("area JSON river identity mismatch".into());
    }
    let areas: Areas<'_> = serde_json::from_str(&r.areas_json).map_err(|e| e.to_string())?;
    let traversed = Node::parse(areas.traversed_areas)?;
    traversed.array()?;
    let junctions = areas
        .junction_areas
        .into_iter()
        .map(|v| {
            let n = Node::parse(v)?;
            n.array()?;
            Ok(n)
        })
        .collect::<Result<Vec<_>, String>>()?;
    if model.get("metadata").is_none() {
        model.set("metadata".into(), Node::Object(Vec::new()))?;
    }
    model
        .get_mut("metadata")
        .unwrap()
        .set("traversed_areas".into(), traversed)?;
    match model.get_mut("branches") {
        Some(Node::Array(branches)) if branches.len() == junctions.len() => {
            for (branch, areas) in branches.iter_mut().zip(junctions) {
                branch.set("junction_areas".into(), areas)?;
            }
        }
        None if junctions.is_empty() => {}
        _ => return Err("area JSON branch count or type mismatch".into()),
    }
    let encoded = model.encode();
    crate::artifact_json::write(&r.output_path, &encoded)?;
    Ok(
        json!({"schema_version":98,"river_id":r.river_id,"output_path":r.output_path,"bytes":encoded.len()}),
    )
}
