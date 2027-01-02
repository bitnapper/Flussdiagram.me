//! Direct PBF-to-river-files execution with native cache and checkpoint recovery.
#[path = "native_build_cache.rs"]
mod cache;
#[path = "native_build_directory.rs"]
mod directory;
#[path = "native_build_fingerprints.rs"]
mod fingerprints;
#[path = "native_build_jobs.rs"]
mod jobs;
#[path = "native_build_links.rs"]
mod links;
#[path = "native_build_memory.rs"]
pub(super) mod memory;
#[path = "native_build_noop.rs"]
mod noop;
#[path = "native_build_processes.rs"]
pub(super) mod processes;
#[path = "native_build_publication.rs"]
mod publication;
#[path = "native_build_region_input.rs"]
mod region_input;
#[path = "native_build_region_snapshot.rs"]
mod region_snapshot;
#[path = "native_build_replay.rs"]
mod replay;
#[path = "native_build_report.rs"]
mod report;
#[path = "native_build_review.rs"]
mod review;
#[path = "native_build_selection.rs"]
mod selection;
#[path = "native_build_timings.rs"]
mod timings;
#[path = "native_build_waterbodies.rs"]
mod waterbodies;
#[path = "native_build_website.rs"]
mod website;
use super::*;
use serde::Deserialize;
use sha2::{Digest, Sha256};
use std::fs;
use std::path::PathBuf;
use std::sync::Arc;
use std::time::Instant;
pub(crate) use website::refresh as refresh_website;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Request {
    schema_version: u32,
    #[serde(default)]
    incremental: bool,
    #[serde(default)]
    finalize_from: Option<PathBuf>,
    #[serde(default)]
    areas: bool,
    #[serde(default)]
    waterbodies: bool,
    #[serde(default)]
    publication: bool,
    #[serde(default)]
    website: Option<website::Request>,
    paths: Vec<String>,
    osmium_command: String,
    filters: Vec<String>,
    casefold: HashMap<char, String>,
    whitespace: String,
    river_ids: Vec<String>,
    #[serde(default)]
    selection: Option<selection::Request>,
    #[serde(default)]
    review: Option<review::Request>,
    #[serde(default)]
    jobs: Option<Value>,
    #[serde(default)]
    publication_bbox: Option<[f64; 4]>,
    model_configuration: Value,
    svg_request: Value,
    workers: usize,
    batch_size: usize,
    retained_limit_bytes: usize,
    file_limit_bytes: u64,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    publication_limit_bytes: Option<u64>,
    output_path: PathBuf,
}

impl Request {
    fn browser(&self) -> bool {
        self.website
            .as_ref()
            .is_some_and(|web| web.browser_wasm.is_some())
    }
    fn river_files(&self) -> &'static [&'static str] {
        if self.browser() {
            &["river.json.gz"]
        } else {
            &["river.json", "river.geojson", "river.svg"]
        }
    }
}

