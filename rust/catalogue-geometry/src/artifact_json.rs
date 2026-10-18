//! Compact UTF-8 JSON with the established Python float spelling and field order.
use serde::de::{EnumAccess, MapAccess, VariantAccess, Visitor};
use serde::Deserialize;
use serde_json::{json, Value};
#[derive(Deserialize)]
#[serde(
    tag = "type",
    content = "value",
    rename_all = "snake_case",
    deny_unknown_fields
)]
pub(crate) enum Ordered {
    Null,
    Bool(bool),
    Int(String),
    Float(f64),
    String(String),
    Array(Vec<Ordered>),
    Object(Vec<(Ordered, Ordered)>),
}
impl Ordered {
    fn scalar(&self) -> Result<String, String> {
        match self {
            Self::Null => Ok("null".into()),
            Self::Bool(v) => Ok(v.to_string()),
            Self::Int(v) => {
                let digits = v.strip_prefix('-').unwrap_or(v);
                if digits.is_empty()
                    || !digits.bytes().all(|c| c.is_ascii_digit())
                    || digits.len() > 1 && digits.starts_with('0')
                    || v == "-0"
                {
                    return Err("invalid ordered JSON integer".into());
                }
                Ok(v.clone())
            }
            Self::Float(v) if v.is_finite() => {
                Ok(number(&serde_json::Number::from_f64(*v).unwrap()))
            }
            Self::String(v) => Ok(v.clone()),
            _ => Err("invalid ordered JSON scalar or key".into()),
        }
    }
    pub(crate) fn encode(&self) -> Result<String, String> {
        match self {
            Self::String(v) => serde_json::to_string(v).map_err(|e| e.to_string()),
            Self::Array(values) => Ok(format!(
                "[{}]",
                values
                    .iter()
                    .map(Self::encode)
                    .collect::<Result<Vec<_>, _>>()?
                    .join(",")
            )),
            Self::Object(values) => Ok(format!(
                "{{{}}}",
                values
                    .iter()
                    .map(|(key, value)| {
                        Ok(format!(
                            "{}:{}",
                            serde_json::to_string(&key.scalar()?).map_err(|e| e.to_string())?,
                            value.encode()?
                        ))
                    })
                    .collect::<Result<Vec<_>, String>>()?
                    .join(",")
            )),
            _ => self.scalar(),
        }
    }
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct OrderedRequest {
    schema_version: u32,
    value: Ordered,
    output_path: std::path::PathBuf,
    newline: bool,
}
/// A smaller wire envelope deserializes directly into the established tree.
struct Compact(Ordered);
impl<'de> Deserialize<'de> for Compact {
    fn deserialize<D: serde::Deserializer<'de>>(deserializer: D) -> Result<Self, D::Error> {
        struct CompactVisitor;
        impl<'de> Visitor<'de> for CompactVisitor {
            type Value = Compact;
            fn expecting(&self, f: &mut std::fmt::Formatter) -> std::fmt::Result {
                f.write_str("a compact ordered JSON value")
            }
            fn visit_enum<A: EnumAccess<'de>>(self, access: A) -> Result<Compact, A::Error> {
                let (tag, value) = access.variant::<String>()?;
                let result = match tag.as_str() {
                    "n" => {
                        value.unit_variant()?;
                        Ordered::Null
                    }
                    "b" => Ordered::Bool(value.newtype_variant()?),
                    "i" => Ordered::Int(value.newtype_variant()?),
                    "f" => Ordered::Float(value.newtype_variant()?),
                    "s" => Ordered::String(value.newtype_variant()?),
                    "a" => Ordered::Array(
                        value
                            .newtype_variant::<Vec<Compact>>()?
                            .into_iter()
                            .map(|v| v.0)
                            .collect(),
                    ),
                    "o" => Ordered::Object(
                        value
                            .newtype_variant::<Vec<(Compact, Compact)>>()?
                            .into_iter()
                            .map(|(k, v)| (k.0, v.0))
                            .collect(),
                    ),
                    _ => {
                        return Err(serde::de::Error::unknown_variant(
                            &tag,
                            &["n", "b", "i", "f", "s", "a", "o"],
                        ))
                    }
                };
                Ok(Compact(result))
            }
        }
        deserializer.deserialize_enum(
            "CompactOrdered",
            &["n", "b", "i", "f", "s", "a", "o"],
            CompactVisitor,
        )
    }
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct CompactRequest {
    schema_version: u32,
    value: Compact,
    output_path: std::path::PathBuf,
    newline: bool,
}
pub fn run_compact_ordered() -> Result<Value, String> {
    let request: CompactRequest =
        crate::worker_protocol::read_request().map_err(|e| e.to_string())?;
    if request.schema_version != 83 {
        return Err("invalid compact ordered JSON schema".into());
    }
    write_ordered(request.value.0, &request.output_path, request.newline)
}
/// JSON text protects object order and integer lexemes from the worker envelope.
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct RawRequest {
    schema_version: u32,
    json: String,
    output_path: std::path::PathBuf,
    newline: bool,
}
struct RawObject<'a>(Vec<(String, &'a serde_json::value::RawValue)>);
impl<'de> Deserialize<'de> for RawObject<'de> {
    fn deserialize<D: serde::Deserializer<'de>>(deserializer: D) -> Result<Self, D::Error> {
        struct ObjectVisitor;
        impl<'de> Visitor<'de> for ObjectVisitor {
            type Value = RawObject<'de>;
            fn expecting(&self, f: &mut std::fmt::Formatter) -> std::fmt::Result {
                f.write_str("an ordered JSON object")
            }
            fn visit_map<A: MapAccess<'de>>(self, mut map: A) -> Result<Self::Value, A::Error> {
                let mut fields = Vec::new();
                while let Some(pair) = map.next_entry()? {
                    fields.push(pair);
                }
                Ok(RawObject(fields))
            }
        }
        deserializer.deserialize_map(ObjectVisitor)
    }
}
/// Re-encode into one output buffer without constructing a typed value tree.
/// RawValue preserves unbounded integer tokens and duplicate object members.
pub(crate) fn encode_raw(
    raw: &serde_json::value::RawValue,
    out: &mut String,
) -> Result<(), String> {
    let text = raw.get();
    match text.as_bytes()[0] {
        b'{' => {
            let fields: RawObject<'_> = serde_json::from_str(text).map_err(|e| e.to_string())?;
            out.push('{');
            for (i, (key, value)) in fields.0.into_iter().enumerate() {
                if i > 0 {
                    out.push(',');
                }
                out.push_str(&serde_json::to_string(&key).map_err(|e| e.to_string())?);
                out.push(':');
                encode_raw(value, out)?;
            }
            out.push('}');
        }
        b'[' => {
            let values: Vec<&serde_json::value::RawValue> =
                serde_json::from_str(text).map_err(|e| e.to_string())?;
            out.push('[');
            for (i, value) in values.into_iter().enumerate() {
                if i > 0 {
                    out.push(',');
                }
                encode_raw(value, out)?;
            }
            out.push(']');
        }
        b'"' => {
            let value: String = serde_json::from_str(text).map_err(|e| e.to_string())?;
            out.push_str(&serde_json::to_string(&value).map_err(|e| e.to_string())?);
        }
        b'n' | b't' | b'f' => out.push_str(text),
        _ if text.contains(['.', 'e', 'E']) => {
            let value: f64 = serde_json::from_str(text).map_err(|e| e.to_string())?;
            let value = serde_json::Number::from_f64(value).ok_or("non-finite JSON number")?;
            out.push_str(&number(&value));
        }
        _ => out.push_str(if text == "-0" { "0" } else { text }),
    }
    Ok(())
}
pub fn run_raw_ordered() -> Result<Value, String> {
    let request: RawRequest = crate::worker_protocol::read_request().map_err(|e| e.to_string())?;
    if request.schema_version != 84 {
        return Err("invalid raw ordered JSON schema".into());
    }
    let raw: &serde_json::value::RawValue =
        serde_json::from_str(&request.json).map_err(|e| e.to_string())?;
    let mut content = String::with_capacity(request.json.len() + usize::from(request.newline));
    encode_raw(raw, &mut content)?;
    if request.newline {
        content.push('\n');
    }
    write(&request.output_path, &content)?;
    Ok(json!({"schema_version":1,"bytes":content.len()}))
}
pub fn run_ordered() -> Result<Value, String> {
    let request: OrderedRequest =
        crate::worker_protocol::read_request().map_err(|e| e.to_string())?;
    if request.schema_version != 52 {
        return Err("invalid ordered JSON schema".into());
    }
    write_ordered(request.value, &request.output_path, request.newline)
}
fn write_ordered(value: Ordered, path: &std::path::Path, newline: bool) -> Result<Value, String> {
    let mut content = value.encode()?;
    if newline {
        content.push('\n');
    }
    write(path, &content)?;
    Ok(json!({"schema_version":1,"bytes":content.len()}))
}
pub(crate) fn number(number: &serde_json::Number) -> String {
    if !number.is_f64() {
        return number.to_string();
    }
    let raw = number.to_string();
    let (sign, raw) = raw
        .strip_prefix('-')
        .map_or(("", raw.as_str()), |s| ("-", s));
    let (mantissa, explicit) = raw.split_once('e').map_or((raw, 0), |(a, b)| {
        (a, b.parse::<i32>().expect("finite float exponent"))
    });
    let decimal = mantissa.find('.').unwrap_or(mantissa.len());
    let digits: String = mantissa.chars().filter(|c| *c != '.').collect();
    let Some(first) = digits.find(|c: char| c != '0') else {
        return format!("{sign}0.0");
    };
    let exponent = explicit + decimal as i32 - first as i32 - 1;
    let digits = digits[first..].trim_end_matches('0');
    if !(-4..16).contains(&exponent) {
        let tail = if digits.len() > 1 {
            format!(".{}", &digits[1..])
        } else {
            String::new()
        };
        return format!(
            "{sign}{}{tail}e{}{:02}",
            &digits[..1],
            if exponent < 0 { "-" } else { "+" },
            exponent.abs()
        );
    }
    let point = exponent + 1;
    if point <= 0 {
        format!("{sign}0.{}{}", "0".repeat((-point) as usize), digits)
    } else if point as usize >= digits.len() {
        format!(
            "{sign}{digits}{}.0",
            "0".repeat(point as usize - digits.len())
        )
    } else {
        format!(
            "{sign}{}.{}",
            &digits[..point as usize],
            &digits[point as usize..]
        )
    }
}
pub(crate) fn encode(value: &Value) -> String {
    match value {
        Value::Null => "null".into(),
        Value::Bool(v) => v.to_string(),
        Value::Number(v) => number(v),
        Value::String(s) => serde_json::to_string(s).expect("UTF-8 string JSON"),
        Value::Array(a) => format!("[{}]", a.iter().map(encode).collect::<Vec<_>>().join(",")),
        Value::Object(o) => object(o.iter().map(|(k, v)| (k.as_str(), v))),
    }
}
pub(crate) fn object<'a>(fields: impl IntoIterator<Item = (&'a str, &'a Value)>) -> String {
    format!(
        "{{{}}}",
        fields
            .into_iter()
            .map(|(key, value)| format!(
                "{}:{}",
                serde_json::to_string(key).expect("UTF-8 key JSON"),
                encode(value)
            ))
            .collect::<Vec<_>>()
            .join(",")
    )
}
pub(crate) fn named_raw<'a>(fields: impl IntoIterator<Item = (&'a str, String)>) -> String {
    format!(
        "{{{}}}",
        fields
            .into_iter()
            .map(|(key, value)| format!(
                "{}:{value}",
                serde_json::to_string(key).expect("UTF-8 key JSON")
            ))
            .collect::<Vec<_>>()
            .join(",")
    )
}
pub(crate) fn write(path: &std::path::Path, content: &str) -> Result<(), String> {
    if let Some(parent) = path.parent().filter(|p| !p.as_os_str().is_empty()) {
        std::fs::create_dir_all(parent).map_err(|e| e.to_string())?;
    }
    std::fs::write(path, content).map_err(|e| e.to_string())
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    schema_version: u32,
    value: Value,
}
pub fn run() -> Result<Value, String> {
    let request: Request = crate::worker_protocol::read_request().map_err(|e| e.to_string())?;
    if request.schema_version != 49 {
        return Err("invalid artifact JSON schema".into());
    }
    Ok(json!({"schema_version":1,"json":encode(&request.value)}))
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn raw_json_preserves_duplicate_members_and_integer_tokens() {
        let raw = serde_json::from_str(
            r#"{"z":[123456789012345678901234567890,1E-5,-0.00],"a":null,"z":true}"#,
        )
        .unwrap();
        let mut out = String::new();
        encode_raw(raw, &mut out).unwrap();
        assert_eq!(
            out,
            r#"{"z":[123456789012345678901234567890,1e-05,-0.0],"a":null,"z":true}"#
        );
    }
    #[test]
    fn raw_json_rejects_overflow_and_invalid_unicode() {
        for text in [r#"[1e400]"#, r#"{"x":"\ud800"}"#] {
            let raw = serde_json::from_str(text).unwrap();
            assert!(encode_raw(raw, &mut String::new()).is_err());
        }
    }
    #[test]
    fn compact_tree_keeps_order_and_numeric_types() {
        let wire = json!({"o":[[{"s":"z"},{"a":["n",{"b":true},{"i":"123456789012345678901234567890"}]}],
            [{"s":"a"},{"f":-0.0}]]});
        let compact: Compact = serde_json::from_value(wire).unwrap();
        assert_eq!(
            compact.0.encode().unwrap(),
            "{\"z\":[null,true,123456789012345678901234567890],\"a\":-0.0}"
        );
    }
    #[test]
    fn compact_tree_rejects_bad_tags_and_shapes() {
        for value in [
            json!({"unknown":1}),
            json!({"i":1}),
            json!({"b":"true"}),
            json!({"a":false}),
            json!({"o":[["n"]]}),
            json!({"i":"1","f":1.}),
        ] {
            assert!(serde_json::from_value::<Compact>(value).is_err());
        }
        let bad_integer: Compact = serde_json::from_value(json!({"i":"01"})).unwrap();
        assert!(bad_integer.0.encode().is_err());
    }
    #[test]
    fn float_notation_and_signed_zero() {
        for (value, expected) in [
            (0., "0.0"),
            (-0., "-0.0"),
            (1., "1.0"),
            (1e-4, "0.0001"),
            (1e-5, "1e-05"),
            (1e16, "1e+16"),
            (1e15, "1000000000000000.0"),
        ] {
            assert_eq!(encode(&json!(value)), expected);
        }
    }
}
