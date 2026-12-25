//! Coherent global data snapshot using established manifest and tile contracts.
use super::*;
use crate::artifact_json::{encode, named_raw};
use std::io::{BufReader, BufWriter, Seek, Write};

const STATE: &str = ".native-publication-state.json";
const BACKUP: &str = ".native-site-backup";

fn hash(value: &impl serde::Serialize) -> String {
    let mut digest = Sha256::new();
    serde_json::to_writer(&mut digest, value).expect("serializable publication signature");
    format!("{:x}", digest.finalize())
}
fn object(v: &Value, keys: &[&str]) -> String {
    named_raw(
        keys.iter()
            .filter(|k| v.get(**k).is_some())
            .map(|k| (*k, encode(&v[*k]))),
    )
}
fn geometry(v: &Value) -> String {
    if v.is_null() {
        "null".into()
    } else {
        object(v, &["type", "coordinates"])
    }
}
fn water_properties(v: &Value) -> Vec<(&'static str, String)> {
    [
        "entity_kind",
        "feature_type",
        "river_id",
        "wikidata_id",
        "name",
        "diagram_available",
        "detail_available",
        "geometry_complete",
        "waterway_types",
        "osm_relation_ids",
        "osm_way_ids",
    ]
    .into_iter()
    .map(|k| (k, encode(&v[k])))
    .collect()
}
fn feature(v: &Value) -> String {
    if v["properties"]["entity_kind"] == "waterbody" {
        named_raw([
            ("type", encode(&v["type"])),
            ("id", encode(&v["id"])),
            ("bbox", encode(&v["bbox"])),
            ("geometry", geometry(&v["geometry"])),
            ("properties", named_raw(water_properties(&v["properties"]))),
        ])
    } else {
        let mut fields = vec![
            ("type", encode(&v["type"])),
            ("id", encode(&v["id"])),
            (
                "properties",
                object(
                    &v["properties"],
                    &[
                        "feature_type",
                        "wikidata_id",
                        "name",
                        "waterway_types",
                        "osm_relation_ids",
                        "osm_way_ids",
                        "geometry_complete",
                        "river_id",
                        "diagram_available",
                    ],
                ),
            ),
            ("geometry", geometry(&v["geometry"])),
        ];
        if v.get("bbox").is_some() {
            fields.push(("bbox", encode(&v["bbox"])));
        }
        named_raw(fields)
    }
}
// The target directory stays private until all files and limits are checked.
struct ArrayFile {
    out: BufWriter<fs::File>,
    empty: bool,
}
impl ArrayFile {
    fn new(path: &Path, mut header: String, key: &str) -> Result<Self, String> {
        let mut out = BufWriter::new(fs::File::create_new(path).map_err(|e| e.to_string())?);
        header.pop(); // reopen the compact object emitted by named_raw
        write!(out, r#"{header},"{key}":["#).map_err(|e| e.to_string())?;
        Ok(Self { out, empty: true })
    }
    fn push(&mut self, text: &str) -> Result<(), String> {
        if !self.empty {
            self.out.write_all(b",").map_err(|e| e.to_string())?;
        }
        self.empty = false;
        self.out
            .write_all(text.as_bytes())
            .map_err(|e| e.to_string())
    }
    fn finish(mut self, bbox: Option<[f64; 4]>, limit: u64) -> Result<usize, String> {
        self.out.write_all(b"]").map_err(|e| e.to_string())?;
        if let Some(b) = bbox {
            write!(self.out, ",\"bbox\":{}", encode(&json!(b))).map_err(|e| e.to_string())?;
        }
        self.out
            .write_all(b"}\n")
            .and_then(|_| self.out.flush())
            .map_err(|e| e.to_string())?;
        let size = self
            .out
            .get_ref()
            .metadata()
            .map_err(|e| e.to_string())?
            .len();
        if size > limit {
            return Err("publication input byte limit exceeded".into());
        }
        usize::try_from(size).map_err(|e| e.to_string())
    }
}
fn water_entry(v: &Value) -> String {
    let mut fields = water_properties(v);
    fields.extend([
        ("bbox", encode(&v["bbox"])),
        ("lawa_ids", encode(&v["lawa_ids"])),
        ("connected_river_ids", encode(&v["connected_river_ids"])),
        (
            "artifacts",
            object(&v["artifacts"], &["river_json", "geojson", "svg"]),
        ),
    ]);
    for key in ["mouth_receiver_name", "search_names"] {
        if let Some(value) = v.get(key) {
            fields.push((key, encode(value)));
        }
    }
    named_raw(fields)
}
fn read(path: &Path, limit: u64) -> Result<String, String> {
    let mut text = String::new();
    fs::File::open(path)
        .map_err(|e| e.to_string())?
        .take(limit + 1)
        .read_to_string(&mut text)
        .map_err(|e| e.to_string())?;
    if text.len() as u64 > limit {
        return Err("publication input byte limit exceeded".into());
    }
    Ok(text)
}
fn link(source: &Path, target: &Path, limit: u64) -> Result<(), String> {
    if !fs::symlink_metadata(source)
        .map_err(|e| e.to_string())?
        .file_type()
        .is_file()
    {
        return Err("publication requires ordinary source files".into());
    }
    file(source, "input", limit)?;
    fs::create_dir_all(target.parent().ok_or("invalid publication path")?)
        .map_err(|e| e.to_string())?;
    if fs::hard_link(source, target).is_err() {
        fs::copy(source, target).map_err(|e| e.to_string())?;
    }
    Ok(())
}
fn files(
    root: &Path,
    directory: &Path,
    depth: usize,
    limit: u64,
    emit: &mut impl FnMut(Value) -> Result<(), String>,
) -> Result<(), String> {
    if depth > 4 {
        return Err("publication directory depth exceeded".into());
    }
    let mut entries = fs::read_dir(directory)
        .map_err(|e| e.to_string())?
        .collect::<Result<Vec<_>, _>>()
        .map_err(|e| e.to_string())?;
    entries.sort_by_key(|e| e.file_name());
    for entry in entries {
        if directory == root && entry.file_name() == STATE {
            continue;
        }
        if directory == root && cache::external_catchment(&entry.file_name()) {
            continue;
        }
        let kind = entry.file_type().map_err(|e| e.to_string())?;
        if kind.is_dir() {
            files(root, &entry.path(), depth + 1, limit, emit)?;
        } else if kind.is_file() {
            let path = entry.path();
            let relative = path.strip_prefix(root).map_err(|e| e.to_string())?;
            emit(file(
                &path,
                &format!("site/{}", relative.to_string_lossy()),
                limit,
            )?)?;
        } else {
            return Err("symlink or special file in publication snapshot".into());
        }
    }
    Ok(())
}
// Keep the sorted traversal order without retaining one JSON tree per file.
// The anonymous file survives the staged directory rename and is dropped
// as soon as the finalization result has been written.
struct FileList {
    file: fs::File,
    count: usize,
}

impl FileList {
    fn capture(root: &Path, limit: u64) -> Result<Self, String> {
        let file = tempfile::tempfile().map_err(|e| e.to_string())?;
        let mut writer = BufWriter::with_capacity(256 * 1024, file);
        let mut count = 0;
        files(root, root, 0, limit, &mut |entry| {
            serde_json::to_writer(&mut writer, &entry).map_err(|e| e.to_string())?;
            writer.write_all(b"\n").map_err(|e| e.to_string())?;
            count += 1;
            Ok(())
        })?;
        let file = writer.into_inner().map_err(|e| e.to_string())?;
        Ok(Self { file, count })
    }
}

impl serde::Serialize for FileList {
    fn serialize<S: serde::Serializer>(&self, serializer: S) -> Result<S::Ok, S::Error> {
        use serde::ser::{Error, SerializeSeq};
        use std::io::BufRead;
        let mut file = &self.file;
        file.rewind().map_err(S::Error::custom)?;
        let mut reader = BufReader::with_capacity(256 * 1024, file);
        let mut line = String::new();
        let mut seq = serializer.serialize_seq(Some(self.count))?;
        for _ in 0..self.count {
            line.clear();
            reader.read_line(&mut line).map_err(S::Error::custom)?;
            let entry: &serde_json::value::RawValue =
                serde_json::from_str(&line).map_err(S::Error::custom)?;
            seq.serialize_element(entry)?;
        }
        seq.end()
    }
}

pub(super) struct Publication {
    fields: Value,
    files: Option<FileList>,
}

impl From<Value> for Publication {
    fn from(fields: Value) -> Self {
        Self {
            fields,
            files: None,
        }
    }
}

impl serde::Serialize for Publication {
    fn serialize<S: serde::Serializer>(&self, serializer: S) -> Result<S::Ok, S::Error> {
        match &self.files {
            Some(files) => cache::ReplaceField(&self.fields, "files", files).serialize(serializer),
            None => self.fields.serialize(serializer),
        }
    }
}

fn reused(root: &Path, signature: &str, limit: u64) -> Option<Value> {
    let root = root.join("site");
    cache::directory(&root).ok()?;
    let state = root.join(STATE);
    if !fs::symlink_metadata(&state).ok()?.file_type().is_file() {
        return None;
    }
    let text = read(&state, limit).ok()?;
    let mut state: Value = serde_json::from_str(&text).ok()?;
    drop(text);
    let mut result = state["result"].take();
    if state["schema_version"] != 1
        || state["signature"] != signature
        || state["result_sha256"] != hash(&result)
    {
        return None;
    }
    let mut expected = result["files"].as_array()?.iter();
    files(&root, &root, 0, limit, &mut |actual| {
        if expected.next() != Some(&actual) {
            return Err("publication file mismatch".into());
        }
        Ok(())
    })
    .ok()?;
    if expected.next().is_some() {
        return None;
    }
    result["cache_status"] = json!("reused");
    result["phase_seconds"] = json!({});
    result["estimated_plan_bytes"] = json!(0);
    Some(result)
}

struct Preparation {
    selected: std::collections::BTreeSet<String>,
    web: Option<website::Prepared>,
    signature: String,
}

fn prepare(
    r: &Request,
    selected: &BTreeMap<String, impl serde::Serialize>,
    base: &str,
    water: &Value,
) -> Result<Preparation, String> {
    let web = r
        .website
        .as_ref()
        .map(|w| website::prepare(w, r.file_limit_bytes))
        .transpose()?;
    // Preserve the sorted JSON field order used by existing snapshots.
    #[derive(serde::Serialize)]
    struct Signature<'a, T> {
        base: &'a str,
        region_bbox: Value,
        rivers: &'a BTreeMap<String, T>,
        schema_version: u32,
        waterbodies_enabled: bool,
        waterbody_files: Option<&'a Value>,
        website: Option<&'a Value>,
    }
    let signature = hash(&Signature {
        base,
        region_bbox: json!(r
            .publication_bbox
            .or(r.selection.as_ref().and_then(|s| s.region_bbox))),
        rivers: selected,
        schema_version: 2,
        waterbodies_enabled: r.waterbodies,
        waterbody_files: water.get("files"),
        website: web.as_ref().map(|w| &w.signature),
    });
    Ok(Preparation {
        selected: selected.keys().cloned().collect(),
        web,
        signature,
    })
}