// Preserve existing output and every completed river checkpoint on fatal errors.
// Roll back only a new output directory without a completed checkpoint.
struct Output {
    path: PathBuf,
    committed: bool,
}
impl Drop for Output {
    fn drop(&mut self) {
        if !self.committed {
            let _ = fs::remove_dir_all(&self.path);
        }
    }
}
fn identity(id: &str) -> bool {
    let mut chars = id.chars();
    matches!(chars.next(), Some('Q' | 'R' | 'W'))
        && id.len() > 1
        && id.len() <= 256
        && chars.all(|c| c.is_ascii_alphanumeric() || c == '_' || c == '-')
}
pub(super) fn validate(r: &Request) -> Result<(), String> {
    if let Some(review) = &r.review {
        review::validate(review, &r.output_path)?;
    }
    if r.publication_bbox.is_some() && (!r.publication || r.selection.is_some())
        || r.jobs.as_ref().is_some_and(|v| !jobs::validate(v))
        || r.publication_bbox
            .is_some_and(|b| b.iter().any(|v| !v.is_finite()) || b[0] >= b[2] || b[1] >= b[3])
    {
        return Err("invalid native jobs or publication bbox".into());
    }
    if let Some(selection) = &r.selection {
        selection::validate(selection)?;
        if !r.river_ids.is_empty() {
            return Err("native selection and explicit river IDs are mutually exclusive".into());
        }
    }
    if let Some(web) = &r.website {
        website::validate(web)?;
        if !r.publication {
            return Err("website requires publication".into());
        }
    }
    let mut ids = HashSet::new();
    if r.schema_version != 127
        || r.paths.is_empty()
        || r.osmium_command.is_empty()
        || r.filters.is_empty()
        || r.river_ids.is_empty() && r.selection.is_none() && r.finalize_from.is_none()
        || r.river_ids.len() > 100_000
        || r.river_ids
            .iter()
            .any(|id| !identity(id) || !ids.insert(id))
        || !(1..=32).contains(&r.workers)
        || !(1..=1024).contains(&r.batch_size)
        || r.retained_limit_bytes == 0
        || r.file_limit_bytes == 0
        || r.file_limit_bytes == u64::MAX
        || matches!(r.publication_limit_bytes, Some(0 | u64::MAX))
        || !r.output_path.is_absolute()
    {
        return Err("invalid schema-127 native build plan or limits".into());
    }
    serde_json::from_value::<batch::Configuration>(r.model_configuration.clone())
        .map_err(|e| e.to_string())?;
    if r.publication && r.svg_request["plan_request"]["embedded"] != true {
        return Err("native publication requires embedded river SVGs".into());
    }
    if r.svg_request["schema_version"] != 125
        || r.svg_request.get("output_path").is_some()
        || r.svg_request.get("event_tokens").is_some()
        || r.svg_request.get("passage_tokens").is_some()
        || !r.svg_request["plan_request"].is_object()
        || r.svg_request["plan_request"].get("model").is_some()
        || r.svg_request["plan_request"].get("y_queries").is_some()
    {
        return Err("native build requires an unbound schema-125 SVG request".into());
    }
    Ok(())
}
fn file(path: &Path, relative: &str, limit: u64) -> Result<Value, String> {
    let mut stream = fs::File::open(path)
        .map_err(|e| e.to_string())?
        .take(limit + 1);
    let mut hash = Sha256::new();
    let mut bytes = 0u64;
    let mut buffer = [0u8; 64 * 1024];
    loop {
        let count = stream.read(&mut buffer).map_err(|e| e.to_string())?;
        if count == 0 {
            break;
        }
        bytes += count as u64;
        hash.update(&buffer[..count]);
    }
    if bytes == 0 {
        return Err(format!(
            "native build output is empty: {relative} ({})",
            path.display()
        ));
    }
    if bytes > limit {
        let size = stream
            .get_ref()
            .metadata()
            .map(|m| m.len())
            .unwrap_or(bytes);
        return Err(format!(
            "native build output byte limit exceeded: {relative} ({}): {size} bytes, limit {limit} bytes",
            path.display()
        ));
    }
    Ok(json!({"path":relative,"bytes":bytes,"sha256":format!("{:x}",hash.finalize())}))
}
fn publish(
    store: &Store,
    areas: &BuildAreas,
    key: &str,
    id: &str,
    row: &Value,
    directory: &Path,
    r: &Request,
) -> Result<Value, String> {
    fs::create_dir(directory).map_err(|e| e.to_string())?;
    let json_started = Instant::now();
    // Native batches finish graph-dependent work before handing off the model.
    let model = &store
        .values
        .get(key)
        .ok_or("missing native batch result")?
        .0["model"];
    let identity = model["wikidata_id"]
        .as_str()
        .filter(|s| !s.is_empty())
        .or_else(|| model["river_id"].as_str());
    if identity != Some(id) {
        return Err("native model belongs to a different river".into());
    }
    let written = crate::retained_model_json::write_prepared(
        model,
        key,
        id,
        json!({"schema_version":126,
        "metadata_file":row["metadata"],"metadata_limit_bytes":r.file_limit_bytes,
        "output_path":directory.join("river.json")}),
    )?;
    let json_seconds = json_started.elapsed().as_secs_f64();
    let area_started = Instant::now();
    if r.areas {
        let enriched = directory.join("river.areas.json");
        let input = directory.join("river.json");
        let dataset = &store.datasets["region"].0;
        // Large intersections and JSON trees leave allocator pages behind
        // in the coordinator long after the area query has completed.
        if let Some(archive) = areas
            .archive
            .as_ref()
            .filter(|_| written["bytes"].as_u64().unwrap_or(0) >= 256 * 1024)
        {
            let ids = crate::area_json::publication_main_nodes(&input, r.file_limit_bytes, id)?;
            let coordinates = ids
                .into_iter()
                .map(|id| dataset.nodes.get(&id).map(|n| [n.lon, n.lat]))
                .collect::<Option<Vec<_>>>()
                .unwrap_or_default();
            let features = &r.model_configuration["features"];
            processes::child_output(
                "area-enrich",
                json!({
                    "archive":archive.path(), "signature":areas.signature,
                    "geos_library":features["geos_library"], "geos_version":features["geos_version"],
                    "request":{"schema_version":105,"river_id":id,"input_path":input,
                        "output_path":enriched,"input_limit_bytes":r.file_limit_bytes,
                        "input_sha256":written["sha256"],"main_coordinates":coordinates}
                }),
                std::process::Stdio::null(),
            )?;
        } else {
            crate::area_json::enrich_dataset(
                json!({"schema_version":106,"river_id":id,
                    "input_path":input,"output_path":enriched,
                    "input_limit_bytes":r.file_limit_bytes}),
                &store.area_indices["areas"],
                dataset,
            )?;
        }
        fs::rename(enriched, directory.join("river.json")).map_err(|e| e.to_string())?;
    }
    let area_seconds = area_started.elapsed().as_secs_f64();
    let svg_started = Instant::now();
    if !r.browser() {
        let mut svg = r.svg_request.clone();
        if r.website.is_some() && svg["stylesheet_reference"].is_null() {
            if let Some(css) = svg["stylesheet"].as_str() {
                let name = crate::svg_reuse::stylesheet_name(css);
                svg["stylesheet"] = Value::Null;
                svg["stylesheet_reference"] = json!(format!("../../{name}"));
            }
        }
        svg["output_path"] = json!(directory.join("river.svg"));
        // Rendering expands the model into a document and a layout plan.
        // Keep these temporary allocations out of subsequent isolated batches.
        if written["bytes"].as_u64().unwrap_or(0) >= 256 * 1024
            && crate::runtime_profile::memory_option("FLUSSDIAGRAMME_BATCH_PROCESS")
        {
            processes::child_output("river-svg", (id, model, svg), std::process::Stdio::null())?;
        } else {
            crate::river_document::retained_file(model, id, svg)?;
        }
    }
    let svg_seconds = svg_started.elapsed().as_secs_f64();
    let files_started = Instant::now();
    let geojson = row["geojson"]["file"]["output_path"]
        .as_str()
        .ok_or("missing prepared GeoJSON path")?;
    if r.browser() {
        publication::bundle(
            &directory.join("river.json"),
            Path::new(geojson),
            r.file_limit_bytes,
        )?;
        fs::remove_file(geojson).map_err(|e| e.to_string())?;
        if r.incremental {
            crate::artifact_reuse::preserve_stamp(
                &r.output_path.join("rivers").join(id).join("river.json.gz"),
                &directory.join("river.json.gz"),
            );
        }
    } else {
        fs::rename(geojson, directory.join("river.geojson")).map_err(|e| e.to_string())?;
    }
    let mut files = Vec::new();
    for &name in r.river_files() {
        files.push(file(
            &directory.join(name),
            &format!("rivers/{id}/{name}"),
            r.file_limit_bytes,
        )?);
    }
    Ok(
        json!({"files":files,"facts":crate::publication_view::facts(model)?,
        "phase_seconds":{"river_json":json_seconds,"svg":svg_seconds,
            "files_and_hashes":files_started.elapsed().as_secs_f64(),
            "area_enrichment":if r.areas {area_seconds} else {0.0}}}),
    )
}
// A valid render hit may have stale area fields. Re-evaluate them from
// the same model's main path and branch coordinates, leaving SVG and GeoJSON
// alone. Replace changed files and checkpoint together using the usual commit.
fn refresh_cached_areas(
    store: &Store,
    r: &Request,
    id: &str,
    directory: &Path,
    signatures: (&str, &str),
    row: &mut Value,
) -> Result<bool, String> {
    let (river_signature, area_signature) = signatures;
    let original = r.output_path.join("rivers").join(id);
    fs::create_dir(directory).map_err(|e| e.to_string())?;
    let name = r.river_files()[0];
    let refreshed = directory.join(name);
    crate::area_json::enrich_dataset(
        json!({"schema_version":106,"river_id":id,
            "input_path":original.join(name),"output_path":refreshed,
            "input_limit_bytes":r.file_limit_bytes}),
        &store.area_indices["areas"],
        &store.datasets["region"].0,
    )?;
    if r.browser() {
        let bytes = fs::read(&refreshed).map_err(|e| e.to_string())?;
        fs::write(&refreshed, crate::compressed::encode(&bytes)?).map_err(|e| e.to_string())?;
    }
    let ack = file(
        &refreshed,
        &format!("rivers/{id}/{name}"),
        r.file_limit_bytes,
    )?;
    let changed = row["files"][0] != ack;
    if changed {
        row["files"][0] = ack;
        for &name in &r.river_files()[1..] {
            let from = original.join(name);
            let to = directory.join(name);
            if fs::hard_link(&from, &to).is_err() {
                fs::copy(from, to).map_err(|e| e.to_string())?;
            }
        }
        cache::save(directory, river_signature, Some(area_signature), id, row)?;
        cache::commit(&r.output_path, directory, id)?;
    } else {
        fs::remove_dir_all(directory).map_err(|e| e.to_string())?;
        cache::save(&original, river_signature, Some(area_signature), id, row)?;
    }
    Ok(changed)
}

