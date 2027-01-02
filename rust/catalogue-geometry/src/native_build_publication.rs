//! Coherent global data snapshot using established manifest and tile contracts.
use super::*;
use crate::artifact_json::{encode, named_raw};
use std::io::{BufReader, BufWriter, Seek, Write};

const STATE: &str = ".native-publication-state.json";
const BACKUP: &str = ".native-site-backup";

#[cfg(test)]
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
    count: usize,
    largest_entry: usize,
}
impl ArrayFile {
    fn new(path: &Path, mut header: String, key: &str) -> Result<Self, String> {
        let mut out = BufWriter::new(fs::File::create_new(path).map_err(|e| e.to_string())?);
        header.pop(); // reopen the compact object emitted by named_raw
        write!(out, r#"{header},"{key}":["#).map_err(|e| e.to_string())?;
        Ok(Self {
            out,
            count: 0,
            largest_entry: 0,
        })
    }
    fn push(&mut self, text: &str) -> Result<(), String> {
        if self.count != 0 {
            self.out.write_all(b",").map_err(|e| e.to_string())?;
        }
        self.count += 1;
        self.largest_entry = self.largest_entry.max(text.len());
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
            object(
                &v["artifacts"],
                if v["artifacts"]["browser_diagram"] == true {
                    &["river_json", "browser_diagram"]
                } else {
                    &["river_json", "geojson", "svg"]
                },
            ),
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
// Both the working SVG and its hardlink under site/ resolve ../../ from
// their own directory. Keep a single stylesheet inode at the two roots.
pub(super) fn styles(r: &Request) -> Vec<(String, &str)> {
    let mut files = Vec::new();
    if r.website.is_some() && !r.browser() {
        if let Some(css) = r.svg_request["stylesheet"].as_str() {
            files.push((crate::svg_reuse::stylesheet_name(css), css));
        }
        if r.waterbodies {
            let css = crate::shared_data::RADIAL_CSS;
            files.push((crate::svg_reuse::stylesheet_name(css), css));
        }
    }
    files
}

pub(super) fn install_styles(r: &Request) -> Result<(), String> {
    for (name, css) in styles(r) {
        let matches = |path: &Path| {
            fs::symlink_metadata(path).is_ok_and(|m| m.is_file() && m.len() == css.len() as u64)
                && fs::read(path).is_ok_and(|bytes| bytes == css.as_bytes())
        };
        let path = r.output_path.join(&name);
        if matches(&path) {
            continue;
        }
        // A still-valid site can be reused without republishing. Repair a
        // missing working link from that snapshot before creating a new file.
        let site = r.output_path.join("site");
        let published = site.join(&name);
        if cache::directory(&site).is_ok()
            && matches(&published)
            && fs::hard_link(&published, &path).is_ok()
        {
            continue;
        }
        // Never truncate an existing inode shared by a previous snapshot.
        let mut builder = tempfile::Builder::new();
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            builder.permissions(fs::Permissions::from_mode(0o644));
        }
        let mut tmp = builder
            .tempfile_in(&r.output_path)
            .map_err(|e| e.to_string())?;
        tmp.write_all(css.as_bytes()).map_err(|e| e.to_string())?;
        tmp.persist(path).map_err(|e| e.to_string())?;
    }
    Ok(())
}

// Preserve the ordered model and coordinate precision without decoding two trees.
pub(super) fn bundle(model: &Path, geometry: &Path, limit: u64) -> Result<(), String> {
    // Only called on private, freshly written staging files, before checksumming.
    processes::ordinary(geometry)?;
    let content = read(model, limit)?;
    let end = content
        .trim_end()
        .strip_suffix('}')
        .ok_or("invalid detail model")?
        .len();
    let mut source = fs::File::open(geometry).map_err(|e| e.to_string())?;
    let output = model.with_extension("json.gz");
    let file = BufWriter::new(fs::File::create(output).map_err(|e| e.to_string())?);
    let mut out = flate2::write::GzEncoder::new(file, flate2::Compression::default());
    out.write_all(&content.as_bytes()[..end])
        .and_then(|_| out.write_all(b",\"geojson\":"))
        .map_err(|e| e.to_string())?;
    drop(content);
    let copied =
        std::io::copy(&mut (&mut source).take(limit), &mut out).map_err(|e| e.to_string())?;
    if copied.saturating_add(end as u64 + b",\"geojson\":}\n".len() as u64) > limit {
        return Err("combined detail exceeds file limit".into());
    }
    out.write_all(b"}\n").map_err(|e| e.to_string())?;
    out.finish()
        .and_then(|mut file| file.flush())
        .map_err(|e| e.to_string())?;
    fs::remove_file(model).map_err(|e| e.to_string())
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
#[derive(Clone, Copy)]
pub(super) struct Limits {
    pub(super) file: u64,
    pub(super) publication: u64,
}

impl From<&Request> for Limits {
    fn from(request: &Request) -> Self {
        Self {
            file: request.file_limit_bytes,
            publication: request
                .publication_limit_bytes
                .unwrap_or(request.file_limit_bytes),
        }
    }
}

fn files(
    root: &Path,
    directory: &Path,
    depth: usize,
    limits: Limits,
    emit: &mut dyn FnMut(Value) -> Result<(), String>,
) -> Result<(), String> {
    if depth > 4 {
        return Err("publication directory depth exceeded".into());
    }
    let skip = |name: &std::ffi::OsStr| {
        directory == root && (name == STATE || cache::external_catchment(name))
    };
    for (name, kind) in directory::entries(directory, skip)? {
        let path = directory.join(name.as_os_str());
        if kind.is_dir() {
            files(root, &path, depth + 1, limits, emit)?;
        } else if kind.is_file() {
            let relative = path.strip_prefix(root).map_err(|e| e.to_string())?;
            let limit = if matches!(
                relative.to_str(),
                Some("manifest.json" | "catalogue.geojson")
            ) {
                limits.publication
            } else {
                limits.file
            };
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
pub(super) struct FileList {
    file: fs::File,
    count: usize,
}

pub(super) struct ListWriter {
    writer: BufWriter<fs::File>,
    count: usize,
}

impl ListWriter {
    fn new() -> std::io::Result<Self> {
        Ok(Self::with_file(tempfile::tempfile()?))
    }
    pub(super) fn with_file(file: fs::File) -> Self {
        Self {
            writer: BufWriter::with_capacity(256 * 1024, file),
            count: 0,
        }
    }
    pub(super) fn push(&mut self, entry: &impl serde::Serialize) -> std::io::Result<()> {
        serde_json::to_writer(&mut self.writer, entry)?;
        self.writer.write_all(b"\n")?;
        self.count += 1;
        Ok(())
    }
    pub(super) fn finish(self) -> std::io::Result<FileList> {
        Ok(FileList {
            file: self.writer.into_inner().map_err(|e| e.into_error())?,
            count: self.count,
        })
    }
}

impl<'de> Deserialize<'de> for FileList {
    fn deserialize<D: serde::Deserializer<'de>>(d: D) -> Result<Self, D::Error> {
        use serde::de::{Error, SeqAccess, Visitor};
        struct Entries;
        impl<'de> Visitor<'de> for Entries {
            type Value = FileList;
            fn expecting(&self, f: &mut std::fmt::Formatter) -> std::fmt::Result {
                f.write_str("a snapshot file list")
            }
            fn visit_seq<A: SeqAccess<'de>>(self, mut seq: A) -> Result<FileList, A::Error> {
                let mut writer = ListWriter::new().map_err(A::Error::custom)?;
                while let Some(entry) = seq.next_element::<Value>()? {
                    writer.push(&entry).map_err(A::Error::custom)?;
                }
                writer.finish().map_err(A::Error::custom)
            }
        }
        d.deserialize_seq(Entries)
    }
}

impl FileList {
    fn capture(root: &Path, limit: Limits) -> Result<Self, String> {
        Self::collect(|emit| files(root, root, 0, limit, emit))
    }

    fn collect(
        visit: impl FnOnce(&mut dyn FnMut(Value) -> Result<(), String>) -> Result<(), String>,
    ) -> Result<Self, String> {
        let mut writer = ListWriter::new().map_err(|e| e.to_string())?;
        visit(&mut |entry| writer.push(&entry).map_err(|e| e.to_string()))?;
        writer.finish().map_err(|e| e.to_string())
    }

    fn reader(&self) -> Result<BufReader<&fs::File>, String> {
        let mut file = &self.file;
        file.rewind().map_err(|e| e.to_string())?;
        Ok(BufReader::with_capacity(256 * 1024, file))
    }
}

impl serde::Serialize for FileList {
    fn serialize<S: serde::Serializer>(&self, serializer: S) -> Result<S::Ok, S::Error> {
        use serde::ser::{Error, SerializeSeq};
        use std::io::BufRead;
        let mut reader = self.reader().map_err(S::Error::custom)?;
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

impl<'de> Deserialize<'de> for Publication {
    fn deserialize<D: serde::Deserializer<'de>>(d: D) -> Result<Self, D::Error> {
        #[derive(Deserialize)]
        struct Fields {
            files: Option<FileList>,
            #[serde(flatten)]
            rest: serde_json::Map<String, Value>,
        }
        let Fields { files, mut rest } = Fields::deserialize(d)?;
        if files.is_some() {
            rest.insert("files".into(), Value::Null);
        }
        Ok(Self {
            fields: Value::Object(rest),
            files,
        })
    }
}

impl Publication {
    pub(super) fn capture(
        mut fields: Value,
        visit: impl FnOnce(&mut dyn FnMut(Value) -> Result<(), String>) -> Result<(), String>,
    ) -> Result<Self, String> {
        fields["files"] = Value::Null;
        Ok(Self {
            fields,
            files: Some(FileList::collect(visit)?),
        })
    }

    // Only the inline API requires an owned JSON tree.
    pub(super) fn into_value(mut self) -> Result<Value, String> {
        if let Some(files) = self.files {
            self.fields["files"] = serde_json::to_value(files).map_err(|e| e.to_string())?;
        }
        Ok(self.fields)
    }

    pub(super) fn save(&self, path: &Path, signature: &str) -> Result<(), String> {
        let mut digest = Sha256::new();
        serde_json::to_writer(&mut digest, self).map_err(|e| e.to_string())?;
        let state = json!({"schema_version":1,"signature":signature,
            "result_sha256":format!("{:x}",digest.finalize()),"result":null});
        let mut writer = BufWriter::new(fs::File::create(path).map_err(|e| e.to_string())?);
        serde_json::to_writer(&mut writer, &cache::ReplaceField(&state, "result", self))
            .map_err(|e| e.to_string())?;
        writer.flush().map_err(|e| e.to_string())
    }

    pub(super) fn verified(
        state: &Path,
        signature: &str,
        limit: u64,
        visit: impl FnOnce(&mut dyn FnMut(Value) -> Result<(), String>) -> Result<(), String>,
        estimate: &str,
    ) -> Option<Self> {
        use std::io::BufRead;
        #[derive(Deserialize)]
        struct State {
            schema_version: u64,
            signature: String,
            result_sha256: String,
            result: Publication,
        }
        let meta = fs::symlink_metadata(state).ok()?;
        if !meta.is_file() || meta.len() > limit {
            return None;
        }
        let mut input = fs::File::open(state).ok()?.take(limit.saturating_add(1));
        let state: State =
            serde_json::from_reader(BufReader::with_capacity(64 * 1024, &mut input)).ok()?;
        if input.limit() == 0 || state.schema_version != 1 || state.signature != signature {
            return None;
        }
        let mut result = state.result;
        let mut digest = Sha256::new();
        serde_json::to_writer(&mut digest, &result).ok()?;
        if format!("{:x}", digest.finalize()) != state.result_sha256 {
            return None;
        }
        let list = result.files.as_ref()?;
        let mut reader = list.reader().ok()?;
        let mut line = String::new();
        let mut remaining = list.count;
        visit(&mut |actual| {
            line.clear();
            if remaining == 0
                || reader.read_line(&mut line).map_err(|e| e.to_string())? == 0
                || serde_json::from_str::<Value>(&line).map_err(|e| e.to_string())? != actual
            {
                return Err("snapshot file mismatch".into());
            }
            remaining -= 1;
            Ok(())
        })
        .ok()?;
        if remaining != 0 {
            return None;
        }
        result.fields["cache_status"] = json!("reused");
        result.fields["phase_seconds"] = json!({});
        result.fields[estimate] = json!(0);
        Some(result)
    }
}

fn reused(root: &Path, signature: &str, limit: Limits) -> Option<Publication> {
    let root = root.join("site");
    cache::directory(&root).ok()?;
    Publication::verified(
        &root.join(STATE),
        signature,
        limit.file,
        |emit| files(&root, &root, 0, limit, emit),
        "estimated_plan_bytes",
    )
}

struct Preparation {
    web: Option<website::Prepared>,
    signature: String,
}

fn prepare(
    r: &Request,
    selected: &impl serde::Serialize,
    base: &str,
    water: &Publication,
) -> Result<Preparation, String> {
    let web = r
        .website
        .as_ref()
        .map(|w| website::prepare(w, r.file_limit_bytes, &r.svg_request))
        .transpose()?;
    // Preserve the sorted JSON field order used by existing snapshots.
    #[derive(serde::Serialize)]
    struct Signature<'a, T> {
        base: &'a str,
        #[serde(skip_serializing_if = "Option::is_none")]
        publication_limit_bytes: Option<u64>,
        region_bbox: Value,
        rivers: &'a T,
        schema_version: u32,
        waterbodies_enabled: bool,
        waterbody_files: Option<&'a FileList>,
        website: Option<&'a Value>,
    }
    let mut digest = Sha256::new();
    serde_json::to_writer(
        &mut digest,
        &Signature {
            base,
            publication_limit_bytes: r.publication_limit_bytes,
            region_bbox: json!(r
                .publication_bbox
                .or(r.selection.as_ref().and_then(|s| s.region_bbox))),
            rivers: selected,
            schema_version: 2,
            waterbodies_enabled: r.waterbodies,
            waterbody_files: water.files.as_ref(),
            website: web.as_ref().map(|w| &w.signature),
        },
    )
    .map_err(|e| e.to_string())?;
    let signature = format!("{:x}", digest.finalize());
    Ok(Preparation { web, signature })
}

pub(super) fn cached(
    r: &Request,
    rows: &impl serde::Serialize,
    base: &str,
    water: &Publication,
) -> Result<Option<Publication>, String> {
    if !r.incremental {
        return Ok(None);
    }
    let prepared = prepare(r, rows, base, water)?;
    Ok(reused(&r.output_path, &prepared.signature, r.into()))
}

// Only a pure polygon outline can be redundant. A shared Wikidata ID
// alone says nothing about independent watercourses crossing a lake.
fn outline_relation(data: &crate::pbf::Imported, props: &Value) -> Option<i64> {
    let [id] = props["osm_relation_ids"].as_array()?.as_slice() else {
        return None;
    };
    let id = id.as_i64()?;
    let rel = data.relations.get(&id)?;
    if !selection::standing_relation(rel) {
        return None;
    }
    let boundary: HashSet<_> = rel
        .members
        .iter()
        .filter(|m| {
            m.kind == "way" && matches!(m.role.as_deref().unwrap_or(""), "" | "outer" | "inner")
        })
        .filter_map(|m| m.r#ref)
        .collect();
    for way in props["osm_way_ids"].as_array()? {
        let way = way.as_i64()?;
        if !boundary.contains(&way)
            || crate::raw::flowing(crate::raw::tag(&data.ways.get(&way)?.tags, "waterway"))
        {
            return None;
        }
    }
    Some(id)
}

fn visit_rivers(
    store: &Store,
    groups: Option<&crate::raw::SavedGroups>,
    r: &Request,
    mut emit: impl FnMut(Value, Option<i64>) -> Result<(), String>,
) -> Result<(), String> {
    let region = r
        .publication_bbox
        .or(r.selection.as_ref().and_then(|s| s.region_bbox));
    crate::raw::visit_publication(
        &store.datasets["region"].0,
        groups,
        |_| true,
        |segments| region.is_none_or(|b| selection::intersects(segments, b)),
        |f| {
            let outline = if r.waterbodies {
                outline_relation(&store.datasets["region"].0, &f["properties"])
            } else {
                None
            };
            emit(f, outline)
        },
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
    visit_rivers(store, groups, r, |feature, outline| {
        serde_json::to_writer(&mut writer, &(feature, outline)).map_err(|e| e.to_string())?;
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
    water: &Publication,
    staging: &Path,
) -> Result<Value, String> {
    build(
        store,
        r,
        &cache::successful_files(rows),
        base,
        water,
        staging,
        SiteMode::Inline,
    )?
    .into_value()
}

pub(super) enum SiteMode {
    Inline,
    Deferred(Option<fs::File>),
}

// The inline publisher already owns a map. The isolated catalogue needs
// only its sorted keys in memory and streams the values into the signature.
pub(super) trait RiverSelection: serde::Serialize {
    fn ids(&self) -> impl ExactSizeIterator<Item = &String>;
    fn contains(&self, id: &str) -> bool;
}

impl RiverSelection for BTreeMap<String, &Value> {
    fn ids(&self) -> impl ExactSizeIterator<Item = &String> {
        self.keys()
    }

    fn contains(&self, id: &str) -> bool {
        self.contains_key(id)
    }
}

pub(super) fn build(
    store: &mut Store,
    r: &Request,
    rows: &impl RiverSelection,
    base: &str,
    water: &Publication,
    staging: &Path,
    mode: SiteMode,
) -> Result<Publication, String> {
    let Preparation { web, signature } = prepare(r, rows, base, water)?;
    if r.incremental {
        if let Some(result) = reused(&r.output_path, &signature, r.into()) {
            return Ok(result);
        }
    }
    let started = Instant::now();
    let target = staging.join("site");
    fs::create_dir(&target).map_err(|e| e.to_string())?;
    memory::release_unused("waterbodies");
    for (name, _) in styles(r) {
        link(
            &r.output_path.join(&name),
            &target.join(&name),
            r.file_limit_bytes,
        )?;
    }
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
    for id in rows.ids() {
        let directory = target.join("rivers").join(id);
        if r.browser() {
            let from = r.output_path.join("rivers").join(id);
            link(
                &from.join("river.json.gz"),
                &directory.join("river.json.gz"),
                r.file_limit_bytes,
            )?;
            manifest.push(&crate::manifest::browser_entry(
                id,
                &directory,
                &target,
                r.file_limit_bytes,
            )?)?;
            continue;
        }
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
    let publication_limit = Limits::from(r).publication;
    let mut published_lakes = Vec::new();
    let mut water_index = if r.waterbodies {
        use std::io::BufRead;
        let list = water.files.as_ref().ok_or("missing waterbody files")?;
        for line in list.reader()?.lines() {
            let ack: Value = serde_json::from_str(&line.map_err(|e| e.to_string())?)
                .map_err(|e| e.to_string())?;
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
        visit_index_array(&mut file, publication_limit, "entries", |mut e| {
            if r.browser() {
                e["artifacts"]["browser_diagram"] = json!(true);
            }
            if let Some(ids) = e["osm_relation_ids"].as_array() {
                published_lakes.extend(ids.iter().filter_map(Value::as_i64));
            }
            manifest.push(&water_entry(&e))
        })?;
        published_lakes.sort_unstable();
        Some(file)
    } else {
        None
    };
    let page_count = manifest.count;
    let largest_entry = manifest.largest_entry;
    let manifest_len = manifest.finish(None, publication_limit)?;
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
    if let Some(b) = region {
        fields.push(("region_bbox", encode(&json!(b))));
    }
    let mut catalogue = ArrayFile::new(
        &target.join("catalogue.geojson"),
        named_raw(fields),
        "features",
    )?;
    let mut bbox: Option<[f64; 4]> = None;
    let mut emit = |f: Value| -> Result<(), String> {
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
    let mut outline_ways = BTreeMap::new();
    let mut river = |mut f: Value, outline: Option<i64>| -> Result<(), String> {
        let props = &mut f["properties"];
        let id = props["river_id"]
            .as_str()
            .or_else(|| props["wikidata_id"].as_str())
            .ok_or("missing publication identity")?;
        let available = rows.contains(id);
        if let Some(rel) =
            outline.filter(|rid| !available && published_lakes.binary_search(rid).is_ok())
        {
            outline_ways.insert(rel, props["osm_way_ids"].take());
            return Ok(());
        }
        props["diagram_available"] = json!(available);
        emit(f)
    };
    let defer = matches!(mode, SiteMode::Deferred(_));
    if let SiteMode::Deferred(Some(file)) = mode {
        for feature in serde_json::Deserializer::from_reader(BufReader::new(file))
            .into_iter::<(Value, Option<i64>)>()
        {
            let (f, outline) = feature.map_err(|e| e.to_string())?;
            river(f, outline)?;
        }
    } else {
        visit_rivers(store, None, r, &mut river)?;
    }
    store.discard_batch_key("region");
    let water_count = if let Some(mut file) = water_index.take() {
        visit_index_array(&mut file, publication_limit, "features", |mut f| {
            let props = f["properties"]
                .as_object_mut()
                .ok_or("invalid waterbody properties")?;
            let ids = props["osm_relation_ids"].clone();
            if let Some(ids) = ids.as_array() {
                for rel in ids.iter().filter_map(Value::as_i64) {
                    if let Some(Value::Array(ways)) = outline_ways.remove(&rel) {
                        let target = props
                            .get_mut("osm_way_ids")
                            .and_then(Value::as_array_mut)
                            .ok_or("invalid waterbody way IDs")?;
                        target.extend(ways);
                        target.sort_unstable_by_key(Value::as_i64);
                        target.dedup();
                    }
                }
            }
            emit(f)
        })?
    } else {
        0
    };
    // Both arrays are streamed. Allow for one decoded item and for the
    // retained names, sorted SEO records and URLs when producing the website.
    let peak_item = catalogue.largest_entry.max(largest_entry);
    catalogue.finish(bbox, publication_limit)?;
    // Reserve the encoded manifest size for variable strings, plus page
    // records, sort keys, index links and copies of the configured URL.
    let pages = if let Some(site) = &r.website {
        site.site_url
            .len()
            .checked_mul(6)
            .and_then(|n| n.checked_add(1024))
            .and_then(|n| n.checked_mul(page_count))
            .and_then(|n| n.checked_add(manifest_len))
            .ok_or("website plan estimate overflow")?
    } else {
        0
    };
    let estimate = peak_item
        .checked_mul(16)
        .and_then(|n| n.checked_add(pages))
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
        Ok(pending.into())
    } else {
        drop(web);
        resume(
            r,
            rows,
            rows.ids().len(),
            base,
            water,
            staging,
            pending.into(),
        )
    }
}

pub(super) fn resume(
    r: &Request,
    rows: &impl serde::Serialize,
    river_count: usize,
    base: &str,
    water: &Publication,
    staging: &Path,
    pending: Publication,
) -> Result<Publication, String> {
    // Only a pending site needs the verified rows streamed into its signature.
    if pending.fields["pending_site"] != true {
        return Ok(pending);
    }
    let pending = pending.fields;
    let started = Instant::now();
    let Preparation { web, signature } = prepare(r, rows, base, water)?;
    if pending["signature"] != signature {
        return Err("publication inputs changed during catalogue handoff".into());
    }
    let target = staging.join("site");
    let phase = memory::Phase::start("site_reload");
    let mut manifest = fs::File::open(target.join("manifest.json")).map_err(|e| e.to_string())?;
    phase.complete();
    let water_count: usize =
        serde_json::from_value(pending["water_count"].clone()).map_err(|e| e.to_string())?;
    let estimate: usize =
        serde_json::from_value(pending["estimate"].clone()).map_err(|e| e.to_string())?;
    let elapsed = pending["elapsed"]
        .as_f64()
        .ok_or("missing catalogue timing")?;
    let bbox = &pending["bbox"];
    let phase = memory::Phase::start("catalogue_tiles");
    let mut file = fs::File::open(target.join("catalogue.geojson")).map_err(|e| e.to_string())?;
    let runtime = &r.model_configuration["features"];
    let tile_request = json!({"schema_version":53,"catalogue":{"bbox":bbox},"manifest":null,
        "geos_library":runtime["geos_library"],"geos_version":runtime["geos_version"],"output_dir":target});
    let publication_limit = Limits::from(r).publication;
    let mut catalogue_count = 0;
    let tile_count = crate::catalogue_tiles::publish(
        tile_request,
        r.browser(),
        r.incremental.then(|| r.output_path.join("site")).as_deref(),
        |emit| {
            catalogue_count = visit_index_array(&mut file, publication_limit, "features", emit)?;
            Ok(())
        },
        |emit| visit_index_array(&mut manifest, publication_limit, "rivers", emit).map(|_| ()),
    )?;
    drop(file);
    phase.complete();
    memory::release_unused("catalogue_tiles");
    let phase = memory::Phase::start("website");
    let website = match (&r.website, web) {
        (Some(request), Some(prepared)) => {
            website::publish(request, prepared, &target, manifest, r)?
        }
        _ => json!({"enabled":false}),
    };
    phase.complete();
    memory::release_unused("website");
    let phase = memory::Phase::start("site_install");
    let mut result = json!({"enabled":true,"website":website,"cache_status":"published","rivers":river_count,"waterbodies":water_count,
        "catalogue_features":catalogue_count,"tiles":tile_count,
        "estimated_plan_bytes":estimate});
    result["files"] = Value::Null;
    let files = FileList::capture(&target, r.into())?;
    result["phase_seconds"] = json!({"total":elapsed+started.elapsed().as_secs_f64()});
    let result = Publication {
        fields: result,
        files: Some(files),
    };
    result.save(&target.join(STATE), &signature)?;
    waterbodies::install_named(&r.output_path, &target, "site", BACKUP)?;
    phase.complete();
    Ok(result)
}

// Manifest and catalogue are produced in different phases. Rewind the same
// file and skip the other array without building its JSON tree.
fn visit_index_array(
    file: &mut fs::File,
    limit: u64,
    field: &str,
    mut emit: impl FnMut(Value) -> Result<(), String>,
) -> Result<usize, String> {
    visit_typed_array(file, limit, field, &mut emit)
}

pub(super) fn visit_typed_array<T: serde::de::DeserializeOwned>(
    file: &mut fs::File,
    limit: u64,
    field: &str,
    emit: &mut dyn FnMut(T) -> Result<(), String>,
) -> Result<usize, String> {
    use serde::de::{
        DeserializeSeed, Deserializer, Error, IgnoredAny, MapAccess, SeqAccess, Visitor,
    };
    use std::io::{BufReader, Seek};
    struct Items<'a, T>(&'a str, &'a mut dyn FnMut(T) -> Result<(), String>);
    impl<'de, T: Deserialize<'de>> DeserializeSeed<'de> for Items<'_, T> {
        type Value = usize;
        fn deserialize<D: Deserializer<'de>>(self, d: D) -> Result<usize, D::Error> {
            d.deserialize_seq(self)
        }
    }
    impl<'de, T: Deserialize<'de>> Visitor<'de> for Items<'_, T> {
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
            while let Some(item) = seq.next_element::<T>()? {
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
        .deserialize_map(Items(field, emit))
        .map_err(|e| e.to_string())?;
    decoder.end().map_err(|e| e.to_string())?;
    Ok(count)
}

#[cfg(test)]
mod cache_tests {
    fn limits(file: u64) -> Limits {
        Limits {
            file,
            publication: file,
        }
    }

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
    fn only_root_streams_use_the_publication_limit() {
        let root = tempfile::tempdir().unwrap();
        let site = root.path();
        let split = Limits {
            file: 4,
            publication: 8,
        };
        for name in ["manifest.json", "catalogue.geojson"] {
            fs::write(site.join(name), b"12345678").unwrap();
        }
        assert_eq!(FileList::capture(site, split).unwrap().count, 2);
        assert!(FileList::capture(site, limits(4)).is_err());
        fs::create_dir(site.join("rivers")).unwrap();
        fs::write(site.join("rivers/manifest.json"), b"12345").unwrap();
        assert!(FileList::capture(site, split).is_err());
        fs::remove_file(site.join("rivers/manifest.json")).unwrap();
        fs::write(site.join("catalogue.geojson"), b"123456789").unwrap();
        assert!(FileList::capture(site, split).is_err());
    }

    #[test]
    fn typed_manifest_can_stop_before_later_invalid_rows() {
        #[derive(Deserialize)]
        struct Row {
            name: String,
        }
        let mut file = tempfile::tempfile().unwrap();
        file.write_all(br#"{"rivers":[{"name":"Main","ignored":[1,2]},{}]}"#)
            .unwrap();
        let mut seen = Vec::new();
        let result = visit_typed_array(&mut file, 1024, "rivers", &mut |row: Row| {
            seen.push(row.name);
            Ok(())
        });
        assert!(result.unwrap_err().contains("missing field"));
        assert_eq!(seen, ["Main"]);
        let stopped =
            visit_typed_array(&mut file, 1024, "rivers", &mut |_: Row| Err("stop".into()));
        assert!(stopped.unwrap_err().contains("stop"));
    }

    #[test]
    fn streamed_catalogue_tracks_peak_entry_but_limits_the_whole_file() {
        let root = tempfile::tempdir().unwrap();
        let mut out = ArrayFile::new(
            &root.path().join("catalogue.geojson"),
            r#"{"version":1}"#.into(),
            "features",
        )
        .unwrap();
        assert_eq!(out.largest_entry, 0);
        out.push("12345").unwrap();
        for _ in 0..1000 {
            out.push("1").unwrap();
        }
        assert_eq!(out.largest_entry, 5);
        assert!(out.finish(None, 1024).is_err());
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
                for name in [
                    "z.html",
                    "nested/Ü.json",
                    "b-long-publication-filename.json",
                    "a.txt",
                ] {
                    fs::write(site.join(name), name).unwrap();
                }
                for name in [
                    "a.txt",
                    "b-long-publication-filename.json",
                    "nested/Ü.json",
                    "z.html",
                ] {
                    expected["files"]
                        .as_array_mut()
                        .unwrap()
                        .push(file(&site.join(name), &format!("site/{name}"), 4096).unwrap());
                }
            }
            let result = Publication {
                fields: json!({"enabled":true,"files":null,"tiles":5}),
                files: Some(FileList::capture(site, limits(4096)).unwrap()),
            };
            let restored: Publication =
                serde_json::from_slice(&serde_json::to_vec(&result).unwrap()).unwrap();
            assert_eq!(hash(&restored), hash(&expected));
            assert_eq!(serde_json::to_value(&restored).unwrap(), expected);
            assert_eq!(hash(&result), hash(&expected));
            assert_eq!(
                serde_json::to_vec(&result).unwrap(),
                serde_json::to_vec(&expected).unwrap()
            );
            assert_eq!(serde_json::to_value(&result).unwrap(), expected);
        }
        assert!(FileList::capture(site, limits(1)).is_err());
    }

    fn snapshot(root: &Path) -> Value {
        let site = root.join("site");
        fs::create_dir(&site).unwrap();
        fs::write(site.join("index.html"), "native page").unwrap();
        fs::write(site.join("catchments.js"), "native script").unwrap();
        let result = json!({"enabled":true,"cache_status":"published",
            "files":FileList::capture(&site, limits(4096)).unwrap(),
            "phase_seconds":{"total":12.0},"estimated_plan_bytes":123});
        let state = json!({"schema_version":1,"signature":"fixture",
            "result_sha256":hash(&result),"result":result});
        fs::write(site.join(STATE), state.to_string()).unwrap();
        result
    }

    #[test]
    fn streamed_state_rejects_invalid_limits_hashes_and_lists() {
        let root = tempfile::tempdir().unwrap();
        snapshot(root.path());
        let path = root.path().join("site").join(STATE);
        let bytes = fs::read(&path).unwrap();
        let limit = bytes.len() as u64;
        assert!(reused(root.path(), "fixture", limits(limit)).is_some());
        assert!(reused(root.path(), "fixture", limits(limit - 1)).is_none());
        assert!(reused(root.path(), "other", limits(4096)).is_none());
        let mut state: Value = serde_json::from_slice(&bytes).unwrap();
        state["result_sha256"] = json!("bad");
        fs::write(&path, state.to_string()).unwrap();
        assert!(reused(root.path(), "fixture", limits(4096)).is_none());
        state["result"]["files"].as_array_mut().unwrap().reverse();
        state["result_sha256"] = json!(hash(&state["result"]));
        fs::write(&path, state.to_string()).unwrap();
        assert!(reused(root.path(), "fixture", limits(4096)).is_none());
        fs::write(&path, &bytes[..bytes.len() - 1]).unwrap();
        assert!(reused(root.path(), "fixture", limits(4096)).is_none());
    }

    #[test]
    fn official_catchment_additions_do_not_invalidate_native_publication() {
        let root = tempfile::tempdir().unwrap();
        let original = snapshot(root.path());
        let site = root.path().join("site");
        assert!(reused(root.path(), "fixture", limits(4096)).is_some());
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
        let result = reused(root.path(), "fixture", limits(4096))
            .expect("GKZ helper must preserve the native cache");
        let result = serde_json::to_value(result).unwrap();
        assert_eq!(result["files"], original["files"]);
        assert_eq!(result["cache_status"], "reused");
        assert_eq!(result["phase_seconds"], json!({}));
        assert_eq!(result["estimated_plan_bytes"], 0);
        fs::write(site.join("catchments-report.json"), "updated report").unwrap();
        assert!(reused(root.path(), "fixture", limits(4096)).is_some());
    }

    #[test]
    fn native_catchments_script_and_other_native_files_remain_content_bound() {
        let root = tempfile::tempdir().unwrap();
        snapshot(root.path());
        let site = root.path().join("site");
        // Equal byte count must not hide a changed native asset.
        fs::write(site.join("catchments.js"), "edited script").unwrap();
        assert!(reused(root.path(), "fixture", limits(4096)).is_none());
        fs::write(site.join("catchments.js"), "native script").unwrap();
        assert!(reused(root.path(), "fixture", limits(4096)).is_some());
        fs::write(site.join("unexpected.json"), "new").unwrap();
        assert!(reused(root.path(), "fixture", limits(4096)).is_none());
        fs::remove_file(site.join("unexpected.json")).unwrap();
        fs::remove_file(site.join("index.html")).unwrap();
        assert!(reused(root.path(), "fixture", limits(4096)).is_none());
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
        assert!(reused(root.path(), "fixture", limits(4096)).is_none());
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
        assert!(reused(root.path(), "fixture", limits(4096)).is_none());
    }
}
