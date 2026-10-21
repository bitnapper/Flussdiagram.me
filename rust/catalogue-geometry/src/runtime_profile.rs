//! Installed native entry: compiled rules/layouts and explicit native host bindings.
use serde::Deserialize;
use serde_json::{json, Value};
use std::ffi::OsString;
use std::io::{Read, Write};
use std::path::{Path, PathBuf};

#[derive(Deserialize)]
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
    Ok(r)
}
pub(crate) fn run(args: &[OsString]) -> Result<Value, String> {
    if args.len() == 1 && args[0] == "--help" {
        println!("Native river build (no Python at runtime)\nRequired: --runtime-config FILE --pbf-input FILE --output DIR and either --river-id ID or --all-rivers\nRepeat --pbf-input/--river-id. Selection: --all-rivers [--region-bbox WEST,SOUTH,EAST,NORTH] [--exclude-river-id ID (repeatable)]. Options: --plan FILE (prepare only; automatic selection resolves during build), --incremental, --areas, --waterbodies, --publication, --website --web-assets DIR [--site-url URL], --osmium-command COMMAND, --workers N, --batch-size N, --native-cache-mib N, --file-limit-mib N, --layout-preset metro|compact|wide, --vertical-scale uniform|proportional");
        println!("Regional options: --jobs auto|1..32 (instead of --workers), --review-state FILE (embedded decisions), --publication-bbox WEST,SOUTH,EAST,NORTH (explicit IDs and publication only)");
        return Ok(json!({"help":true}));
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
        Ok(json!({"prepared":true,"schema_version":127,"plan":Path::new(path)}))
    } else {
        crate::worker_protocol::build_rivers_from_plan(plan)
    }
}
