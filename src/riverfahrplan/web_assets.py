"""Prepare the static web client with content-derived asset versions."""

import argparse
from hashlib import sha256
from pathlib import Path
import re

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
    "app.js",
)
FONT_ASSETS = (
    "fonts/B612-Regular.ttf",
    "fonts/B612-Bold.ttf",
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


def copy_web_assets(source, destination):
    """Copy the web client and add SHA-256 versions to local asset URLs.

    Filenames remain stable so existing deployment scripts and server rules keep
    working. The query value changes automatically whenever the served bytes do.
    Deployment-specific ``config.js`` and generated river artefacts deliberately
    retain stable URLs and must be revalidated by the web server.
    """
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)

    files = _read_tree(source)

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


def make_parser():
    parser = argparse.ArgumentParser(
        description="Copy and content-version the static riverfahrplan web client"
    )
    parser.add_argument("output", type=Path, help="deployable output directory")
    return parser


def main(argv=None):
    args = make_parser().parse_args(argv)
    copy_web_assets(default_web_dir(), args.output)
    print(f"Weboberfläche vorbereitet: {args.output / 'index.html'}")


if __name__ == "__main__":
    main()
