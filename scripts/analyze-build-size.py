#!/usr/bin/env python3
"""Measure on-disk output by artefact type with optional per-waterway JSON analysis."""

import argparse
from collections import Counter, defaultdict
import gzip
import json
import os
import stat
import sys
import zlib
from pathlib import Path


FULL_INDEX_FILES = ("manifest.json", "catalogue.geojson")


def category(relative):
    if len(relative.parts) >= 3 and relative.parts[0] == "rivers":
        name = relative.name.removesuffix(".gz")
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


def purpose(path):
    if path.parts[0] == "site" and path.name.startswith(".native-"):
        return "Website – Zustand"
    if path.name.startswith(".native-"):
        return "Build-Zustand"
    if path.name.startswith("build-report") or path.parts[0] == "reports":
        return "Berichte"
    if path.parts[0] == "site":
        if path.name in FULL_INDEX_FILES and len(path.parts) == 2:
            return "Website – Vollindizes"
        return "Website"
    if path.parts[0] in {"rivers", "waterbodies", "cache"}:
        return "Arbeitsdaten"
    return "Sonstiges"


# Only published detail documents are decoded. Keep the much larger aggregate
# indexes, reports, tile files and working copies out of the analysis.
DETAIL_FIELDS = {
    "main_path": "Hauptlauf",
    "events": "Ereignisse",
    "branches": "Nebenläufe",
    "passages": "Passagen",
    "connections": "Anschlüsse",
    "diagram": "Diagrammdaten",
    "osm_objects": "OSM-Objekte ohne Tags",
    "tags": "OSM-Tags",
    "qa_findings": "QA-Meldungen",
    "metadata": "Übrige Metadaten",
    "coordinates": "Koordinaten",
    "geojson": "Übriges GeoJSON",
    "other": "Übrige Modelldaten",
}


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()


def measure_document(raw, separate_geometry):
    """Partition compact UTF-8 bytes by removing nested fields before their parents."""
    model = json.loads(raw)
    if not isinstance(model, dict):
        raise ValueError("JSON-Objekt erwartet")
    sizes = Counter()
    repeats = Counter()
    seen = {"tags": set(), "coordinates": set()}

    def charge(parent, key):
        if not isinstance(parent, dict) or key not in parent:
            return
        value = parent.pop(key)
        encoded = compact(value)
        # All selected keys are plain ASCII. Removing one member also removes
        # exactly one comma unless the object is now empty.
        sizes[key] += len(key) + 3 + len(encoded) + bool(parent)
        if key in seen and value:
            if encoded in seen[key]:
                repeats[key] += len(encoded)
            else:
                seen[key].add(encoded)

    def geometry(obj):
        if isinstance(obj, dict):
            charge(obj, "coordinates")
            for child in obj.get("geometries") or ():
                geometry(child)

    geo = model if separate_geometry else model.get("geojson")
    if isinstance(geo, dict):
        for feature in geo.get("features") or ():
            if isinstance(feature, dict):
                geometry(feature.get("geometry"))
    if separate_geometry:
        sizes["geojson"] += len(compact(model))
    else:
        charge(model, "geojson")
        metadata = model.get("metadata")
        if isinstance(metadata, dict):
            for record in metadata.get("osm_objects") or ():
                charge(record, "tags")
            charge(metadata, "osm_objects")
            charge(metadata, "qa_findings")
        for field in ("metadata", "main_path", "events", "branches", "passages", "connections", "diagram"):
            charge(model, field)
        sizes["other"] += len(compact(model))
    return sizes, repeats


class DetailAnalysis:
    def __init__(self):
        self.parts = Counter()
        self.repeated = Counter(tags=0, coordinates=0)
        self.files = Counter()
        self.raw = self.compressed = self.stored = self.compressed_files = 0

    def visit(self, path, relative):
        if len(relative.parts) != 4 or relative.parts[0] != "site":
            return
        _, folder, ident, name = relative.parts
        compressed = name.endswith(".gz")
        name = name.removesuffix(".gz")
        expected = {"rivers": "river.json", "waterbodies": "waterbody.json"}.get(folder)
        if not expected or name not in (expected, f"{ident}.geojson"):
            return
        stored = Path(path).read_bytes()
        separate = name != expected
        try:
            raw = gzip.decompress(stored) if compressed else stored
            sizes, repeats = measure_document(raw, separate)
        except (ValueError, TypeError, RecursionError, gzip.BadGzipFile, EOFError, zlib.error) as error:
            raise ValueError(f"{path}: {error}") from error
        self.files["geojson" if separate else folder] += 1
        self.parts.update(sizes)
        self.repeated.update(repeats)
        self.raw += len(raw)
        self.compressed_files += compressed
        self.stored += len(stored)
        self.compressed += len(stored) if compressed else len(gzip.compress(raw, compresslevel=6, mtime=0))
        count = sum(self.files.values())
        if count % 10000 == 0 and sys.stderr.isatty():
            print(f"Detailanalyse · {count} Dateien gelesen", file=sys.stderr)

    def report(self):
        return dict(files=dict(self.files), raw_bytes=self.raw, compact_bytes=sum(self.parts.values()),
                    parts_bytes=dict(self.parts), repeated_value_bytes=dict(self.repeated),
                    gzip_bytes=self.compressed, compressed_files=self.compressed_files, stored_bytes=self.stored)


