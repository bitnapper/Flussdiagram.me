import argparse
import json
import re
from datetime import date
from pathlib import Path

from .model_io import load_river_model_file
from .wikidata_export_paths import _site_from_model_path, export_model_path, export_site
from .wikidata_waterbodies import load_import_model, relation_candidates
from .wikidata_gkz import fetch_entities, QID, _write
from .wikidata_descriptions import tributary_descriptions


SIDE_ITEMS = {
    "left": "Q27834806",
    "right": "Q25303601",
}


def orographic_side(model, branch):
    """Convert path-relative branch side to the bank looking downstream.

    Native and reference builders store the main path mouth-to-source. Never
    change the stored side: SVG layout depends on that upstream convention.
    Validate endpoints so an unknown orientation cannot silently export a bank.
    """
    path = model.main_path
    if branch.side not in SIDE_ITEMS or len(path) < 2 or model.source_node_id == model.mouth_node_id:
        return None
    if (path[0], path[-1]) == (model.mouth_node_id, model.source_node_id):
        return {'left': 'right', 'right': 'left'}[branch.side]
    if (path[0], path[-1]) == (model.source_node_id, model.mouth_node_id):
        return branch.side
    return None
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
            f"https://www.openstreetmap.org/node/{branch.junction_node_id}" if branch.junction_node_id is not None else None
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
            for url in dict.fromkeys(url for url in urls if url and (node_id is None or url != f"https://www.openstreetmap.org/node/{node_id}"))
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


