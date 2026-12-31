//! Installed native entry: compiled rules/layouts and explicit native host bindings.
use crate::worker_protocol::BuildOutput;
use serde::Deserialize;
use serde_json::{json, Value};
use std::ffi::OsString;
use std::io::{Read, Write};
use std::path::{Path, PathBuf};

/// Native builds and their child stages share the low-memory defaults.
/// Standalone converters and worker sessions retain their opt-in behavior.
pub(crate) fn memory_option(key: &str) -> bool {
    static BUILD: std::sync::LazyLock<bool> = std::sync::LazyLock::new(|| {
        matches!(
            std::env::args_os()
                .nth(1)
                .as_deref()
                .and_then(|arg| arg.to_str()),
            Some("--native-build" | "--build-rivers" | "--native-build-stage")
        )
    });
    if let Some(value) = std::env::var_os(key) {
        return value == "1";
    }
    // Explicit osmium staging takes precedence over the default native scanner.
    if key == "FLUSSDIAGRAMME_NATIVE_PBF"
        && std::env::var("FLUSSDIAGRAMME_STAGE_PBF").as_deref() == Ok("1")
    {
        return false;
    }
    *BUILD
}

#[derive(Deserialize, serde::Serialize)]
#[serde(deny_unknown_fields)]
struct Runtime {
    schema_version: u32,
    geos_library: PathBuf,
    geos_version: String,
    proj_library: PathBuf,
    proj_version: String,
}
fn absolute(path: &Path) -> Result<PathBuf, String> {
    path.canonicalize()
        .map_err(|e| format!("{}: {e}", path.display()))
}
fn output(path: &Path) -> Result<PathBuf, String> {
    if path.is_symlink() {
        return Err("native output cannot be a symlink".into());
    }
    if path.exists() {
        return absolute(path);
    }
    let parent = path
        .parent()
        .filter(|p| !p.as_os_str().is_empty())
        .unwrap_or(Path::new("."));
    Ok(absolute(parent)?.join(path.file_name().ok_or("invalid output path")?))
}
fn read_runtime(path: &Path) -> Result<Runtime, String> {
    let mut bytes = Vec::new();
    std::fs::File::open(path)
        .map_err(|e| e.to_string())?
        .take(65537)
        .read_to_end(&mut bytes)
        .map_err(|e| e.to_string())?;
    if bytes.len() > 65536 {
        return Err("native runtime config byte limit exceeded".into());
    }
    let mut r: Runtime = serde_json::from_slice(&bytes).map_err(|e| e.to_string())?;
    if r.schema_version != 1 || !r.geos_library.is_absolute() || !r.proj_library.is_absolute() {
        return Err("invalid native runtime configuration".into());
    }
    r.geos_library = absolute(&r.geos_library)?;
    r.proj_library = absolute(&r.proj_library)?;
    // Check both libraries before creating output. Their dependencies can
    // then be unmapped before the long-lived supervisor starts the import.
    crate::worker_protocol::check_runtime(&r)?;
    Ok(r)
}

