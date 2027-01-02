//! Merge a model checkpoint with publication results without retaining all
//! river records. The on-disk report and optional CLI view have separate spools.
use super::*;
use serde::de::{DeserializeSeed, Error, MapAccess, SeqAccess, Visitor};
use serde_json::value::RawValue;
use std::io::Seek;

// Only paths that are never edited or needed in the compact CLI output.
// During finalization the selection is needed for pruning, and the publication
// and waterbody sections will be replaced by their final versions.
const ARRAYS: &[&[&str]] = &[
    &["structural_qa", "findings"],
    &["areas", "index", "result", "areas"],
    &["selection", "river_ids"],
];
const FILE_LISTS: &[&[&str]] = &[&["publication", "files"], &["waterbodies", "files"]];

pub(super) struct Report {
    pub fields: Value,
    pub successful: usize,
    pub river_ids: Vec<String>,
    pub errors: usize,
    root: PathBuf,
    arrays: Vec<cache::ReportArray>,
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
            root: root.to_owned(),
            arrays: Vec::new(),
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
        let digest = self
            .rows
            .checkpoint_with_arrays(root, &self.fields, self.arrays)?;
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
            } else if let Some(&path) = ARRAYS.iter().chain(FILE_LISTS).find(|path| {
                path[0] == key && (self.reuse || matches!(path[0], "structural_qa" | "areas"))
            }) {
                self.fields[key] = map.next_value_seed(Section {
                    root: &self.root,
                    arrays: &mut self.arrays,
                    path,
                    depth: 1,
                })?;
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

// Keep the incoming file lists separate until both the handoff and the
// pending model checkpoint have been validated.
pub(super) struct Finalization {
    fields: Value,
    arrays: Vec<cache::ReportArray>,
}

impl Finalization {
    pub(super) fn read(path: &Path, digest: &str) -> Result<Self, String> {
        use serde::Deserializer;
        processes::ordinary(path)?;
        let root = path.parent().ok_or("missing finalization directory")?;
        let file = fs::File::open(path).map_err(|e| e.to_string())?;
        let mut parser = serde_json::Deserializer::from_reader(std::io::BufReader::with_capacity(
            64 * 1024,
            file,
        ));
        let result = parser
            .deserialize_map(FinalizationReader(root))
            .map_err(|e| e.to_string())?;
        parser.end().map_err(|e| e.to_string())?;
        if result.fields["report_sha256"] != digest {
            return Err("native finalization result does not match checkpoint".into());
        }
        Ok(result)
    }

    pub(super) fn merge(mut self, report: &mut Report) -> Value {
        for path in FILE_LISTS {
            report.fields[path[0]] = self.fields[path[0]].take();
        }
        report.arrays.append(&mut self.arrays);
        self.fields
    }
}

struct FinalizationReader<'a>(&'a Path);

impl<'de> Visitor<'de> for FinalizationReader<'_> {
    type Value = Finalization;
    fn expecting(&self, f: &mut std::fmt::Formatter) -> std::fmt::Result {
        f.write_str("native finalization result")
    }
    fn visit_map<A: MapAccess<'de>>(self, mut map: A) -> Result<Finalization, A::Error> {
        let mut fields = json!({});
        let mut arrays = Vec::new();
        while let Some(key) = map.next_key::<String>()? {
            if fields.get(&key).is_some() {
                return Err(A::Error::custom("duplicate finalization key"));
            }
            let value = if let Some(&path) = FILE_LISTS.iter().find(|path| path[0] == key) {
                map.next_value_seed(Section {
                    root: self.0,
                    arrays: &mut arrays,
                    path,
                    depth: 1,
                })?
            } else {
                map.next_value::<Value>()?
            };
            fields[key] = value;
        }
        for path in FILE_LISTS {
            let section = &fields[path[0]];
            if !section.is_object() || (section["enabled"] == true && !section["files"].is_array())
            {
                return Err(A::Error::custom("missing or invalid finalization section"));
            }
        }
        Ok(Finalization { fields, arrays })
    }
}

// Keep mutable metadata in fields and replace the large array with a
// placeholder. Only the full report writer reinserts the spooled bytes.
struct Section<'a> {
    root: &'a Path,
    arrays: &'a mut Vec<cache::ReportArray>,
    path: &'static [&'static str],
    depth: usize,
}

