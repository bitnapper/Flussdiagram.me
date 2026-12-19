import json
from copy import deepcopy
from datetime import date

import pytest


def test_new_item_export_converts_upstream_side_without_changing_model():
    model = model_with_tributaries()
    model.main_path = [1, 6, 5, 9]
    before = deepcopy(model)
    proposal = build_import_proposal(model, '2026-09-29')
    lines = proposal_to_quickstatements(proposal, allow_unverified=True)
    assert 'P3871|Q25303601' in lines  # stored left is downstream right
    assert 'P3871|Q27834806' not in lines
    assert model == before

from flussdiagramme.model import MouthReceiver, RiverBranch, RiverModel
from flussdiagramme.wikidata_import import (
    build_import_proposal,
    main,
    proposal_to_quickstatements,
)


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
                junction_lon=10.25,
                junction_lat=51.5,
                side="left",
                waterway_type="stream",
                junction_areas=[
                    {
                        "object_type": "relation", "osm_id": 501,
                        "category": "administrative", "name": "Landkreis",
                        "wikidata_id": "Q501", "admin_level": "6",
                        "boundary": "administrative", "match": "interior",
                    },
                    {
                        "object_type": "relation", "osm_id": 502,
                        "category": "administrative", "name": "Gemeinde",
                        "wikidata_id": "Q502", "admin_level": "8",
                        "boundary": "administrative", "match": "interior",
                    },
                    {
                        "object_type": "relation", "osm_id": 600,
                        "category": "protected", "name": "Auenwald",
                        "wikidata_id": "Q600", "admin_level": None,
                        "boundary": "protected_area", "match": "interior",
                    },
                    {
                        "object_type": "relation", "osm_id": 601,
                        "category": "protected", "name": "Grenzschutzgebiet",
                        "wikidata_id": "Q601", "admin_level": None,
                        "boundary": "protected_area", "match": "boundary",
                    },
                ],
            ),
            RiverBranch(
                way_id=302,
                kind="distributary",
                label="Nicht exportieren",
                junction_node_id=7,
                junction_km=8.0,
            ),
        ],
        metadata={
            "osm_objects": [{
                "object_type": "way",
                "osm_id": 301,
                "roles": ["branch"],
                "tags": {
                    "waterway": "stream",
                    "name": "Neuer Bach",
                    "alt_name": "Mühlenbach;Bach an der Mühle",
                    "old_name": "Alter Mühlenbach",
                    "ref:fgkz": "1234",
                },
            }],
        },
    )


def test_proposal_contains_only_new_tributaries_with_available_context():
    proposal = build_import_proposal(model_with_tributaries(), date(2026, 9, 14))

    assert proposal["writes_performed"] is False
    assert proposal["schema_version"] == 2
    assert proposal["retrieved"] == "2026-09-14"
    assert len(proposal["tributaries"]) == 1
    assert proposal["skipped_existing_tributaries"][0]["wikidata_id"] == "Q300"

    tributary = proposal["tributaries"][0]
    assert tributary["osm"] == {
        "object_type": "way",
        "osm_id": 301,
        "url": "https://www.openstreetmap.org/way/301",
        "way_ids": [301],
        "confluence_node_id": 6,
        "confluence_url": "https://www.openstreetmap.org/node/6",
    }
    assert tributary["coordinate"] == {
        "latitude": 51.5,
        "longitude": 10.25,
        "precision": 0.00001,
    }
    assert tributary["source_tags"]["ref:fgkz"] == "1234"
    create = tributary["operations"][0]
    assert create["status"] == "ready"
    assert create["aliases"] == [
        "Mühlenbach", "Bach an der Mühle", "Alter Mühlenbach",
    ]