pub(crate) fn check_libraries(value: Value) -> Result<(), String> {
    let r: Runtime = serde_json::from_value(value).map_err(|e| e.to_string())?;
    // Both existing ABI wrappers verify the selected native runtime/version.
    crate::geos::Context::new(
        r.geos_library.to_str().ok_or("invalid GEOS path")?,
        &r.geos_version,
    )?;
    crate::proj_geod::Geod::load(
        r.proj_library.to_str().ok_or("invalid PROJ path")?,
        &r.proj_version,
        6378137.0,
        1.0 / 298.257223563,
    )?;
    Ok(())
}
pub(crate) fn run(args: &[OsString]) -> Result<BuildOutput, String> {
    if args.len() == 1 && args[0] == "--help" {
        println!("Native river build (no Python at runtime)\nRequired: --runtime-config FILE --pbf-input FILE --output DIR and either --river-id ID or --all-rivers\nRepeat --pbf-input/--river-id. Selection: --all-rivers [--region-bbox WEST,SOUTH,EAST,NORTH] [--exclude-river-id ID (repeatable)]. Options: --plan FILE (prepare only; automatic selection resolves during build), --incremental, --areas, --waterbodies, --publication, --website --web-assets DIR [--site-url URL], --osmium-command COMMAND, --workers N, --batch-size N, --native-cache-mib N, --file-limit-mib N, --publication-limit-mib N, --layout-preset metro|compact|wide, --vertical-scale uniform|proportional");
        println!("Regional options: --cli-report summary|timings (limit stdout only), --jobs auto|1..32 (instead of --workers), --review-state FILE (embedded decisions), --publication-bbox WEST,SOUTH,EAST,NORTH (explicit IDs and publication only)");
        return Ok(BuildOutput::Json(json!({"help":true})));
    }
    let mut options = std::collections::BTreeMap::<String, OsString>::new();
    let mut paths = Vec::new();
    let mut ids = Vec::new();
    let mut exclusions = Vec::new();
    let mut flags = std::collections::BTreeSet::new();
    let mut i = 0;
    while i < args.len() {
        let key = args[i].to_str().ok_or("invalid native option")?.to_owned();
        i += 1;
        if matches!(
            key.as_str(),
            "--incremental"
                | "--areas"
                | "--waterbodies"
                | "--publication"
                | "--website"
                | "--all-rivers"
        ) {
            if !flags.insert(key) {
                return Err("duplicate native flag".into());
            }
            continue;
        }
        if !matches!(
            key.as_str(),
            "--runtime-config"
                | "--cli-report"
                | "--web-assets"
                | "--site-url"
                | "--pbf-input"
                | "--river-id"
                | "--exclude-river-id"
                | "--region-bbox"
                | "--output"
                | "--plan"
                | "--osmium-command"
                | "--workers"
                | "--jobs"
                | "--review-state"
                | "--publication-bbox"
                | "--batch-size"
                | "--native-cache-mib"
                | "--file-limit-mib"
                | "--publication-limit-mib"
                | "--layout-preset"
                | "--vertical-scale"
        ) {
            return Err(format!("unknown native option {key}"));
        }
        let value = args.get(i).ok_or("missing native option value")?.clone();
        i += 1;
        match key.as_str() {
            "--pbf-input" => paths.push(absolute(Path::new(&value))?),
            "--river-id" => ids.push(value.into_string().map_err(|_| "invalid river identity")?),
            "--exclude-river-id" => exclusions.push(
                value
                    .into_string()
                    .map_err(|_| "invalid exclusion identity")?,
            ),
            _ => {
                if options.insert(key, value).is_some() {
                    return Err("duplicate native option".into());
                }
            }
        }
    }
    let cli_timings = match options.get("--cli-report") {
        None => None,
        Some(mode) if mode == "summary" => Some(false),
        Some(mode) if mode == "timings" => Some(true),
        Some(_) => return Err("expected --cli-report summary or timings".into()),
    };
    let automatic = flags.contains("--all-rivers");
    if paths.is_empty() || automatic == !ids.is_empty() {
        return Err("native build requires PBF inputs and either river IDs or --all-rivers".into());
    }
    if !automatic && (!exclusions.is_empty() || options.contains_key("--region-bbox")) {
        return Err("region/exclusion options require --all-rivers".into());
    }
    let required = |key: &str| {
        options
            .get(key)
            .ok_or_else(|| format!("required native option {key}"))
    };
    let runtime = read_runtime(Path::new(required("--runtime-config")?))?;
    let destination = output(Path::new(required("--output")?))?;
    let text = |key: &str, default: &str| {
        options.get(key).map_or(Ok(default.to_owned()), |s| {
            s.to_str()
                .map(str::to_owned)
                .ok_or("invalid option text".to_owned())
        })
    };
    let number = |key: &str, default: usize, max: usize| -> Result<usize, String> {
        let value = text(key, &default.to_string())?
            .parse::<usize>()
            .map_err(|e| e.to_string())?;
        if value == 0 || value > max {
            return Err(format!("invalid numeric option {key}"));
        }
        Ok(value)
    };
    let mut profile: Value =
        serde_json::from_str(include_str!("../native-defaults.json")).map_err(|e| e.to_string())?;
    if profile["schema_version"] != 1 {
        return Err("unsupported compiled native profile".into());
    }
    let preset = text("--layout-preset", "metro")?;
    let layout = profile["layouts"]
        .get(&preset)
        .ok_or("unknown layout preset")?
        .clone();
    let scale = text("--vertical-scale", "uniform")?;
    if !matches!(scale.as_str(), "uniform" | "proportional") {
        return Err("unknown vertical scale".into());
    }
    let config = &mut profile["model_configuration"];
    for stage in ["features", "branches"] {
        config[stage]["geos_library"] = json!(runtime.geos_library);
        config[stage]["geos_version"] = json!(runtime.geos_version);
    }
    config["start"]["geodesic_runtime"]["library"] = json!(runtime.proj_library);
    config["start"]["geodesic_runtime"]["version"] = json!(runtime.proj_version);
    let website = flags.contains("--website");
    if !website && (options.contains_key("--web-assets") || options.contains_key("--site-url")) {
        return Err("website resource/URL options require --website".into());
    }
    let publication = flags.contains("--publication") || website;
    let mut svg = profile["svg_request"].take();
    svg["plan_request"]["layout"] = layout;
    svg["plan_request"]["embedded"] = json!(publication);
    svg["plan_request"]["vertical_scale"] = json!(scale);
    let limit =
        |key, default| number(key, default, usize::MAX / (1024 * 1024)).map(|n| n * 1024 * 1024);
    let mut plan = json!({"schema_version":127,"incremental":flags.contains("--incremental"),"areas":flags.contains("--areas"),"waterbodies":flags.contains("--waterbodies"),"publication":publication,"paths":paths,"river_ids":ids,"output_path":destination,"osmium_command":text("--osmium-command","osmium")?,"workers":number("--workers",2,32)?,"batch_size":number("--batch-size",4,1024)?,"retained_limit_bytes":limit("--native-cache-mib",6144)?,"file_limit_bytes":limit("--file-limit-mib",512)?,"filters":profile["filters"],"casefold":profile["casefold"],"whitespace":profile["whitespace"],"model_configuration":profile["model_configuration"],"svg_request":svg});
    // Explicit file limits and older plans retain their original semantics.
    if options.contains_key("--publication-limit-mib")
        || (publication && !options.contains_key("--file-limit-mib"))
    {
        plan["publication_limit_bytes"] = json!(limit("--publication-limit-mib", 8192)?);
    }
    if options.contains_key("--jobs") {
        if options.contains_key("--workers") {
            return Err("--jobs and --workers are mutually exclusive".into());
        }
        plan["jobs"] = if text("--jobs", "auto")? == "auto" {
            json!("auto")
        } else {
            json!(number("--jobs", 1, 32)?)
        };
    }
    if let Some(path) = options.get("--review-state") {
        plan["review"] =
            json!({"state_path":output(Path::new(path))?,"decisions":profile["review_decisions"]});
    }
    if options.contains_key("--publication-bbox") {
        if automatic || !publication {
            return Err("--publication-bbox requires explicit IDs and publication".into());
        }
        let bbox = text("--publication-bbox", "")?
            .split(',')
            .map(|s| s.trim().parse::<f64>().map_err(|e| e.to_string()))
            .collect::<Result<Vec<_>, _>>()?;
        plan["publication_bbox"] = json!(bbox);
    }
    if automatic {
        let bbox = options
            .get("--region-bbox")
            .map(|_| {
                text("--region-bbox", "")?
                    .split(',')
                    .map(|s| s.trim().parse::<f64>().map_err(|e| e.to_string()))
                    .collect::<Result<Vec<_>, _>>()
            })
            .transpose()?;
        plan["selection"] = json!({"region_bbox":bbox,"exclude_river_ids":exclusions});
    }
    if website {
        let assets = absolute(Path::new(required("--web-assets")?))?;
        let url = text("--site-url", "https://flussdiagram.me/")?;
        plan["website"] =
            json!({"assets_path":assets,"site_url":format!("{}/",url.trim_end_matches('/'))});
        if let Some(path) = std::env::var_os("FLUSSDIAGRAMME_BROWSER_WASM") {
            plan["website"]["browser_wasm"] = json!(absolute(Path::new(&path))?);
        }
    }
    crate::worker_protocol::validate_river_plan(plan.clone())?;
    if let Some(path) = options.get("--plan") {
        let mut file = std::fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(path)
            .map_err(|e| e.to_string())?;
        serde_json::to_writer(&mut file, &plan).map_err(|e| e.to_string())?;
        file.write_all(b"\n").map_err(|e| e.to_string())?;
        Ok(BuildOutput::Json(
            json!({"prepared":true,"schema_version":127,"plan":Path::new(path)}),
        ))
    } else {
        let mut output = crate::worker_protocol::build_rivers_from_plan(plan, cli_timings)?;
        if let (BuildOutput::Json(report), Some(timings)) = (&mut output, cli_timings) {
            compact_report(report, timings);
        }
        Ok(output)
    }
}

