//! Complete website finalization inside the owned global snapshot.
use super::*;
use serde::Serialize;
use std::time::{SystemTime, UNIX_EPOCH};

const FONTS: &[&str] = &[
    "fonts/B612-Regular.ttf",
    "fonts/B612-Bold.ttf",
    "fonts/LibertinusSerif-Regular.otf",
    "fonts/LibertinusSerif-Semibold.otf",
    "fonts/LibertinusSerif-Bold.otf",
];
const ASSETS: &[&str] = &[
    "favicon.svg",
    "vendor/leaflet.css",
    "app.css",
    "vendor/leaflet.js",
    "metadata.js",
    "osm-map-link.js",
    "osm-editor.js",
    "river-ids.js",
    "catchments.js",
    "app.js",
];
#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Request {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub browser_wasm: Option<PathBuf>,
    pub assets_path: PathBuf,
    pub site_url: String,
}
pub(super) struct Prepared {
    files: BTreeMap<String, Vec<u8>>,
    pub signature: Value,
    pub estimated_bytes: usize,
}
pub(super) fn validate(r: &Request) -> Result<(), String> {
    let valid =
        regex::Regex::new(r"^https?://[^/?#\s]+(?:/[^?#\s]*)?/$").map_err(|e| e.to_string())?;
    if !r.assets_path.is_absolute() || !valid.is_match(&r.site_url) {
        return Err(
            "website requires an absolute asset directory and normalized HTTP(S) site URL".into(),
        );
    }
    Ok(())
}
fn digest(bytes: &[u8]) -> String {
    format!("{:x}", Sha256::digest(bytes))
}
fn walk(
    root: &Path,
    dir: &Path,
    depth: usize,
    limit: u64,
    out: &mut BTreeMap<String, Vec<u8>>,
) -> Result<(), String> {
    if depth > 4 {
        return Err("website asset directory depth exceeded".into());
    }
    cache::directory(dir)?;
    for entry in fs::read_dir(dir).map_err(|e| e.to_string())? {
        let entry = entry.map_err(|e| e.to_string())?;
        let path = entry.path();
        let kind = entry.file_type().map_err(|e| e.to_string())?;
        let relative = path
            .strip_prefix(root)
            .map_err(|e| e.to_string())?
            .to_string_lossy()
            .into_owned();
        let first = relative.split('/').next().unwrap();
        if (first.starts_with('.') && first != ".well-known")
            || matches!(
                first,
                "rivers"
                    | "waterbodies"
                    | "object-index"
                    | "catalogue-tiles"
                    | "manifest.json"
                    | "catalogue.geojson"
                    | "web-index.json"
                    | "rivers.html"
                    | "statistik.html"
                    | "robots.txt"
            )
            || first.starts_with("sitemap")
        {
            return Err("website assets collide with generated files".into());
        }
        if kind.is_dir() {
            walk(root, &path, depth + 1, limit, out)?;
        } else if kind.is_file() {
            file(&path, "asset", limit)?;
            let mut content = Vec::new();
            fs::File::open(&path)
                .map_err(|e| e.to_string())?
                .take(limit + 1)
                .read_to_end(&mut content)
                .map_err(|e| e.to_string())?;
            if content.len() as u64 > limit {
                return Err("website asset byte limit exceeded".into());
            }
            out.insert(relative, content);
            if out.len() > 10_000 {
                return Err("website asset count limit exceeded".into());
            }
        } else {
            return Err("website assets require ordinary files and directories".into());
        }
    }
    Ok(())
}
pub(super) fn prepare(r: &Request, limit: u64, svg: &Value) -> Result<Prepared, String> {
    validate(r)?;
    let mut files = BTreeMap::new();
    walk(&r.assets_path, &r.assets_path, 0, limit, &mut files)?;
    for name in FONTS
        .iter()
        .chain(ASSETS)
        .chain(["index.html", "impressum.html", "datenschutz.html"].iter())
    {
        if !files.contains_key(*name) {
            return Err(format!("missing website asset {name}"));
        }
    }
    if let Some(path) = &r.browser_wasm {
        processes::ordinary(path)?;
        if fs::metadata(path).map_err(|e| e.to_string())?.len() > limit {
            return Err("renderer exceeds website asset limit".into());
        }
        let wasm = fs::read(path).map_err(|e| e.to_string())?;
        if !wasm.starts_with(b"\0asm\x01\0\0\0") {
            return Err("invalid browser renderer".into());
        }
        let name = format!("diagram-{}.wasm", version(&wasm));
        let worker = files
            .get("diagram-worker.js")
            .ok_or("missing diagram-worker.js")?;
        let config = json!({"compressed":true,"module":name,"request":svg,"worker":format!("diagram-worker.js?v={}",version(worker))});
        let app = files.get_mut("app.js").unwrap();
        let mut code = format!("window.FLUSSDIAGRAMME_RENDERER = {config};\n").into_bytes();
        code.append(app);
        *app = code;
        files.insert(name, wasm);
    }
    let signatures: BTreeMap<_, _> = files.iter().map(|(p, b)| (p, digest(b))).collect();
    let estimated_bytes = files
        .values()
        .try_fold(0usize, |n, b| n.checked_add(b.len()))
        .and_then(|n| n.checked_mul(4))
        .ok_or("website asset estimate overflow")?;
    Ok(Prepared {
        signature: json!({"site_url":r.site_url,"files":signatures}),
        files,
        estimated_bytes,
    })
}
fn text(bytes: &[u8]) -> Result<String, String> {
    String::from_utf8(bytes.to_vec()).map_err(|e| e.to_string())
}
fn version(bytes: &[u8]) -> String {
    digest(bytes)[..12].to_owned()
}
fn css_asset(input: &str, asset: &str, version: &str) -> Result<String, String> {
    let pattern = regex::Regex::new(&format!(
        r#"url\((['"]?){}(?:\?v=[^)'\"]+)?(['"]?)\)"#,
        regex::escape(asset)
    ))
    .map_err(|e| e.to_string())?;
    let mut count = 0;
    let result = pattern
        .replace_all(input, |caps: &regex::Captures| {
            if caps[1] != caps[2] {
                return caps[0].to_owned();
            }
            count += 1;
            format!("url({}{asset}?v={version}{})", &caps[1], &caps[2])
        })
        .into_owned();
    if count != 1 {
        return Err(format!(
            "expected one CSS reference to {asset}, found {count}"
        ));
    }
    Ok(result)
}
fn html_asset(input: &str, asset: &str, version: &str, required: bool) -> Result<String, String> {
    let pattern = regex::Regex::new(&format!(
        r#"((?:href|src)="){}(?:\?v=[^"]+)?(")"#,
        regex::escape(asset)
    ))
    .map_err(|e| e.to_string())?;
    let mut count = 0;
    let result = pattern
        .replace_all(input, |caps: &regex::Captures| {
            count += 1;
            format!("{}{asset}?v={version}{}", &caps[1], &caps[2])
        })
        .into_owned();
    if required && count != 1 {
        return Err(format!(
            "expected one HTML reference to {asset}, found {count}"
        ));
    }
    Ok(result)
}
fn stamp(path: &Path) -> Result<i64, String> {
    let nanos = fs::metadata(path)
        .map_err(|e| e.to_string())?
        .modified()
        .map_err(|e| e.to_string())?
        .duration_since(UNIX_EPOCH)
        .map_err(|e| e.to_string())?
        .as_nanos();
    i64::try_from(nanos).map_err(|e| e.to_string())
}
fn adopt(stage: &Path, target: &Path, names: impl Iterator<Item = String>) -> Result<(), String> {
    for name in names {
        let path = target.join(&name);
        fs::create_dir_all(path.parent().ok_or("invalid website output path")?)
            .map_err(|e| e.to_string())?;
        fs::rename(stage.join("result").join(name), path).map_err(|e| e.to_string())?;
    }
    Ok(())
}
fn source_timestamp(value: &str) -> Option<&str> {
    let value = value.trim();
    let bytes = value.as_bytes();
    if bytes.len() != 20
        || bytes[4] != b'-'
        || bytes[7] != b'-'
        || bytes[10] != b'T'
        || bytes[13] != b':'
        || bytes[16] != b':'
        || bytes[19] != b'Z'
        || !bytes
            .iter()
            .enumerate()
            .all(|(i, b)| [4, 7, 10, 13, 16, 19].contains(&i) || b.is_ascii_digit())
    {
        return None;
    }
    let year: u32 = value[0..4].parse().ok()?;
    let month: usize = value[5..7].parse().ok()?;
    let day: u32 = value[8..10].parse().ok()?;
    let leap = year.is_multiple_of(4) && (!year.is_multiple_of(100) || year.is_multiple_of(400));
    let days = [
        31,
        if leap { 29 } else { 28 },
        31,
        30,
        31,
        30,
        31,
        31,
        30,
        31,
        30,
        31,
    ];
    if year == 0
        || !(1..=12).contains(&month)
        || day == 0
        || day > days[month - 1]
        || value[11..13].parse::<u32>().ok()? > 23
        || value[14..16].parse::<u32>().ok()? > 59
        || value[17..19].parse::<u32>().ok()? > 59
    {
        return None;
    }
    Some(value)
}
fn escape_source(value: &str) -> String {
    value
        .replace('&', "&amp;")
        .replace('<', "&lt;")
        .replace('>', "&gt;")
        .replace('"', "&quot;")
        .replace('\'', "&#39;")
}
fn source_dates_html(sources: &[(String, Option<String>)]) -> String {
    let mut html = String::from("<h2>OSM-Datenstand</h2><p>Datenstand der verwendeten PBF-Exporte (UTC), nicht das Datum der Diagrammerzeugung:</p><ul>");
    for (name, timestamp) in sources {
        html.push_str(&format!("<li>{}: ", escape_source(name)));
        match timestamp.as_deref().and_then(source_timestamp) {
            Some(stamp) => html.push_str(&format!("<time datetime=\"{stamp}\">{stamp}</time>")),
            None => html.push_str("nicht im PBF-Header angegeben oder nicht lesbar"),
        }
        html.push_str("</li>");
    }
    html.push_str("</ul>");
    html
}
fn inject_section(html: &str, start: &str, end: &str, replacement: &str) -> String {
    if let Some((before, rest)) = html.split_once(start) {
        if let Some((_, after)) = rest.split_once(end) {
            return format!("{before}{start}\n{replacement}\n{end}{after}");
        }
    }
    html.to_owned()
}

