import json
from pathlib import Path
import subprocess
import sys


SCRIPT = Path(__file__).parents[1] / "scripts" / "audit-missing-members.py"


def test_missing_members_are_matched_against_each_source_pbf(tmp_path):
    pbfs = [tmp_path / "a.osm.pbf", tmp_path / "b.osm.pbf"]
    for pbf in pbfs:
        pbf.write_bytes(b"test")
    report = {
        "sources": [pbf.name for pbf in pbfs],
        "rivers": [
            {"wikidata_id": "Q1", "name": "River 1"},
            {"wikidata_id": "Q2", "name": "River 2"},
        ],
        "qa": {"findings": [
            {"code": "missing_main_relation_members", "wikidata_id": "Q1", "osm_id": 10,
             "details": {"members": [{"object_type": "way", "osm_id": 1},
                                      {"object_type": "way", "osm_id": 3}]}},
            {"code": "missing_main_relation_members", "wikidata_id": "Q2", "osm_id": 20,
             "details": {"members": [{"object_type": "way", "osm_id": 2},
                                      {"object_type": "node", "osm_id": 4}]}},
        ]},
    }
    report_path = tmp_path / "build-report.json"
    report_path.write_text(json.dumps(report), encoding="utf-8")
    fake_osmium = tmp_path / "osmium"
    fake_osmium.write_text(
        "#!/usr/bin/env python3\n"
        "import pathlib, sys\n"
        "wanted = set(pathlib.Path(sys.argv[sys.argv.index('-i') + 1]).read_text().split())\n"
        "available = {'a.osm.pbf': ['w1', 'n4', 'r10'], 'b.osm.pbf': ['w2', 'r20']}\n"
        "for osm_id in available[pathlib.Path(sys.argv[-1]).name]:\n"
        "    if osm_id in wanted: print(f'{osm_id} v1')\n"
        "sys.exit(1 if wanted - set(available[pathlib.Path(sys.argv[-1]).name]) else 0)\n",
        encoding="utf-8",
    )
    fake_osmium.chmod(0o755)
    output = tmp_path / "audit.json"
    command = [sys.executable, str(SCRIPT), "--report", str(report_path),
               "--osmium-command", str(fake_osmium), "--output", str(output)]
    for pbf in pbfs:
        command.extend(["--pbf-input", str(pbf)])

    result = subprocess.run(command, check=True, capture_output=True, text=True)
    audit = json.loads(output.read_text(encoding="utf-8"))

    assert audit["summary"] == {
        "affected_rivers": 2,
        "missing_members": 4,
        "present_in_source": 3,
        "absent_from_sources": 1,
        "rivers_with_present_members": 2,
        "control_relations_found": 2,
    }
    assert audit["rivers"][0]["present_in_source"] == {"w1": ["a.osm.pbf"]}
    assert audit["rivers"][0]["absent_from_sources"] == ["w3"]
    assert audit["rivers"][1]["present_in_source"] == {
        "n4": ["a.osm.pbf"], "w2": ["b.osm.pbf"]
    }
    assert "3 found in source PBFs" in result.stdout


def test_audit_rejects_pbf_names_that_do_not_match_build_report(tmp_path):
    report = tmp_path / "build-report.json"
    report.write_text(json.dumps({"sources": ["original.osm.pbf"], "qa": {"findings": []}}))
    wrong = tmp_path / "different.osm.pbf"
    wrong.write_bytes(b"test")
    output = tmp_path / "audit.json"

    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--report", str(report),
         "--pbf-input", str(wrong), "--output", str(output)],
        capture_output=True, text=True,
    )

    assert result.returncode == 1
    assert "do not match" in result.stderr
    assert not output.exists()


def test_getid_processing_error_is_not_classified_as_missing_ids(tmp_path):
    import runpy

    pbf = tmp_path / "source.osm.pbf"
    pbf.write_bytes(b"test")
    ids_file = tmp_path / "ids.txt"
    ids_file.write_text("w1\n", encoding="ascii")
    fake_osmium = tmp_path / "osmium"
    fake_osmium.write_text(
        "#!/usr/bin/env python3\nimport sys\n"
        "print('corrupt input', file=sys.stderr)\n"
        "sys.exit(1)\n",
        encoding="utf-8",
    )
    fake_osmium.chmod(0o755)

    script = runpy.run_path(str(SCRIPT), run_name="audit_test")
    import pytest
    with pytest.raises(RuntimeError, match="corrupt input"):
        script["find_in_pbf"](str(fake_osmium), pbf, ids_file, {"w1"})


def test_audit_rejects_zero_matches_without_a_positive_control(tmp_path):
    import runpy

    script = runpy.run_path(str(SCRIPT), run_name="audit_test")
    pbf = tmp_path / "source.osm.pbf"
    pbf.write_bytes(b"test")
    fake_osmium = tmp_path / "osmium"
    fake_osmium.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    fake_osmium.chmod(0o755)
    report = {
        "sources": [pbf.name],
        "qa": {"findings": [{"code": "missing_main_relation_members",
                             "wikidata_id": "Q1", "osm_id": 10,
                             "details": {"members": [{"object_type": "way", "osm_id": 1}]}}]},
    }

    import pytest
    with pytest.raises(RuntimeError, match="No known relation IDs"):
        script["audit"](report, [pbf], str(fake_osmium))