pub(super) fn cached(
    r: &Request,
    rows: &BTreeMap<String, impl serde::Serialize>,
    base: &str,
    water: &Value,
) -> Result<Option<Value>, String> {
    if !r.incremental {
        return Ok(None);
    }
    let prepared = prepare(r, rows, base, water)?;
    Ok(reused(
        &r.output_path,
        &prepared.signature,
        r.file_limit_bytes,
    ))
}

fn visit_rivers(
    store: &Store,
    groups: Option<&crate::raw::SavedGroups>,
    r: &Request,
    emit: impl FnMut(Value) -> Result<(), String>,
) -> Result<(), String> {
    let region = r
        .publication_bbox
        .or(r.selection.as_ref().and_then(|s| s.region_bbox));
    crate::raw::visit_publication(
        &store.datasets["region"].0,
        groups,
        |_| true,
        |segments| region.is_none_or(|b| selection::intersects(segments, b)),
        emit,
    )
}

// Save only the filtered river features. This lets the isolated finalizer
// release the region before rendering waterbodies and building the manifest.
pub(super) fn stage_rivers(
    store: &Store,
    r: &Request,
    staging: &Path,
    groups: Option<&crate::raw::SavedGroups>,
) -> Result<fs::File, String> {
    let mut writer = BufWriter::new(tempfile::tempfile_in(staging).map_err(|e| e.to_string())?);
    visit_rivers(store, groups, r, |feature| {
        serde_json::to_writer(&mut writer, &feature).map_err(|e| e.to_string())?;
        writer.write_all(b"\n").map_err(|e| e.to_string())
    })?;
    let mut file = writer.into_inner().map_err(|e| e.to_string())?;
    file.rewind().map_err(|e| e.to_string())?;
    Ok(file)
}