def test_way_wikidata_tag_suppresses_new_item_for_legacy_model():
    model = model_with_tributaries()
    branch = model.branches[1]
    assert branch.relation_id is None
    assert branch.wikidata_id is None
    model.metadata["osm_objects"][0]["tags"]["wikidata"] = "Q141505112"

    proposal = build_import_proposal(model, "2026-09-26")

    assert proposal["tributaries"] == []
    skipped = proposal["skipped_existing_tributaries"]
    assert skipped[-1]["wikidata_id"] == "Q141505112"
    assert skipped[-1]["osm"]["object_type"] == "way"
    assert skipped[-1]["osm"]["osm_id"] == 301


def test_proposal_maps_wikidata_properties_and_osm_references():
    proposal = build_import_proposal(model_with_tributaries(), "2026-09-14")
    operations = proposal["tributaries"][0]["operations"][1:]
    assert [operation["property"] for operation in operations] == [
        "P31", "P10689", "P625", "P403", "P131", "P3018", "P974",
    ]
    assert operations[0]["value"] == "Q47521"
    assert operations[1]["value"] == "301"
    assert operations[2]["qualifiers"] == [
        {"property": "P518", "value": "Q1233637"},
    ]
    assert operations[3]["qualifiers"] == [
        {"property": "P3871", "value": "Q27834806"},
    ]
    assert operations[4]["value"] == "Q502"
    assert operations[5]["value"] == "Q600"
    receiver = operations[6]
    assert receiver["subject"] == "Q100"
    assert receiver["value"] == "NEW-1"
    assert receiver["qualifiers"] == [
        {"property": "P2148", "value": 7.0, "unit": "Q828224"},
        {"property": "P3871", "value": "Q27834806"},
    ]
    assert operations[4]["references"][0]["reference_urls"] == [
        {"property": "P854", "value": "https://www.openstreetmap.org/relation/502"},
    ]
    assert operations[4]["references"][0]["osm_node_id"] == {
        "property": "P11693", "value": "6",
    }
    assert proposal["warnings"][0]["code"] == "protected_area_boundary_match"


def test_missing_label_or_coordinates_blocks_quickstatements():
    model = model_with_tributaries()
    branch = model.branches[1]
    branch.label = None
    branch.junction_lon = None
    branch.junction_lat = None
    model.metadata["osm_objects"] = []

    proposal = build_import_proposal(model, "2026-09-14")
    create = proposal["tributaries"][0]["operations"][0]
    assert create["status"] == "blocked"
    assert create["blocked_reasons"] == [
        "missing_label_for_new_item",
        "missing_confluence_coordinates",
    ]
    assert proposal_to_quickstatements(proposal) == ""


def test_quickstatements_contains_new_item_statements_and_sources():
    proposal = build_import_proposal(model_with_tributaries(), "2026-09-14")
    assert proposal_to_quickstatements(proposal) == ""
    output = proposal_to_quickstatements(proposal, allow_unverified=True)

    assert output.startswith('CREATE\nLAST|Lde|"Neuer Bach"\n')
    assert 'LAST|P10689|"301"' in output
    assert "LAST|P625|@51.5/10.25" in output
    assert "P518|Q1233637" in output
    assert "LAST|P131|Q502" in output
    assert "LAST|P3018|Q600" in output
    assert "Q100|P974|LAST|P2148|+7.00U828224|P3871|Q27834806" in output
    assert "S248|Q936" in output
    assert 'S11693|"6"' in output
    assert 'S854|"https://www.openstreetmap.org/node/6"' not in output
    assert 'S854|"https://flussdiagram.me/#wikidata=Q100"|S813|' in output
    assert "S813|+2026-09-14T00:00:00Z/11" in output


