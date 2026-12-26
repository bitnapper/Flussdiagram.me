#!/usr/bin/env python3
"""Export a public-only copy of a completed native site, one file at a time."""
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile

PRIVATE = {"manifest.json", "catalogue.geojson", ".native-publication-state.json"}
COMPRESS = {"rivers", "waterbodies", "catalogue-tiles", "object-index"}


def compact_svg(data, output):
    header, _, body = data.partition(b"\n")
    if not header.startswith(b"<?xml ") or body.count(b"<style>") != 1:
        return data
    prefix, _, rest = body.partition(b"<style>")
    css, end, suffix = rest.partition(b"</style>")
    if not end or b"<" in css or b"&" in css:
        return data
    name = "diagram-" + hashlib.sha256(css).hexdigest()[:16] + ".css"
    path = output / name
    if not path.exists():
        path.write_bytes(css)
    instruction = f'<?xml-stylesheet type="text/css" href="../../{name}"?>'
    return header + b"\n" + instruction.encode() + b"\n" + prefix + b"<!--diagram-style-->" + suffix


def export(source, destination, compressed=False):
    source, destination = source.resolve(), destination.resolve()
    if destination.exists() or source in destination.parents:
        raise ValueError("Choose a new directory outside the source site")
    if not all((source / name).is_file() for name in ("web-index.json", "manifest.json", "index.html")):
        raise ValueError("Expected a complete native site directory")
    if b"<!--diagram-style-->" not in (source / "app.js").read_bytes():
        raise ValueError("Refresh the web client before exporting compact diagrams")
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
        output = Path(temp) / "site"
        output.mkdir()
        for root, dirs, names in os.walk(source, onerror=raise_error):
            directory = Path(root)
            if any((directory / name).is_symlink() for name in dirs + names):
                raise ValueError(f"Unexpected symlink in {directory}")
            for name in names:
                path = directory / name
                rel = path.relative_to(source)
                if str(rel) in PRIVATE:
                    continue
                target = output / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                entity = len(rel.parts) == 3 and rel.parts[0] == "rivers"
                zip_file = compressed and rel.parts[0] in COMPRESS and path.suffix in {
                    ".svg", ".geojson", ".json", ".html"
                }
                if entity and name == "river.json":
                    model = json.loads(path.read_bytes())
                    model.pop("main_path", None)
                    data = json.dumps(model, ensure_ascii=False, separators=(",", ":")).encode()
                elif entity and name == path.parent.name + ".svg":
                    data = compact_svg(path.read_bytes(), output)
                elif zip_file:
                    data = path.read_bytes()
                else:
                    shutil.copy2(path, target)
                    continue
                if zip_file:
                    target = target.with_name(name + ".gz")
                    data = gzip.compress(data, compresslevel=6, mtime=0)
                with target.open("xb") as stream:
                    stream.write(data)
        output.rename(destination)


def raise_error(error):
    raise error


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("site", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--gzip", action="store_true", help="Requires gzip_static always and gunzip on")
    args = parser.parse_args()
    try:
        export(args.site, args.destination, args.gzip)
    except (OSError, ValueError) as error:
        parser.error(str(error))
