"""Prepare the static web client with content-derived asset versions."""

import argparse
from hashlib import sha256
from html import escape
import json
import os
from pathlib import Path
import re
from urllib.parse import quote, urljoin, urlsplit, urlunsplit
from xml.sax.saxutils import escape as xml_escape

from .build_options import DEFAULT_RUST_COMMAND, DEFAULT_SITE_URL
from .resources import default_web_dir


VERSIONED_ASSETS = (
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
)
SITEMAP_INDEX_MAX_ENTRIES = 50_000
SITEMAP_MAX_URLS = 50_000
SITEMAP_MAX_BYTES = 52_428_800

FONT_ASSETS = (
    "fonts/B612-Regular.ttf",
    "fonts/B612-Bold.ttf",
    "fonts/LibertinusSerif-Regular.otf",
    "fonts/LibertinusSerif-Semibold.otf",
    "fonts/LibertinusSerif-Bold.otf",
)


def content_version(content):
    """Return a compact deterministic version for an asset's exact bytes."""
    return sha256(content).hexdigest()[:12]


def _replace_css_url(css, asset, version):
    pattern = re.compile(
        rf"url\((?P<quote>['\"]?){re.escape(asset)}"
        rf"(?:\?v=[^)'\"]+)?(?P=quote)\)"
    )
    replacement = rf"url(\g<quote>{asset}?v={version}\g<quote>)"
    updated, count = pattern.subn(replacement, css)
    if count != 1:
        raise ValueError(f"Expected one CSS reference to {asset}, found {count}")
    return updated


def _replace_html_asset(html, asset, version, required=False):
    pattern = re.compile(
        rf'(?P<prefix>(?:href|src)=")({re.escape(asset)})'
        rf'(?:\?v=[^"]+)?(?P<suffix>")'
    )
    replacement = rf"\g<prefix>{asset}?v={version}\g<suffix>"
    updated, count = pattern.subn(replacement, html)
    if required and count != 1:
        raise ValueError(f"Expected one HTML reference to {asset}, found {count}")
    return updated


def _read_tree(source, prefix=""):
    files = {}
    for item in source.iterdir():
        relative_path = f"{prefix}/{item.name}" if prefix else item.name
        if item.is_dir():
            files.update(_read_tree(item, relative_path))
        else:
            files[relative_path] = item.read_bytes()
    return files


OSM_DATA_MARKERS = ("<!-- OSM_DATA_START -->", "<!-- OSM_DATA_END -->")
BUILD_TIME_MARKERS = ("<!-- BUILD_TIME_START -->", "<!-- BUILD_TIME_END -->")


def _legal_section(html, markers):
    before, start, remaining = html.partition(markers[0])
    content, end, after = remaining.partition(markers[1])
    return (before, content.strip(), after) if start and end else None


def read_legal_metadata(path):
    if not path.is_file():
        return {}
    html = path.read_text(encoding="utf-8")
    return {markers: section[1] for markers in (OSM_DATA_MARKERS, BUILD_TIME_MARKERS)
            if (section := _legal_section(html, markers)) is not None}


def copy_web_assets(source, destination, *, legal_metadata=None):
    """Copy the web client and add SHA-256 versions to local asset URLs.

    Filenames remain stable so existing deployment scripts and server rules keep
    working. The query value changes automatically whenever the served bytes do.
    Deployment-specific ``config.js`` and generated river artefacts deliberately
    retain stable URLs and must be revalidated by the web server.
    Callers refreshing an existing site can supply its published legal metadata.
    """
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)

    files = _read_tree(source)
    if "impressum.html" in files:
        html = files["impressum.html"].decode("utf-8")
        for markers, content in (legal_metadata or {}).items():
            section = _legal_section(html, markers)
            if section is not None:
                before, _, after = section
                start, end = markers
                html = f"{before}{start}\n{content}\n{end}{after}"
        files["impressum.html"] = html.encode("utf-8")

    versions = {
        asset: content_version(files[asset])
        for asset in FONT_ASSETS
    }

    css = files["app.css"].decode("utf-8")
    for asset in FONT_ASSETS:
        css = _replace_css_url(css, asset, versions[asset])
    files["app.css"] = css.encode("utf-8")

    versions.update(
        {asset: content_version(files[asset]) for asset in VERSIONED_ASSETS}
    )
    for relative_path in sorted(files):
        if not relative_path.endswith(".html"):
            continue
        html = files[relative_path].decode("utf-8")
        for asset in VERSIONED_ASSETS:
            html = _replace_html_asset(
                html,
                asset,
                versions[asset],
                required=relative_path == "index.html",
            )
        files[relative_path] = html.encode("utf-8")

    for relative_path, content in files.items():
        target = destination / relative_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    return versions