pub(super) fn publish(
    store: &mut Store,
    r: &Request,
    rows: &[Value],
    base: &str,
    water: &Value,
    staging: &Path,
) -> Result<Value, String> {
    build(
        store,
        r,
        &cache::successful_files(rows),
        base,
        water,
        staging,
        false,
        None,
    )
}

pub(super) fn build(
    store: &mut Store,
    r: &Request,
    rows: &BTreeMap<String, impl serde::Serialize>,
    base: &str,
    water: &Value,
    staging: &Path,
    defer: bool,
    rivers: Option<fs::File>,
) -> Result<Value, String> {
    let Preparation {
        selected,
        web,
        signature,
    } = prepare(r, rows, base, water)?;
    if r.incremental {
        if let Some(result) = reused(&r.output_path, &signature, r.file_limit_bytes) {
            return Ok(result);
        }
    }
    let started = Instant::now();
    let target = staging.join("site");
    fs::create_dir(&target).map_err(|e| e.to_string())?;
    memory::release_unused("waterbodies");
    let phase = memory::Phase::start("manifest");
    let generator = json!({"name":"flussdiagramme","version":env!("CARGO_PKG_VERSION")});
    let generator_json = object(&generator, &["name", "version"]);
    let mut manifest = ArrayFile::new(
        &target.join("manifest.json"),
        named_raw([
            ("schema_version", "1".into()),
            ("generator", generator_json.clone()),
        ]),
        "rivers",
    )?;
    for id in &selected {
        let directory = target.join("rivers").join(id);
        for (source, name) in [
            ("river.json", "river.json".to_owned()),
            ("river.svg", format!("{id}.svg")),
            ("river.geojson", format!("{id}.geojson")),
        ] {
            link(
                &r.output_path.join("rivers").join(id).join(source),
                &directory.join(name),
                r.file_limit_bytes,
            )?;
        }
        manifest.push(&crate::manifest::staged_entry(id, &directory, &target)?)?;
    }
    let mut water_index = if r.waterbodies {
        for ack in water["files"].as_array().ok_or("missing waterbody files")? {
            let path = ack["path"].as_str().ok_or("invalid waterbody path")?;
            if path != "waterbodies/index.json" {
                link(
                    &r.output_path.join(path),
                    &target.join(path),
                    r.file_limit_bytes,
                )?;
            }
        }
        let mut file = fs::File::open(r.output_path.join("waterbodies/index.json"))
            .map_err(|e| e.to_string())?;
        visit_index_array(&mut file, r.file_limit_bytes, "entries", |e| {
            manifest.push(&water_entry(&e))
        })?;
        Some(file)
    } else {
        None
    };
    let manifest_len = manifest.finish(None, r.file_limit_bytes)?;
    phase.complete();
    memory::release_unused("manifest");
    let phase = memory::Phase::start("catalogue");
    let region = r
        .publication_bbox
        .or(r.selection.as_ref().and_then(|s| s.region_bbox));
    let mut fields = vec![
        ("type", "\"FeatureCollection\"".into()),
        ("schema_version", "1".into()),
        ("generator", generator_json),
    ];
    let mut metadata =
        json!({"type":"FeatureCollection","schema_version":1,"generator":generator,"features":[]});
    if let Some(b) = region {
        metadata["region_bbox"] = json!(b);
        fields.push(("region_bbox", encode(&json!(b))));
    }
    let mut catalogue = ArrayFile::new(
        &target.join("catalogue.geojson"),
        named_raw(fields),
        "features",
    )?;
    let mut bbox: Option<[f64; 4]> = None;
    let mut bytes = SerializedBytes::default();
    let mut emit = |f: Value| -> Result<(), String> {
        // Preserve the plan estimate based on serde_json's compact spelling.
        if !catalogue.empty {
            bytes.write_all(b",").map_err(|e| e.to_string())?;
        }
        serde_json::to_writer(&mut bytes, &f).map_err(|e| e.to_string())?;
        if let Some(b) = f.get("bbox") {
            let b: [f64; 4] = serde_json::from_value(b.clone()).map_err(|e| e.to_string())?;
            match &mut bbox {
                None => bbox = Some(b),
                Some(a) => {
                    for i in 0..2 {
                        if b[i] < a[i] {
                            a[i] = b[i];
                        }
                        if b[i + 2] > a[i + 2] {
                            a[i + 2] = b[i + 2];
                        }
                    }
                }
            }
        }
        catalogue.push(&feature(&f))
    };
    let mut river = |mut f: Value| -> Result<(), String> {
        let props = &mut f["properties"];
        let id = props["river_id"]
            .as_str()
            .or_else(|| props["wikidata_id"].as_str())
            .ok_or("missing publication identity")?;
        props["diagram_available"] = json!(selected.contains(id));
        emit(f)
    };
    if let Some(file) = rivers {
        for feature in
            serde_json::Deserializer::from_reader(BufReader::new(file)).into_iter::<Value>()
        {
            river(feature.map_err(|e| e.to_string())?)?;
        }
    } else {
        visit_rivers(store, None, r, &mut river)?;
    }
    store.discard_batch_key("region");
    let water_count = if let Some(mut file) = water_index.take() {
        visit_index_array(&mut file, r.file_limit_bytes, "features", emit)?
    } else {
        0
    };
    catalogue.finish(bbox, r.file_limit_bytes)?;
    if let Some(b) = bbox {
        metadata["bbox"] = json!(b);
    }
    serde_json::to_writer(&mut bytes, &metadata).map_err(|e| e.to_string())?;
    let estimate = bytes
        .0
        .checked_add(manifest_len)
        .and_then(|n| n.checked_mul(16))
        .and_then(|n| n.checked_add(web.as_ref().map_or(0, |w| w.estimated_bytes)))
        .ok_or("publication plan estimate overflow")?;
    let held = store
        .bytes
        .saturating_add(store.dataset_bytes)
        .saturating_add(store.regional_bytes)
        .saturating_add(store.area_bytes);
    if estimate > r.retained_limit_bytes.saturating_sub(held) {
        return Err("retained publication plan byte estimate limit exceeded".into());
    }
    phase.complete();
    let pending = json!({"pending_site":true,"bbox":bbox,"signature":signature,"estimate":estimate,
        "water_count":water_count,"elapsed":started.elapsed().as_secs_f64()});
    if defer {
        Ok(pending)
    } else {
        drop(selected);
        drop(web);
        serde_json::to_value(finish_pending(r, staging, pending, || {
            prepare(r, rows, base, water)
        })?)
        .map_err(|e| e.to_string())
    }
}