// Keep the fields consumed by native_build_output.py. Leave ranking and
// formatting in Python so the CLI and offline statistics use identical rules.
pub(crate) fn compact_report(report: &mut Value, timings: bool) {
    keep(
        report,
        &[
            "completed",
            "summary",
            "failure_counts",
            "cache",
            "waterbodies",
            "publication",
            "timings",
            "live_timings",
            "rivers",
        ],
    );
    if let Some(water) = report.get_mut("waterbodies") {
        keep(water, &["count", "cache_status", "phase_seconds"]);
    }
    if let Some(site) = report.get_mut("publication") {
        keep(site, &["phase_seconds"]);
    }
    if let Some(rows) = report.get_mut("rivers").and_then(Value::as_array_mut) {
        rows.retain_mut(|row| compact_row(row, timings));
    }
}

fn keep(value: &mut Value, keys: &[&str]) {
    if let Some(obj) = value.as_object_mut() {
        obj.retain(|key, _| keys.contains(&key.as_str()));
    }
}
pub(crate) fn compact_row(row: &mut Value, timings: bool) -> bool {
    let problem = matches!(
        row["status"].as_str(),
        Some("error" | "deferred" | "review_required")
    );
    let measured = timings
        && row["cache_status"] != "reused"
        && matches!(row["status"].as_str(), Some("ok" | "error"));
    if !problem && !measured {
        return false;
    }
    keep(
        row,
        &[
            "river_id",
            "name",
            "facts",
            "status",
            "error",
            "reason",
            "message",
            "cache_status",
            "phase_seconds",
        ],
    );
    if let Some(facts) = row.get_mut("facts") {
        keep(facts, &["name"]);
    }
    if !measured {
        row.as_object_mut().unwrap().remove("phase_seconds");
    }
    true
}

