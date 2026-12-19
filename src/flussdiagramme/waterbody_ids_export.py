"""Export waterway identifiers and optionally compare DIBAVOD with Wikidata."""
import argparse
import csv
import json
from pathlib import Path
import re
import sys

from .wikidata_export_paths import export_site

SCHEMES = {
    "ref:gewiss": ("CH", "GEWISS"),
    "ref:gwlnr": ("CH", "GWLNR"),
    "dibavod:id": ("CZ", "DIBAVOD"),
}
FIELDS = ("river_id", "wikidata_id", "name", "country", "scheme", "tag", "value", "osm_url",
          "wikidata_property", "wikidata_values", "wikidata_url", "comparison")
DIBAVOD = "dibavod:id"
PROPERTY = "P7227"


def identifier_groups(site, qids=()):
    manifest = json.loads((site / "manifest.json").read_text(encoding="utf-8"))
    for entry in manifest["rivers"]:
        qid = entry.get("wikidata_id")
        if qids and qid not in qids:
            continue
        artifact = entry.get("artifacts", {}).get("river_json")
        if not artifact:
            continue
        path = (site / artifact).resolve()
        if not path.is_relative_to(site):
            raise ValueError(f"Gewässermodell liegt außerhalb des veröffentlichten Bestands: {artifact}")
        model = json.loads(path.read_text(encoding="utf-8"))
        seen = set()
        rows = []
        identity_fields = {
            "river_id": entry.get("river_id") or qid,
            "wikidata_id": qid,
            "name": entry.get("name"),
        }
        for record in model.get("metadata", {}).get("osm_objects", []):
            object_type = record.get("object_type")
            object_id = record.get("osm_id")
            if object_type not in {"way", "relation"} or not object_id or "main" not in record.get("roles", []):
                continue
            for tag, (country, scheme) in SCHEMES.items():
                for raw_value in record.get("tags", {}).get(tag, "").split(";"):
                    value = raw_value.strip()
                    identity = (tag, value, object_type, object_id)
                    if not value or identity in seen:
                        continue
                    seen.add(identity)
                    rows.append({
                        **identity_fields,
                        "country": country,
                        "scheme": scheme,
                        "tag": tag,
                        "value": value,
                        "osm_url": f"https://www.openstreetmap.org/{object_type}/{object_id}",
                    })
        if rows or qids:
            yield identity_fields, rows


def claim_values(entity, property_id):
    values = set()
    claims = [claim for claim in entity.get("claims", {}).get(property_id, [])
              if claim.get("rank") != "deprecated"]
    preferred = [claim for claim in claims if claim.get("rank") == "preferred"]
    for claim in preferred or claims:
        snak = claim.get("mainsnak", {})
        if snak.get("snaktype") in {"novalue", "somevalue"}:
            continue
        value = snak.get("datavalue", {}).get("value")
        if isinstance(value, str) and value.strip():
            values.add(value.strip())
    return values


def normalize_dibavod(value):
    return re.sub(r"^([0-9]+)\.0+$", r"\1", value)


def identifier_rows(site, *, compare=False, qids=()):
    groups = list(identifier_groups(site, qids))
    entities = {}
    if compare:
        from .wikidata_gkz import fetch_entities
        entities = fetch_entities({
            identity["wikidata_id"] for identity, rows in groups
            if identity["wikidata_id"] and (qids or any(row["tag"] == DIBAVOD for row in rows))
        })
    for identity, rows in groups:
        qid = identity["wikidata_id"]
        dibavod_rows = [row for row in rows if row["tag"] == DIBAVOD]
        yield from (row for row in rows if row["tag"] != DIBAVOD)
        entity = entities.get(qid)
        if not entity or "missing" in entity:
            entity = None
        if entity:
            idvt = claim_values(entity, "P12163")
            if idvt:
                yield {
                    **identity, "country": "CZ", "scheme": "IDVT",
                    "wikidata_property": "P12163",
                    "wikidata_values": ";".join(sorted(idvt)),
                    "wikidata_url": f"https://www.wikidata.org/wiki/{qid}#P12163",
                    "comparison": "not_comparable",
                }
        values = claim_values(entity, PROPERTY) if entity else set()
        if not dibavod_rows and not values:
            continue
        osm = {normalize_dibavod(row["value"]) for row in dibavod_rows}
        wikidata = {normalize_dibavod(value) for value in values}
        if not compare:
            status = "not_checked"
        elif not qid:
            status = "no_wikidata_item"
        elif not entity or "missing" in entity:
            status = "wikidata_unavailable"
        elif not osm:
            status = "wikidata_only"
        elif not wikidata:
            status = "osm_only"
        else:
            status = "match" if osm == wikidata else "different"
        for row in dibavod_rows or [{**identity, "country": "CZ", "scheme": "DIBAVOD", "tag": DIBAVOD}]:
            yield {
                **row,
                "wikidata_property": PROPERTY,
                "wikidata_values": ";".join(sorted(values)),
                "wikidata_url": f"https://www.wikidata.org/wiki/{qid}#{PROPERTY}" if qid else "",
                "comparison": status,
            }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="Build- oder Site-Ordner, standardmäßig BUILD_OUTPUT")
    parser.add_argument("--wikidata", action="store_true", help="DIBAVOD mit Wikidata abgleichen und vorhandene IDVT ausgeben")
    parser.add_argument("--qid", action="append", default=[], help="Nur dieses Gewässer prüfen (wiederholbar)")
    args = parser.parse_args()
    writer = csv.DictWriter(sys.stdout, FIELDS)
    try:
        site = export_site(args.output)
        writer.writeheader()
        writer.writerows(identifier_rows(site, compare=args.wikidata, qids=set(args.qid)))
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"Export fehlgeschlagen: {error}\n")


if __name__ == "__main__":
    main()