def print_details(details):
    counts = details["files"]
    print("\nGewässerdetails")
    print(f"Flüsse: {counts.get('rivers', 0)} · Stehende Gewässer: {counts.get('waterbodies', 0)} · "
          f"Separate GeoJSON-Dateien: {counts.get('geojson', 0)}")
    if not counts:
        print("Keine Gewässerdateien in der Website gefunden.")
        return
    total = details["compact_bytes"]
    print(f"{'Inhalt (kompaktes JSON)':<28} {'Größe':>12} {'Anteil':>9}")
    for key, size in sorted(details["parts_bytes"].items(), key=lambda item: (-item[1], item[0])):
        print(f"{DETAIL_FIELDS[key]:<28} {human(size):>12} {size / total:>9.1%}")
    print(f"{'Gesamt':<28} {human(total):>12} {'100 %':>9}")
    print("\nWiederholte Werte innerhalb einzelner Dateien (bereits oben enthalten):")
    for key, size in details["repeated_value_bytes"].items():
        print(f"  {DETAIL_FIELDS[key]:<26} {human(size):>12}")
    print("Obergrenze ohne Referenzkosten. Nur identische, nicht leere Tag-Objekte und Koordinatenlisten.")
    raw, compressed = details["raw_bytes"], details["gzip_bytes"]
    if details["compressed_files"]:
        stored = details["stored_bytes"]
        print(f"Gewässerdetails · {details['compressed_files']} gzip-Dateien · entpackt {human(raw)} · "
              f"gespeichert {human(stored)} ({(stored - raw) / raw:+.1%}).")
        if details["compressed_files"] == sum(counts.values()):
            return
    print(f"Transfervergleich je Datei mit gzip (Stufe 6), summiert: {human(raw)} → {human(compressed)} "
          f"({(compressed - raw) / raw:+.1%}).")
    print("Unkomprimierte Dateien wurden nur zum Vergleich komprimiert.")


UPLOAD_LABELS = {
    "details": "Gewässerdetails",
    "html": "HTML-Seiten",
    "tiles": "Katalogkacheln",
    "other": "Sonstige Webressourcen",
}


def upload_rules():
    paths, names = set(), set()
    for rule in Path(__file__).with_name("upload-excludes.txt").read_text().splitlines():
        if not rule:
            continue
        if any(c in rule for c in "*?[") or ("/" in rule and not rule.startswith("/")):
            raise ValueError(f"Unbekannte Upload-Ausschlussregel: {rule}")
        if rule.startswith("/"):
            paths.add(("site", *rule[1:].split("/")))
        else:
            names.add(rule)
    if not paths and not names:
        raise ValueError("Upload-Ausschlussliste ist leer")
    return paths, names


def upload_category(path):
    if path.parts[1] == "catalogue-tiles":
        return "tiles"
    if path.suffix.lower() == ".html":
        return "html"
    if (path.parts[1] in ("rivers", "waterbodies") and len(path.parts) >= 4
            and path.name.removesuffix(".gz").endswith((".json", ".geojson", ".svg"))):
        return "details"
    return "other"