#[test]
fn cli_report_retains_diagnostics_and_only_requested_timings() {
    let full = json!({"completed":true,"summary":{"failed":1},"structural_qa":[1],
        "publication":{"files":[1],"phase_seconds":{"total":2}},
        "waterbodies":{"count":3,"files":[1]},"rivers":[
            {"river_id":"Q1","status":"ok","phase_seconds":{"start":2},"files":[1]},
            {"river_id":"Q2","status":"error","error":{"message":"bad"},"facts":{"name":"A","extra":1}},
            {"river_id":"Q3","status":"review_required","reason":"changed"},
            {"river_id":"Q4","status":"ok","cache_status":"reused"},
            {"river_id":"Q5","status":"deferred","message":"later"}]});
    for timings in [false, true] {
        let mut report = full.clone();
        compact_report(&mut report, timings);
        assert!(report.get("structural_qa").is_none());
        assert_eq!(report["waterbodies"], json!({"count":3}));
        assert_eq!(report["publication"], json!({"phase_seconds":{"total":2}}));
        let rows = report["rivers"].as_array().unwrap();
        let start = usize::from(timings);
        if timings {
            assert_eq!(
                rows[0],
                json!({"river_id":"Q1","status":"ok","phase_seconds":{"start":2}})
            );
        }
        assert_eq!(rows.len(), 3 + start);
        assert_eq!(rows[start]["facts"], json!({"name":"A"}));
        assert_eq!(rows[start]["error"]["message"], "bad");
        assert_eq!(rows[start + 1]["reason"], "changed");
        assert_eq!(rows[start + 2]["message"], "later");
    }
}