def test_cli_writes_review_and_quickstatements(tmp_path, monkeypatch):
    monkeypatch.setattr("flussdiagramme.wikidata_import.fetch_entities", lambda *args, **kwargs: {
        "Q300":{"id":"Q300","claims":{"P402":[{"rank":"normal","mainsnak":{"snaktype":"value","datavalue":{"value":"900"}}}]}}})
    model_path = tmp_path / "river.json"
    model_path.write_text(
        json.dumps(model_with_tributaries().as_dict()),
        encoding="utf-8",
    )
    output = tmp_path / "private" / "proposal.json"
    quickstatements = tmp_path / "private" / "proposal.qs"
    monkeypatch.setattr(
        "sys.argv",
        [
            "flussdiagramme-wikidata-import",
            str(model_path),
            "--output", str(output),
            "--quickstatements-output", str(quickstatements),
            "--allow-unverified-new-items",
            "--retrieved", "2026-09-14",
        ],
    )

    assert main() == 0
    assert json.loads(output.read_text(encoding="utf-8"))["writes_performed"] is False
    assert quickstatements.read_text(encoding="utf-8").startswith("CREATE\n")


def test_length_and_distance_serialisation_precision():
    from flussdiagramme.wikidata_import import _quickstatements_value
    assert _quickstatements_value(6.634, "Q828224", "P2043") == "+6.63U828224"
    assert _quickstatements_value(6.636, "Q828224", "P2148") == "+6.64U828224"
    assert _quickstatements_value(1234.56, "Q11573", "P2043") == "+1.23U828224"
    assert _quickstatements_value(0, "Q828224", "P2148") == "+0.00U828224"
    assert _quickstatements_value(6.634, "Q828224", "P2044") == "+6.634U828224"


def test_every_reference_is_a_separate_command():
    proposal = build_import_proposal(model_with_tributaries(), "2026-09-14")
    lines = proposal_to_quickstatements(proposal, allow_unverified=True).splitlines()
    hydro = [line for line in lines if line.startswith("LAST|P403|") or line.startswith("Q100|P974|")]
    assert len(hydro) == 4
    for line in hydro:
        assert line.count("S813|") == 1
        assert ("S248|Q936" in line) != ("flussdiagram.me" in line)
        assert "!S" not in line