#[derive(Default)]
struct BuildAreas {
    archive: Option<tempfile::NamedTempFile>,
    signature: Option<String>,
    pending: Option<(crate::areas::Request, usize, usize)>,
    source_seconds: f64,
    index_seconds: f64,
}
impl BuildAreas {
    fn source(r: &Request) -> Value {
        json!({
            "paths":r.paths,"osmium_command":r.osmium_command,
            "geos_library":r.model_configuration["features"]["geos_library"],
            "geos_version":r.model_configuration["features"]["geos_version"]
        })
    }

    fn prepare(
        r: &Request,
        root: &std::path::Path,
        shared: Option<&[String]>,
        started: Instant,
    ) -> Result<(tempfile::NamedTempFile, f64), String> {
        let file = tempfile::NamedTempFile::new_in(root).map_err(|e| e.to_string())?;
        let mut source = Self::source(r);
        if let Some(paths) = shared {
            source["paths"] = json!(paths);
        }
        processes::child_output(
            "areas",
            &source,
            file.reopen().map_err(|e| e.to_string())?.into(),
        )?;
        Ok((file, started.elapsed().as_secs_f64()))
    }

    fn import(
        store: &mut Store,
        r: &Request,
        prepared: Option<(tempfile::NamedTempFile, f64)>,
    ) -> Result<Self, String> {
        if !r.areas || r.river_ids.is_empty() {
            return Ok(Self::default());
        }
        let started = Instant::now();
        if let Some((file, elapsed)) = prepared {
            let (request, signature, bytes) = crate::areas::Request::prepared(
                file.reopen().map_err(|e| e.to_string())?,
                &r.model_configuration["features"],
            )?;
            store.check_area_budget(bytes)?;
            store.area_bytes += bytes;
            return Ok(Self {
                archive: Some(file),
                signature: Some(signature),
                pending: Some((request, bytes, bytes)),
                source_seconds: elapsed + started.elapsed().as_secs_f64(),
                ..Self::default()
            });
        }
        eprintln!("Rust: importing boundary data");
        store.check_area_budget(2 * 1024 * 1024)?;
        let request = crate::areas::Request::from_pbf(Self::source(r))?;
        let mut areas = Self::reserve(store, request)?;
        areas.source_seconds = started.elapsed().as_secs_f64();
        Ok(areas)
    }

    fn reserve(store: &mut Store, request: crate::areas::Request) -> Result<Self, String> {
        let signature = request.source_signature()?;
        let index_bytes = request.estimated_retained_bytes()?;
        // Preserve the index allowance during model batches and account for a
        // larger deferred source when it contains many unused boundary records.
        let reserved = index_bytes.max(request.pbf_source_bytes());
        store.check_area_budget(reserved)?;
        store.area_bytes += reserved;
        Ok(Self {
            signature: Some(signature),
            pending: Some((request, index_bytes, reserved)),
            ..Self::default()
        })
    }

    fn ensure_index(&mut self, store: &mut Store) -> Result<(), String> {
        if let Some((request, bytes, reserved)) = self.pending.take() {
            let started = Instant::now();
            store.area_bytes -= reserved;
            let index = crate::areas::Index::start(request, bytes)?;
            store.area_indices.insert("areas".into(), index);
            store.area_bytes += bytes;
            self.index_seconds = started.elapsed().as_secs_f64();
            eprintln!(
                "Rust: area index ready in {:.1}s; {}",
                self.index_seconds,
                memory::status()
            );
        }
        Ok(())
    }

    fn release(&mut self, store: &mut Store) -> Result<Value, String> {
        if let Some((_, _, reserved)) = self.pending.take() {
            store.area_bytes -= reserved;
        }
        if let Some(index) = store.area_indices.remove("areas") {
            store.area_bytes -= index.bytes;
            // The full inventory is only needed after the last river batch.
            return index.report("areas", 103);
        }
        Ok(Value::Null)
    }
}

