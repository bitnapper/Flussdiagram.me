//! Complete website finalization inside the owned global snapshot.
use super::*;
use serde::Serialize;
use std::time::UNIX_EPOCH;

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
pub(super) fn prepare(r: &Request, limit: u64) -> Result<Prepared, String> {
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
pub(super) fn publish(
    r: &Request,
    mut prepared: Prepared,
    root: &Path,
    manifest: &Value,
    folds: &HashMap<char, String>,
    limit: u64,
) -> Result<Value, String> {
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
    let entries = manifest["rivers"]
        .as_array()
        .ok_or("missing website manifest entries")?;
    let phase = memory::Phase::start("website_objects");
    let records=entries.iter().map(|entry| {
        let relative=entry["artifacts"]["river_json"].as_str().ok_or("missing website model path")?;let path=root.join(relative);
        Ok(json!({"river_id":entry.get("river_id").unwrap_or(&entry["wikidata_id"]),"stamp":[relative,stamp(&path)?,fs::metadata(&path).map_err(|e|e.to_string())?.len()],"path":path,"keys":null}))
    }).collect::<Result<Vec<Value>,String>>()?;
    let stage = tempfile::tempdir_in(root).map_err(|e| e.to_string())?;
    let objects = crate::object_publication::publish(
        json!({"schema_version":114,"root":root,"staging_root":stage.path(),"input_limit_bytes":limit.min(512*1024*1024),"output_limit_bytes":512*1024*1024,"records":records}),
    )?;
    adopt(
        stage.path(),
        &root.join("object-index"),
        (0..256).map(|n| format!("{n:03}.json")),
    )?;
    phase.complete();
    let phase = memory::Phase::start("website_html");
    let mut sorted = entries.iter().collect::<Vec<_>>();
    let fold = |s: &str| {
        s.chars()
            .map(|c| folds.get(&c).cloned().unwrap_or_else(|| c.to_string()))
            .collect::<String>()
    };
    let id = |v: &Value| {
        v.get("river_id")
            .unwrap_or(&v["wikidata_id"])
            .as_str()
            .unwrap_or("")
            .to_owned()
    };
    sorted.sort_by_key(|e| (fold(e["name"].as_str().unwrap_or("")), id(e)));
    let mut urls = vec![
        r.site_url.clone(),
        format!("{}rivers.html", r.site_url),
        format!("{}impressum.html", r.site_url),
        format!("{}datenschutz.html", r.site_url),
    ];
    let seo_records=sorted.iter().map(|entry| {
        let id=id(entry);let relative=format!("rivers/{id}.html");let canonical=format!("{}{relative}",r.site_url);urls.push(canonical.clone());
        let wikidata=entry["wikidata_id"].as_str().is_some_and(|s|!s.is_empty());
        let app_url=if wikidata {format!("{}#wikidata={id}",r.site_url)} else {format!("{}#osm={}/{}",r.site_url,if id.starts_with('R') {"relation"} else {"way"},&id[1..])};
        json!({"river_id":id,"name":entry["name"],"waterbody":entry["entity_kind"]=="waterbody","length":entry["length_km"].as_f64().map(|n|format!("{n:.2}")),"canonical":canonical,"app_url":app_url,"wikidata_url":if wikidata {Some(format!("https://www.wikidata.org/wiki/{id}"))} else {None},"relative_url":relative})
    }).collect::<Vec<_>>();
    let templates=["index.html","impressum.html","datenschutz.html"].iter().map(|name| {
        let path=root.join(name);let bytes=fs::read(&path).map_err(|e|e.to_string())?;
        Ok(json!({"name":name,"path":path,"bytes":bytes.len(),"mtime_ns":stamp(&path)?,"sha256":digest(&bytes)}))
    }).collect::<Result<Vec<Value>,String>>()?;
    let stage = tempfile::tempdir_in(root).map_err(|e| e.to_string())?;
    let html = crate::seo_html::publish(
        json!({"schema_version":116,"root":root,"staging_root":stage.path(),"input_limit_bytes":limit.min(16*1024*1024),"output_limit_bytes":512*1024*1024,"site_url":r.site_url,"index_url":format!("{}rivers.html",r.site_url),"stylesheet":format!("../app.css?v={}",versions["app.css"]),"favicon":format!("../favicon.svg?v={}",versions["favicon.svg"]),"css_version":versions["app.css"],"favicon_version":versions["favicon.svg"],"templates":templates,"records":seo_records}),
    )?;
    adopt(
        stage.path(),
        root,
        html["files"]
            .as_array()
            .ok_or("invalid SEO outputs")?
            .iter()
            .map(|f| f["path"].as_str().unwrap().to_owned()),
    )?;
    let stage = tempfile::tempdir_in(root).map_err(|e| e.to_string())?;
    phase.complete();
    let phase = memory::Phase::start("website_sitemaps");
    let sitemaps = crate::sitemap::publish(
        json!({"schema_version":115,"root":root,"staging_root":stage.path(),"urls":urls,"part_url_prefix":format!("{}sitemap-",r.site_url),"sitemap_url":format!("{}sitemap.xml",r.site_url),"max_urls":50_000,"max_bytes":52_428_800,"max_parts":50_000,"output_limit_bytes":512*1024*1024}),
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
    Ok(
        json!({"enabled":true,"asset_versions":versions,"seo_records":entries.len(),"object_shards":256,"object_records":objects["records"]}),
    )
}