impl<'de> DeserializeSeed<'de> for Section<'_> {
    type Value = Value;
    fn deserialize<D: serde::Deserializer<'de>>(self, d: D) -> Result<Value, D::Error> {
        d.deserialize_any(self)
    }
}

impl<'de> Visitor<'de> for Section<'_> {
    type Value = Value;
    fn expecting(&self, f: &mut std::fmt::Formatter) -> std::fmt::Result {
        f.write_str("a report section or array")
    }
    fn visit_unit<E>(self) -> Result<Value, E> {
        Ok(Value::Null)
    }
    fn visit_map<A: MapAccess<'de>>(self, mut map: A) -> Result<Value, A::Error> {
        let mut fields = json!({});
        while let Some(key) = map.next_key::<String>()? {
            if fields.get(&key).is_some() {
                return Err(A::Error::custom("duplicate report section key"));
            }
            let value = if self.path.get(self.depth) == Some(&key.as_str()) {
                map.next_value_seed(Section {
                    root: self.root,
                    arrays: self.arrays,
                    path: self.path,
                    depth: self.depth + 1,
                })?
            } else {
                map.next_value::<Value>()?
            };
            fields[key] = value;
        }
        Ok(fields)
    }
    fn visit_seq<A: SeqAccess<'de>>(self, mut seq: A) -> Result<Value, A::Error> {
        let mut rows = cache::RiverRows::new(self.root).map_err(A::Error::custom)?;
        while let Some(item) = seq.next_element::<Box<RawValue>>()? {
            rows.push(&item).map_err(A::Error::custom)?;
        }
        self.arrays.push((&self.path[..self.depth], rows));
        Ok(json!([]))
    }
}