pub(super) fn run_stage(
    mut r: Request,
    plan: Value,
    snapshot: Option<PathBuf>,
    defer_finalization: bool,
) -> Result<Value, String> {
    validate(&r)?;
    if r.finalize_from.is_some() {
        return Err("replay requires the native build supervisor".into());
    }
    // The finalizer independently hashes the inputs again when it validates
    // this checkpoint. Both model-stage signatures can share this snapshot.
    let initial_inputs = defer_finalization
        .then(|| cache::input_digests(&r))
        .transpose()?;
    let finalization_input_signature = initial_inputs
        .as_ref()
        .map(|inputs| cache::signature_with_inputs(&r, inputs))
        .transpose()?;
    let mut review_state = r.review.as_ref().map(review::State::open).transpose()?;
    let started = Instant::now();
    let runtime = cache::runtime_identity()?;
    eprintln!("Rust: runtime {}", runtime);
    let existing = r.output_path.try_exists().map_err(|e| e.to_string())?;
    if existing && !r.incremental {
        return Err("new native output directory already exists".into());
    }
    if !existing {
        fs::create_dir(&r.output_path).map_err(|e| e.to_string())?;
    }
    let mut output = Output {
        path: r.output_path.clone(),
        committed: existing,
    };
    let _lock = cache::initialize(&r.output_path, existing)?;
    if !existing {
        fs::create_dir(r.output_path.join("rivers")).map_err(|e| e.to_string())?;
    }
    publication::install_styles(&r)?;
    cache::recover(&r.output_path)?;
    waterbodies::recover(&r.output_path)?;
    waterbodies::recover_named(&r.output_path, "site", ".native-site-backup")?;
    let staging = tempfile::Builder::new()
        .prefix(".flussdiagramme-build-")
        .tempdir_in(&r.output_path)
        .map_err(|e| e.to_string())?;
    let rivers = staging.path().join("rivers");
    let work = staging.path().join("work");
    fs::create_dir(&rivers).map_err(|e| e.to_string())?;
    fs::create_dir(&work).map_err(|e| e.to_string())?;
    // Only an in-process finalizer needs the complete regional dataset.
    // River-only builds can release it as soon as the archive is ready.
    let archive_enabled = (defer_finalization || !(r.waterbodies || r.publication))
        && crate::runtime_profile::memory_option("FLUSSDIAGRAMME_REGIONAL_ARCHIVE");
    let isolated_region =
        archive_enabled && crate::runtime_profile::memory_option("FLUSSDIAGRAMME_REGION_PROCESS");
    let has_targets = r.selection.is_some() || !r.river_ids.is_empty();
    let prepare_boundaries = has_targets
        && r.areas
        && crate::runtime_profile::memory_option("FLUSSDIAGRAMME_AREA_ARCHIVE")
        && crate::runtime_profile::memory_option("FLUSSDIAGRAMME_AREA_PROCESS");
    let shared = ((prepare_boundaries || (has_targets && !r.areas && isolated_region))
        && crate::runtime_profile::memory_option("FLUSSDIAGRAMME_SHARED_PBF")
        && crate::pbf::shared::supported(&r.paths, &r.filters))
    .then(|| {
        (0..r.paths.len())
            .map(|i| {
                staging
                    .path()
                    .join(format!("shared-{i}.pbf"))
                    .to_string_lossy()
                    .into_owned()
            })
            .collect::<Vec<_>>()
    });
    let source_started = Instant::now();
    // Finish scanning the original sources before mapping regional nodes.
    // Without an area consumer the temporary files need only river filters.
    if let Some(paths) = &shared {
        processes::child_output(
            "shared-pbf",
            json!({"paths": r.paths, "filters": r.filters, "targets": paths,
                   "boundaries": prepare_boundaries}),
            std::process::Stdio::null(),
        )?;
    }
    let prefilter_seconds = if shared.is_some() && !prepare_boundaries {
        source_started.elapsed().as_secs_f64()
    } else {
        0.0
    };
    let prepared_areas = prepare_boundaries
        .then(|| BuildAreas::prepare(&r, staging.path(), shared.as_deref(), source_started))
        .transpose()?;
    let mut store = Store::empty(r.retained_limit_bytes);
    store.model_pool = Some(batch::parallel::Pool::default());
    let region = if isolated_region {
        use std::io::Seek;
        let mut file = tempfile::tempfile_in(staging.path()).map_err(|e| e.to_string())?;
        processes::child_output(
            "region",
            json!({"plan":plan,"inputs":initial_inputs,"snapshot":snapshot,"shared":shared}),
            file.try_clone().map_err(|e| e.to_string())?.into(),
        )?;
        file.rewind().map_err(|e| e.to_string())?;
        let (region, ids, workers): (Region, Vec<String>, usize) = store.restore_region(file)?;
        r.river_ids = ids;
        r.workers = workers;
        r.model_configuration["finalize"]["way_river_ids"] = json!([]);
        eprintln!("Rust: regional handoff loaded; {}", memory::status());
        region
    } else {
        let (mut region, originals) = prepare_region(
            &mut store,
            &mut r,
            staging.path(),
            initial_inputs,
            if archive_enabled {
                RegionMode::Archived
            } else {
                RegionMode::Resident
            },
            snapshot.as_deref(),
            shared.as_deref(),
        )?;
        index_region(&mut store, &r, staging.path(), &mut region, originals)?;
        region
    };
    drop(plan);
    for path in shared.into_iter().flatten() {
        fs::remove_file(path).map_err(|e| e.to_string())?;
    }
    let Region {
        imported,
        import_seconds,
        index_seconds,
        structural_qa,
        structural_qa_seconds,
        names,
        selection_report,
        job_limits,
        signature,
        river_context,
        scoped_links,
    } = region;
    let mut live_timings = timings::Timings::default();
    let mut reused_count = 0;
    let mut areas_rechecked = 0;
    let mut area_models_updated = 0;
    // Only the in-process finalizer needs random access to completed rows.
    let mut rows = Vec::new();
    let mut spool = defer_finalization
        .then(|| cache::RiverRows::new(staging.path()))
        .transpose()?;
    let (mut processed, mut failed, mut deferred, mut review_required) =
        (0usize, 0usize, 0usize, 0usize);
    let mut failure_counts = std::collections::BTreeMap::<String, usize>::new();
    let mut batches = Vec::new();
    let mut areas = BuildAreas::import(&mut store, &r, prepared_areas)?;
    // Archived signatures are already complete. A second Arc here would
    // prevent the coordinator from replacing the mapped coordinate table.
    let scoped_links = Arc::new(scoped_links);
    let fingerprint_source = (!archive_enabled).then(|| {
        Arc::new(fingerprints::Source::new(
            Arc::clone(&store.datasets["region"].0),
            Arc::clone(&scoped_links),
            river_context,
        ))
    });
    let fingerprint_worker = fingerprint_source
        .as_ref()
        .filter(|_| r.workers > 1 && r.batch_size > 1 && r.river_ids.len() > 1)
        .map(|source| source.start_worker())
        .transpose()?;
    let fingerprint_group_size = if fingerprint_worker.is_some() {
        fingerprints::GROUP_SIZE
    } else {
        1
    };
    eprintln!("Rust: structural QA completed; processing river batches");
    for (number, ids) in r.river_ids.chunks(r.batch_size).enumerate() {
        let preparation_started = Instant::now();
        store.load_archive_entries(ids, processed + ids.len() == r.river_ids.len())?;
        let mut review_rows = live_timings.cache_check("review", || {
            ids.iter()
                .map(|id| match (&r.review, &mut review_state) {
                    (Some(config), Some(state)) => state.result(
                        config,
                        &store,
                        id,
                        names.get(id).map_or(id.as_str(), String::as_str),
                    ),
                    _ => Ok(None),
                })
                .collect::<Result<Vec<_>, String>>()
        })?;
        let mut checks = Vec::with_capacity(ids.len());
        let mut pending = Vec::new();
        let mut selected_ways = BTreeMap::new();
        for (group_index, group) in ids.chunks(fingerprint_group_size).enumerate() {
            let first = group_index * fingerprint_group_size;
            let mut jobs = std::array::from_fn(|_| None);
            let mut selection_seconds = [0.0; fingerprints::GROUP_SIZE];
            // GEOS selection stays on this thread. Retain at most one small group
            // of ID lists while both fingerprint workers borrow the source.
            for (offset, id) in group.iter().enumerate() {
                if !archive_enabled && review_rows[first + offset].is_none() {
                    let started = Instant::now();
                    let selection = live_timings
                        .cache_check("selection", || store.regional_select("region", id).ok());
                    selection_seconds[offset] = started.elapsed().as_secs_f64();
                    jobs[offset] = selection.map(|selection| fingerprints::Job::new(id, selection));
                }
            }
            if let Some(source) = &fingerprint_source {
                live_timings.cache_check("fingerprint", || {
                    source.calculate_group(fingerprint_worker.as_ref(), &mut jobs)
                })?;
            }
            for (offset, (id, job)) in group.iter().zip(jobs).enumerate() {
                let started = Instant::now();
                let i = first + offset;
                let mut seconds = selection_seconds[offset];
                let (selection, river_signature) = if let Some(job) = job {
                    let (selection, signature, elapsed) = job.finish()?;
                    seconds += elapsed;
                    (Some(selection), Some(signature))
                } else {
                    (None, store.archive.as_ref().and_then(|a| a.signature(id)))
                };
                let hit =
                    river_signature
                        .as_ref()
                        .filter(|_| r.incremental)
                        .and_then(|signature| {
                            cache::reused(
                                &r.output_path,
                                signature,
                                areas.signature.as_deref(),
                                id,
                                r.file_limit_bytes,
                                &mut live_timings,
                            )
                        });
                if review_rows[i].is_none() && hit.is_none() {
                    pending.push((i, id));
                    if let Some(archive) = &store.archive {
                        archive.links(id, &r.river_ids, &mut selected_ways)?;
                    }
                    if let Some(selected) = selection {
                        selected_ways.extend(scoped_links.select(selected.ways));
                    }
                }
                checks.push((
                    hit,
                    seconds + started.elapsed().as_secs_f64(),
                    river_signature,
                ));
            }
        }
        live_timings.wall("review_cache", preparation_started.elapsed().as_secs_f64());
        let mut batch_rows = std::collections::VecDeque::new();
        if !pending.is_empty() {
            let preparation_started = Instant::now();
            let jobs: Vec<batch::Job> = pending
                .iter()
                .map(|(i, id)| {
                    serde_json::from_value(json!({"river_id":id,"save_as":format!("job-{i}"),
                    "publication":{"output_path":work.join(format!("{i}.jsonl")),
                    "geojson_output_path":work.join(format!("{i}.geojson")),
                    "metadata_output_path":work.join(format!("{i}.metadata.json")),
                    "record_limit_bytes":r.file_limit_bytes}}))
                    .map_err(|e| e.to_string())
                })
                .collect::<Result<_, _>>()?;
            let configuration = links::configuration(&r.model_configuration, selected_ways);
            live_timings.wall(
                "batch_preparation",
                preparation_started.elapsed().as_secs_f64(),
            );
            let phase = Instant::now();
            if batch::trace::enabled() {
                batch::trace::emit(
                    "batch_begin",
                    None,
                    json!({"batch":number+1,"river_ids":ids}),
                );
                batch::trace::snapshot("batch_store_before", None, &store);
            }
            let batch = if crate::runtime_profile::memory_option("FLUSSDIAGRAMME_BATCH_PROCESS") {
                processes::isolated_batch(&mut store, jobs, configuration, r.workers, &work)?
            } else {
                store.regional_model_batch(
                    "region",
                    123,
                    jobs,
                    configuration,
                    processes::model_options(),
                    r.workers,
                )?
            };
            batch::trace::snapshot("batch_store_after", None, &store);
            let batch_seconds = phase.elapsed().as_secs_f64();
            live_timings.wall("model_batch", batch_seconds);
            batches.push(json!({"batch":number+1,"seconds":batch_seconds,
                "execution":batch["execution"],"parallel":batch.get("parallel"),"jobs":pending.len()}));
            batch_rows.extend(
                batch["jobs"]
                    .as_array()
                    .ok_or("invalid native batch rows")?
                    .iter()
                    .cloned(),
            );
        }
        for (i, id) in ids.iter().enumerate() {
            let key = format!("job-{i}");
            let mut row;
            if let Some(review) = review_rows[i].take() {
                row = review;
            } else if let Some(hit) = checks[i].0.take() {
                row = hit.row;
                row["phase_seconds"] = json!({});
                row.as_object_mut().unwrap().remove("parallel");
                if !hit.area_current {
                    areas.ensure_index(&mut store)?;
                    let phase = Instant::now();
                    let river = checks[i]
                        .2
                        .as_deref()
                        .ok_or("missing cached river signature")?;
                    let area = areas
                        .signature
                        .as_deref()
                        .ok_or("missing current area signature")?;
                    let updated = refresh_cached_areas(
                        &store,
                        &r,
                        id,
                        &rivers.join(id),
                        (river, area),
                        &mut row,
                    )?;
                    areas_rechecked += 1;
                    area_models_updated += usize::from(updated);
                    let elapsed = phase.elapsed().as_secs_f64();
                    row["phase_seconds"]["area_cache_refresh"] = json!(elapsed);
                    live_timings.wall("area_cache_refresh", elapsed);
                }
                row["cache_status"] = json!("reused");
                reused_count += 1;
            } else {
                let original = batch_rows
                    .pop_front()
                    .ok_or("missing native batch result")?;
                row = original.clone();
                if row["river_id"] != *id {
                    return Err("native batch identity mismatch".into());
                }
                for field in ["retained", "publication", "geojson", "metadata"] {
                    row.as_object_mut()
                        .ok_or("invalid native batch row")?
                        .remove(field);
                }
                if row["status"] == "ok" {
                    areas.ensure_index(&mut store)?;
                    let phase = Instant::now();
                    let directory = rivers.join(id);
                    let result = (|| -> Result<(), String> {
                        let result = publish(&store, &areas, &key, id, &original, &directory, &r)?;
                        row["files"] = result["files"].clone();
                        row["facts"] = result["facts"].clone();
                        for (name, seconds) in result["phase_seconds"].as_object().unwrap() {
                            row["phase_seconds"][name] = seconds.clone();
                        }
                        row["phase_seconds"]["publication"] = json!(phase.elapsed().as_secs_f64());
                        let river_signature = checks[i]
                            .2
                            .as_deref()
                            .ok_or("missing successful river cache signature")?;
                        cache::save(
                            &directory,
                            river_signature,
                            areas.signature.as_deref(),
                            id,
                            &row,
                        )?;
                        cache::commit(&r.output_path, &directory, id)?;
                        Ok(())
                    })();
                    live_timings.wall("publish_checkpoint", phase.elapsed().as_secs_f64());
                    match result {
                        Ok(()) => {
                            output.committed = true;
                        }
                        Err(message) => {
                            if directory.exists() {
                                fs::remove_dir_all(&directory).map_err(|e| e.to_string())?;
                            }
                            row["status"] = json!("error");
                            row["error"] = json!({"phase":"publication","message":message});
                            row.as_object_mut().unwrap().remove("files");
                        }
                    }
                }
                row["cache_status"] = json!(if row["status"] == "ok" {
                    "rendered"
                } else {
                    "failed"
                });
                batch::trace::snapshot("before_model_release", Some(id), &store);
                store.discard_batch_key(&key);
                batch::trace::snapshot("after_model_release", Some(id), &store);
            }
            row["cache_check_seconds"] = json!(checks[i].1);
            live_timings.row(&row);
            match row["status"].as_str() {
                Some("error") => {
                    failed += 1;
                    let category = row["error"]
                        .as_object_mut()
                        .ok_or("missing river error")?
                        .entry("category")
                        .or_insert_with(|| json!("processing_error"));
                    *failure_counts
                        .entry(
                            category
                                .as_str()
                                .ok_or("invalid error category")?
                                .to_owned(),
                        )
                        .or_default() += 1;
                }
                Some("deferred") => deferred += 1,
                Some("review_required") => review_required += 1,
                _ => {}
            }
            if let Some(file) = &mut spool {
                file.push(&row)?;
            } else {
                rows.push(row);
            }
            processed += 1;
            let failures = live_timings.failed;
            let rendered = live_timings.rendered;
            let report_started = Instant::now();
            cache::report(
                &r.output_path,
                &json!({"schema_version":127,"completed":false,"runtime":runtime,
                "processed":processed,"last_river":id,
                "summary":{"requested":r.river_ids.len(),"rendered":rendered,"failed":failures},
                "cache":{"reused":reused_count,"rebuilt":rendered-reused_count,
                    "areas_rechecked":areas_rechecked,"area_models_updated":area_models_updated},
                "live_timings":live_timings.report()}),
            )?;
            live_timings.wall("progress_report", report_started.elapsed().as_secs_f64());
        }
        if number == 0 || (number + 1) % 25 == 0 || processed == r.river_ids.len() {
            eprintln!(
                "Rust: processed {}/{} river targets; elapsed {:.1}s; {}",
                processed,
                r.river_ids.len(),
                started.elapsed().as_secs_f64(),
                memory::status()
            );
            eprintln!(
                "Rust: timing interval (seconds; worker sums overlap): {}",
                live_timings.take_window()
            );
        }
        fs::remove_dir_all(&work).map_err(|e| e.to_string())?;
        fs::create_dir(&work).map_err(|e| e.to_string())?;
        store.release_archive_entries();
        batch::trace::snapshot("batch_cleanup_complete", None, &store);
    }
    drop(fingerprint_worker);
    drop(fingerprint_source);
    drop(scoped_links);
    if let Some(archive) = store.archive.take() {
        store.regional_bytes -= archive.bytes;
    }
    let release = memory::Phase::start("release_river_state");
    if let Some(index) = store.regional_indices.remove("region") {
        store.regional_bytes -= index.bytes;
        drop(index);
    }
    let area_index = areas.release(&mut store)?;
    drop(store.model_pool.take());
    batch::trace::snapshot("finalization_river_state_released", None, &store);
    release.complete();
    eprintln!(
        "Rust: river processing complete; {}",
        if defer_finalization {
            "saving finalization checkpoint"
        } else {
            "finalizing waterbodies and website"
        }
    );
    let waterbodies = if r.waterbodies && !defer_finalization {
        let phase = memory::Phase::start("waterbodies");
        let files = cache::successful_files(&rows);
        let water_signature = waterbodies::signature(&signature, &files)?;
        let result = waterbodies::publish(
            &mut store,
            &r,
            &files.into_keys().collect::<Vec<_>>(),
            water_signature,
            staging.path(),
            false,
            None,
        )?;
        phase.complete();
        result
    } else {
        json!({"enabled":false}).into()
    };
    let publication = if r.publication && !defer_finalization {
        let phase = memory::Phase::start("publication");
        let result = publication::publish(
            &mut store,
            &r,
            &rows,
            &signature,
            &waterbodies,
            staging.path(),
        )?;
        phase.complete();
        result
    } else {
        json!({"enabled":false})
    };
    let release = memory::Phase::start("release_dataset");
    store.discard_batch_key("region");
    batch::trace::snapshot("finalization_dataset_released", None, &store);
    release.complete();
    if !store.values.is_empty()
        || !store.datasets.is_empty()
        || !store.regional_indices.is_empty()
        || !store.area_indices.is_empty()
        || store.bytes != 0
        || store.dataset_bytes != 0
        || store.regional_bytes != 0
        || store.area_bytes != 0
    {
        return Err("native build retained state was not released".into());
    }
    let rendered = processed - failed - deferred - review_required;
    let phase = (!defer_finalization).then(|| memory::Phase::start("build_report"));
    let requested = processed;
    let mut report = json!({"schema_version":127,"completed":true,"runtime":runtime,
        "scope":"native river, area, standing-water, global data and optional complete website publication",
        "publication_bbox":r.publication_bbox,
        "publication":null,
        "waterbodies":null,
        "areas":{"enabled":r.areas,"index_prepared":!area_index.is_null(),"index":null},
        "cache":{"incremental":r.incremental,"reused":reused_count,"rebuilt":rendered-reused_count,
                    "areas_rechecked":areas_rechecked,"area_models_updated":area_models_updated},
        "summary":{"requested":processed,"rendered":rendered,"failed":failed},
        "failure_counts":failure_counts,
        "dataset_counts":imported["dataset_counts"],"workers":r.workers,"batch_size":r.batch_size,
        "structural_qa":null,
        "live_timings":live_timings.report(),
        "timings":{"import_seconds":import_seconds + prefilter_seconds,"index_seconds":index_seconds,
            "structural_qa_seconds":structural_qa_seconds,
            "area_index_seconds":areas.source_seconds + areas.index_seconds,
            "area_source_seconds":areas.source_seconds,"area_geos_seconds":areas.index_seconds,
            "total_seconds":started.elapsed().as_secs_f64()},"batches":null,"rivers":null,
        "retained_after":{"values":store.values.len(),"datasets":store.datasets.len(),
            "area_indices":store.area_indices.len(),"area_bytes":store.area_bytes,
            "regional_indices":store.regional_indices.len(),"json_bytes":store.bytes,
            "dataset_bytes":store.dataset_bytes,"regional_bytes":store.regional_bytes}});
    // Move the large result trees rather than serializing them into duplicate Values.
    report["areas"]["index"] = area_index;
    report["publication"] = publication;
    report["waterbodies"] = waterbodies.into_value()?;
    report["structural_qa"] = structural_qa;
    report["batches"] = Value::Array(batches);
    report["rivers"] = Value::Array(rows);
    if let Some(selection) = selection_report {
        if let Some(skipped) = selection["skipped"].as_array() {
            for item in skipped {
                let key = item["reason"].as_str().ok_or("invalid selection reason")?;
                let count = report["summary"][key].as_u64().unwrap_or(0);
                report["summary"][key] = json!(count + 1);
            }
        }
        report["selection"] = selection;
    }
    report["review_state_sha256"] = noop::review_digest(&r)?;
    if let Some(limits) = job_limits {
        report["job_limits"] = limits;
    }
    if let Some(review) = &r.review {
        report["review_state_path"] = json!(review.state_path);
        let s = &mut report["summary"];
        s["deferred"] = json!(deferred);
        s["review_required"] = json!(review_required);
        s["requested_rivers"] = json!(requested);
        s["rendered_rivers"] = json!(rendered);
        s["failed_rivers"] = json!(failed);
        s["deferred_rivers"] = json!(deferred);
        s["review_required_rivers"] = json!(review_required);
    }
    if defer_finalization {
        report["completed"] = json!(false);
        report["finalization_pending"] = json!(true);
        report["finalization_signature"] = json!(signature);
        report["finalization_input_signature"] = json!(finalization_input_signature);
        report["model_process_id"] = json!(std::process::id());
    }
    if let Some(file) = spool {
        file.checkpoint(&r.output_path, &report)?;
    } else {
        cache::report(&r.output_path, &report)?;
    }
    if let Some(phase) = phase {
        phase.complete();
    }
    // Remove all private files before acknowledging the completed directory.
    staging.close().map_err(|e| e.to_string())?;
    output.committed = true;
    Ok(report)
}