pub(super) fn resume<T: serde::Serialize>(
    r: &Request,
    read_rows: impl FnOnce() -> Result<BTreeMap<String, T>, String>,
    base: &str,
    water: &Value,
    staging: &Path,
    pending: Value,
) -> Result<Publication, String> {
    // Cached and disabled publications never reopen the handoff. Keep the
    // raw file lists only until the publication signature has been checked.
    finish_pending(r, staging, pending, || {
        prepare(r, &read_rows()?, base, water)
    })
}

fn finish_pending(
    r: &Request,
    staging: &Path,
    pending: Value,
    prepare_site: impl FnOnce() -> Result<Preparation, String>,
) -> Result<Publication, String> {
    if pending["pending_site"] != true {
        return Ok(pending.into());
    }
    let started = Instant::now();
    let Preparation {
        selected,
        web,
        signature,
    } = prepare_site()?;
    if pending["signature"] != signature {
        return Err("publication inputs changed during catalogue handoff".into());
    }
    let river_count = selected.len();
    drop(selected);
    let target = staging.join("site");
    let phase = memory::Phase::start("site_reload");
    let manifest = fs::File::open(target.join("manifest.json")).map_err(|e| e.to_string())?;
    phase.complete();
    finish(
        r,
        target,
        web,
        signature,
        river_count,
        serde_json::from_value(pending["water_count"].clone()).map_err(|e| e.to_string())?,
        serde_json::from_value(pending["estimate"].clone()).map_err(|e| e.to_string())?,
        pending["elapsed"]
            .as_f64()
            .ok_or("missing catalogue timing")?
            + started.elapsed().as_secs_f64(),
        pending["bbox"].clone(),
        manifest,
    )
}