fn inject_source_dates(html: &str, sources: &[(String, Option<String>)]) -> String {
    inject_section(
        html,
        "<!-- OSM_DATA_START -->",
        "<!-- OSM_DATA_END -->",
        &source_dates_html(sources),
    )
}

fn build_timestamp(epoch_seconds: u64) -> String {
    let seconds = epoch_seconds % 86_400;
    let hour = seconds / 3_600;
    let minute = seconds / 60 % 60;
    let second = seconds % 60;
    // Convert Unix days to the Gregorian calendar in March-based 400-year cycles.
    let days = epoch_seconds / 86_400 + 719_468;
    let era = days / 146_097;
    let day_of_era = days % 146_097;
    let year_of_era =
        (day_of_era - day_of_era / 1_460 + day_of_era / 36_524 - day_of_era / 146_096) / 365;
    let day_of_year = day_of_era - (365 * year_of_era + year_of_era / 4 - year_of_era / 100);
    let march_month = (5 * day_of_year + 2) / 153;
    let day = day_of_year - (153 * march_month + 2) / 5 + 1;
    let month = if march_month < 10 {
        march_month + 3
    } else {
        march_month - 9
    };
    let year = era * 400 + year_of_era + if month <= 2 { 1 } else { 0 };
    format!("{year:04}-{month:02}-{day:02}T{hour:02}:{minute:02}:{second:02}Z")
}
fn pbf_source_dates(paths: &[String], osmium: &str) -> Vec<(String, Option<String>)> {
    paths
        .iter()
        .map(|path| {
            let name = Path::new(path)
                .file_name()
                .unwrap_or_default()
                .to_string_lossy()
                .into_owned();
            let stamp = std::process::Command::new(osmium)
                .args([
                    "fileinfo",
                    "-g",
                    "header.option.osmosis_replication_timestamp",
                    path,
                ])
                .output()
                .ok()
                .filter(|o| o.status.success())
                .and_then(|o| String::from_utf8(o.stdout).ok())
                .and_then(|s| source_timestamp(&s).map(str::to_owned));
            (name, stamp)
        })
        .collect()
}

