//! SEO HTML serialization from prepared scalar metadata and verified templates.
use crate::object_index::{open_file, File};
use serde::Deserialize;
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::collections::BTreeMap;
use std::io::Read;
use std::path::{Path, PathBuf};
pub(crate) const NATIVE_LIMIT: u64 = 8 * 1024 * 1024 * 1024;
const LIMIT: u64 = 512 * 1024 * 1024;
const INPUT_LIMIT: u64 = 16 * 1024 * 1024;
const ORIGIN: &str = "https://flussdiagram.me/";
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Template {
    pub(crate) name: String,
    pub(crate) path: PathBuf,
    pub(crate) bytes: u64,
    pub(crate) mtime_ns: i64,
    pub(crate) sha256: String,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Record {
    pub(crate) river_id: String,
    pub(crate) name: String,
    pub(crate) waterbody: bool,
    pub(crate) length: Option<String>,
    pub(crate) length_km: Option<f64>,
    pub(crate) area_m2: Option<f64>,
    pub(crate) canonical: String,
    pub(crate) app_url: String,
    pub(crate) wikidata_url: Option<String>,
    pub(crate) relative_url: String,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Request {
    pub(crate) schema_version: u32,
    pub(crate) root: PathBuf,
    pub(crate) staging_root: PathBuf,
    pub(crate) input_limit_bytes: u64,
    pub(crate) output_limit_bytes: u64,
    pub(crate) site_url: String,
    pub(crate) index_url: String,
    pub(crate) stylesheet: String,
    pub(crate) favicon: String,
    pub(crate) css_version: String,
    pub(crate) favicon_version: String,
    pub(crate) templates: Vec<Template>,
    pub(crate) records: Vec<Record>,
}
fn html(text: &str) -> String {
    text.replace('&', "&amp;")
        .replace('<', "&lt;")
        .replace('>', "&gt;")
        .replace('"', "&quot;")
        .replace('\'', "&#x27;")
}
fn string(text: &str) -> String {
    serde_json::to_string(text).expect("UTF-8 JSON string")
}
fn object(fields: &[(&str, String)]) -> String {
    format!(
        "{{{}}}",
        fields
            .iter()
            .map(|(key, raw)| format!("{}: {raw}", string(key)))
            .collect::<Vec<_>>()
            .join(", ")
    )
}
fn structured(r: &Request, record: &Record, view_kind: &str, description: &str) -> String {
    object(&[
        ("@context", string("https://schema.org")),
        ("@type", string("WebPage")),
        ("url", string(&record.canonical)),
        ("name", string(&format!("{} – {view_kind}", record.name))),
        ("description", string(description)),
        ("inLanguage", string("de")),
        (
            "isPartOf",
            object(&[
                ("@type", string("WebSite")),
                ("url", string(&r.site_url)),
                ("name", string("Flussdiagram.me – World Wide Waterways")),
            ]),
        ),
        (
            "mainEntity",
            object(&[
                ("@type", string("Place")),
                ("name", string(&record.name)),
                ("identifier", string(&record.river_id)),
                (
                    "sameAs",
                    record
                        .wikidata_url
                        .as_ref()
                        .map_or_else(|| "null".into(), |url| string(url)),
                ),
            ]),
        ),
    ])
    .replace("</", "<\\/")
}
fn page(r: &Request, record: &Record) -> String {
    let view_kind = if record.waterbody {
        "Gewässerdaten"
    } else {
        "Flussdiagramm"
    };
    let description = if record.waterbody {
        format!("Karte und verfügbare Gewässerdaten zu {}.", record.name)
    } else if let Some(length) = &record.length {
        format!(
            "Flussdiagramm und verfügbare Gewässerdaten zu {} ({length} km).",
            record.name
        )
    } else {
        format!(
            "Flussdiagramm und verfügbare Gewässerdaten zu {}.",
            record.name
        )
    };
    let structured = structured(r, record, view_kind, &description);
    let qid = &record.river_id;
    let osm_type = if qid.starts_with('R') {
        "relation"
    } else {
        "way"
    };
    let metadata = if let Some(url) = &record.wikidata_url {
        format!(
            "<dt>Wikidata</dt><dd><a href=\"{url}\">{}</a></dd>",
            html(qid)
        )
    } else {
        format!("<dt>OSM-{}</dt><dd><a href=\"https://www.openstreetmap.org/{osm_type}/{}\">{}</a></dd>",
            if qid.starts_with('R') { "Relation" } else { "Way" }, &qid[1..],html(&qid[1..]))
    };
    let length_html = record.length.as_ref().map_or_else(String::new, |length| {
        format!("\n      <dt>Länge des Hauptlaufs</dt><dd>{length} km</dd>")
    });
    format!(
        r###"<!doctype html>
<html lang="de">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="description" content="{v0}">
  <meta name="robots" content="index,follow,max-image-preview:large">
  <link rel="canonical" href="{v1}">
  <title>{v2} – Flussdiagram.me</title>
  <meta property="og:type" content="article">
  <meta property="og:site_name" content="Flussdiagram.me – World Wide Waterways">
  <meta property="og:title" content="{v3} – {v4}">
  <meta property="og:description" content="{v5}">
  <meta property="og:url" content="{v6}">
  <meta property="og:locale" content="de_DE">
  <link rel="icon" type="image/svg+xml" sizes="any" href="{v7}">
  <link rel="stylesheet" href="{v8}">
  <script type="application/ld+json">{v9}</script>
</head>
<body class="legal-page">
  <main class="legal-content">
    <p class="eyebrow"><a href="{v10}">Flussdiagram.me</a></p>
    <h1>{v11}</h1>
    <p>{v12}</p>
    <dl class="metadata-list">
      {v13}{v14}
    </dl>
    <p><a href="{v15}">{v16} in der interaktiven Karte öffnen</a></p>
    <p><a href="../rivers.html">Alle Gewässer</a></p>
  </main>
</body>
</html>
"###,
        v0 = html(&description),
        v1 = html(&record.canonical),
        v2 = html(&record.name),
        v3 = html(&record.name),
        v4 = view_kind,
        v5 = html(&description),
        v6 = html(&record.canonical),
        v7 = html(&r.favicon),
        v8 = html(&r.stylesheet),
        v9 = structured,
        v10 = html(&r.site_url),
        v11 = html(&record.name),
        v12 = html(&description),
        v13 = metadata,
        v14 = length_html,
        v15 = html(&record.app_url),
        v16 = html(&record.name)
    )
}
fn index(r: &Request, links: &str) -> String {
    format!(
        r###"<!doctype html>
<html lang="de">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="description" content="Verzeichnis der verfügbaren Flussdiagramme und Gewässerdaten">
  <meta name="robots" content="index,follow">
  <link rel="canonical" href="{v0}">
  <title>Gewässerverzeichnis – Flussdiagram.me</title>
  <link rel="icon" type="image/svg+xml" sizes="any" href="favicon.svg?v={v1}">
  <link rel="stylesheet" href="app.css?v={v2}">
</head>
<body class="legal-page">
  <main class="legal-content">
    <p class="eyebrow"><a href="{v3}">Flussdiagram.me</a></p>
    <h1>Gewässerverzeichnis</h1>
    <p>Verfügbare schematische Flussdiagramme und Gewässerdaten.</p>
    <ul>
{v4}
    </ul>
  </main>
</body>
</html>
"###,
        v0 = html(&r.index_url),
        v1 = r.favicon_version,
        v2 = r.css_version,
        v3 = html(&r.site_url),
        v4 = links
    )
}
fn german_number(value: f64, decimals: usize) -> String {
    let formatted = format!("{value:.decimals$}");
    let (whole, fraction) = formatted.split_once('.').unwrap_or((&formatted, ""));
    let mut result = String::new();
    for (index, digit) in whole.chars().enumerate() {
        if index > 0 && (whole.len() - index) % 3 == 0 {
            result.push('.');
        }
        result.push(digit);
    }
    if !fraction.is_empty() {
        result.push(',');
        result.push_str(fraction);
    }
    result
}

fn statistics(r: &Request, records: impl Iterator<Item = usize>, legal: &str) -> String {
    let (mut rivers, mut waters) = (0, 0);
    let (mut lengths, mut areas) = (Vec::new(), Vec::new());
    for index in records {
        let record = &r.records[index];
        let (measurements, value) = if record.waterbody {
            waters += 1;
            (&mut areas, record.area_m2.map(|area| area / 1_000_000.))
        } else {
            rivers += 1;
            (
                &mut lengths,
                record
                    .length_km
                    .or_else(|| record.length.as_ref()?.parse().ok()),
            )
        };
        if let Some(value) = value.filter(|value| value.is_finite() && *value > 0.) {
            measurements.push((record, value));
        }
    }
    let metric = |rows: &[(&Record, f64)], unit| {
        if rows.is_empty() {
            "Keine Angaben".into()
        } else {
            format!(
                "{} {unit}",
                german_number(rows.iter().map(|(_, value)| value).sum(), 1)
            )
        }
    };
    let length = metric(&lengths, "km");
    let area = metric(&areas, "km²");
    let ranking = |mut rows: Vec<(&Record, f64)>, unit| {
        rows.sort_by(|(a, x), (b, y)| y.total_cmp(x).then_with(|| a.river_id.cmp(&b.river_id)));
        if rows.is_empty() {
            return "<p>Keine Angaben.</p>".into();
        }
        let items: String = rows
            .iter()
            .take(5)
            .map(|(record, value)| {
                format!(
                    "<li><a href=\"{}\">{}</a> <span>{} {unit}</span></li>",
                    html(&record.app_url),
                    html(&record.name),
                    german_number(*value, 1)
                )
            })
            .collect();
        format!("<ol>{items}</ol>")
    };
    let section = |start, end| {
        legal
            .split_once(start)
            .and_then(|(_, tail)| tail.split_once(end))
            .map_or("", |(body, _)| body)
    };
    let source_dates = section("<!-- OSM_DATA_START -->", "<!-- OSM_DATA_END -->");
    let build_date = section("<!-- BUILD_TIME_START -->", "<!-- BUILD_TIME_END -->");
    let area_count = german_number(areas.len() as f64, 0);
    let river_count = german_number(rivers as f64, 0);
    let water_count = german_number(waters as f64, 0);
    let top_rivers = ranking(lengths, "km");
    let top_waters = ranking(areas, "km²");
    let site_url = html(&r.site_url);
    format!(
        r#"<!doctype html>
<html lang="de">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="description" content="Statistik zum veröffentlichten Gewässerkatalog von Flussdiagram.me">
  <link rel="canonical" href="{site_url}statistik.html">
  <link rel="icon" href="favicon.svg?v={favicon}">
  <link rel="stylesheet" href="app.css?v={css}">
  <title>Flussdiagram.me in Zahlen</title>
</head>
<body class="legal-page">
  <header class="site-header">
    <div>
      <p class="eyebrow">Privates, nicht-kommerzielles Projekt</p>
      <a class="site-title" href="./">
        <span class="site-tagline">World Wide Waterways:</span>
        Flussdiagram.me
      </a>
    </div>
    <nav class="legal-nav" aria-label="Seitennavigation">
      <a href="rivers.html">Gewässerverzeichnis</a>
      <a href="statistik.html" aria-current="page">Statistik</a>
      <a href="impressum.html">Impressum</a>
      <a href="datenschutz.html">Datenschutz</a>
    </nav>
  </header>
  <main class="legal-content">
    <h1>Flussdiagram.me in Zahlen</h1>
    <dl class="site-statistics">
      <div><dt>Fließgewässer</dt><dd>{river_count}</dd></div>
      <div><dt>Stehende Gewässer</dt><dd>{water_count}</dd></div>
      <div><dt>Kartierte Flusskilometer</dt><dd>{length}</dd></div>
      <div><dt>Erfasste Wasserfläche</dt><dd>{area}<small>Flächenangaben für {area_count} von {water_count} stehenden Gewässern</small></dd></div>
    </dl>
    <p class="metadata-note">Die Flusskilometer summieren die veröffentlichten Hauptlauflängen. Gemeinsame Abschnitte können mehrfach enthalten sein.</p>
    <div class="site-statistics-lists">
      <section><h2>Längste Fließgewässer</h2>{top_rivers}</section>
      <section><h2>Größte Wasserflächen</h2>{top_waters}</section>
    </div>
    {source_dates}
    {build_date}
  </main>
</body>
</html>
"#,
        favicon = html(&r.favicon_version),
        css = html(&r.css_version)
    )
}

fn stamp(metadata: &std::fs::Metadata) -> Result<i64, String> {
    let value = metadata.modified().map_err(|e| e.to_string())?;
    let ns = match value.duration_since(std::time::UNIX_EPOCH) {
        Ok(d) => i128::try_from(d.as_nanos()).map_err(|e| e.to_string())?,
        Err(e) => -i128::try_from(e.duration().as_nanos()).map_err(|e| e.to_string())?,
    };
    i64::try_from(ns).map_err(|e| e.to_string())
}
// Compare the actual HTML, including template, canonical URL and asset versions.
// Never write through a link into an installed or rollback snapshot.
fn same_page(previous: &Path, text: &str) -> bool {
    let Ok(meta) = previous.symlink_metadata() else {
        return false;
    };
    if !meta.is_file() || meta.len() != text.len() as u64 {
        return false;
    }
    let Ok(file) = std::fs::File::open(previous) else {
        return false;
    };
    let mut bytes = Vec::with_capacity(text.len() + 1);
    file.take(meta.len() + 1).read_to_end(&mut bytes).is_ok() && bytes == text.as_bytes()
}

fn build(
    mut r: Request,
    max_output: u64,
    previous_site: Option<&Path>,
    changes_only: bool,
    mut written: impl FnMut(&str, &str),
) -> Result<(usize, usize), String> {
    if r.schema_version != 116
        || !r.root.is_absolute()
        || !r.staging_root.is_absolute()
        || r.input_limit_bytes == 0
        || r.input_limit_bytes > INPUT_LIMIT
        || r.output_limit_bytes == 0
        || r.output_limit_bytes > max_output
        || r.records.len() > 1_000_000
    {
        return Err("invalid SEO HTML schema/path/limit".into());
    }
    let root = r.root.canonicalize().map_err(|e| e.to_string())?;
    let stage = r.staging_root.canonicalize().map_err(|e| e.to_string())?;
    if stage == root
        || !stage.starts_with(&root)
        || stage
            .read_dir()
            .map_err(|e| e.to_string())?
            .next()
            .is_some()
    {
        return Err("SEO HTML stage must be private and empty below root".into());
    }
    if r.templates.len() != 3 {
        return Err("SEO HTML requires three templates".into());
    }
    let owned = tempfile::tempdir_in(&stage).map_err(|e| e.to_string())?;
    std::fs::create_dir(owned.path().join("rivers")).map_err(|e| e.to_string())?;
    let previous = previous_site.unwrap_or(&root);
    let reuse = previous.symlink_metadata().is_ok_and(|m| m.is_dir())
        && previous
            .join("rivers")
            .symlink_metadata()
            .is_ok_and(|m| m.is_dir());
    let mut total = 0u64;
    let mut write = |name: &str, text: &str| -> Result<(), String> {
        total = total
            .checked_add(text.len() as u64)
            .ok_or("SEO HTML output overflow")?;
        if total > r.output_limit_bytes {
            return Err("SEO HTML aggregate output limit".into());
        }
        let target = owned.path().join(name);
        let unchanged =
            reuse && name.starts_with("rivers/") && same_page(&previous.join(name), text);
        // A refresh installs into the previous site itself. Unchanged pages
        // need neither a temporary hard link nor an entry in the file list.
        if changes_only && unchanged {
            return Ok(());
        }
        if !unchanged || std::fs::hard_link(previous.join(name), &target).is_err() {
            std::fs::write(target, text).map_err(|e| e.to_string())?;
        }
        written(name, text);
        Ok(())
    };
    let mut legal = String::new();
    for (name, input) in ["index.html", "impressum.html", "datenschutz.html"]
        .into_iter()
        .zip(&r.templates)
    {
        if input.name != name || input.path != root.join(name) || input.path.is_symlink() {
            return Err("invalid SEO HTML template identity".into());
        }
        let file = open_file(
            &root,
            &File {
                path: input.path.clone(),
                bytes: input.bytes,
                mtime_ns: input.mtime_ns,
            },
            r.input_limit_bytes,
        )?;
        let mut bytes = Vec::new();
        (&file)
            .take(r.input_limit_bytes + 1)
            .read_to_end(&mut bytes)
            .map_err(|e| e.to_string())?;
        let after = file.metadata().map_err(|e| e.to_string())?;
        if bytes.len() as u64 != input.bytes
            || after.len() != input.bytes
            || stamp(&after)? != input.mtime_ns
            || format!("{:x}", Sha256::digest(&bytes)) != input.sha256
        {
            return Err("SEO HTML template changed/hash mismatch".into());
        }
        let text = String::from_utf8(bytes)
            .map_err(|e| e.to_string())?
            .replace("\r\n", "\n")
            .replace('\r', "\n")
            .replace(ORIGIN, &r.site_url);
        if name == "impressum.html" {
            legal.clone_from(&text);
        }
        write(name, &text)?;
    }
    let id =
        regex::Regex::new(r"^(?:Q[0-9A-Za-z_-]+|[RW][1-9][0-9]*)$").map_err(|e| e.to_string())?;
    let length_pattern =
        regex::Regex::new(r"^-?(?:[0-9]+\.[0-9]{2}|inf|nan)$").map_err(|e| e.to_string())?;
    use unicode_normalization::{is_nfc, UnicodeNormalization};
    for record in &mut r.records {
        if !is_nfc(&record.name) {
            record.name = record.name.nfc().collect();
        }
    }
    let mut last = BTreeMap::new();
    let mut links = String::new();
    for (position, record) in r.records.iter().enumerate() {
        if !id.is_match(&record.river_id)
            || record.relative_url != format!("rivers/{}.html", record.river_id)
        {
            return Err("invalid SEO HTML river identity/path".into());
        }
        if record
            .length
            .as_ref()
            .is_some_and(|value| !length_pattern.is_match(value))
            || record.wikidata_url.as_ref().is_some_and(|url| {
                *url != format!("https://www.wikidata.org/wiki/{}", record.river_id)
            })
        {
            return Err("invalid prepared SEO HTML numeric/identity value".into());
        }
        last.insert(&record.river_id, position);
        let display_id = if record.wikidata_url.is_some() {
            record.river_id.clone()
        } else {
            format!(
                "OSM {}/{}",
                record.river_id[..1].to_lowercase(),
                &record.river_id[1..]
            )
        };
        use std::fmt::Write;
        if position != 0 {
            links.push('\n');
        }
        write!(
            links,
            "      <li><a href=\"{}\">{}</a> <small>({})</small></li>",
            record.relative_url,
            html(&record.name),
            html(&display_id)
        )
        .expect("writing to a String");
    }
    for (identity, position) in &last {
        let name = format!("rivers/{identity}.html");
        write(&name, &page(&r, &r.records[*position]))?;
    }
    write("rivers.html", &index(&r, &links))?;
    drop(links);
    write(
        "statistik.html",
        &statistics(&r, last.values().copied(), &legal),
    )?;
    std::fs::rename(owned.path(), stage.join("result")).map_err(|e| e.to_string())?;
    Ok((r.records.len(), last.len()))
}

// The native publisher inventories the finished site separately. Only
// keep the paths needed to adopt the staged pages here.
pub(crate) fn publish(
    request: Request,
    previous_site: &Path,
    changes_only: bool,
) -> Result<Vec<String>, String> {
    let mut paths = Vec::new();
    build(
        request,
        NATIVE_LIMIT,
        Some(previous_site),
        changes_only,
        |name, _| {
            // Refresh owns a fresh staging directory and can move the entire
            // detail tree in one rename. Full builds also have model files.
            if !changes_only || !name.starts_with("rivers/") {
                paths.push(name.to_owned());
            }
        },
    )?;
    if changes_only {
        paths.push("rivers".to_owned());
    }
    paths.sort_unstable();
    Ok(paths)
}

pub fn run() -> Result<Value, String> {
    let request = crate::worker_protocol::read_request().map_err(|e| e.to_string())?;
    let mut files = Vec::new();
    let (records, pages) = build(request, LIMIT, None, false, |name, text| {
        files.push(json!({"path":name,"bytes":text.len(),"sha256":format!("{:x}",Sha256::digest(text.as_bytes()))}));
    })?;
    files.sort_by(|a, b| a["path"].as_str().cmp(&b["path"].as_str()));
    let mut result = json!({"schema_version":116,"records":records,"pages":pages});
    result["files"] = Value::Array(files);
    Ok(result)
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn html_escape_matches_python_quotes_and_entities() {
        assert_eq!(html("ä🦖<&gt;>'\""), "ä🦖&lt;&amp;gt;&gt;&#x27;&quot;");
    }
    #[test]
    fn ordered_json_spaces_do_not_change_string_contents() {
        assert_eq!(
            object(&[("x", string("a,b:c\n🦖")), ("y", "null".into())]),
            "{\"x\": \"a,b:c\\n🦖\", \"y\": null}"
        );
    }
}