def _site_url(value):
    """Validate and normalise the public root URL used in canonical metadata."""
    parts = urlsplit(value)
    if parts.scheme not in {"http", "https"} or not parts.netloc:
        raise ValueError("Site URL must be an absolute HTTP(S) URL")
    if parts.query or parts.fragment:
        raise ValueError("Site URL must not contain a query or fragment")
    path = parts.path.rstrip("/") + "/"
    return urlunsplit((parts.scheme, parts.netloc, path, "", ""))


def _river_page_path(entry, destination):
    river_id = entry.get("river_id") or entry.get("wikidata_id")
    if not isinstance(river_id, str) or not re.fullmatch(r"(?:Q[0-9A-Za-z_-]+|[RW][1-9][0-9]*)", river_id):
        raise ValueError(f"Invalid river ID in manifest: {river_id!r}")
    return Path(destination) / "rivers" / f"{river_id}.html"


def _description(entry):
    name = str(entry["name"])
    if entry.get("entity_kind") == "waterbody":
        return f"Karte und verfügbare Gewässerdaten zu {name}."
    length = entry.get("length_km")
    if isinstance(length, (int, float)) and not isinstance(length, bool):
        return f"Flussdiagramm und verfügbare Gewässerdaten zu {name} ({length:.2f} km)."
    return f"Flussdiagramm und verfügbare Gewässerdaten zu {name}."


def _json_ld(data):
    return json.dumps(data, ensure_ascii=False).replace("</", "<\\/")


def _river_page(entry, *, site_url, stylesheet, favicon):
    qid = entry.get("river_id") or entry["wikidata_id"]
    name = str(entry["name"])
    description = _description(entry)
    view_kind = "Gewässerdaten" if entry.get("entity_kind") == "waterbody" else "Flussdiagramm"
    canonical = urljoin(site_url, f"rivers/{quote(qid)}.html")
    osm_type = "relation" if qid.startswith("R") else "way"
    app_url = urljoin(site_url, f"#wikidata={quote(qid)}" if entry.get("wikidata_id") else f"#osm={osm_type}/{qid[1:]}")
    wikidata_url = f"https://www.wikidata.org/wiki/{quote(qid)}" if entry.get("wikidata_id") else None
    structured = {
        "@context": "https://schema.org",
        "@type": "WebPage",
        "url": canonical,
        "name": f"{name} – {view_kind}",
        "description": description,
        "inLanguage": "de",
        "isPartOf": {
            "@type": "WebSite",
            "url": site_url,
            "name": "Flussdiagram.me – World Wide Waterways",
        },
        "mainEntity": {
            "@type": "Place",
            "name": name,
            "identifier": qid,
            "sameAs": wikidata_url,
        },
    }
    length = entry.get("length_km")
    length_html = ""
    if isinstance(length, (int, float)) and not isinstance(length, bool):
        length_html = f"\n      <dt>Länge des Hauptlaufs</dt><dd>{length:.2f} km</dd>"
    return f"""<!doctype html>
<html lang="de">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="description" content="{escape(description, quote=True)}">
  <meta name="robots" content="index,follow,max-image-preview:large">
  <link rel="canonical" href="{escape(canonical, quote=True)}">
  <title>{escape(name)} – Flussdiagram.me</title>
  <meta property="og:type" content="article">
  <meta property="og:site_name" content="Flussdiagram.me – World Wide Waterways">
  <meta property="og:title" content="{escape(name, quote=True)} – {view_kind}">
  <meta property="og:description" content="{escape(description, quote=True)}">
  <meta property="og:url" content="{escape(canonical, quote=True)}">
  <meta property="og:locale" content="de_DE">
  <link rel="icon" type="image/svg+xml" sizes="any" href="{escape(favicon, quote=True)}">
  <link rel="stylesheet" href="{escape(stylesheet, quote=True)}">
  <script type="application/ld+json">{_json_ld(structured)}</script>
</head>
<body class="legal-page">
  <main class="legal-content">
    <p class="eyebrow"><a href="{escape(site_url, quote=True)}">Flussdiagram.me</a></p>
    <h1>{escape(name)}</h1>
    <p>{escape(description)}</p>
    <dl class="metadata-list">
      {f'<dt>Wikidata</dt><dd><a href="{wikidata_url}">{escape(qid)}</a></dd>' if wikidata_url else f'<dt>OSM-{"Relation" if qid.startswith("R") else "Way"}</dt><dd><a href="https://www.openstreetmap.org/{osm_type}/{qid[1:]}">{escape(qid[1:])}</a></dd>'}{length_html}
    </dl>
    <p><a href="{escape(app_url, quote=True)}">{escape(name)} in der interaktiven Karte öffnen</a></p>
    <p><a href="../rivers.html">Alle Gewässer</a></p>
  </main>
</body>
</html>
"""