// Ignore the large OSM ID arrays and other fields used only by the catalogue.
struct PageEntry {
    id: String,
    name: String,
    wikidata: bool,
    waterbody: bool,
    length_km: Option<f64>,
}
#[derive(Deserialize)]
struct WebEntry {
    river_id: Option<String>,
    wikidata_id: Option<String>,
    name: String,
    entity_kind: Option<String>,
    length_km: Option<f64>,
    artifacts: Option<WebArtifacts>,
}
#[derive(Deserialize)]
struct WebArtifacts {
    river_json: String,
}
impl WebEntry {
    fn into_page(self) -> Result<PageEntry, String> {
        let wikidata = self.wikidata_id.as_deref().is_some_and(|s| !s.is_empty());
        Ok(PageEntry {
            id: self
                .river_id
                .or(self.wikidata_id)
                .ok_or("missing website identity")?,
            name: self.name,
            waterbody: self.entity_kind.as_deref() == Some("waterbody"),
            wikidata,
            length_km: self.length_km,
        })
    }
    fn id(&self) -> &str {
        self.river_id
            .as_deref()
            .or(self.wikidata_id.as_deref())
            .unwrap_or("")
    }
}

pub(super) fn publish(
    r: &Request,
    mut prepared: Prepared,
    root: &Path,
    mut manifest: fs::File,
    request: &super::Request,
) -> Result<Value, String> {
    let limit = request.file_limit_bytes;
    let legal = text(&prepared.files["impressum.html"])?;
    let elapsed = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_err(|error| error.to_string())?;
    let timestamp = build_timestamp(elapsed.as_secs());
    let build = format!(
        "<p>Build-Zeitstempel (UTC): <time datetime=\"{timestamp}\">{timestamp}</time></p>"
    );
    let legal = inject_source_dates(
        &legal,
        &pbf_source_dates(&request.paths, &request.osmium_command),
    );
    let legal = inject_section(
        &legal,
        "<!-- BUILD_TIME_START -->",
        "<!-- BUILD_TIME_END -->",
        &build,
    );
    prepared
        .files
        .insert("impressum.html".into(), legal.into_bytes());
    let mut versions = BTreeMap::new();
    for name in FONTS {
        versions.insert(*name, version(&prepared.files[*name]));
    }
    let mut css = text(&prepared.files["app.css"])?;
    for name in FONTS {
        css = css_asset(&css, name, &versions[name])?;
    }
    prepared.files.insert("app.css".into(), css.into_bytes());
    for name in ASSETS {
        versions.insert(*name, version(&prepared.files[*name]));
    }
    for (name, bytes) in &mut prepared.files {
        if name.ends_with(".html") {
            let mut html = text(bytes)?;
            for asset in ASSETS {
                html = html_asset(&html, asset, &versions[asset], name == "index.html")?;
            }
            *bytes = html.into_bytes();
        }
        if bytes.len() as u64 > limit {
            return Err("website output file byte limit exceeded".into());
        }
        let target = root.join(name);
        fs::create_dir_all(target.parent().ok_or("invalid asset target")?)
            .map_err(|e| e.to_string())?;
        fs::write(target, bytes).map_err(|e| e.to_string())?;
    }
    drop(prepared);
    let publication_limit = request.publication_limit_bytes.unwrap_or(limit);
    let phase = memory::Phase::start("website_objects");
    let stage = tempfile::tempdir_in(root).map_err(|e| e.to_string())?;
    // Feed the object index directly. Keep only the fields needed for the
    // sorted HTML pages, dropping each artifact path before the next row.
    let mut sorted = Vec::new();
    let objects = crate::object_publication::publish(root, stage.path(), limit, |emit| {
        publication::visit_typed_array(
            &mut manifest,
            publication_limit,
            "rivers",
            &mut |entry: WebEntry| {
                let path = root.join(
                    &entry
                        .artifacts
                        .as_ref()
                        .ok_or("missing website artifacts")?
                        .river_json,
                );
                emit(
                    entry.id(),
                    crate::object_index::File {
                        mtime_ns: stamp(&path)?,
                        bytes: fs::metadata(&path).map_err(|e| e.to_string())?.len(),
                        path,
                    },
                )?;
                sorted.push(entry.into_page()?);
                Ok(())
            },
        )
        .map(|_| ())
    })?;
    drop(manifest);
    adopt(
        stage.path(),
        &root.join("object-index"),
        (0..256).map(|n| format!("{n:03}.json")),
    )?;
    phase.complete();
    let previous_site = std::env::var_os("FLUSSDIAGRAMME_PREVIOUS_HTML")
        .map(std::path::PathBuf::from)
        .unwrap_or_else(|| request.output_path.join("site"));
    let count = Pages {
        root,
        previous_site: &previous_site,
        changes_only: false,
        folds: &request.casefold,
        site_url: &r.site_url,
        css_version: &versions["app.css"],
        favicon_version: &versions["favicon.svg"],
        limit,
        output_limit: request.publication_limit_bytes.unwrap_or(512 * 1024 * 1024),
    }
    .publish(sorted)?;
    Ok(
        json!({"enabled":true,"asset_versions":versions,"seo_records":count,"object_shards":256,"object_records":objects["records"]}),
    )
}