#[cfg(test)]
mod area_index_tests {
    use super::*;

    #[test]
    fn deferred_area_source_reserves_memory_without_starting_geos() {
        let request = || {
            serde_json::from_value(json!({
                "schema_version":0,"geos_library":"unused","geos_version":"unused",
                "nodes":[],"ways":[],"relations":[],"mode":"index","coordinates":[]
            }))
            .unwrap()
        };
        let mut store = Store::empty(4 * 1024 * 1024);
        let mut areas = BuildAreas::reserve(&mut store, request()).unwrap();
        assert!(areas.signature.is_some());
        assert!(areas.pending.is_some());
        assert!(store.area_indices.is_empty());
        assert_eq!(store.area_bytes, 2 * 1024 * 1024);
        assert!(areas.release(&mut store).unwrap().is_null());
        assert_eq!(store.area_bytes, 0);
        assert_eq!(areas.index_seconds, 0.0);

        let mut areas = BuildAreas::reserve(&mut store, request()).unwrap();
        // Invalid schema fails only when construction is actually requested.
        assert_eq!(
            areas.ensure_index(&mut store),
            Err("invalid area schema".into())
        );
        assert_eq!(store.area_bytes, 0);
        assert!(store.area_indices.is_empty());
    }
}

fn mapped_node_dir(staging: &std::path::Path) -> Option<&std::path::Path> {
    (crate::runtime_profile::memory_option("FLUSSDIAGRAMME_MAPPED_NODES")).then_some(staging)
}

