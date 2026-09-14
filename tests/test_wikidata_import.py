import json
from datetime import date

from riverfahrplan.model import MouthReceiver, RiverBranch, RiverModel
from riverfahrplan.wikidata_import import build_import_proposal, main


def model_with_tributaries():
    return RiverModel(
        wikidata_id="Q100",
        name="Hauptfluss",
        mouth_node_id=1,
        source_node_id=9,
        main_length_km=12.5,
        main_path=[9, 1],
        mouth_receiver=MouthReceiver("way", 88, "Ziel", "river", "left", "Q200"),
        branches=[
            RiverBranch(
                way_id=300,
                kind="tributary",
                label="Bekannter Bach",
                junction_node_id=5,
                junction_km=3.4567,
                side="right",
                relation_id=900,
                wikidata_id="Q300",
            ),
            RiverBranch(
                way_id=301,
                kind="tributary",
                label="Neuer Bach",
                junction_node_id=6,
                junction_km=7.0,
                side=None,
            ),
            RiverBranch(
                way_id=302,
                kind="distributary",
                label="Nicht exportieren",
                junction_node_id=7,
                junction_km=8.0,
            ),
        ],
    )


def test_proposal_contains_reciprocal_statements_and_provenance():
    proposal = build_import_proposal(model_with_tributaries(), date(2026, 9, 14))

    assert proposal["writes_performed"] is False
    assert proposal["retrieved"] == "2026-09-14"
    assert len(proposal["tributaries"]) == 2

    known = proposal["tributaries"][0]
    assert known["osm"] == {
        "object_type": "relation",
        "osm_id": 900,
        "url": "https://www.openstreetmap.org/relation/900",
        "confluence_node_id": 5,
        "confluence_url": "https://www.openstreetmap.org/node/5",
    }
    assert [operation["property"] for operation in known["operations"]] == [
        "P974",
        "P403",
    ]
    receiver_claim = known["operations"][0]
    assert receiver_claim["subject"] == "Q100"
    assert receiver_claim["value"] == "Q300"
    assert receiver_claim["qualifiers"] == [
        {"property": "P2148", "value": 3.457, "unit": "Q828224"},
        {"property": "P3871", "value": "Q25303601"},
    ]
    assert receiver_claim["references"][0]["reference_url"]["value"].endswith(
        "/node/5"
    )

    reverse_claim = known["operations"][1]
    assert reverse_claim["subject"] == "Q300"
    assert reverse_claim["property"] == "P403"
    assert reverse_claim["value"] == "Q100"
    assert reverse_claim["qualifiers"] == [
        {"property": "P3871", "value": "Q25303601"}
    ]


def test_missing_qid_becomes_reviewable_create_item_operation():
    proposal = build_import_proposal(model_with_tributaries(), "2026-09-14")
    new = proposal["tributaries"][1]

    assert new["operations"][0] == {
        "action": "create_item",
        "temporary_id": "NEW-2",
        "label": "Neuer Bach",
        "status": "ready",
        "osm": new["osm"],
    }
    assert new["operations"][1]["value"] == "NEW-2"
    assert new["operations"][2]["subject"] == "NEW-2"
    assert proposal["warnings"] == [
        {
            "code": "missing_tributary_side",
            "subject": "NEW-2",
            "osm": new["osm"],
        }
    ]


def test_cli_writes_private_proposal(tmp_path, monkeypatch):
    model_path = tmp_path / "river.json"
    model_path.write_text(
        json.dumps(model_with_tributaries().as_dict()),
        encoding="utf-8",
    )
    output = tmp_path / "private" / "proposal.json"
    monkeypatch.setattr(
        "sys.argv",
        [
            "riverfahrplan-wikidata-import",
            str(model_path),
            "--output",
            str(output),
            "--retrieved",
            "2026-09-14",
        ],
    )

    assert main() == 0
    assert json.loads(output.read_text(encoding="utf-8"))["writes_performed"] is False
