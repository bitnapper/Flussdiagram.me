//! Bounded sitemap/robots serializer. URL preparation remains in the caller.
use serde::Deserialize;
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::path::{Path, PathBuf};

const LIMIT: usize = 512 * 1024 * 1024;
const HEADER: &str = "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<urlset xmlns=\"http://www.sitemaps.org/schemas/sitemap/0.9\">\n";
const FOOTER: &str = "</urlset>\n";
const INDEX_HEADER: &str = "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<sitemapindex xmlns=\"http://www.sitemaps.org/schemas/sitemap/0.9\">\n";
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    schema_version: u32,
    root: PathBuf,
    staging_root: PathBuf,
    urls: Vec<String>,
    part_url_prefix: String,
    sitemap_url: String,
    max_urls: usize,
    max_bytes: usize,
    max_parts: usize,
    output_limit_bytes: usize,
}
fn xml(text: &str) -> String {
    text.replace('&', "&amp;")
        .replace('<', "&lt;")
        .replace('>', "&gt;")
}
fn write(
    path: &Path,
    name: &str,
    content: &str,
    total: &mut usize,
    limit: usize,
) -> Result<Value, String> {
    *total = total
        .checked_add(content.len())
        .ok_or("sitemap output overflow")?;
    if *total > limit {
        return Err("sitemap output exceeds aggregate limit".into());
    }
    std::fs::write(path.join(name), content).map_err(|e| e.to_string())?;
    Ok(
        json!({"path":name,"bytes":content.len(),"sha256":format!("{:x}",Sha256::digest(content.as_bytes()))}),
    )
}
fn build(r: Request) -> Result<Value, String> {
    if r.schema_version != 115
        || !r.root.is_absolute()
        || !r.staging_root.is_absolute()
        || r.max_urls == 0
        || r.max_urls > 50_000
        || r.max_parts == 0
        || r.max_parts > 50_000
        || r.max_bytes == 0
        || r.max_bytes > 52_428_800
        || r.output_limit_bytes == 0
        || r.output_limit_bytes > LIMIT
    {
        return Err("invalid sitemap schema/path/limits".into());
    }
    let root = r.root.canonicalize().map_err(|e| e.to_string())?;
    let stage = r.staging_root.canonicalize().map_err(|e| e.to_string())?;
    if stage == root
        || !stage.starts_with(root)
        || stage
            .read_dir()
            .map_err(|e| e.to_string())?
            .next()
            .is_some()
    {
        return Err("sitemap stage must be private and empty below root".into());
    }
    let owned = tempfile::tempdir_in(&stage).map_err(|e| e.to_string())?;
    let mut files = Vec::new();
    let mut total = 0;
    let mut chunk = HEADER.to_owned();
    let mut count = 0;
    for url in &r.urls {
        if url.chars().count() >= 2048 {
            return Err("Sitemap URL is too long".into());
        }
        let entry = format!("  <url><loc>{}</loc></url>\n", xml(url));
        if HEADER.len() + entry.len() + FOOTER.len() > r.max_bytes {
            return Err("Sitemap URL exceeds the XML byte limit".into());
        }
        if count > 0
            && (count >= r.max_urls || chunk.len() + entry.len() + FOOTER.len() > r.max_bytes)
        {
            chunk.push_str(FOOTER);
            let name = format!("sitemap-{:04}.xml", files.len() + 1);
            files.push(write(
                owned.path(),
                &name,
                &chunk,
                &mut total,
                r.output_limit_bytes,
            )?);
            if files.len() >= r.max_parts {
                return Err("Too many Sitemap files for one index".into());
            }
            chunk = HEADER.to_owned();
            count = 0;
        }
        chunk.push_str(&entry);
        count += 1;
    }
    chunk.push_str(FOOTER);
    // The reference allows an empty urlset even with an artificially tiny limit.
    if files.is_empty() {
        files.push(write(
            owned.path(),
            "sitemap.xml",
            &chunk,
            &mut total,
            r.output_limit_bytes,
        )?);
    } else {
        let name = format!("sitemap-{:04}.xml", files.len() + 1);
        files.push(write(
            owned.path(),
            &name,
            &chunk,
            &mut total,
            r.output_limit_bytes,
        )?);
        let mut index = INDEX_HEADER.to_owned();
        for file in &files {
            let name = file["path"]
                .as_str()
                .ok_or("invalid internal sitemap name")?;
            let suffix = name
                .strip_prefix("sitemap-")
                .ok_or("invalid internal sitemap prefix")?;
            index.push_str(&format!(
                "  <sitemap><loc>{}</loc></sitemap>\n",
                xml(&format!("{}{suffix}", r.part_url_prefix))
            ));
        }
        index.push_str("</sitemapindex>\n");
        if index.len() > r.max_bytes {
            return Err("Sitemap index exceeds the XML byte limit".into());
        }
        files.push(write(
            owned.path(),
            "sitemap.xml",
            &index,
            &mut total,
            r.output_limit_bytes,
        )?);
    }
    let robots = format!(
        "User-agent: *\nAllow: /\nSitemap: {}\n\nUser-Agent: __usage_ai-training\nDisallow: /\n\nUser-Agent: GPTBot\nUser-Agent: ClaudeBot\nDisallow: /\n",
        r.sitemap_url
    );
    files.push(write(
        owned.path(),
        "robots.txt",
        &robots,
        &mut total,
        r.output_limit_bytes,
    )?);
    std::fs::rename(owned.path(), stage.join("result")).map_err(|e| e.to_string())?;
    Ok(json!({"schema_version":115,"files":files,"urls":r.urls.len()}))
}
pub(crate) fn publish(request: Value) -> Result<Value, String> {
    build(serde_json::from_value(request).map_err(|e| e.to_string())?)
}
pub fn run() -> Result<Value, String> {
    let request: Request = crate::worker_protocol::read_request().map_err(|e| e.to_string())?;
    build(request)
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn xml_keeps_quotes_and_escapes_ampersands_first() {
        assert_eq!(xml("ä🦖'\"<&gt;>"), "ä🦖'\"&lt;&amp;gt;&gt;");
    }
    #[test]
    fn output_quota_is_aggregate() {
        let d = tempfile::tempdir().unwrap();
        let mut total = 0;
        write(d.path(), "first", "abc", &mut total, 5).unwrap();
        assert!(write(d.path(), "second", "abc", &mut total, 5).is_err());
        assert!(!d.path().join("second").exists());
    }
}