#[derive(serde::Serialize, Deserialize)]
struct Region {
    imported: Value,
    import_seconds: f64,
    index_seconds: f64,
    structural_qa: Value,
    structural_qa_seconds: f64,
    names: BTreeMap<String, String>,
    selection_report: Option<Value>,
    job_limits: Option<Value>,
    signature: String,
    river_context: String,
    scoped_links: links::Links,
}

fn region_stage(value: Value) -> Result<(), String> {
    let mut r: Request =
        serde_json::from_value(value["plan"].clone()).map_err(|e| e.to_string())?;
    validate(&r)?;
    let root = tempfile::tempdir().map_err(|e| e.to_string())?;
    let mut store = Store::empty(r.retained_limit_bytes);
    let file = tempfile::tempfile_in(root.path()).map_err(|e| e.to_string())?;
    processes::child_output(
        "region-import",
        value,
        file.try_clone().map_err(|e| e.to_string())?.into(),
    )?;
    let handoff_bytes = file.metadata().map_err(|e| e.to_string())?.len();
    let started = Instant::now();
    let (mut region, ids, workers, originals) =
        region_input::restore(file, root.path(), &mut store)?;
    r.river_ids = ids;
    r.workers = workers;
    let elapsed = started.elapsed().as_secs_f64();
    region.import_seconds += elapsed;
    eprintln!(
        "Rust: regional index input restored ({handoff_bytes} bytes) in {elapsed:.3}s; {}",
        memory::status()
    );
    index_region(&mut store, &r, root.path(), &mut region, Some(originals))?;
    store
        .export_region((region, &r.river_ids, r.workers), &r.river_ids)
        .map_err(|e| e.to_string())?;
    eprintln!("Rust: regional preparation completed; {}", memory::status());
    Ok(())
}

