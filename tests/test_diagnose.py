import json

from flussdiagramme.diagnose import diagnose, main


CATALOGUE = {"features": [{"properties": {
    "wikidata_id": "Q1", "osm_relation_ids": [123], "osm_way_ids": [456],
    "geometry_complete": True,
}}]}
MANIFEST = {"rivers": [{"wikidata_id": "Q1", "name": "Testfluss"}]}


def test_identifies_build_stage_by_qid_and_osm_id():
    ok = {"rivers": [{"wikidata_id": "Q1", "status": "ok"}]}
    assert diagnose(ok, CATALOGUE, MANIFEST, osm_relation_id=123)["status"] == "rendered"
    assert diagnose(ok, CATALOGUE, MANIFEST, osm_way_id=999)["status"] == "not_in_catalogue"
    assert diagnose(ok, CATALOGUE, MANIFEST, wikidata_id="Q2")["status"] == "not_in_catalogue"
    assert diagnose({"rivers": []}, CATALOGUE, MANIFEST, wikidata_id="Q1")["status"] == "not_selected"
    assert diagnose(ok, CATALOGUE, {"rivers": []}, wikidata_id="Q1")["status"] == "missing_manifest_entry"
    failed = {"rivers": [{"wikidata_id": "Q1", "status": "error", "error_type": "ValueError", "message": "bad network"}]}
    result = diagnose(failed, CATALOGUE, MANIFEST, osm_way_id=456)
    assert result["status"] == "render_failed"
    assert result["detail"] == "bad network"


def test_cli_reads_existing_build_without_rendering(tmp_path, capsys):
    for name, content in (("build-report.json", {"rivers": []}),
                          ("catalogue.geojson", CATALOGUE), ("manifest.json", MANIFEST)):
        (tmp_path / name).write_text(json.dumps(content), encoding="utf-8")
    assert main(["--output-dir", str(tmp_path), "--osm-relation-id", "123"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "not_selected"


def test_connection_can_be_rendered_inside_another_river(tmp_path):
    geojson = {"features": [{"properties": {
        "feature_type": "diagram_object", "kind": "transfer",
        "label": "Eckergraben", "osm_relation_ids": [15704005],
    }}]}
    (tmp_path / "ecker.geojson").write_text(json.dumps(geojson), encoding="utf-8")
    manifest = {"rivers": [{"wikidata_id": "Q1281562", "name": "Ecker",
                            "artifacts": {"geojson": "ecker.geojson"}}]}
    result = diagnose({"rivers": []}, {"features": []}, manifest,
                      output_dir=tmp_path, osm_relation_id=15704005)
    assert result["status"] == "rendered_as_branch"
    assert result["diagrams"][0]["wikidata_id"] == "Q1281562"