#[derive(Deserialize)]
struct ReusedRow<'a> {
    status: &'a str,
    cache_status: &'a str,
    phase_seconds: &'a RawValue,
    seconds: &'a RawValue,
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
        loop {
            let mut row = if report.reuse {
                let Some(raw) = seq.next_element::<Box<RawValue>>()? else {
                    break;
                };
                // Already normalized successes never appear in either CLI view.
                if let Ok(saved) = serde_json::from_str::<ReusedRow>(raw.get()) {
                    if saved.status == "ok"
                        && saved.cache_status == "reused"
                        && saved.phase_seconds.get() == "{}"
                        && saved.seconds.get() == "0.0"
                    {
                        report.successful += 1;
                        report.rows.push(&raw).map_err(A::Error::custom)?;
                        continue;
                    }
                }
                serde_json::from_str::<Value>(raw.get()).map_err(A::Error::custom)?
            } else if let Some(row) = seq.next_element::<Value>()? {
                row
            } else {
                break;
            };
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
                    "schema_version":127,
                    "structural_qa":{"findings":[{"message":"Äsche","ids":[1,2]},null]},
                    "areas":{"index":{"result":{"areas":[{"name":"東"}],"count":1}}},
                    "selection":{"river_ids":["Q1","Q2","Q3","Q4","Q5"]},
                    "publication":{"enabled":true,"files":[{"path":"map","size":42}],"other":true},
                    "waterbodies":{"count":0,"files":[]},
                    "rivers":[{"river_id":"Q1","name":"Äsche\n東","status":"ok","phase_seconds":{"a":1.5}},
                    {"river_id":"Q2","status":"error","facts":{"name":"Bach","other":1},"error":{"message":"bad"}},
                    {"river_id":"Q3","status":"deferred","reason":"later"},
                    {"river_id":"Q4","status":"review_required"},
                    {"river_id":"Q5","status":"ok","cache_status":"reused","seconds":0.0,"phase_seconds":{},"facts":{"extra":[1,2]}}]});
                cache::report(root.path(), &expected).unwrap();
                let mut parsed =
                    Report::read(&path, &cache::digest(&path).unwrap(), cli, reuse).unwrap();
                assert_eq!((parsed.successful, parsed.errors), (2, 1));
                assert_eq!(parsed.fields["structural_qa"]["findings"], json!([]));
                assert_eq!(
                    parsed.fields["areas"]["index"]["result"]["areas"],
                    json!([])
                );
                if reuse {
                    assert_eq!(parsed.arrays.len(), 5);
                    assert_eq!(parsed.fields["publication"]["files"], json!([]));
                    parsed.fields["publication"]["cache_status"] = json!("reused");
                    expected["publication"]["cache_status"] = json!("reused");
                } else {
                    assert_eq!(parsed.arrays.len(), 2);
                    assert_eq!(parsed.fields["selection"], expected["selection"]);
                    assert_eq!(parsed.river_ids.len(), 5);
                    parsed.fields["publication"] = json!({"files":["replacement"]});
                    expected["publication"] = parsed.fields["publication"].clone();
                }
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
    fn finalization_streams_file_lists_into_full_report_only() {
        let root = tempfile::tempdir().unwrap();
        let checkpoint = root.path().join("build-report.json");
        let path = root.path().join("result.json");
        for cli in [None, Some(false), Some(true)] {
            let mut expected = json!({"summary":{"failed":0}, "rivers":[],
                "structural_qa":{"findings":[{"message":"test"}]},
                "selection":{"river_ids":["Q1"]}, "waterbodies":null, "publication":null});
            cache::report(root.path(), &expected).unwrap();
            let hash = cache::digest(&checkpoint).unwrap();
            let files: Vec<_> = (0..4096)
                .map(|id| json!({"path":format!("site/Ä/{id}"),"bytes":id}))
                .collect();
            let handoff = json!({"report_sha256":hash,"seconds":1.5,"process_id":42,
                "publication":{"enabled":true,"files":files,"phase_seconds":{"write":1}},
                "waterbodies":{"enabled":true,"count":0,"files":[],"cache_status":"reused"}});
            fs::write(&path, serde_json::to_vec(&handoff).unwrap()).unwrap();
            let result = Finalization::read(&path, &hash).unwrap();
            assert_eq!(result.arrays.len(), 2);
            assert_eq!(result.fields["publication"]["files"], json!([]));
            let mut report = Report::read(&checkpoint, &hash, cli, false).unwrap();
            let metadata = result.merge(&mut report);
            assert_eq!(metadata["seconds"], 1.5);
            assert_eq!(metadata["process_id"], 42);
            for key in ["publication", "waterbodies"] {
                expected[key] = handoff[key].clone();
            }
            let (BuildOutput::File { file, .. }, digest) = report.persist(root.path()).unwrap()
            else {
                panic!()
            };
            assert_eq!(
                fs::read(&checkpoint).unwrap(),
                serde_json::to_vec(&expected).unwrap()
            );
            assert_eq!(digest, cache::digest(&checkpoint).unwrap());
            if let Some(timings) = cli {
                crate::runtime_profile::compact_report(&mut expected, timings);
            }
            assert_eq!(serde_json::from_reader::<_, Value>(file).unwrap(), expected);
        }
    }

    #[test]
    fn finalization_checks_hash_sections_and_end_of_input() {
        let root = tempfile::tempdir().unwrap();
        let path = root.path().join("result.json");
        let valid = r#"{"report_sha256":"ok","waterbodies":{"enabled":false},"publication":{"enabled":false}}"#;
        fs::write(&path, valid).unwrap();
        assert!(Finalization::read(&path, "ok").unwrap().arrays.is_empty());
        assert!(Finalization::read(&path, "stale").is_err());
        for broken in [
            format!("{valid} trailing"),
            valid.replace(r#""publication""#, r#""publication":{},"publication""#),
            valid.replace("false", "true"),
            r#"{"report_sha256":"ok","waterbodies":{},"publication":{"files":[{}"#.to_owned(),
        ] {
            fs::write(&path, &broken).unwrap();
            assert!(Finalization::read(&path, "ok").is_err());
            assert_eq!(fs::read_to_string(&path).unwrap(), broken);
        }
    }

    #[test]
    fn invalid_or_changed_rows_never_replace_checkpoint() {
        let root = tempfile::tempdir().unwrap();
        let path = root.path().join("build-report.json");
        for bytes in [
            r#"{"rivers":[{"status":"ok"},{"status":"unknown"}]}"#,
            r#"{"rivers":[],"rivers":[]}"#,
            r#"{"rivers":[],"structural_qa":{"findings":[{},]}}"#,
            r#"{"rivers":[],"publication":{"files":[],"files":[]}}"#,
            r#"{"rivers":[],"waterbodies":{"files":[{"id":1}"#,
            r#"{"rivers":[],"areas":{"index":{"result":{"areas":[]}}}} extra"#,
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
