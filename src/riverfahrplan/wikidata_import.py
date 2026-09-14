import argparse
import json
from datetime import date
from pathlib import Path

from .pipeline import load_river_model_file


SIDE_ITEMS = {
    "left": "Q27834806",
    "right": "Q25303601",
}
KILOMETRE = "Q828224"
OPENSTREETMAP = "Q936"


def osm_identity(branch):
    if branch.relation_id is not None:
        object_type, osm_id = "relation", branch.relation_id
    else:
        object_type, osm_id = "way", branch.way_id
    return {
        "object_type": object_type,
        "osm_id": osm_id,
        "url": f"https://www.openstreetmap.org/{object_type}/{osm_id}",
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


def build_import_proposal(model, retrieved):
    """Build a review-only Wikidata proposal from one neutral RiverModel."""
    retrieved = date.fromisoformat(str(retrieved)).isoformat()
    reference_base = {
        "stated_in": {"property": "P248", "value": OPENSTREETMAP},
        "retrieved": {"property": "P813", "value": retrieved},
    }
    entries = []
    warnings = []

    for index, branch in enumerate(
        (item for item in model.branches if item.kind == "tributary"),
        start=1,
    ):
        osm = osm_identity(branch)
        subject = branch.wikidata_id or f"NEW-{index}"
        side_item = SIDE_ITEMS.get(branch.side)
        qualifiers = [
            {
                "property": "P2148",
                "value": round(branch.junction_km, 3),
                "unit": KILOMETRE,
            }
        ]
        if side_item:
            qualifiers.append({"property": "P3871", "value": side_item})
        else:
            warnings.append(
                {
                    "code": "missing_tributary_side",
                    "subject": subject,
                    "osm": osm,
                }
            )

        reference = {
            **reference_base,
            "reference_url": {
                "property": "P854",
                "value": osm["confluence_url"],
            },
        }
        operations = []
        if not branch.wikidata_id:
            operations.append(
                {
                    "action": "create_item",
                    "temporary_id": subject,
                    "label": branch.label,
                    "status": "ready" if branch.label else "blocked",
                    "osm": osm,
                }
            )
            if not branch.label:
                warnings.append(
                    {
                        "code": "missing_label_for_new_item",
                        "subject": subject,
                        "osm": osm,
                    }
                )

        operations.extend(
            [
                {
                    "action": "add_statement",
                    **statement(
                        model.wikidata_id,
                        "P974",
                        subject,
                        qualifiers,
                        reference,
                    ),
                },
                {
                    "action": "add_statement",
                    **statement(
                        subject,
                        "P403",
                        model.wikidata_id,
                        (
                            [{"property": "P3871", "value": side_item}]
                            if side_item
                            else []
                        ),
                        reference,
                    ),
                },
            ]
        )
        entries.append(
            {
                "name": branch.label,
                "wikidata_id": branch.wikidata_id,
                "distance_from_mouth_km": round(branch.junction_km, 3),
                "side": branch.side,
                "osm": osm,
                "operations": operations,
            }
        )

    return {
        "schema_version": 1,
        "purpose": "private_wikidata_import_review",
        "writes_performed": False,
        "river": {
            "name": model.name,
            "wikidata_id": model.wikidata_id,
        },
        "retrieved": retrieved,
        "tributaries": entries,
        "warnings": warnings,
    }


def write_import_proposal(model, output, retrieved=None):
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    proposal = build_import_proposal(model, retrieved or date.today())
    output.write_text(
        json.dumps(proposal, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return output


def make_parser():
    parser = argparse.ArgumentParser(
        description="Privaten, prüfbaren Wikidata-Importvorschlag erzeugen"
    )
    parser.add_argument("river_json", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--retrieved",
        type=date.fromisoformat,
        help="OSM-Abrufdatum als YYYY-MM-DD (Standard: heute)",
    )
    return parser


def main():
    args = make_parser().parse_args()
    model = load_river_model_file(args.river_json)
    output = write_import_proposal(model, args.output, args.retrieved)
    print(f"Wikidata-Importvorschlag: {output.resolve()}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
