//! Compact UTF-8 JSON with the established Python float spelling and field order.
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
pub fn run_ordered() -> Result<Value, String> {
    let request: OrderedRequest =
        serde_json::from_reader(std::io::stdin().lock()).map_err(|e| e.to_string())?;
    if request.schema_version != 52 {
        return Err("invalid ordered JSON schema".into());
    }
    let mut content = request.value.encode()?;
    if request.newline {
        content.push('\n');
    }
    write(&request.output_path, &content)?;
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
    let request: Request =
        serde_json::from_reader(std::io::stdin().lock()).map_err(|e| e.to_string())?;
    if request.schema_version != 49 {
        return Err("invalid artifact JSON schema".into());
    }
    Ok(json!({"schema_version":1,"json":encode(&request.value)}))
}
#[cfg(test)]
mod tests {
    use super::*;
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