fn waterbody_area(root: &Path, id: &str, limit: u64) -> Option<f64> {
    #[derive(Deserialize)]
    struct Area {
        area_m2: Option<f64>,
    }
    let dir = root.join("waterbodies").join(id);
    let plain = dir.join("waterbody.json");
    let compressed = !plain.try_exists().ok()?;
    let path = if compressed {
        dir.join("waterbody.json.gz")
    } else {
        plain
    };
    let path = path.canonicalize().ok()?;
    if !path.starts_with(root) || fs::metadata(&path).ok()?.len() > limit {
        return None;
    }
    let bytes = if compressed {
        crate::compressed::read(&path, limit).ok()?
    } else {
        fs::read(path).ok()?
    };
    serde_json::from_slice::<Area>(&bytes).ok()?.area_m2
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Refresh {
    root: PathBuf,
    site_url: String,
    css_version: String,
    favicon_version: String,
    casefold: HashMap<char, String>,
}

pub(crate) fn refresh() -> Result<Value, String> {
    let r: Refresh = crate::worker_protocol::read_request().map_err(|e| e.to_string())?;
    let root = r.root.canonicalize().map_err(|e| e.to_string())?;
    if root != r.root
        || !root
            .file_name()
            .and_then(|n| n.to_str())
            .is_some_and(|n| n.starts_with(".website-refresh-"))
        || root.join("rivers").symlink_metadata().is_ok()
    {
        return Err("invalid website refresh staging directory".into());
    }
    let site = root.parent().ok_or("missing build root")?.join("site");
    let path = site.join("manifest.json");
    processes::ordinary(&path)?;
    let mut manifest = fs::File::open(path).map_err(|e| e.to_string())?;
    let mut entries = Vec::new();
    let valid =
        regex::Regex::new(r"^(?:Q[0-9A-Za-z_-]+|[RW][1-9][0-9]*)$").map_err(|e| e.to_string())?;
    publication::visit_typed_array(
        &mut manifest,
        crate::seo_html::NATIVE_LIMIT,
        "rivers",
        &mut |entry: WebEntry| {
            if entries.len() >= 1_000_000 || !valid.is_match(entry.id()) {
                return Err("invalid website identity or record limit exceeded".into());
            }
            entries.push(entry.into_page()?);
            Ok(())
        },
    )?;
    let count = Pages {
        root: &root,
        previous_site: &site,
        changes_only: true,
        folds: &r.casefold,
        site_url: &r.site_url,
        css_version: &r.css_version,
        favicon_version: &r.favicon_version,
        limit: 16 * 1024 * 1024,
        output_limit: crate::seo_html::NATIVE_LIMIT,
    }
    .publish(entries)?;
    Ok(json!({"pages":count}))
}

struct Pages<'a> {
    root: &'a Path,
    previous_site: &'a Path,
    changes_only: bool,
    folds: &'a HashMap<char, String>,
    site_url: &'a str,
    css_version: &'a str,
    favicon_version: &'a str,
    limit: u64,
    output_limit: u64,
}

