import argparse
import json
from datetime import date
from pathlib import Path

from .pipeline import load_river_model_file


SIDE_ITEMS = {
    "left": "Q27834806",
    "right": "Q25303601",
}
WATERWAY_ITEMS = {
    "river": "Q4022",
    "stream": "Q47521",
    "canal": "Q12284",
}
WATERCOURSE = "Q355304"
KILOMETRE = "Q828224"
OPENSTREETMAP = "Q936"
OSM_RELATION_ID = "P402"
OSM_WAY_ID = "P10689"
OSM_NODE_ID = "P11693"
RIVER_MOUTH = "Q1233637"


def osm_identity(branch):
    if branch.relation_id is not None:
        object_type, osm_id = "relation", branch.relation_id
    else:
        object_type, osm_id = "way", branch.way_id
    return {
        "object_type": object_type,
        "osm_id": osm_id,
        "url": f"https://www.openstreetmap.org/{object_type}/{osm_id}",
        "way_ids": sorted(set(branch.way_ids or [branch.way_id])),
        "confluence_node_id": branch.junction_node_id,
        "confluence_url": (
            f"https://www.openstreetmap.org/node/{branch.junction_node_id}"
        ),
    }


def statement(subject, prop, value, qualifiers, reference):
    return {
        "subject": subject,
        "property": prop,
        "value": value,
        "qualifiers": qualifiers,
        "references": [reference],
    }


def _reference(retrieved, *urls, node_id=None):
    reference = {
        "stated_in": {"property": "P248", "value": OPENSTREETMAP},
        "retrieved": {"property": "P813", "value": retrieved},
        "reference_urls": [
            {"property": "P854", "value": url}
            for url in dict.fromkeys(url for url in urls if url)
        ],
    }
    if node_id is not None:
        reference["osm_node_id"] = {
            "property": OSM_NODE_ID,
            "value": str(node_id),
        }
    return reference


def _source_objects(model, osm):
    identities = {
        ("way", way_id) for way_id in osm["way_ids"]
    } | {
        (osm["object_type"], osm["osm_id"]),
        ("node", osm["confluence_node_id"]),
    }
    return [
        record
        for record in model.metadata.get("osm_objects", [])
        if (record.get("object_type"), record.get("osm_id")) in identities
    ]


def _source_tags(source_objects, osm):
    ordered = sorted(
        source_objects,
        key=lambda record: (
            record.get("object_type") == osm["object_type"]
            and record.get("osm_id") == osm["osm_id"]
        ),
    )
    tags = {}
    for record in ordered:
        tags.update(record.get("tags", {}))
    return tags


def _split_names(value):
    return [name.strip() for name in (value or "").split(";") if name.strip()]


def _split_wikidata_ids(value):
    """Return all non-empty OSM wikidata=* values without trusting syntax."""
    return {
        wikidata_id.strip()
        for wikidata_id in (value or "").split(";")
        if wikidata_id.strip()
    }


def _existing_wikidata_ids(model, branch):
    """Resolve existing identities from both the model and preserved OSM tags.

    Older River JSON files and uncommon branch construction paths may not have
    copied a Way's ``wikidata=*`` value into ``RiverBranch.wikidata_id``.  The
    import review must fail safe in that case: an identity on any source Way or
    relation is enough to suppress a new-item proposal.
    """
    identities = _split_wikidata_ids(branch.wikidata_id)
    osm = osm_identity(branch)
    for source in _source_objects(model, osm):
        identities.update(
            _split_wikidata_ids(source.get("tags", {}).get("wikidata"))
        )
    return identities


def _specific_administrative_areas(areas):
    candidates = [
        area for area in areas
        if area.get("category") == "administrative"
        and area.get("wikidata_id")
        and area.get("match", "interior") == "interior"
    ]
    if not candidates:
        return []

    def level(area):
        try:
            return int(area.get("admin_level"))
        except (TypeError, ValueError):
            return -1

    most_specific = max(map(level, candidates))
    return [area for area in candidates if level(area) == most_specific]


def _area_reference(retrieved, osm, area):
    area_url = (
        f"https://www.openstreetmap.org/{area['object_type']}/{area['osm_id']}"
    )
    return _reference(
        retrieved,
        osm["confluence_url"],
        area_url,
        node_id=osm["confluence_node_id"],
    )