fn region_import_stage(mut value: Value) -> Result<(), String> {
    let mut r: Request = serde_json::from_value(value["plan"].take()).map_err(|e| e.to_string())?;
    validate(&r)?;
    let inputs = serde_json::from_value(value["inputs"].take()).map_err(|e| e.to_string())?;
    let root = tempfile::tempdir().map_err(|e| e.to_string())?;
    let mut store = Store::empty(r.retained_limit_bytes);
    let snapshot: Option<PathBuf> =
        serde_json::from_value(value["snapshot"].take()).map_err(|e| e.to_string())?;
    let shared: Option<Vec<String>> =
        serde_json::from_value(value["shared"].take()).map_err(|e| e.to_string())?;
    let (region, originals) = prepare_region(
        &mut store,
        &mut r,
        root.path(),
        inputs,
        RegionMode::Isolated,
        snapshot.as_deref(),
        shared.as_deref(),
    )?;
    region_input::write(
        std::io::stdout().lock(),
        &store.datasets["region"].0,
        originals.ok_or("missing regional originals")?,
        (region, r.river_ids, r.workers),
    )
    .map_err(|e| format!("writing regional index input: {e}"))?;
    eprintln!(
        "Rust: regional import handoff complete; {}",
        memory::status()
    );
    Ok(())
}

enum RegionMode {
    Resident,
    Archived,
    Isolated,
}

