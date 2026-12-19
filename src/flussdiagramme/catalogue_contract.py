"""Shared catalogue schema and manifest identities, without graph imports."""
import json
from pathlib import Path

CATALOGUE_SCHEMA_VERSION = 1


def manifest_wikidata_ids(path):
    manifest = json.loads(Path(path).read_text(encoding="utf-8"))
    return {
        entry.get("river_id") or entry["wikidata_id"]
        for entry in manifest.get("rivers", [])
        if entry.get("wikidata_id")
    }