def _write_sitemaps(destination, urls, site_url, *, backend="python", rust_command=None):
    if backend not in {"python", "rust", "compare"}:
        raise ValueError(f"Unknown sitemap backend: {backend}")
    if backend != "python":
        from .sitemap_rust import publish
        return publish(destination, urls, site_url, backend=backend, rust_command=rust_command,
                       max_urls=SITEMAP_MAX_URLS, max_bytes=SITEMAP_MAX_BYTES,
                       max_parts=SITEMAP_INDEX_MAX_ENTRIES, reference=_write_sitemaps)
    return _write_sitemaps_python(destination, urls, site_url)


def _write_sitemaps_python(destination, urls, site_url):
    """Keep XML within the Sitemap protocol's URL-count and byte limits."""
    header = '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
    footer = '</urlset>\n'
    base_size = len((header + footer).encode("utf-8"))
    chunks, entries, size = [], [], base_size
    for url in urls:
        if len(url) >= 2048:
            raise ValueError(f"Sitemap URL is too long: {url[:100]}")
        entry = f"  <url><loc>{xml_escape(url)}</loc></url>\n"
        entry_size = len(entry.encode("utf-8"))
        if base_size + entry_size > SITEMAP_MAX_BYTES:
            raise ValueError("Sitemap URL exceeds the XML byte limit")
        if entries and (len(entries) >= SITEMAP_MAX_URLS or size + entry_size > SITEMAP_MAX_BYTES):
            chunks.append(header + "".join(entries) + footer)
            entries, size = [], base_size
        entries.append(entry)
        size += entry_size
    chunks.append(header + "".join(entries) + footer)
    generated = set()
    if len(chunks) == 1:
        sitemap = chunks[0]
    else:
        if len(chunks) > SITEMAP_INDEX_MAX_ENTRIES:
            raise ValueError("Too many Sitemap files for one index")
        locations = []
        for index, content in enumerate(chunks, 1):
            name = f"sitemap-{index:04d}.xml"
            generated.add(name)
            (destination / name).write_text(content, encoding="utf-8")
            locations.append(f"  <sitemap><loc>{xml_escape(urljoin(site_url, name))}</loc></sitemap>\n")
        sitemap = ('<?xml version="1.0" encoding="UTF-8"?>\n'
                   '<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
                   + "".join(locations) + '</sitemapindex>\n')
        if len(sitemap.encode("utf-8")) > SITEMAP_MAX_BYTES:
            raise ValueError("Sitemap index exceeds the XML byte limit")
    (destination / "sitemap.xml").write_text(sitemap, encoding="utf-8")
    for old in destination.glob("sitemap-*.xml"):
        if re.fullmatch(r"sitemap-[0-9]{4,}\.xml", old.name) and old.name not in generated:
            old.unlink()


