//! Merge a model checkpoint with publication results without retaining all
//! river records. The on-disk report and optional CLI view have separate spools.
use super::*;
use serde::de::{DeserializeSeed, Error, MapAccess, SeqAccess, Visitor};
use std::io::Seek;

pub(super) struct Report {
    pub fields: Value,
    pub successful: usize,
    pub river_ids: Vec<String>,
    pub errors: usize,
    rows: cache::RiverRows,
    cli: Option<(bool, cache::RiverRows)>,
    reuse: bool,
}

impl Report {
    pub(super) fn read(
        path: &Path,
        digest: &str,
        cli: Option<bool>,
        reuse: bool,
    ) -> Result<Self, String> {
        let root = path.parent().ok_or("missing report directory")?;
        let mut report = Self {
            fields: json!({}),
            successful: 0,
            river_ids: Vec::new(),
            errors: 0,
            rows: cache::RiverRows::new(root)?,
            cli: cli
                .map(|timings| cache::RiverRows::new(root).map(|rows| (timings, rows)))
                .transpose()?,
            reuse,
        };
        processes::verified_read(path, digest, |reader| {
            use serde::Deserializer;
            let mut parser = serde_json::Deserializer::from_reader(reader);
            parser.deserialize_map(&mut report)?;
            parser.end()
        })?;
        Ok(report)
    }

    pub(super) fn persist(mut self, root: &Path) -> Result<(BuildOutput, String), String> {
        let failed = self.fields["summary"]["failed"].as_u64().unwrap_or(0) > 0;
        let digest = self.rows.checkpoint(root, &self.fields)?;
        let file = if let Some((timings, rows)) = self.cli {
            crate::runtime_profile::compact_report(&mut self.fields, timings);
            let mut file = tempfile::tempfile_in(root).map_err(|e| e.to_string())?;
            rows.write_to(&mut file, &self.fields)?;
            file.rewind().map_err(|e| e.to_string())?;
            file
        } else {
            fs::File::open(root.join("build-report.json")).map_err(|e| e.to_string())?
        };
        Ok((BuildOutput::File { file, failed }, digest))
    }
}

impl<'de> Visitor<'de> for &mut Report {
    type Value = ();
    fn expecting(&self, f: &mut std::fmt::Formatter) -> std::fmt::Result {
        f.write_str("native build report")
    }
    fn visit_map<A: MapAccess<'de>>(self, mut map: A) -> Result<(), A::Error> {
        while let Some(key) = map.next_key::<String>()? {
            if self.fields.get(&key).is_some() {
                return Err(A::Error::custom("duplicate report key"));
            }
            if key == "rivers" {
                map.next_value_seed(Rows(self))?;
                self.fields[key] = json!([]);
            } else {
                self.fields[key] = map.next_value::<Value>()?;
            }
        }
        if self.fields.get("rivers").is_none() {
            return Err(A::Error::missing_field("rivers"));
        }
        Ok(())
    }
}

struct Rows<'a>(&'a mut Report);
impl<'de> DeserializeSeed<'de> for Rows<'_> {
    type Value = ();
    fn deserialize<D: serde::Deserializer<'de>>(self, d: D) -> Result<(), D::Error> {
        d.deserialize_seq(self)
    }
}
impl<'de> Visitor<'de> for Rows<'_> {
    type Value = ();
    fn expecting(&self, f: &mut std::fmt::Formatter) -> std::fmt::Result {
        f.write_str("river rows")
    }
    fn visit_seq<A: SeqAccess<'de>>(self, mut seq: A) -> Result<(), A::Error> {
        let report = self.0;
        while let Some(mut row) = seq.next_element::<Value>()? {
            match row["status"].as_str() {
                Some("ok") => report.successful += 1,
                Some("error") => report.errors += 1,
                Some("deferred" | "review_required") => (),
                _ => return Err(A::Error::custom("invalid report river status")),
            }
            if !report.reuse {
                report.river_ids.push(
                    row["river_id"]
                        .as_str()
                        .ok_or_else(|| A::Error::custom("invalid river result"))?
                        .to_owned(),
                );
            }
            if report.reuse {
                row["cache_status"] = json!("reused");
                row["phase_seconds"] = json!({});
                row["seconds"] = json!(0.0);
            }
            report.rows.push(&row).map_err(A::Error::custom)?;
            if let Some((timings, rows)) = &mut report.cli {
                if crate::runtime_profile::compact_row(&mut row, *timings) {
                    rows.push(&row).map_err(A::Error::custom)?;
                }
            }
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn streamed_full_and_cli_reports_match_in_memory_projection() {
        let root = tempfile::tempdir().unwrap();
        let path = root.path().join("build-report.json");
        for reuse in [false, true] {
            for cli in [None, Some(false), Some(true)] {
                let mut expected = json!({"summary":{"failed":1},"completed":true,
                    "schema_version":127,"structural_qa":[1,2],"publication":{"files":["large"]},
                    "rivers":[{"river_id":"Q1","name":"Äsche\n東","status":"ok","phase_seconds":{"a":1.5}},
                    {"river_id":"Q2","status":"error","facts":{"name":"Bach","other":1},"error":{"message":"bad"}},
                    {"river_id":"Q3","status":"deferred","reason":"later"},
                    {"river_id":"Q4","status":"review_required"}]});
                cache::report(root.path(), &expected).unwrap();
                let parsed =
                    Report::read(&path, &cache::digest(&path).unwrap(), cli, reuse).unwrap();
                assert_eq!((parsed.successful, parsed.errors), (1, 1));
                if reuse {
                    for row in expected["rivers"].as_array_mut().unwrap() {
                        row["cache_status"] = json!("reused");
                        row["phase_seconds"] = json!({});
                        row["seconds"] = json!(0.0);
                    }
                }
                let (BuildOutput::File { file, failed }, digest) =
                    parsed.persist(root.path()).unwrap()
                else {
                    panic!()
                };
                assert!(failed);
                assert_eq!(digest, cache::digest(&path).unwrap());
                assert_eq!(
                    fs::read(&path).unwrap(),
                    serde_json::to_vec(&expected).unwrap()
                );
                if let Some(timings) = cli {
                    crate::runtime_profile::compact_report(&mut expected, timings);
                }
                assert_eq!(serde_json::from_reader::<_, Value>(file).unwrap(), expected);
            }
        }
    }

    #[test]
    fn invalid_or_changed_rows_never_replace_checkpoint() {
        let root = tempfile::tempdir().unwrap();
        let path = root.path().join("build-report.json");
        for bytes in [
            r#"{"rivers":[{"status":"ok"},{"status":"unknown"}]}"#,
            r#"{"rivers":[],"rivers":[]}"#,
            r#"{"rivers":["#,
            r#"{}"#,
        ] {
            fs::write(&path, bytes).unwrap();
            assert!(Report::read(&path, &cache::digest(&path).unwrap(), Some(true), true).is_err());
            assert!(
                matches!(Report::read(&path,"changed",None,false),Err(e) if e.contains("checkpoint changed"))
            );
            assert_eq!(fs::read_to_string(&path).unwrap(), bytes);
        }
    }
}