impl Pages<'_> {
    fn publish(self, mut sorted: Vec<PageEntry>) -> Result<usize, String> {
        let Self {
            root,
            previous_site,
            changes_only,
            folds,
            site_url,
            css_version,
            favicon_version,
            limit,
            output_limit,
        } = self;
        // The viewer resolves a shared ID to its last manifest entry. Keep
        // both object-index inputs but only one page and sitemap URL per ID.
        let mut seen = HashSet::new();
        sorted.reverse();
        sorted.retain(|entry| seen.insert(entry.id.clone()));
        drop(seen);
        sorted.reverse();
        let count = sorted.len();
        let phase = memory::Phase::start("website_html");
        let fold = |s: &str| {
            s.chars()
                .map(|c| folds.get(&c).cloned().unwrap_or_else(|| c.to_string()))
                .collect::<String>()
        };
        sorted.sort_by_cached_key(|e| (fold(&e.name), e.id.clone()));
        let mut urls = vec![
            site_url.to_owned(),
            format!("{}rivers.html", site_url),
            format!("{}statistik.html", site_url),
            format!("{}impressum.html", site_url),
            format!("{}datenschutz.html", site_url),
        ];
        let records = sorted
            .into_iter()
            .map(|entry| {
                let id = entry.id;
                let relative = format!("rivers/{id}.html");
                let canonical = format!("{}{relative}", site_url);
                urls.push(canonical.clone());
                let app_url = if entry.wikidata {
                    format!("{}#wikidata={id}", site_url)
                } else {
                    format!(
                        "{}#osm={}/{}",
                        site_url,
                        if id.starts_with('R') {
                            "relation"
                        } else {
                            "way"
                        },
                        &id[1..]
                    )
                };
                let waterbody = entry.waterbody;
                let area = if waterbody {
                    waterbody_area(
                        if changes_only { previous_site } else { root },
                        &id,
                        limit.min(16 * 1024 * 1024),
                    )
                } else {
                    None
                };
                crate::seo_html::Record {
                    wikidata_url: entry
                        .wikidata
                        .then(|| format!("https://www.wikidata.org/wiki/{id}")),
                    river_id: id,
                    name: entry.name,
                    waterbody,
                    area_m2: area,
                    length_km: entry.length_km,
                    length: entry.length_km.map(|n| format!("{n:.2}")),
                    canonical,
                    app_url,
                    relative_url: relative,
                }
            })
            .collect();
        let templates = ["index.html", "impressum.html", "datenschutz.html"]
            .into_iter()
            .map(|name| {
                let path = root.join(name);
                let bytes = fs::read(&path).map_err(|e| e.to_string())?;
                Ok(crate::seo_html::Template {
                    name: name.to_owned(),
                    mtime_ns: stamp(&path)?,
                    path,
                    bytes: bytes.len() as u64,
                    sha256: digest(&bytes),
                })
            })
            .collect::<Result<Vec<_>, String>>()?;
        let stage = tempfile::tempdir_in(root).map_err(|e| e.to_string())?;
        let paths = crate::seo_html::publish(
            crate::seo_html::Request {
                schema_version: 116,
                root: root.to_owned(),
                staging_root: stage.path().to_owned(),
                input_limit_bytes: limit.min(16 * 1024 * 1024),
                output_limit_bytes: output_limit.min(crate::seo_html::NATIVE_LIMIT),
                site_url: site_url.to_owned(),
                index_url: format!("{}rivers.html", site_url),
                stylesheet: format!("../app.css?v={}", css_version),
                favicon: format!("../favicon.svg?v={}", favicon_version),
                css_version: css_version.to_owned(),
                favicon_version: favicon_version.to_owned(),
                templates,
                records,
            },
            previous_site,
            changes_only,
        )?;
        adopt(stage.path(), root, paths.into_iter())?;
        let stage = tempfile::tempdir_in(root).map_err(|e| e.to_string())?;
        phase.complete();
        let phase = memory::Phase::start("website_sitemaps");
        let sitemaps = crate::sitemap::publish(
            json!({"schema_version":115,"root":root,"staging_root":stage.path(),"urls":urls,"part_url_prefix":format!("{}sitemap-",site_url),"sitemap_url":format!("{}sitemap.xml",site_url),"max_urls":50_000,"max_bytes":52_428_800,"max_parts":50_000,"output_limit_bytes":512*1024*1024}),
        )?;
        adopt(
            stage.path(),
            root,
            sitemaps["files"]
                .as_array()
                .ok_or("invalid sitemap outputs")?
                .iter()
                .map(|f| f["path"].as_str().unwrap().to_owned()),
        )?;
        phase.complete();
        Ok(count)
    }
}