def build_import_proposal(model, retrieved, language="de"):
    """Build a review-only proposal for direct tributaries without a QID."""
    retrieved = date.fromisoformat(str(retrieved)).isoformat()
    entries = []
    warnings = []
    skipped_existing = []

    new_tributaries = []
    for branch in model.branches:
        if branch.kind != "tributary":
            continue
        wikidata_ids = sorted(_existing_wikidata_ids(model, branch))
        if not wikidata_ids:
            new_tributaries.append(branch)
            continue
        skipped = {
            "name": branch.label,
            "wikidata_id": (
                branch.wikidata_id
                if branch.wikidata_id in wikidata_ids
                else wikidata_ids[0] if len(wikidata_ids) == 1 else None
            ),
            "osm": osm_identity(branch),
        }
        if len(wikidata_ids) > 1:
            skipped["wikidata_ids"] = wikidata_ids
            warnings.append({
                "code": "ambiguous_existing_wikidata_ids",
                "osm": skipped["osm"],
                "wikidata_ids": wikidata_ids,
            })
        skipped_existing.append(skipped)

    for index, branch in enumerate(new_tributaries, start=1):
        osm = osm_identity(branch)
        subject = f"NEW-{index}"
        source_objects = _source_objects(model, osm)
        tags = _source_tags(source_objects, osm)
        label = branch.label or tags.get("name")
        aliases = list(dict.fromkeys([
            *_split_names(tags.get("alt_name")),
            *_split_names(tags.get("old_name")),
        ]))
        aliases = [alias for alias in aliases if alias != label]
        side_item = SIDE_ITEMS.get(branch.side)
        coordinate = (
            {
                "latitude": branch.junction_lat,
                "longitude": branch.junction_lon,
                "precision": 0.00001,
            }
            if branch.junction_lat is not None and branch.junction_lon is not None
            else None
        )
        blocked_reasons = []
        if not label:
            blocked_reasons.append("missing_label_for_new_item")
        if coordinate is None:
            blocked_reasons.append("missing_confluence_coordinates")
        if not side_item:
            warnings.append({
                "code": "missing_tributary_side",
                "subject": subject,
                "osm": osm,
            })
        for code in blocked_reasons:
            warnings.append({"code": code, "subject": subject, "osm": osm})

        base_reference = _reference(
            retrieved,
            osm["url"],
            osm["confluence_url"],
            node_id=osm["confluence_node_id"],
        )
        operations = [{
            "action": "create_item",
            "temporary_id": subject,
            "label": label,
            "language": language,
            "description": f"Nebenfluss von {model.name}",
            "aliases": aliases,
            "status": "blocked" if blocked_reasons else "ready",
            "blocked_reasons": blocked_reasons,
            "osm": osm,
        }]
        operations.append({
            "action": "add_statement",
            **statement(
                subject,
                "P31",
                WATERWAY_ITEMS.get(branch.waterway_type, WATERCOURSE),
                [],
                base_reference,
            ),
        })
        operations.append({
            "action": "add_statement",
            **statement(
                subject,
                OSM_RELATION_ID if osm["object_type"] == "relation" else OSM_WAY_ID,
                str(osm["osm_id"]),
                [],
                base_reference,
            ),
        })
        if coordinate is not None:
            operations.append({
                "action": "add_statement",
                **statement(
                    subject,
                    "P625",
                    coordinate,
                    [{"property": "P518", "value": RIVER_MOUTH}],
                    base_reference,
                ),
            })
        operations.append({
            "action": "add_statement",
            **statement(
                subject,
                "P403",
                model.wikidata_id,
                ([{"property": "P3871", "value": side_item}]
                 if side_item else []),
                base_reference,
            ),
        })

        areas = list(branch.junction_areas)
        administrative = _specific_administrative_areas(areas)
        if len(administrative) > 1:
            warnings.append({
                "code": "ambiguous_administrative_area",
                "subject": subject,
                "osm": osm,
                "areas": administrative,
            })
        elif administrative:
            area = administrative[0]
            operations.append({
                "action": "add_statement",
                **statement(
                    subject,
                    "P131",
                    area["wikidata_id"],
                    [],
                    _area_reference(retrieved, osm, area),
                ),
            })

        for area in areas:
            if (
                area.get("category") != "protected"
                or not area.get("wikidata_id")
            ):
                continue
            if area.get("match", "interior") != "interior":
                warnings.append({
                    "code": "protected_area_boundary_match",
                    "subject": subject,
                    "osm": osm,
                    "area": area,
                })
                continue
            operations.append({
                "action": "add_statement",
                **statement(
                    subject,
                    "P3018",
                    area["wikidata_id"],
                    [],
                    _area_reference(retrieved, osm, area),
                ),
            })

        receiver_qualifiers = [{
            "property": "P2148",
            "value": round(branch.junction_km, 3),
            "unit": KILOMETRE,
        }]
        if side_item:
            receiver_qualifiers.append({"property": "P3871", "value": side_item})
        operations.append({
            "action": "add_statement",
            **statement(
                model.wikidata_id,
                "P974",
                subject,
                receiver_qualifiers,
                base_reference,
            ),
        })

        entries.append({
            "name": label,
            "wikidata_id": None,
            "distance_from_mouth_km": round(branch.junction_km, 3),
            "side": branch.side,
            "waterway_type": branch.waterway_type,
            "coordinate": coordinate,
            "junction_areas": areas,
            "source_tags": tags,
            "source_objects": source_objects,
            "osm": osm,
            "duplicate_check": {
                "status": "required",
                "osm_property": (
                    OSM_RELATION_ID
                    if osm["object_type"] == "relation"
                    else OSM_WAY_ID
                ),
                "osm_id": str(osm["osm_id"]),
                "label": label,
            },
            "operations": operations,
        })

    return {
        "schema_version": 2,
        "purpose": "private_wikidata_import_review",
        "writes_performed": False,
        "river": {
            "name": model.name,
            "wikidata_id": model.wikidata_id,
        },
        "retrieved": retrieved,
        "language": language,
        "tributaries": entries,
        "skipped_existing_tributaries": skipped_existing,
        "warnings": warnings,
    }