def build_import_proposal(model, retrieved, language="de", entities=None, *,
                          site_url="https://flussdiagram.me/", diagram_retrieved=None,
                          include_existing=True):
    """Build a review-only proposal for direct tributaries without a QID."""
    retrieved = date.fromisoformat(str(retrieved)).isoformat()
    is_waterbody = getattr(model, "entity_kind", None) == "waterbody"
    entries = []
    warnings = list(getattr(model, "import_review_rows", []))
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
        names = {
            name
            for record in source_objects
            if (record.get("object_type"), record.get("osm_id")) == (osm["object_type"], osm["osm_id"])
            for name in _split_names(record.get("tags", {}).get("name"))
        }
        label = next(iter(names)) if len(names) == 1 else None
        aliases = list(dict.fromkeys([
            *_split_names(tags.get("alt_name")),
            *_split_names(tags.get("old_name")),
        ]))
        aliases = [alias for alias in aliases if alias != label]
        unsafe_direction = branch.qa_flags or any(
            f.get('code') in {'reversed_main_way', 'mixed_main_way_direction'}
            or f.get('severity') == 'error' for f in model.metadata.get('qa_findings', []))
        side_item = None if is_waterbody or unsafe_direction else SIDE_ITEMS.get(orographic_side(model, branch))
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
        if is_waterbody and not branch.waterbody_terminal:
            blocked_reasons.append("mouth_not_proven_in_selected_waterbody")
        if not label:
            blocked_reasons.append("missing_label_for_new_item")
        if coordinate is None:
            blocked_reasons.append("missing_confluence_coordinates")
        if not side_item and not is_waterbody:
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
        if osm["confluence_node_id"] is not None:
            base_reference["reference_urls"] = []
        if is_waterbody and osm["confluence_node_id"] is None:
            base_reference["reference_urls"].extend({"property":"P854", "value":f'https://www.openstreetmap.org/{r["object_type"]}/{r["osm_id"]}'}
                for r in model.metadata.get("osm_objects", []) if "main" in r.get("roles", []))
        descriptions = (
            {'de': f'Zufluss von {model.name}', 'en': f'watercourse flowing into {model.name}'}
            if is_waterbody else
            tributary_descriptions(model.name, (entities or {}).get(model.wikidata_id),
                                  orographic_side(model, branch) if side_item else None)
        )
        operations = [{
            "action": "create_item",
            "temporary_id": subject,
            "label": label,
            "language": language,
            "description": descriptions.get(language, f"Nebenfluss von {model.name}"),
            "descriptions": descriptions,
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
        from .wikidata_basins import own_basin, natural_connection, verified_confluence
        parent_entity = (entities or {}).get(model.wikidata_id, {})
        basin = own_basin(parent_entity) if isinstance(parent_entity, dict) and parent_entity.get('id') == model.wikidata_id and 'missing' not in parent_entity and 'redirect' not in parent_entity else None
        basin_reason = None
        if basin and natural_connection(model, branch):
            operations.append({"action": "add_statement", **statement(subject, "P4614", basin, [], {
                "derived_from": {"property": "P3452", "value": model.wikidata_id},
            })})
        elif basin:
            basin_reason = "Keine eindeutige natürliche Zuflussverbindung"
        else:
            basin_reason = "Kein eindeutiges Einzugsgebiet (P4614) am aufnehmenden Gewässer"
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

        receiver_qualifiers = [] if is_waterbody else [{
            "property": "P2148",
            "value": round(branch.junction_km, 2),
            "unit": KILOMETRE,
        }]
        if side_item:
            receiver_qualifiers.append({"property": "P3871", "value": side_item})
        operations.append({
            "action": "add_statement",
            **statement(
                model.wikidata_id,
                "P200" if is_waterbody else "P974",
                subject,
                receiver_qualifiers,
                base_reference,
            ),
        })

        diagram_reference = {"reference_urls":[{"property":"P854","value":f"{site_url}#wikidata={model.wikidata_id}"}],
                             "retrieved":{"property":"P813","value":diagram_retrieved or retrieved}}
        for operation in operations:
            if operation.get("property") in {"P403", "P974", "P200"}:
                operation["references"] = [base_reference, diagram_reference]

        entries.append({
            "name": label,
            "river_id": branch.river_id or f'{osm["object_type"][0].upper()}{osm["osm_id"]}',
            "wikidata_id": None,
            "distance_from_mouth_km": None if is_waterbody else round(branch.junction_km, 2),
            "side": branch.side,
            "waterway_type": branch.waterway_type,
            "coordinate": coordinate,
            "junction_areas": areas,
            "confluence_verified": verified_confluence(model, branch),
            "basin_review_reason": basin_reason,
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

    proposal = {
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
    if include_existing and entities is not None:
        from .wikidata_tributaries import build_relation_export
        relation_lines, relation_rows = build_relation_export(model, entities, retrieved)
        proposal["existing_item_quickstatements"] = relation_lines
        proposal["relation_review"] = relation_rows
    return proposal


def _quickstatements_value(value, unit=None, property_id=None):
    if isinstance(value, dict) and {"latitude", "longitude"} <= set(value):
        return f"@{value['latitude']}/{value['longitude']}"
    if unit is not None:
        # QuickStatements uses U<item number>, without the Wikidata Q prefix.
        if property_id in {"P2043", "P2148"}:
            if unit == "Q11573":
                value, unit = value / 1000, "Q828224"
            if unit == "Q828224":
                return f"{value:+.2f}U828224"
        return f"{value:+}U{unit.removeprefix('Q')}"
    if isinstance(value, str) and value.startswith("Q") and value[1:].isdigit():
        return value
    return json.dumps(str(value), ensure_ascii=False)


def _quickstatements_reference(reference):
    fields = []
    derived_from = reference.get("derived_from")
    if derived_from:
        fields.extend(["S" + derived_from["property"][1:], derived_from["value"]])
    stated_in = reference.get("stated_in")
    if stated_in:
        fields.extend(["S" + stated_in["property"][1:], stated_in["value"]])
    for key in ("osm_relation_id", "osm_way_id", "osm_node_id"):
        if osm_id := reference.get(key):
            fields.extend(["S" + osm_id["property"][1:], json.dumps(osm_id["value"])])
    for url in reference.get("reference_urls", []):
        fields.extend(["S" + url["property"][1:], json.dumps(url["value"])])
    retrieved = reference.get("retrieved")
    if retrieved:
        fields.extend([
            "S" + retrieved["property"][1:],
            f"+{retrieved['value']}T00:00:00Z/11",
        ])
    return fields


def _quickstatements_source_lines(fields, references):
    """One command per reference: never mix independent source groups."""
    if not references:
        return ["|".join(fields)]
    return ["|".join([*fields, *_quickstatements_reference(reference)]) for reference in references]


def proposal_to_quickstatements(proposal, allow_unverified=False):
    """Serialize ready proposal entries without performing any Wikidata writes."""
    lines = list(proposal.get("existing_item_quickstatements", []))
    for entry in proposal.get("tributaries", []):
        create = next(
            (item for item in entry["operations"] if item["action"] == "create_item"),
            None,
        )
        if create is None or create.get("status") != "ready":
            continue
        check = entry.get("duplicate_check", {}).get("status")
        if check in {"existing", "ambiguous"} or (check != "confirmed_missing" and not allow_unverified):
            continue
        language = create.get("language", proposal.get("language", "de"))
        lines.extend([
            "CREATE",
            f"LAST|L{language}|{json.dumps(create['label'], ensure_ascii=False)}",
        ])
        descriptions = {language: create['description'], **create.get('descriptions', {})}
        lines.extend(
            f"LAST|D{lang}|{json.dumps(value, ensure_ascii=False)}"
            for lang, value in descriptions.items()
        )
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
                operation["value"], operation.get("unit"), operation["property"]
            )
            fields = [subject, operation["property"], value]
            for qualifier in operation.get("qualifiers", []):
                fields.extend([
                    qualifier["property"],
                    _quickstatements_value(
                        qualifier["value"],
                        qualifier.get("unit"),
                        qualifier["property"],
                    ),
                ])
            lines.extend(_quickstatements_source_lines(fields, operation.get("references", [])))
    return "\n".join(lines) + ("\n" if lines else "")


def _confirm_missing_tributaries(proposal, confirmed):
    from .wikidata_relations import fetch_owners

    select_all = None in confirmed
    selected = {}
    ambiguous = set()
    for entry in proposal["tributaries"]:
        osm = entry["osm"]
        key = f'{osm["object_type"]}/{osm["osm_id"]}'
        if not select_all and key not in confirmed:
            continue
        if key in selected or key in ambiguous:
            if not select_all:
                raise ValueError(f"Mehrdeutiger Zufluss im Modell: {key}")
            if key in selected:
                selected.pop(key)["duplicate_check"]["status"] = "ambiguous"
            entry["duplicate_check"]["status"] = "ambiguous"
            ambiguous.add(key)
            continue
        selected[key] = entry
    if missing := confirmed - selected.keys() - ambiguous - {None}:
        raise ValueError("Keine anlegbaren Zuflüsse für: " + ", ".join(sorted(missing)))

    selected = {
        key: entry for key, entry in selected.items()
        if any(op["action"] == "create_item" and op["status"] == "ready"
               for op in entry["operations"])
    }
    relation_ids = {str(entry["osm"]["osm_id"]) for entry in selected.values()
                    if entry["osm"]["object_type"] == "relation"}
    way_ids = {str(way) for entry in selected.values() for way in entry["osm"]["way_ids"]}
    way_ids.update(str(entry["osm"]["osm_id"]) for entry in selected.values()
                   if entry["osm"]["object_type"] == "way")
    relation_owners = fetch_owners(relation_ids) if relation_ids else {}
    way_owners = fetch_owners(way_ids, property_id=OSM_WAY_ID) if way_ids else {}
    for entry in selected.values():
        osm = entry["osm"]
        owners = set()
        if osm["object_type"] == "relation":
            owners.update(relation_owners.get(str(osm["osm_id"]), ()))
        ways = set(osm["way_ids"])
        if osm["object_type"] == "way":
            ways.add(osm["osm_id"])
        for way in ways:
            owners.update(way_owners.get(str(way), ()))
        entry["duplicate_check"].update(
            status="existing" if owners else "confirmed_missing",
            wikidata_candidates=sorted(owners),
        )


def _area_claim_values(entity, area_qid, property_id):
    if entity.get("id") != area_qid or "missing" in entity or "redirect" in entity:
        return set()
    claims = entity.get("claims", {}).get(property_id, [])
    active = [claim for claim in claims if claim.get("rank") in {"normal", "preferred"}]
    best = [claim for claim in active if claim["rank"] == "preferred"] or active
    values = set()
    for claim in best:
        snak = claim.get("mainsnak", {})
        value = snak.get("datavalue", {}).get("value")
        qid = value.get("id") if isinstance(value, dict) else None
        if (snak.get("snaktype") != "value" or claim.get("qualifiers")
                or not isinstance(qid, str) or not QID.fullmatch(qid)):
            return set()
        values.add(qid)
    return values


def _country_areas(areas):
    return [
        area for area in areas
        if area.get("category") == "administrative" and area.get("match") == "interior"
        and area.get("object_type") == "relation"
        and type(area.get("osm_id")) is int and area["osm_id"] > 0
        and QID.fullmatch(area.get("wikidata_id") or "")
    ]


def _countries_at_confluences(areas_by_subject, *, maxlag=None):
    area_qids = {area["wikidata_id"] for areas in areas_by_subject.values() for area in areas
                 if str(area.get("admin_level")) != "2"}
    entities = fetch_entities(area_qids, maxlag=maxlag) if area_qids else {}
    countries_by_area = {qid: _area_claim_values(entities.get(qid, {}), qid, "P17") for qid in area_qids}
    # Some municipalities only state the higher administrative unit.
    # Follow a single unqualified P131 chain and keep the original OSM polygon as evidence.
    pending = {qid: qid for qid in area_qids if not countries_by_area[qid]}
    for _ in range(3):
        parents = {}
        for area, qid in pending.items():
            entity = entities.get(qid, {})
            if entity.get("claims", {}).get("P17"):
                continue
            values = _area_claim_values(entity, qid, "P131")
            if len(values) == 1:
                parents[area] = next(iter(values))
        if not parents:
            break
        missing = set(parents.values()) - entities.keys()
        if missing:
            entities.update(fetch_entities(missing, maxlag=maxlag))
        pending = {}
        for area, qid in parents.items():
            countries = _area_claim_values(entities.get(qid, {}), qid, "P17")
            if countries:
                countries_by_area[area] = countries
            else:
                pending[area] = qid
    result = {}
    for subject, areas in areas_by_subject.items():
        relation_ids = {}
        for area in areas:
            area_qid = area["wikidata_id"]
            countries = ({area_qid} if str(area.get("admin_level")) == "2"
                         else countries_by_area[area_qid])
            for country in countries:
                relation_ids.setdefault(country, set()).add(area["osm_id"])
        if len(relation_ids) == 1:
            result[subject] = next(iter(relation_ids.items()))
    return result


def _country_review_reason(areas):
    return ("Kein eindeutig ableitbarer Staat in den Verwaltungsgebieten am Mündungspunkt" if areas
            else "Kein auswertbares OSM-Verwaltungsgebiet am Mündungspunkt")


def _country_reference(retrieved, relation_id):
    return {
        "stated_in": {"property": "P248", "value": OPENSTREETMAP},
        "osm_relation_id": {"property": OSM_RELATION_ID, "value": str(relation_id)},
        "retrieved": {"property": "P813", "value": str(retrieved)},
    }


def _add_confirmed_tributary_countries(proposal, *, maxlag=None):
    entries = {
        index: entry for index, entry in enumerate(proposal["tributaries"])
        if entry["duplicate_check"]["status"] == "confirmed_missing" and entry["confluence_verified"]
    }
    areas = {index: _country_areas(entry["junction_areas"]) for index, entry in entries.items()}
    countries = _countries_at_confluences(areas, maxlag=maxlag)
    for index, entry in enumerate(proposal["tributaries"]):
        if entry["duplicate_check"]["status"] == "confirmed_missing" and index not in countries:
            entry["country_review_reason"] = (_country_review_reason(areas[index]) if index in areas
                                              else "Mündungspunkt nicht eindeutig belegt")
    for index, (country, relation_ids) in countries.items():
        entry = entries[index]
        create = next(op for op in entry["operations"] if op["action"] == "create_item")
        entry["operations"].append({
            "action": "add_statement",
            **statement(create["temporary_id"], "P17", country, [],
                        _country_reference(proposal["retrieved"], min(relation_ids))),
        })


def write_import_proposal(model, output, retrieved=None, language="de", entities=None, *, confirmed=(), maxlag=None, dist=None, protected_paths=()):
    output = Path(output)
    proposal = build_import_proposal(model, retrieved or date.today(), language, entities=entities)
    if entities:
        from .wikidata_tributaries import build_passage_export, build_waterbody_export, existing_tributary_countries
        passage_lines, passage_rows = build_passage_export(
            model, entities, diagram_retrieved=date.today().isoformat(),
            osm_retrieved=proposal["retrieved"])
        proposal["existing_item_quickstatements"].extend(passage_lines)
        proposal["passage_review"] = passage_rows
        if getattr(model, "entity_kind", None) == "waterbody":
            flow_lines, flow_rows = build_waterbody_export(model, entities, osm_retrieved=proposal["retrieved"])
            proposal["existing_item_quickstatements"].extend(
                line for line in flow_lines if line.split("|", 2)[1] in {"P200", "P201"})
            proposal["waterbody_flow_review"] = [
                row for row in flow_rows if row.get("property") in {"P200", "P201"}]
        lines, rows = existing_tributary_countries([model], entities, osm_retrieved=proposal["retrieved"], maxlag=maxlag)
        proposal["existing_item_quickstatements"].extend(lines)
        proposal["country_review"] = rows
    if confirmed:
        _confirm_missing_tributaries(proposal, set(confirmed))
        _add_confirmed_tributary_countries(proposal, maxlag=maxlag)
        from .web_assets import DEFAULT_SITE_URL
        from .wikidata_new_metadata import enrich_new_tributaries
        enrich_new_tributaries(proposal, dist, (output, *protected_paths), DEFAULT_SITE_URL, date.today().isoformat())
    _write(output, json.dumps(proposal, ensure_ascii=False, indent=2) + "\n")
    return output, proposal


def _osm_confirmation(value):
    if not re.fullmatch(r"(relation|way)/[1-9][0-9]*", value):
        raise argparse.ArgumentTypeError("relation/ID oder way/ID erwartet")
    return value


def add_confirm_missing_argument(parser):
    parser.add_argument(
        "--confirm-missing", action="append", nargs="?", type=_osm_confirmation, default=[], metavar="relation/ID|way/ID",
        help="Ohne ID alle anlegbaren direkten Zuflüsse vorschlagen, mit ID einzelne auswählen (wiederholbar)",
    )


def make_parser():
    parser = argparse.ArgumentParser(
        description="Privaten, prüfbaren Wikidata-Importvorschlag erzeugen"
    )
    parser.add_argument("source", metavar="QID_ODER_RIVER_JSON")
    parser.add_argument("--output", type=Path, help="Standard bei QID: <QID>-import.json")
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
    add_confirm_missing_argument(parser)
    parser.add_argument("--language", default="de")
    parser.add_argument("--dist", type=Path, help="Build-Verzeichnis für Wasserflächen (sonst aus dem Standardpfad abgeleitet)")
    parser.add_argument("--maxlag", type=int)
    parser.add_argument(
        "--retrieved",
        type=date.fromisoformat,
        help="OSM-Abrufdatum als YYYY-MM-DD (Standard: heute)",
    )
    return parser


def main():
    parser = make_parser()
    args = parser.parse_args()
    if args.confirm_missing and args.allow_unverified_new_items:
        parser.error("--confirm-missing und --allow-unverified-new-items sind nicht kombinierbar")
    source = Path(args.source)
    qid = args.source if QID.fullmatch(args.source) and not source.is_file() else None
    try:
        if qid:
            args.dist = export_site(args.dist)
            args.river_json = export_model_path(args.dist, qid)
            args.output = args.output or Path(f"{qid}-import.json")
        else:
            args.river_json = source
            if args.output is None:
                parser.error("Ein River-JSON-Pfad benötigt --output")
            if args.dist is not None:
                args.dist = export_site(args.dist)
    except (ValueError, OSError) as exc:
        parser.exit(1, f"Fehler: {exc}\n")
    protected = [args.output] + ([args.quickstatements_output] if args.quickstatements_output else [])
    if len({p.resolve() for p in [args.river_json,*protected]}) != 1+len(protected):
        raise ValueError("Eingabe und Ausgaben müssen unterschiedliche Dateien sein")
    if qid and (args.dist / "manifest.json").resolve() in {p.resolve() for p in protected}:
        raise ValueError("Ausgaben dürfen das Build-Manifest nicht überschreiben")
    model = load_import_model(args.river_json, args.dist, protected_paths=protected)
    if qid and model.wikidata_id != qid:
        raise ValueError(f"River-JSON-Kennung {model.wikidata_id} passt nicht zu {qid}")
    if not isinstance(model.wikidata_id,str) or not QID.fullmatch(model.wikidata_id):
        raise ValueError("Aufnehmendes Gewässer benötigt eine gültige Wikidata-ID")
    candidates = {qid for qid in relation_candidates(model) if isinstance(qid,str) and QID.fullmatch(qid)}
    from .wikidata_tributaries import identities, passage_identities
    candidates.update(identities(model) | passage_identities(model))
    candidates.add(model.wikidata_id)
    entities = fetch_entities(candidates, maxlag=args.maxlag)
    output, proposal = write_import_proposal(
        model,
        args.output,
        args.retrieved,
        args.language,
        entities=entities,
        confirmed=args.confirm_missing,
        dist=args.dist or _site_from_model_path(args.river_json),
        protected_paths=protected,
        maxlag=args.maxlag,
    )
    print(f"Wikidata-Importvorschlag: {output.resolve()}", flush=True)
    if args.quickstatements_output:
        quickstatements_output = Path(args.quickstatements_output)
        _write(
            quickstatements_output,
            proposal_to_quickstatements(
                proposal,
                allow_unverified=args.allow_unverified_new_items,
            ),
        )
        print(f"QuickStatements: {quickstatements_output.resolve()}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
