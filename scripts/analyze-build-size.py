#!/usr/bin/env python3
"""Measure on-disk output by artefact type without parsing large JSON files."""

import argparse
from collections import defaultdict
import gzip
import json
from pathlib import Path


FULL_INDEX_FILES = ("manifest.json", "catalogue.geojson")


def category(relative):
    if len(relative.parts) >= 3 and relative.parts[0] == "rivers":
        name = relative.name
        if name.endswith("-standalone.svg"):
            return "river export SVG"
        if name.endswith("-embedded.svg"):
            return "legacy embedded SVG"
        if name.endswith(".svg"):
            return "river web SVG"
        if name.endswith(".geojson"):
            return "river GeoJSON"
        if name == "river.json":
            return "river JSON"
        return "river other"
    if relative.as_posix() == "web-index.json":
        return "startup data"
    if relative.as_posix() in FULL_INDEX_FILES:
        return "full build indexes"
    if relative.parts[0] == "catalogue-tiles":
        return "catalogue tiles"
    return "site and other"


def inventory(root):
    groups = defaultdict(lambda: {"files": 0, "bytes": 0})
    files = []
    for path in root.rglob("*"):
        if not path.is_file() or path.is_symlink():
            continue
        relative = path.relative_to(root)
        size = path.stat().st_size
        group = groups[category(relative)]
        group["files"] += 1
        group["bytes"] += size
        files.append((relative.as_posix(), size))
    return dict(groups), files


def gzip_size(path):
    """Count gzip bytes without retaining the compressed content in memory."""
    class Counter:
        count = 0

        def write(self, data):
            self.count += len(data)
            return len(data)

        def flush(self):
            pass

    output = Counter()
    with path.open("rb") as source, gzip.GzipFile(fileobj=output, mode="wb", mtime=0) as target:
        while chunk := source.read(1024 * 1024):
            target.write(chunk)
    return output.count


def analyse(root, top=10, measure_gzip=False):
    root = Path(root)
    # Measure public artifacts once, excluding native checkpoints and work data.
    if (root / "site").is_dir() or (root / ".native-build.json").is_file():
        root = root / "site"
    if not root.is_dir():
        raise ValueError(f"Build-Verzeichnis fehlt: {root}")
    groups, files = inventory(root)
    by_name = dict(files)
    startup = {}
    startup_names = ("web-index.json",) if "web-index.json" in by_name else FULL_INDEX_FILES
    for name in startup_names:
        if name in by_name:
            startup[name] = {"bytes": by_name[name]}
            if measure_gzip:
                startup[name]["gzip_bytes"] = gzip_size(root / name)
    river_geojson = sorted(
        ((name, size) for name, size in files if category(Path(name)) == "river GeoJSON"),
        key=lambda item: (-item[1], item[0]),
    )
    return {
        "root": str(root.resolve()),
        "total_bytes": sum(size for _, size in files),
        "file_count": len(files),
        "categories": dict(sorted(groups.items())),
        "startup_files": startup,
        "full_index_files": {name: by_name[name] for name in FULL_INDEX_FILES if name in by_name},
        "largest_catalogue_tiles": [
            {"path": name, "bytes": size}
            for name, size in sorted(
                ((name, size) for name, size in files if name.startswith("catalogue-tiles/")),
                key=lambda item: (-item[1], item[0]),
            )[:top]
        ],
        "largest_river_geojson": [
            {"path": name, "bytes": size} for name, size in river_geojson[:top]
        ],
    }


def human(size):
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if size < 1024 or unit == "TiB":
            return f"{size:.1f} {unit}"
        size /= 1024


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build_dir", type=Path, help="Buildordner oder öffentlicher Webordner (Rust: OUTPUT/site)")
    parser.add_argument("--top", type=int, default=10, help="Anzahl größter GeoJSON-Dateien")
    parser.add_argument("--gzip-startup", action="store_true",
                        help="Startdateien testweise mit gzip komprimieren (zusätzliche Lesezeit)")
    parser.add_argument("--json", action="store_true", help="Maschinenlesbare Ausgabe")
    args = parser.parse_args(argv)
    if args.top < 0:
        parser.error("--top muss nichtnegativ sein")
    try:
        result = analyse(args.build_dir, args.top, args.gzip_startup)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    print(f"{result['root']}: {human(result['total_bytes'])} in {result['file_count']} Dateien")
    for name, group in sorted(result["categories"].items(), key=lambda item: -item[1]["bytes"]):
        percent = 100 * group["bytes"] / result["total_bytes"] if result["total_bytes"] else 0
        print(f"  {name:20} {human(group['bytes']):>12}  {percent:5.1f}%  {group['files']} Dateien")
    print("Startdateien (werden beim Öffnen der Website geladen):")
    for name, sizes in result["startup_files"].items():
        gzip_note = f", gzip {human(sizes['gzip_bytes'])}" if "gzip_bytes" in sizes else ""
        print(f"  {name}: {human(sizes['bytes'])}{gzip_note}")
    if "web-index.json" in result["startup_files"]:
        print("Vollständige Build-Indizes (nicht beim Seitenstart geladen):")
        for name, size in result["full_index_files"].items():
            print(f"  {name}: {human(size)}")
        print("Größte Katalogkacheln:")
        for item in result["largest_catalogue_tiles"]:
            print(f"  {human(item['bytes']):>12}  {item['path']}")
    print("Größte Gewässer-GeoJSON-Dateien:")
    for item in result["largest_river_geojson"]:
        print(f"  {human(item['bytes']):>12}  {item['path']}")


if __name__ == "__main__":
    main()