def disk_usage(root, *, details=False):
    """Count directory entries and unique regular files and optionally inspect published details."""
    root = Path(root).resolve()
    if not root.is_dir():
        raise ValueError(f"Build-Verzeichnis fehlt: {root}")
    standalone = ((root / "web-index.json").is_file() and not (root / "site").is_dir()
                  and not (root / ".native-build.json").is_file())
    analysis = DetailAnalysis() if details else None
    seen = defaultdict(set)
    skipped = 0

    def counters():
        return dict(paths=0, files=0, logical_bytes=0, unique_bytes=0, allocated_bytes=0)

    total = counters()
    purposes = defaultdict(counters)
    types = defaultdict(counters)

    excluded_paths, excluded_names = upload_rules()
    upload = {key: dict(files=0, bytes=0) for key in (*UPLOAD_LABELS, "total", "excluded")}

    def visit(directory, relative, excluded=False):
        nonlocal skipped
        with os.scandir(directory) as entries:
            for entry in entries:
                if not relative.parts and entry.name == "site" and has_site:
                    continue
                metadata = entry.stat(follow_symlinks=False)
                path = relative / entry.name
                public = path.parts[0] == "site"
                omit = public and (excluded or entry.name in excluded_names or path.parts in excluded_paths)
                if stat.S_ISDIR(metadata.st_mode):
                    visit(entry.path, path, omit)
                    continue
                if not stat.S_ISREG(metadata.st_mode):
                    skipped += 1
                    continue
                # rsync -a sends each pathname, even for shared local inodes.
                if public:
                    groups = ("excluded",) if omit else ("total", upload_category(path))
                    for key in groups:
                        upload[key]["files"] += 1
                        upload[key]["bytes"] += metadata.st_size
                duplicate = False
                if metadata.st_nlink > 1:
                    device = seen[metadata.st_dev]
                    duplicate = metadata.st_ino in device
                    device.add(metadata.st_ino)
                if analysis is not None and not duplicate:
                    analysis.visit(entry.path, path)
                suffix = path.suffix.lower() or "(ohne Endung)"
                for group in (total, purposes[purpose(path)], types[suffix]):
                    group["paths"] += 1
                    group["logical_bytes"] += metadata.st_size
                    if not duplicate:
                        group["files"] += 1
                        group["unique_bytes"] += metadata.st_size
                        group["allocated_bytes"] += metadata.st_blocks * 512

    # Charge links shared with the working tree to the site, regardless of
    # filesystem enumeration order. Never follow a symlink to another tree.
    site = root / "site"
    has_site = not site.is_symlink() and site.is_dir()
    if has_site:
        visit(site, Path("site"))
    visit(root, Path("site") if standalone else Path())
    report = dict(root=str(root), total=total, purposes=dict(purposes), types=dict(types),
                  skipped=skipped, hardlink_aliases=total["paths"] - total["files"])
    if has_site or standalone:
        report["upload"] = upload
    if analysis is not None:
        report["details"] = analysis.report()
    return report


def print_disk(report):
    print(report["root"])
    total = report["total"]
    if not total["paths"]:
        print("Keine regulären Dateien im angegebenen Verzeichnis.")
        return
    for title, groups in (("Verwendungszweck", report["purposes"]), ("Dateityp", report["types"])):
        print(f"\n{title:<25} {'Pfade':>10} {'Dateien':>10} {'Logisch':>12} {'Einmalig':>12} {'Belegt':>12}")
        rows = sorted(groups.items(), key=lambda item: (-item[1]["allocated_bytes"], item[0]))
        for name, row in rows + [("Gesamt", total)]:
            print(f"{name:<25} {row['paths']:>10} {row['files']:>10} {human(row['logical_bytes']):>12} "
                  f"{human(row['unique_bytes']):>12} {human(row['allocated_bytes']):>12}")
    if "upload" in report:
        print(f"\n{'Upload-Bestand':<25} {'Dateien':>10} {'Logisch':>12}")
        labels = {**UPLOAD_LABELS, "total": "Upload gesamt", "excluded": "Vom Upload ausgeschlossen"}
        for key, label in labels.items():
            row = report["upload"][key]
            print(f"{label:<25} {row['files']:>10} {human(row['bytes']):>12}")
        print("Reguläre Dateien der Website vor dem Abgleich mit dem Server.")
    print(f"\nZusätzliche Hardlink-Pfade: {report['hardlink_aliases']} "
          f"({human(total['logical_bytes'] - total['unique_bytes'])} mehrfach sichtbar).")
    print("Gemeinsame Dateien zählen zuerst zu site/. Belegt enthält nur Dateiblöcke.")
    if report["skipped"]:
        print(f"Übersprungene Links oder Sonderdateien: {report['skipped']}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build_dir", type=Path, help="Buildordner oder öffentlicher Webordner (Rust: OUTPUT/site)")
    parser.add_argument("--disk", action="store_true", help="Gesamten Build inklusive Arbeitsdaten vermessen")
    parser.add_argument("--details", action="store_true", help="Gewässer-JSON nach Inhalt und Wiederholungen analysieren (inklusive --disk)")
    parser.add_argument("--top", type=int, default=10, help="Anzahl größter GeoJSON-Dateien")
    parser.add_argument("--gzip-startup", action="store_true",
                        help="Startdateien testweise mit gzip komprimieren (zusätzliche Lesezeit)")
    parser.add_argument("--json", action="store_true", help="Maschinenlesbare Ausgabe")
    args = parser.parse_args(argv)
    if args.details:
        args.disk = True
    if args.top < 0:
        parser.error("--top muss nichtnegativ sein")
    try:
        result = disk_usage(args.build_dir, details=args.details) if args.disk else analyse(args.build_dir, args.top, args.gzip_startup)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    if args.disk:
        print_disk(result)
        if args.details:
            print_details(result["details"])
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