def _quickstatements_value(value, unit=None):
    if isinstance(value, dict) and {"latitude", "longitude"} <= set(value):
        return f"@{value['latitude']}/{value['longitude']}"
    if unit is not None:
        # QuickStatements uses U<item number>, without the Wikidata Q prefix.
        return f"{value:+}U{unit.removeprefix('Q')}"
    if isinstance(value, str) and value.startswith("Q") and value[1:].isdigit():
        return value
    return json.dumps(str(value), ensure_ascii=False)


def _quickstatements_reference(reference):
    fields = []
    stated_in = reference.get("stated_in")
    if stated_in:
        fields.extend(["S" + stated_in["property"][1:], stated_in["value"]])
    osm_node_id = reference.get("osm_node_id")
    if osm_node_id:
        fields.extend([
            "S" + osm_node_id["property"][1:],
            json.dumps(osm_node_id["value"]),
        ])
    for url in reference.get("reference_urls", []):
        fields.extend(["S" + url["property"][1:], json.dumps(url["value"])])
    retrieved = reference.get("retrieved")
    if retrieved:
        fields.extend([
            "S" + retrieved["property"][1:],
            f"+{retrieved['value']}T00:00:00Z/11",
        ])
    return fields


def proposal_to_quickstatements(proposal, allow_unverified=False):
    """Serialize ready proposal entries without performing any Wikidata writes."""
    lines = []
    for entry in proposal.get("tributaries", []):
        create = next(
            (item for item in entry["operations"] if item["action"] == "create_item"),
            None,
        )
        if create is None or create.get("status") != "ready":
            continue
        if (
            entry.get("duplicate_check", {}).get("status") != "confirmed_missing"
            and not allow_unverified
        ):
            continue
        language = create.get("language", proposal.get("language", "de"))
        lines.extend([
            "CREATE",
            f"LAST|L{language}|{json.dumps(create['label'], ensure_ascii=False)}",
            f"LAST|D{language}|{json.dumps(create['description'], ensure_ascii=False)}",
        ])
        lines.extend(
            f"LAST|A{language}|{json.dumps(alias, ensure_ascii=False)}"
            for alias in create.get("aliases", [])
        )
        temporary_id = create["temporary_id"]
        for operation in entry["operations"]:
            if operation["action"] != "add_statement":
                continue
            subject = "LAST" if operation["subject"] == temporary_id else operation["subject"]
            value = "LAST" if operation["value"] == temporary_id else _quickstatements_value(
                operation["value"]
            )
            fields = [subject, operation["property"], value]
            for qualifier in operation.get("qualifiers", []):
                fields.extend([
                    qualifier["property"],
                    _quickstatements_value(
                        qualifier["value"],
                        qualifier.get("unit"),
                    ),
                ])
            for reference in operation.get("references", []):
                fields.extend(_quickstatements_reference(reference))
            lines.append("|".join(fields))
    return "\n".join(lines) + ("\n" if lines else "")


def write_import_proposal(model, output, retrieved=None, language="de"):
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    proposal = build_import_proposal(model, retrieved or date.today(), language)
    output.write_text(
        json.dumps(proposal, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return output, proposal


def make_parser():
    parser = argparse.ArgumentParser(
        description="Privaten, prüfbaren Wikidata-Importvorschlag erzeugen"
    )
    parser.add_argument("river_json", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--quickstatements-output",
        type=Path,
        help="zusätzlich ausführbare QuickStatements für nicht blockierte Einträge",
    )
    parser.add_argument(
        "--allow-unverified-new-items",
        action="store_true",
        help=(
            "QuickStatements auch erzeugen, wenn die manuelle Dublettenprüfung "
            "noch nicht als bestätigt markiert ist"
        ),
    )
    parser.add_argument("--language", default="de")
    parser.add_argument(
        "--retrieved",
        type=date.fromisoformat,
        help="OSM-Abrufdatum als YYYY-MM-DD (Standard: heute)",
    )
    return parser


def main():
    args = make_parser().parse_args()
    model = load_river_model_file(args.river_json)
    output, proposal = write_import_proposal(
        model,
        args.output,
        args.retrieved,
        args.language,
    )
    print(f"Wikidata-Importvorschlag: {output.resolve()}", flush=True)
    if args.quickstatements_output:
        quickstatements_output = Path(args.quickstatements_output)
        quickstatements_output.parent.mkdir(parents=True, exist_ok=True)
        quickstatements_output.write_text(
            proposal_to_quickstatements(
                proposal,
                allow_unverified=args.allow_unverified_new_items,
            ),
            encoding="utf-8",
        )
        print(f"QuickStatements: {quickstatements_output.resolve()}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