def test_cli_qid_defaults_to_json_proposal(tmp_path, monkeypatch):
    model = model_with_tributaries()
    directory = tmp_path / "dist" / "rivers" / model.wikidata_id
    directory.mkdir(parents=True)
    (directory / "river.json").write_text(json.dumps(model.as_dict()))
    (tmp_path / "config").mkdir()
    (tmp_path / "config/build.local.conf").write_text("BUILD_OUTPUT=dist\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("FLUSSDIAGRAMME_CONFIG", raising=False)
    monkeypatch.setattr("flussdiagramme.wikidata_import.fetch_entities", lambda *args, **kwargs: {})
    monkeypatch.setattr("sys.argv", ["flussdiagramme-wikidata-import", model.wikidata_id])

    assert main() == 0
    proposal = tmp_path / f"{model.wikidata_id}-import.json"
    assert json.loads(proposal.read_text())["writes_performed"] is False
    assert not list(tmp_path.glob("*.qs"))


def test_confirm_missing_checks_osm_owners_before_allowing_create(monkeypatch):
    from flussdiagramme import wikidata_relations
    from flussdiagramme.wikidata_import import _confirm_missing_tributaries

    proposal = build_import_proposal(model_with_tributaries(), "2026-09-29")
    entry = proposal["tributaries"][0]
    osm = entry["osm"]
    selected = {f'{osm["object_type"]}/{osm["osm_id"]}'}
    calls = []

    def fetch(ids, *, property_id="P402"):
        calls.append((ids, property_id))
        return {key: {"Q999"} for key in ids} if property_id == "P10689" else {}

    monkeypatch.setattr(wikidata_relations, "fetch_owners", fetch)
    _confirm_missing_tributaries(proposal, selected)
    assert (set(map(str, osm["way_ids"])), "P10689") in calls
    assert entry["duplicate_check"]["wikidata_candidates"] == ["Q999"]
    assert entry["duplicate_check"]["status"] == "existing"
    assert "CREATE" not in proposal_to_quickstatements({**proposal, "tributaries": [entry]}, allow_unverified=True)

    monkeypatch.setattr(wikidata_relations, "fetch_owners", lambda *args, **kwargs: {})
    _confirm_missing_tributaries(proposal, selected)
    assert proposal_to_quickstatements(proposal).splitlines().count("CREATE") == 1

def test_new_item_requires_unique_name_on_exact_osm_object():
    model = model_with_tributaries()
    branch = model.branches[1]
    branch.relation_id = 42
    relation = {"object_type": "relation", "osm_id": 42, "tags": {"alt_name": "Ersatzname"}}
    model.metadata["osm_objects"].append(relation)

    for name in (None, "  ", "Bach A;Bach B", "  Amtlicher Bach  "):
        if name is not None:
            relation["tags"]["name"] = name
        proposal = build_import_proposal(model, "2026-09-14")
        qs = proposal_to_quickstatements(proposal, allow_unverified=True)
        if name == "  Amtlicher Bach  ":
            assert qs.startswith('CREATE\nLAST|Lde|"Amtlicher Bach"\n')
        else:
            assert qs == ""

@pytest.mark.parametrize("second_country,match,verified,expected,queried", [
    ("Q183", "interior", True, True, {"Q501", "Q502"}),
    ("Q39", "interior", True, False, {"Q501", "Q502"}),
    ("Q39", "boundary", True, False, set()),
    ("Q183", "interior", False, False, set()),
])
def test_new_tributary_country_is_evidenced_at_the_confluence(
    monkeypatch, second_country, match, verified, expected, queried
):
    from flussdiagramme import wikidata_import, wikidata_relations
    from flussdiagramme.wikidata_tributaries import _new_tributary_export

    model = model_with_tributaries()
    if verified:
        model.main_path = [9, 6, 1]
    model.branches[1].qa_flags = ["missing_side"]
    for area in model.branches[1].junction_areas:
        if area["category"] == "administrative":
            area["match"] = match
    calls = []

    def entities(qids, *, maxlag):
        calls.extend(qids)
        assert maxlag == 5
        countries = {"Q501": "Q183", "Q502": second_country}
        return {qid: {"id": qid, "claims": {"P17": [{
            "rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"value": {"id": countries[qid]}}},
        }]}} for qid in qids}

    monkeypatch.setattr(wikidata_import, "fetch_entities", entities)
    monkeypatch.setattr(wikidata_relations, "fetch_owners", lambda *args, **kwargs: {})
    lines, rows = _new_tributary_export(model, [None], osm_retrieved="2026-09-14",
                                      diagram_retrieved=None, site_url="https://flussdiagram.me/", maxlag=5)
    assert set(calls) == queried
    country_lines = [line for line in lines if line.startswith("LAST|P17|")]
    if expected:
        assert len(country_lines) == 1
        assert country_lines[0] == 'LAST|P17|Q183|S248|Q936|S402|"501"|S813|+2026-09-14T00:00:00Z/11'
        assert "Land an der Mündung (P17): Q183" in rows[0]["reason"]
    else:
        assert not country_lines

@pytest.mark.parametrize("existing", ["missing", "no_reference", "matching", "legacy_url", "different"])
def test_existing_tributary_country_uses_only_the_missing_osm_reference(monkeypatch, existing):
    from flussdiagramme import wikidata_import
    from flussdiagramme.wikidata_tributaries import existing_tributary_countries

    model = model_with_tributaries()
    model.main_path = [9, 6, 1]
    model.branches[1].wikidata_id = "Q301"
    def snak(value):
        return {"snaktype": "value", "datavalue": {"value": value}}

    area_entities = {qid: {"id": qid, "claims": {"P17": [
        {"rank": "normal", "mainsnak": snak({"id": "Q183"})},
    ]}} for qid in ("Q501", "Q502")}
    monkeypatch.setattr(wikidata_import, "fetch_entities", lambda ids, **kwargs: area_entities)
    claim = {"rank": "normal", "mainsnak": snak({"id": "Q39" if existing == "different" else "Q183"})}
    if existing in {"matching", "legacy_url"}:
        claim["references"] = [{"snaks": {
            "P248": [snak({"id": "Q936"})],
            "P813": [snak({"time": "+2026-01-01T00:00:00Z"})],
            **({"P402": [snak("502")]} if existing == "matching" else
               {"P854": [snak("https://www.openstreetmap.org/relation/501")]}),
        }}]
    entities = {"Q301": {"id": "Q301", "claims": {} if existing == "missing" else {"P17": [claim]}}}

    lines, rows = existing_tributary_countries([model], entities, osm_retrieved="2026-09-14")
    if existing in {"missing", "no_reference"}:
        assert lines == ['Q301|P17|Q183|S248|Q936|S402|"501"|S813|+2026-09-14T00:00:00Z/11']
        assert rows[0]["status"] == "ready"
    else:
        assert lines == []
        assert rows[0]["status"] == ("review" if existing == "different" else "existing")


def test_confirmed_tributary_exports_metadata_from_its_own_model_and_official_audit(tmp_path, monkeypatch):
    from flussdiagramme import wikidata_gkz, wikidata_new_metadata, wikidata_relations
    from flussdiagramme.wikidata_tributaries import _new_tributary_export

    model = model_with_tributaries()
    branch = model.branches[1]
    branch.junction_areas = []
    main_record = {'object_type': 'way', 'osm_id': 301, 'roles': ['main'],
                   'tags': {'name': 'Neuer Bach', 'ref:fgkz': '4822'}}
    model.metadata['osm_objects'][0]['tags'].update(main_record['tags'])
    child = RiverModel(wikidata_id='W301', name='Neuer Bach', source_node_id=21,
                       mouth_node_id=6, main_path=[6, 21], main_length_km=2.345,
                       metadata={'osm_objects': [
                           main_record,
                           {'object_type': 'node', 'osm_id': 21, 'tags': {'natural': 'spring', 'ele': '422.5'}},
                           {'object_type': 'node', 'osm_id': 6, 'tags': {'ele': '347'}},
                       ]})
    directory = tmp_path / 'rivers/W301'
    directory.mkdir(parents=True)
    (directory / 'river.json').write_text(json.dumps(child.as_dict()))
    (directory / 'W301.geojson').write_text(json.dumps({'features': [{
        'properties': {'feature_type': 'main_stem', 'river_id': 'W301', 'source_node_id': 21,
                       'mouth_node_id': 6, 'coordinate_order': 'source_to_mouth'},
        'geometry': {'type': 'LineString', 'coordinates': [[10.0, 51.0], [10.25, 51.5]]},
    }]}))
    official = {'source': {'name': 'NLWKN', 'url': wikidata_gkz.NLWKN,
                           'license': 'dl-de/by-2-0', 'retrieved': '2026-09-10'},
                'features': [{'properties': {'objectid': 42, 'gkz': '4822', 'gwz': '4822',
                                             'gew_name': 'Neuer Bach'}}]}
    candidate = wikidata_gkz.build_candidates(official, {**child.as_dict(), 'wikidata_id': None}, '4822')[0]
    (tmp_path / 'catchments-report.json').write_text(json.dumps(
        {'schema_version': 1, 'gkz_candidates': [{**candidate, 'river_id': 'W301'}]}))
    monkeypatch.setattr(wikidata_relations, 'fetch_owners', lambda *args, **kwargs: {})
    monkeypatch.setattr(wikidata_new_metadata, 'fetch_code_owners', lambda codes: {})
    options = dict(osm_retrieved='2026-09-14', diagram_retrieved='2026-09-15',
                   site_url='https://flussdiagram.me/', dist=tmp_path)
    lines, _ = _new_tributary_export(model, [None], **options)
    assert 'LAST|P625|@51.0/10.0|P518|Q7376362|S248|Q936|S11693|"21"|S813|+2026-09-14T00:00:00Z/11' in lines
    assert 'LAST|P2044|+422.5U11573|P518|Q7376362|S248|Q936|S11693|"21"|S813|+2026-09-14T00:00:00Z/11' in lines
    assert any(line.startswith('LAST|P403|Q100|') and '|P2044|+347.0U11573|' in line for line in lines)
    assert 'LAST|P2043|+2.35U828224|S854|"https://flussdiagram.me/#osm=way%2F301"|S813|+2026-09-15T00:00:00Z/11' in lines
    assert any(line.startswith('LAST|P3866|"4822"|S854|') and '2026-09-10' in line for line in lines)

    child.metadata['qa_findings'] = [{'severity': 'error', 'code': 'missing_mouth_receiver'}]
    (directory / 'river.json').write_text(json.dumps(child.as_dict()))
    monkeypatch.setattr(wikidata_new_metadata, 'fetch_code_owners', lambda codes: {'4822': {'Q999'}})
    lines, _ = _new_tributary_export(model, [None], **options)
    assert not any(line.startswith(('LAST|P2043|', 'LAST|P2044|', 'LAST|P3866|')) or
                   '|P518|Q7376362|' in line or '|P2044|' in line for line in lines)


def test_new_item_exports_both_descriptions_without_changing_label():
    model = model_with_tributaries()
    model.name = 'Rhein'
    entities = {'Q100': {'id': 'Q100', 'claims': {},
                         'labels': {'en': {'language': 'en', 'value': 'Rhine'}}}}
    proposal = build_import_proposal(model, '2026-09-29', entities=entities,
                                     include_existing=False)
    lines = proposal_to_quickstatements(proposal, allow_unverified=True).splitlines()
    assert 'LAST|Lde|"Neuer Bach"' in lines
    assert 'LAST|Dde|"linker Nebenfluss des Rheins"' in lines
    assert 'LAST|Den|"left tributary of the Rhine"' in lines
    assert 'LAST|Len|"Neuer Bach"' not in lines


def test_existing_country_follows_unambiguous_administrative_parent_even_for_canal(monkeypatch):
    from flussdiagramme import wikidata_import
    from flussdiagramme.wikidata_tributaries import existing_tributary_countries

    model = model_with_tributaries()
    model.main_path = [9, 6, 1]
    branch = model.branches[1]
    branch.wikidata_id = 'Q301'
    branch.waterway_type = 'canal'
    branch.qa_flags = ['unknown_side']
    branch.junction_areas = [branch.junction_areas[0]]

    def claim(qid):
        return {'rank': 'normal', 'mainsnak': {
            'snaktype': 'value', 'datavalue': {'value': {'id': qid}}}}

    areas = {
        'Q501': {'id': 'Q501', 'claims': {'P131': [claim('Q503')]}},
        'Q503': {'id': 'Q503', 'claims': {'P17': [claim('Q183')]}},
    }
    monkeypatch.setattr(wikidata_import, 'fetch_entities', lambda ids, **kwargs: {qid: areas[qid] for qid in ids})
    entities = {'Q301': {'id': 'Q301', 'claims': {}}}
    lines, rows = existing_tributary_countries([model], entities, osm_retrieved='2026-09-14')
    assert lines == ['Q301|P17|Q183|S248|Q936|S402|"501"|S813|+2026-09-14T00:00:00Z/11']
    assert rows[0]['status'] == 'ready'

    areas['Q501']['claims']['P131'].append(claim('Q504'))
    lines, rows = existing_tributary_countries([model], entities, osm_retrieved='2026-09-14')
    assert not lines
    assert rows[0]['status'] == 'review'
    assert 'Kein eindeutig ableitbarer Staat' in rows[0]['reason']
