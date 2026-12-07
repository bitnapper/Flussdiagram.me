"""Export OSM identifiers from the published waterway models for review."""
import argparse
import csv
import json
from pathlib import Path
import sys

from .wikidata_export_paths import export_site

SCHEMES = {"ref:gewiss": "GEWISS", "ref:gwlnr": "GWLNR"}
FIELDS = ("river_id", "wikidata_id", "name", "country", "scheme", "tag", "value", "osm_url")


def identifier_rows(site):
    manifest = json.loads((site / "manifest.json").read_text(encoding="utf-8"))
    for entry in manifest["rivers"]:
        artifact = entry.get("artifacts", {}).get("river_json")
        if not artifact:
            continue
        path = (site / artifact).resolve()
        if not path.is_relative_to(site):
            raise ValueError(f"Gewässermodell liegt außerhalb des veröffentlichten Bestands: {artifact}")
        model = json.loads(path.read_text(encoding="utf-8"))
        seen = set()
        for record in model.get("metadata", {}).get("osm_objects", []):
            object_type = record.get("object_type")
            object_id = record.get("osm_id")
            if object_type not in {"way", "relation"} or not object_id or "main" not in record.get("roles", []):
                continue
            for tag, scheme in SCHEMES.items():
                for raw_value in record.get("tags", {}).get(tag, "").split(";"):
                    value = raw_value.strip()
                    identity = (tag, value, object_type, object_id)
                    if not value or identity in seen:
                        continue
                    seen.add(identity)
                    yield {
                        "river_id": entry.get("river_id") or entry.get("wikidata_id"),
                        "wikidata_id": entry.get("wikidata_id"),
                        "name": entry.get("name"),
                        "country": "CH",
                        "scheme": scheme,
                        "tag": tag,
                        "value": value,
                        "osm_url": f"https://www.openstreetmap.org/{object_type}/{object_id}",
                    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="Build- oder Site-Ordner, standardmäßig BUILD_OUTPUT")
    args = parser.parse_args()
    writer = csv.DictWriter(sys.stdout, FIELDS)
    try:
        site = export_site(args.output)
        writer.writeheader()
        writer.writerows(identifier_rows(site))
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"Export fehlgeschlagen: {error}\n")


if __name__ == "__main__":
    main()