def build_seo_files(destination, versions, site_url=DEFAULT_SITE_URL, *, sitemap_backend="python", html_backend="python", rust_command=None):
    """Create crawlable pages and discovery files from an existing manifest."""
    destination = Path(destination)
    manifest_path = destination / "manifest.json"
    if not manifest_path.is_file():
        raise ValueError(f"Manifest not found: {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    rivers = manifest.get("rivers")
    if not isinstance(rivers, list):
        raise ValueError(f"Manifest has no river list: {manifest_path}")
    site_url = _site_url(site_url)
    entries = _seo_entries(rivers)
    sitemap_urls = _write_seo_html(destination, entries, versions, site_url,
        **({} if html_backend == "python" else {"backend": html_backend, "rust_command": rust_command}))

    _write_sitemaps(destination, sitemap_urls, site_url,
                    **({} if sitemap_backend == "python" else {"backend": sitemap_backend, "rust_command": rust_command}))
    if sitemap_backend == "python":
        _write_robots(destination, site_url)
    return len(entries)


def _seo_entries(rivers):
    return sorted(
        rivers,
        key=lambda item: (
            str(item.get("name", "")).casefold(),
            item.get("river_id") or item.get("wikidata_id") or "",
        ),
    )


def _write_seo_html(destination, entries, versions, site_url, *, backend="python", rust_command=None):
    if backend not in {"python", "rust", "compare"}:
        raise ValueError(f"Unknown SEO HTML backend: {backend}")
    if backend != "python":
        from .seo_html_rust import publish
        return publish(destination, entries, versions, site_url, backend=backend,
                       rust_command=rust_command, reference=_write_seo_html_python)
    return _write_seo_html_python(destination, entries, versions, site_url)


def _write_seo_html_python(destination, entries, versions, site_url):
    stylesheet = f"../app.css?v={versions['app.css']}"
    favicon = f"../favicon.svg?v={versions['favicon.svg']}"
    # The source templates name the documented production origin. An explicit
    # --site-url must consistently replace it in copied canonical, Open Graph,
    # navigation and JSON-LD URLs as well as in generated pages.
    for page_name in ("index.html", "impressum.html", "datenschutz.html"):
        page_path = destination / page_name
        html = page_path.read_text(encoding="utf-8")
        page_path.write_text(
            html.replace(DEFAULT_SITE_URL, site_url), encoding="utf-8"
        )

    river_dir = destination / "rivers"
    river_dir.mkdir(parents=True, exist_ok=True)
    generated_names = set()
    links = []
    sitemap_urls = [
        site_url,
        urljoin(site_url, "rivers.html"),
        urljoin(site_url, "impressum.html"),
        urljoin(site_url, "datenschutz.html"),
    ]
    for entry in entries:
        page_path = _river_page_path(entry, destination)
        generated_names.add(page_path.name)
        page_path.write_text(
            _river_page(
                entry,
                site_url=site_url,
                stylesheet=stylesheet,
                favicon=favicon,
            ),
            encoding="utf-8",
        )
        qid = entry.get("river_id") or entry["wikidata_id"]
        display_id = qid if entry.get("wikidata_id") else f"OSM {qid[0].lower()}/{qid[1:]}"
        links.append(
            f'      <li><a href="rivers/{quote(qid)}.html">'
            f'{escape(str(entry["name"]))}</a> <small>({escape(display_id)})</small></li>'
        )
        sitemap_urls.append(urljoin(site_url, f"rivers/{quote(qid)}.html"))

    for old_page in river_dir.glob("*.html"):
        if (re.fullmatch(r"(?:Q[0-9A-Za-z_-]+|[RW][1-9][0-9]*)\.html", old_page.name)
                and old_page.name not in generated_names and old_page.is_file()):
            old_page.unlink()

    index_url = urljoin(site_url, "rivers.html")
    river_index = f"""<!doctype html>
<html lang="de">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="description" content="Verzeichnis der verfügbaren Flussdiagramme und Gewässerdaten">
  <meta name="robots" content="index,follow">
  <link rel="canonical" href="{escape(index_url, quote=True)}">
  <title>Gewässerverzeichnis – Flussdiagram.me</title>
  <link rel="icon" type="image/svg+xml" sizes="any" href="favicon.svg?v={versions['favicon.svg']}">
  <link rel="stylesheet" href="app.css?v={versions['app.css']}">
</head>
<body class="legal-page">
  <main class="legal-content">
    <p class="eyebrow"><a href="{escape(site_url, quote=True)}">Flussdiagram.me</a></p>
    <h1>Gewässerverzeichnis</h1>
    <p>Verfügbare schematische Flussdiagramme und Gewässerdaten.</p>
    <ul>
{chr(10).join(links)}
    </ul>
  </main>
</body>
</html>
"""
    (destination / "rivers.html").write_text(river_index, encoding="utf-8")

    return sitemap_urls


def _robots_text(site_url):
    return (
        f"User-agent: *\nAllow: /\nSitemap: {urljoin(site_url, 'sitemap.xml')}\n"
        "\nUser-Agent: __usage_ai-training\nDisallow: /\n\nUser-Agent: GPTBot\nUser-Agent: ClaudeBot\nDisallow: /\n"
    )


def _write_robots(destination, site_url):
    (destination / "robots.txt").write_text(_robots_text(site_url), encoding="utf-8")


def _object_identities(value):
    if isinstance(value, list):
        for item in value:
            yield from _object_identities(item)
    elif isinstance(value, dict):
        pairs = [(value.get("object_type"), value.get("osm_id"))]
        pairs.extend((kind, value.get(kind + "_id"))
                     for kind in ("node", "way", "relation"))
        for kind, number in pairs:
            if kind in ("node", "way", "relation") and isinstance(number, int) and not isinstance(number, bool) and 0 < number <= 9007199254740991:
                yield f"{kind}/{number}"
        for kind in ("node", "way", "relation"):
            for number in value.get(kind + "_ids", []) or []:
                if isinstance(number, int) and not isinstance(number, bool) and 0 < number <= 9007199254740991:
                    yield f"{kind}/{number}"
        for child in value.values():
            yield from _object_identities(child)


def build_object_index(destination, entries, *, backend="python", rust_command=None, _native_publication=True):
    """Shard object-to-diagram links; reuse unchanged per-river identity lists."""
    from .backend_selection import validate_backend
    validate_backend(backend, rust_command)
    destination = Path(destination)
    directory = destination / "object-index"
    directory.mkdir(exist_ok=True)
    cache_path = destination.parent / f".{destination.name}-object-index-cache.json"
    try:
        previous = json.loads(cache_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        previous = {}
    records = []
    pending = []
    for entry in entries:
        river_id = entry.get("river_id") or entry.get("wikidata_id")
        relative = entry.get("artifacts", {}).get("river_json")
        if not river_id or not relative:
            continue
        path = (destination / relative).resolve()
        if not path.is_relative_to(destination.resolve()):
            raise ValueError(f"River artifact outside output: {relative}")
        if not path.is_file():
            continue
        stat = path.stat()
        stamp = [relative, stat.st_mtime_ns, stat.st_size]
        old = previous.get(river_id, {})
        keys = old.get("keys") if old.get("stamp") == stamp and backend != "compare" else None
        record = {"river_id": river_id, "stamp": stamp, "path": path, "keys": keys}
        if keys is None:
            if backend == "python":
                record["keys"] = sorted(set(_object_identities(json.loads(path.read_text(encoding="utf-8")))))
            else:
                pending.append(record)
        records.append(record)
    if backend != "python" and _native_publication:
        from .object_publication_rust import publish
        return publish(destination, records, backend=backend, rust_command=rust_command,
                       reference=lambda target: _write_object_reference(target, records))
    if pending:
        from .object_index_rust import read_keys
        values = read_keys(destination, pending, backend=backend, rust_command=rust_command,
                           reference=_object_identities)
        for record, keys in zip(pending, values):
            record["keys"] = keys
    return _write_object_records(destination, records)


def _write_object_reference(destination, records):
    values = [{**record, "keys": (record["keys"] if record["keys"] is not None else
               sorted(set(_object_identities(json.loads(record["path"].read_text(encoding="utf-8"))))))}
              for record in records]
    return _write_object_records(destination, values)


def _write_object_records(destination, records):
    directory = destination / "object-index"
    directory.mkdir(parents=True, exist_ok=True)
    cache_path = destination.parent / f".{destination.name}-object-index-cache.json"
    cache = {}
    shards = [{} for _ in range(256)]
    for record in records:
        river_id, stamp, keys = record["river_id"], record["stamp"], record["keys"]
        cache[river_id] = {"stamp": stamp, "keys": keys}
        for key in keys:
            bucket = shards[int(key.split("/")[1]) % 256]
            bucket.setdefault(key, []).append(river_id)

    for number, shard in enumerate(shards):
        path = directory / f"{number:03}.json"
        content = json.dumps({key: sorted(set(ids)) for key, ids in sorted(shard.items())}, separators=(",", ":")) + "\n"
        if not path.is_file() or path.read_text(encoding="utf-8") != content:
            temporary = path.with_suffix(".tmp")
            temporary.write_text(content, encoding="utf-8")
            temporary.replace(path)
    temporary = cache_path.with_suffix(".tmp")
    temporary.write_text(json.dumps(cache, separators=(",", ":")), encoding="utf-8")
    temporary.replace(cache_path)


def prepare_web_site(source, destination, site_url=DEFAULT_SITE_URL, *, object_index_backend="python",
                     sitemap_backend="python", html_backend="python", rust_command=None, legal_metadata=None):
    """Stage assets and generate every manifest-derived discovery page."""
    destination = Path(destination)
    index = destination / "web-index.json"
    catalogue = destination / "catalogue.geojson"
    manifest = destination / "manifest.json"
    if manifest.is_file():
        data = json.loads(manifest.read_text(encoding="utf-8"))
        migrated = False
        for entry in data.get("rivers", []):
            artifacts = entry.get("artifacts", {})
            old_path = artifacts.get("embedded_svg")
            if not old_path:
                continue
            legacy = destination / old_path
            web_svg = destination / artifacts["svg"]
            if legacy.is_file():
                legacy.replace(web_svg)
            elif web_svg.is_file():
                with web_svg.open("rb") as source_svg:
                    if b'data-embedded="true"' not in source_svg.read(1024 * 1024):
                        raise ValueError(f"Altes Web-SVG fehlt: {legacy}")
            else:
                raise ValueError(f"Altes Web-SVG fehlt: {legacy}")
            del artifacts["embedded_svg"]
            migrated = True
        if migrated:
            temporary = manifest.with_suffix(".json.tmp")
            temporary.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n",
                                 encoding="utf-8")
            temporary.replace(manifest)
    if catalogue.is_file() and manifest.is_file() and (
        not index.is_file() or
        index.stat().st_mtime_ns < max(catalogue.stat().st_mtime_ns, manifest.stat().st_mtime_ns)
    ):
        from .catalogue_tiles import write_web_catalogue
        write_web_catalogue(
            json.loads(catalogue.read_text(encoding="utf-8")),
            data, destination
        )
    if manifest.is_file():
        build_object_index(destination, data.get("rivers", []),
            **({} if object_index_backend == "python" else
               {"backend": object_index_backend, "rust_command": rust_command}))
    versions = copy_web_assets(source, destination, legal_metadata=legal_metadata)
    river_count = build_seo_files(destination, versions, site_url,
        **({} if sitemap_backend == html_backend == "python" else
           {"sitemap_backend": sitemap_backend, "html_backend": html_backend, "rust_command": rust_command}))
    return versions, river_count


def make_parser():
    parser = argparse.ArgumentParser(
        description="Copy and content-version the static riverfahrplan web client"
    )
    parser.add_argument("output", type=Path, help="deployable output directory")
    parser.add_argument("--site-url", default=DEFAULT_SITE_URL,
                        help="öffentliche Basis-URL für Canonicals und Sitemap")
    parser.add_argument("--waterbody-diagrams", action="store_true",
                        help="Kreisdiagramme stehender Gewässer aus vorhandenen Build-Artefakten erzeugen (ohne PBF)")
    parser.add_argument("--rust-command", default=os.environ.get("BUILD_RUST_COMMAND") or DEFAULT_RUST_COMMAND,
                        help="Rust-Worker für --waterbody-diagrams")
    return parser


def main(argv=None):
    args = make_parser().parse_args(argv)
    try:
        if args.waterbody_diagrams:
            from .connected_waterbodies import refresh_waterbody_diagrams
            from .worker_session import RustWorkerSession
            print("Gewässerdiagramme: vorhandene Build-Artefakte aufbereiten …", flush=True)
            with RustWorkerSession(args.rust_command) as worker:
                diagrams = refresh_waterbody_diagrams(args.output, backend="rust", rust_command=worker)
            print(f"Gewässerdiagramme: {diagrams} SVGs erzeugt; Webkatalog aktualisieren …", flush=True)
        legal_metadata = read_legal_metadata(args.output / "impressum.html")
        _versions, count = prepare_web_site(default_web_dir(), args.output, args.site_url,
                                            legal_metadata=legal_metadata)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"Fehler: {exc}")
        return 1
    print(f"Weboberfläche vorbereitet: {args.output / 'index.html'} ({count} Gewässerseiten)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