#[cfg(test)]
mod source_date_tests {
    use super::*;
    #[test]
    fn formats_build_timestamp_in_utc() {
        assert_eq!(build_timestamp(0), "1970-01-01T00:00:00Z");
        assert_eq!(build_timestamp(1_709_210_096), "2024-02-29T12:34:56Z");
        assert_eq!(build_timestamp(4_107_542_400), "2100-03-01T00:00:00Z");
    }

    #[test]
    fn validates_header_timestamp_without_build_time_fallback() {
        assert_eq!(
            source_timestamp("2024-02-29T12:34:56Z\n"),
            Some("2024-02-29T12:34:56Z")
        );
        for bad in [
            "",
            "2025-02-29T12:34:56Z",
            "2026-13-01T00:00:00Z",
            "2026-01-01T24:00:00Z",
            "<script>",
        ] {
            assert_eq!(source_timestamp(bad), None);
        }
    }
    #[test]
    fn keeps_each_source_and_unknown_dates_and_escapes_names() {
        let html = source_dates_html(&[
            ("a<&.pbf".into(), Some("2026-10-25T20:00:00Z".into())),
            ("b.pbf".into(), None),
        ]);
        assert!(html.contains("a&lt;&amp;.pbf"));
        assert!(html.contains("datetime=\"2026-10-25T20:00:00Z\""));
        assert!(html.contains("b.pbf: nicht im PBF-Header"));
    }
    #[test]
    fn replaces_only_marked_source_section_and_is_repeatable() {
        let source = "Kontakt<!-- OSM_DATA_START -->old<!-- OSM_DATA_END -->Medien";
        let dates = vec![("a.pbf".into(), None)];
        let changed = inject_source_dates(source, &dates);
        assert!(changed.starts_with("Kontakt<!-- OSM_DATA_START -->"));
        assert!(changed.ends_with("<!-- OSM_DATA_END -->Medien"));
        assert_eq!(inject_source_dates(&changed, &dates), changed);
        assert_eq!(
            inject_source_dates("Custom contact", &dates),
            "Custom contact"
        );
    }
}