fn finish(
    r: &Request,
    target: PathBuf,
    web: Option<website::Prepared>,
    signature: String,
    river_count: usize,
    water_count: usize,
    estimate: usize,
    elapsed: f64,
    bbox: Value,
    mut manifest: fs::File,
) -> Result<Publication, String> {
    let started = Instant::now();
    let phase = memory::Phase::start("catalogue_tiles");
    let mut file = fs::File::open(target.join("catalogue.geojson")).map_err(|e| e.to_string())?;
    let runtime = &r.model_configuration["features"];
    let tile_request = json!({"schema_version":53,"catalogue":{"bbox":bbox},"manifest":null,
        "geos_library":runtime["geos_library"],"geos_version":runtime["geos_version"],"output_dir":target});
    let mut catalogue_count = 0;
    let tile_count = crate::catalogue_tiles::publish(
        tile_request,
        |emit| {
            catalogue_count = visit_index_array(&mut file, r.file_limit_bytes, "features", emit)?;
            Ok(())
        },
        |emit| visit_index_array(&mut manifest, r.file_limit_bytes, "rivers", emit).map(|_| ()),
    )?;
    drop(file);
    phase.complete();
    memory::release_unused("catalogue_tiles");
    let phase = memory::Phase::start("website");
    let website = match (&r.website, web) {
        (Some(request), Some(prepared)) => website::publish(
            request,
            prepared,
            &target,
            manifest,
            &r.casefold,
            r.file_limit_bytes,
            &r.paths,
            &r.osmium_command,
        )?,
        _ => json!({"enabled":false}),
    };
    phase.complete();
    memory::release_unused("website");
    let phase = memory::Phase::start("site_install");
    let mut result = json!({"enabled":true,"website":website,"cache_status":"published","rivers":river_count,"waterbodies":water_count,
        "catalogue_features":catalogue_count,"tiles":tile_count,
        "estimated_plan_bytes":estimate});
    result["files"] = Value::Null;
    let files = FileList::capture(&target, r.file_limit_bytes)?;
    result["phase_seconds"] = json!({"total":elapsed+started.elapsed().as_secs_f64()});
    let result = Publication {
        fields: result,
        files: Some(files),
    };
    let mut digest = Sha256::new();
    serde_json::to_writer(&mut digest, &result).map_err(|e| e.to_string())?;
    let state = json!({"schema_version":1,"signature":signature,
        "result_sha256":format!("{:x}", digest.finalize()),"result":null});
    let mut writer =
        BufWriter::new(fs::File::create(target.join(STATE)).map_err(|e| e.to_string())?);
    serde_json::to_writer(&mut writer, &cache::ReplaceField(&state, "result", &result))
        .map_err(|e| e.to_string())?;
    writer.flush().map_err(|e| e.to_string())?;
    drop(writer);
    waterbodies::install_named(&r.output_path, &target, "site", BACKUP)?;
    phase.complete();
    Ok(result)
}