fn prepare_region(
    store: &mut Store,
    r: &mut Request,
    root: &std::path::Path,
    initial_inputs: Option<Vec<String>>,
    mode: RegionMode,
    snapshot: Option<&Path>,
    shared: Option<&[String]>,
) -> Result<(Region, Option<crate::regional_source::Source>), String> {
    let phase = Instant::now();
    let isolated = matches!(mode, RegionMode::Isolated);
    let archive_enabled = !matches!(mode, RegionMode::Resident);
    eprintln!("Rust: PBF import started ({} input files)", r.paths.len());
    batch::trace::snapshot("before_pbf_import", None, store);
    let index_nodes = isolated && r.selection.as_ref().and_then(|s| s.region_bbox).is_none();
    let imported = store.import_pbf(
        "region".into(),
        shared.unwrap_or(&r.paths).to_vec(),
        r.osmium_command.clone(),
        r.filters.clone(),
        PbfImportOptions {
            index_nodes,
            casefold: r.casefold.clone(),
            whitespace: r.whitespace.clone(),
            preserve_tag_order: true,
            mode: if archive_enabled {
                crate::pbf::ImportMode::Regional
            } else {
                crate::pbf::ImportMode::Full
            },
        },
        if isolated || snapshot.is_some() {
            Some(root)
        } else {
            mapped_node_dir(root)
        },
    )?;
    let import_seconds = phase.elapsed().as_secs_f64();
    let snapshot_writer = snapshot
        .map(|root| region_snapshot::coordinates(root, &store.datasets["region"].0))
        .transpose()?;
    // Archived selections supply their own node order. Without a bounding
    // box the isolated importer only checks IDs. Its successor loads the
    // coordinates when building the spatial index.
    if archive_enabled && !index_nodes {
        let (source, previous, _) = store
            .datasets
            .get_mut("region")
            .ok_or("missing regional dataset")?;
        if let Some(data) = std::sync::Arc::get_mut(source) {
            data.nodes.compact()?;
            let remaining = Store::estimated_dataset_bytes(data);
            store.dataset_bytes = store.dataset_bytes - *previous + remaining;
            *previous = remaining;
        }
    }
    batch::trace::snapshot("after_pbf_import", None, store);
    eprintln!(
        "Rust: PBF import completed in {:.1}s; dataset counts: {}. Selecting targets...",
        import_seconds, imported["dataset_counts"]
    );
    eprintln!("Rust: {}", memory::status());
    let phase = Instant::now();
    let data = &store.datasets["region"].0;
    let (groups, links) = crate::raw::groups_with_trace(
        |id| data.nodes.contains_key(id),
        &data.ways,
        &data.relations,
        None,
        true,
        |event| batch::trace::snapshot(event, None, store),
    );
    batch::trace::snapshot("regional_components_ready", None, store);
    let mut snapshot_groups = snapshot_writer.map(region_snapshot::Groups::new);
    let mut names = BTreeMap::new();
    let groups = groups.map(|g| {
        if let Some(writer) = &mut snapshot_groups {
            writer.push(&g)?;
        }
        if r.review.is_some() {
            let name = g
                .properties
                .as_ref()
                .and_then(|p| p.get("name"))
                .and_then(Value::as_str)
                .unwrap_or(&g.id);
            names.insert(g.id.clone(), name.to_owned());
        }
        Ok(g)
    });
    let mut skipped = Vec::new();
    let selection_report = if let Some(selection) = &r.selection {
        let (ids, report, findings) = selection::resolve(groups, data, selection)?;
        skipped = findings;
        r.river_ids = ids;
        Some(report)
    } else {
        if snapshot.is_some() || r.review.is_some() {
            for group in groups {
                group?;
            }
        } else {
            drop(groups);
        }
        None
    };
    if let (Some(root), Some(writer)) = (snapshot, snapshot_groups) {
        region_snapshot::finish(root, writer, data)?;
    }
    batch::trace::snapshot("regional_groups_released", None, store);
    eprintln!("Rust: selected {} river targets", r.river_ids.len());
    let job_limits = r.jobs.as_ref().map(|mode| {
        let (workers, limits) = jobs::host(mode, r.river_ids.len());
        r.workers = workers;
        limits
    });
    // Match the regional Python contract: fallback links may only name a
    // requested target that is not excluded by the active review decisions.
    let link_targets: HashSet<&str> = r
        .river_ids
        .iter()
        .map(String::as_str)
        .filter(|id| {
            !r.review
                .as_ref()
                .is_some_and(|review| review.decisions.contains_key(*id))
        })
        .collect();
    let mut links = links;
    links.retain(|(_, id)| link_targets.contains(id.as_ref()));
    drop(link_targets);
    let scoped_links = links::Links(links);
    r.model_configuration["finalize"]["way_river_ids"] = json!([]);
    let selection_seconds = phase.elapsed().as_secs_f64();
    let phase = Instant::now();
    eprintln!("Rust: structural QA started; {}", memory::status());
    let mut qa_ids: HashSet<_> = r.river_ids.iter().cloned().collect();
    qa_ids.extend(
        skipped
            .iter()
            .filter_map(|v| v["wikidata_id"].as_str().map(str::to_owned)),
    );
    let mut structural_qa = crate::structural_qa::retained(
        &store.datasets["region"].0,
        Some(qa_ids),
        r.selection
            .as_ref()
            .is_some_and(|selection| selection.region_bbox.is_none()),
    )?;
    structural_qa["findings"]
        .as_array_mut()
        .ok_or("missing structural findings")?
        .extend(skipped);
    let structural_qa_seconds = phase.elapsed().as_secs_f64();
    batch::trace::snapshot("structural_qa_released", None, store);
    let phase = Instant::now();
    let originals = if archive_enabled {
        let (source, _, _) = store
            .datasets
            .get_mut("region")
            .ok_or("missing regional dataset")?;
        let data = std::sync::Arc::get_mut(source).ok_or("regional source already shared")?;
        data.nodes.release_membership();
        super::regional_checkpoint("regional_membership_released", || json!({}));
        let originals = crate::regional_source::Source::partition(root, data)
            .map_err(|e| format!("partitioning regional source: {e}"))?;
        memory::release_unused("regional_partition");
        super::regional_checkpoint("regional_partition_ready", || json!({}));
        Some(originals)
    } else {
        None
    };
    let index_seconds = selection_seconds + phase.elapsed().as_secs_f64();
    let inputs = match initial_inputs {
        Some(inputs) => inputs,
        None => cache::input_digests(r)?,
    };
    let (signature, river_context) = cache::signatures(r, &inputs, &scoped_links)?;
    eprintln!("Rust: model configuration prepared; {}", memory::status());
    Ok((
        Region {
            imported,
            import_seconds,
            index_seconds,
            structural_qa,
            structural_qa_seconds,
            names,
            selection_report,
            job_limits,
            signature,
            river_context,
            scoped_links,
        },
        originals,
    ))
}

fn index_region(
    store: &mut Store,
    r: &Request,
    root: &Path,
    region: &mut Region,
    originals: Option<crate::regional_source::Source>,
) -> Result<(), String> {
    let phase = Instant::now();
    let features = &r.model_configuration["features"];
    eprintln!(
        "Rust: preparing regional index ({} workers, batch size {})",
        r.workers, r.batch_size
    );

    batch::trace::snapshot("before_regional_index", None, store);
    store.regional_index(
        "region".into(),
        features["geos_library"]
            .as_str()
            .ok_or("missing GEOS library")?
            .into(),
        features["geos_version"]
            .as_str()
            .ok_or("missing GEOS version")?
            .into(),
        originals.as_ref().map(|_| root),
    )?;
    batch::trace::snapshot("after_regional_index", None, store);
    region.index_seconds += phase.elapsed().as_secs_f64();
    eprintln!("Rust: regional index ready; {}", memory::status());
    let scoped_links = &region.scoped_links;
    let river_context = &region.river_context;
    if let Some(originals) = originals {
        let phase = Instant::now();
        // The archive travels with this exact river order. Resolve targets
        // once here so the model process needs no regional way-to-river table.
        let positions: std::collections::HashMap<_, _> = r
            .river_ids
            .iter()
            .enumerate()
            .map(|(i, id)| (id.as_str(), i as i64))
            .collect();
        store.archive_region(
            root,
            &r.river_ids,
            originals,
            |id, data, selection, source| {
                crate::dataset_fingerprint::native_river_source(
                    data,
                    selection,
                    id,
                    river_context,
                    |way| scoped_links.target(way),
                    Some(source),
                )
            },
            |way| {
                scoped_links
                    .target(way)
                    .map(|id| {
                        positions
                            .get(id)
                            .copied()
                            .ok_or_else(|| format!("unknown regional link target {id}"))
                    })
                    .transpose()
            },
        )?;
        drop(positions);
        region.scoped_links = links::Links(Vec::new());
        eprintln!(
            "Rust: regional archive prepared in {:.2}s; {}",
            phase.elapsed().as_secs_f64(),
            memory::status()
        );
        batch::trace::snapshot("regional_archive_ready", None, store);
    }
    Ok(())
}