#[cfg(test)]
mod cache_tests {
    use super::*;

    #[test]
    fn water_index_reads_each_array_in_order_and_checks_limit() {
        let mut file = tempfile::tempfile().unwrap();
        let data = br#"{"features":[{"id":"W2"},{"id":"W1"}],"entries":[]}"#;
        file.write_all(data).unwrap();
        let limit = data.len() as u64;
        assert_eq!(
            visit_index_array(&mut file, limit, "entries", |_| panic!()).unwrap(),
            0
        );
        let mut ids = Vec::new();
        assert_eq!(
            visit_index_array(&mut file, limit, "features", |v| {
                ids.push(v["id"].clone());
                Ok(())
            })
            .unwrap(),
            2
        );
        assert_eq!(ids, vec![json!("W2"), json!("W1")]);
        assert!(visit_index_array(&mut file, limit - 1, "features", |_| panic!()).is_err());
        assert!(
            visit_index_array(&mut file, limit, "features", |_| Err("stop".into()))
                .unwrap_err()
                .contains("stop")
        );
    }

    #[test]
    fn water_index_rejects_bad_arrays_and_trailing_data() {
        for data in [
            r#"{}"#,
            r#"{"features":null}"#,
            r#"{"features":[],"features":[]}"#,
            r#"{"features":[]}!"#,
        ] {
            let mut file = tempfile::tempfile().unwrap();
            file.write_all(data.as_bytes()).unwrap();
            assert!(visit_index_array(&mut file, 1024, "features", |_| Ok(())).is_err());
        }
    }

    #[test]
    fn staged_array_keeps_empty_and_populated_output_order() {
        let root = tempfile::tempdir().unwrap();
        let path = root.path().join("manifest.json");
        let empty = ArrayFile::new(&path, r#"{"version":1}"#.into(), "rivers").unwrap();
        let expected = "{\"version\":1,\"rivers\":[]}\n";
        assert_eq!(
            empty.finish(None, expected.len() as u64).unwrap(),
            expected.len()
        );
        assert_eq!(fs::read_to_string(path).unwrap(), expected);

        let path = root.path().join("catalogue.geojson");
        let mut out = ArrayFile::new(&path, r#"{"version":1}"#.into(), "features").unwrap();
        out.push("1").unwrap();
        out.push("2").unwrap();
        out.finish(Some([0., 1., 2., 3.]), 1024).unwrap();
        assert_eq!(
            fs::read_to_string(path).unwrap(),
            format!(
                "{{\"version\":1,\"features\":[1,2],\"bbox\":{}}}\n",
                encode(&json!([0., 1., 2., 3.]))
            )
        );
    }

    #[test]
    fn streamed_file_list_preserves_bytes_and_rewinds() {
        let root = tempfile::tempdir().unwrap();
        let site = root.path();
        for populated in [false, true] {
            let mut expected = json!({"enabled":true, "files":[], "tiles":5});
            if populated {
                fs::create_dir(site.join("nested")).unwrap();
                for name in ["z.html", "nested/Ü.json", "a.txt"] {
                    fs::write(site.join(name), name).unwrap();
                }
                for name in ["a.txt", "nested/Ü.json", "z.html"] {
                    expected["files"]
                        .as_array_mut()
                        .unwrap()
                        .push(file(&site.join(name), &format!("site/{name}"), 4096).unwrap());
                }
            }
            let result = Publication {
                fields: json!({"enabled":true,"files":null,"tiles":5}),
                files: Some(FileList::capture(site, 4096).unwrap()),
            };
            assert_eq!(hash(&result), hash(&expected));
            assert_eq!(
                serde_json::to_vec(&result).unwrap(),
                serde_json::to_vec(&expected).unwrap()
            );
            assert_eq!(serde_json::to_value(&result).unwrap(), expected);
        }
        assert!(FileList::capture(site, 1).is_err());
    }

    fn snapshot(root: &Path) -> Value {
        let site = root.join("site");
        fs::create_dir(&site).unwrap();
        fs::write(site.join("index.html"), "native page").unwrap();
        fs::write(site.join("catchments.js"), "native script").unwrap();
        let result = json!({"enabled":true,"cache_status":"published",
            "files":FileList::capture(&site, 4096).unwrap(),
            "phase_seconds":{"total":12.0},"estimated_plan_bytes":123});
        let state = json!({"schema_version":1,"signature":"fixture",
            "result_sha256":hash(&result),"result":result});
        fs::write(site.join(STATE), state.to_string()).unwrap();
        result
    }

    #[test]
    fn official_catchment_additions_do_not_invalidate_native_publication() {
        let root = tempfile::tempdir().unwrap();
        let original = snapshot(root.path());
        let site = root.path().join("site");
        assert!(reused(root.path(), "fixture", 4096).is_some());
        fs::create_dir(site.join("catchments")).unwrap();
        fs::write(site.join("catchments/Q1-0123456789abcdef.geojson"), "area").unwrap();
        for name in [
            "catchments-index.json",
            "catchments-state.json",
            "catchments-report.json",
            "catchments-audit.csv",
            "catchments-official.csv",
        ] {
            fs::write(site.join(name), "official result").unwrap();
        }
        let result = reused(root.path(), "fixture", 4096)
            .expect("GKZ helper must preserve the native cache");
        assert_eq!(result["files"], original["files"]);
        assert_eq!(result["cache_status"], "reused");
        assert_eq!(result["phase_seconds"], json!({}));
        assert_eq!(result["estimated_plan_bytes"], 0);
        fs::write(site.join("catchments-report.json"), "updated report").unwrap();
        assert!(reused(root.path(), "fixture", 4096).is_some());
    }

    #[test]
    fn native_catchments_script_and_other_native_files_remain_content_bound() {
        let root = tempfile::tempdir().unwrap();
        snapshot(root.path());
        let site = root.path().join("site");
        // Equal byte count must not hide a changed native asset.
        fs::write(site.join("catchments.js"), "edited script").unwrap();
        assert!(reused(root.path(), "fixture", 4096).is_none());
        fs::write(site.join("catchments.js"), "native script").unwrap();
        assert!(reused(root.path(), "fixture", 4096).is_some());
        fs::write(site.join("unexpected.json"), "new").unwrap();
        assert!(reused(root.path(), "fixture", 4096).is_none());
        fs::remove_file(site.join("unexpected.json")).unwrap();
        fs::remove_file(site.join("index.html")).unwrap();
        assert!(reused(root.path(), "fixture", 4096).is_none());
    }

    #[test]
    fn reserved_catchment_names_are_excluded_only_at_the_site_root() {
        let root = tempfile::tempdir().unwrap();
        snapshot(root.path());
        let nested = root.path().join("site/rivers");
        fs::create_dir(&nested).unwrap();
        fs::write(
            nested.join("catchments-report.json"),
            "unexpected nested file",
        )
        .unwrap();
        assert!(reused(root.path(), "fixture", 4096).is_none());
    }

    #[cfg(unix)]
    #[test]
    fn native_assets_cannot_be_replaced_with_symlinks() {
        let root = tempfile::tempdir().unwrap();
        snapshot(root.path());
        let asset = root.path().join("site/catchments.js");
        let external = root.path().join("external.js");
        fs::write(&external, "native script").unwrap();
        fs::remove_file(&asset).unwrap();
        std::os::unix::fs::symlink(external, asset).unwrap();
        assert!(reused(root.path(), "fixture", 4096).is_none());
    }
}

// Manifest and catalogue are produced in different phases. Rewind the same
// file and skip the other array without building its JSON tree.
fn visit_index_array(
    file: &mut fs::File,
    limit: u64,
    field: &str,
    mut emit: impl FnMut(Value) -> Result<(), String>,
) -> Result<usize, String> {
    use serde::de::{
        DeserializeSeed, Deserializer, Error, IgnoredAny, MapAccess, SeqAccess, Visitor,
    };
    use std::io::{BufReader, Seek};
    struct Items<'a>(&'a str, &'a mut dyn FnMut(Value) -> Result<(), String>);
    impl<'de> DeserializeSeed<'de> for Items<'_> {
        type Value = usize;
        fn deserialize<D: Deserializer<'de>>(self, d: D) -> Result<usize, D::Error> {
            d.deserialize_seq(self)
        }
    }
    impl<'de> Visitor<'de> for Items<'_> {
        type Value = usize;
        fn expecting(&self, f: &mut std::fmt::Formatter) -> std::fmt::Result {
            write!(f, "index field {}", self.0)
        }
        fn visit_map<M: MapAccess<'de>>(self, mut map: M) -> Result<usize, M::Error> {
            let mut count = None;
            while let Some(key) = map.next_key::<String>()? {
                if key == self.0 {
                    if count.is_some() {
                        return Err(M::Error::custom("duplicate index field"));
                    }
                    count = Some(map.next_value_seed(Items(self.0, self.1))?);
                } else {
                    map.next_value::<IgnoredAny>()?;
                }
            }
            count.ok_or_else(|| M::Error::custom(format!("missing index field {}", self.0)))
        }
        fn visit_seq<S: SeqAccess<'de>>(self, mut seq: S) -> Result<usize, S::Error> {
            let mut count = 0;
            while let Some(item) = seq.next_element::<Value>()? {
                (self.1)(item).map_err(S::Error::custom)?;
                count += 1;
            }
            Ok(count)
        }
    }
    if file.metadata().map_err(|e| e.to_string())?.len() > limit {
        return Err("publication input byte limit exceeded".into());
    }
    file.rewind().map_err(|e| e.to_string())?;
    let mut decoder = serde_json::Deserializer::from_reader(BufReader::new(file.take(limit)));
    let count = (&mut decoder)
        .deserialize_map(Items(field, &mut emit))
        .map_err(|e| e.to_string())?;
    decoder.end().map_err(|e| e.to_string())?;
    Ok(count)
}
