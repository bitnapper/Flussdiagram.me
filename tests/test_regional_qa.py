import argparse
import json
from io import BytesIO
from pathlib import Path
import subprocess
import sys
import threading

import pytest

from riverfahrplan.catalogue import build_catalogue
from riverfahrplan.graph import build_graph
from riverfahrplan.hydrology import build_river_model
from riverfahrplan.osm import OsmDataset, OsmNode, OsmWay, OsmRelation
from riverfahrplan.pipeline import load_dataset_file, process
from riverfahrplan.pbf import (
    OSMIUM_FILTER_EXPRESSIONS,
    REGIONAL_FILTER_EXPRESSIONS,
    load_pbf_dataset,
    osmium_filter_command,
)
from riverfahrplan.query_loader import QueryLoader
from riverfahrplan.qa import collect_osm_qa_findings, collect_structural_qa_findings
from riverfahrplan.regional import (
    RegionalDatasetIndex,
    _QuietStatus,
    _format_duration,
    _parse_jobs,
    _resolve_jobs,
    _slowest_rivers,
    build_regional_site,
    make_parser,
)
from riverfahrplan.resources import default_query_dir, default_web_dir
from riverfahrplan.svg_renderer import render_svg

FIXTURE = Path(__file__).parent / "fixtures" / "simple_river.json"
QUERY_DIR = default_query_dir()
WEB_DIR = default_web_dir()
REGIONAL_SITE_SCRIPT = (
    Path(__file__).parents[1] / "scripts" / "build-regional-site.sh"
)


def test_osm_dataset_merges_streamed_osm_xml():
    dataset = load_dataset_file(FIXTURE)
    dataset.nodes.clear()
    dataset.ways.clear()
    dataset.relations.clear()
    dataset.merge_xml(BytesIO(b"""<?xml version='1.0' encoding='UTF-8'?>
<osm version='0.6'>
  <node id='1' lat='51.0' lon='10.0'><tag k='name' v='Quelle'/></node>
  <node id='2' lat='50.9' lon='10.1'/>
  <way id='10'><nd ref='1'/><nd ref='2'/><tag k='waterway' v='river'/></way>
  <relation id='20'>
    <member type='way' ref='10' role='main_stream'/>
    <tag k='type' v='waterway'/><tag k='wikidata' v='QXML'/>
  </relation>
</osm>"""))

    assert dataset.nodes[1].tags == {"name": "Quelle"}
    assert dataset.ways[10].node_ids == [1, 2]
    assert dataset.ways[10].tags == {"waterway": "river"}
    assert dataset.relations[20].members == [
        {"type": "way", "ref": 10, "role": "main_stream"}
    ]


def test_pbf_adapter_streams_osmium_output_into_catalogue(tmp_path):
    pbf_path = tmp_path / "region.osm.pbf"
    pbf_path.write_bytes(b"placeholder")
    fake_osmium = tmp_path / "osmium"
    fake_osmium.write_text(
        """#!/usr/bin/env python3
print(\"\"\"<osm version='0.6'>
<node id='1' lat='51.0' lon='10.0'/>
<node id='2' lat='50.9' lon='10.1'/>
<way id='10'><nd ref='1'/><nd ref='2'/><tag k='waterway' v='river'/></way>
<relation id='20'><member type='way' ref='10' role='main_stream'/>
<tag k='type' v='waterway'/><tag k='waterway' v='river'/>
<tag k='name' v='XML River'/><tag k='wikidata' v='QXML'/></relation>
</osm>\"\"\")
""",
        encoding="utf-8",
    )
    fake_osmium.chmod(0o755)

    dataset = load_pbf_dataset(pbf_path, fake_osmium)
    catalogue = build_catalogue(dataset)

    assert catalogue["features"][0]["properties"]["wikidata_id"] == "QXML"
    assert catalogue["features"][0]["properties"]["geometry_complete"] is True
    command = osmium_filter_command(pbf_path, fake_osmium)
    assert command[-len(OSMIUM_FILTER_EXPRESSIONS):] == list(OSMIUM_FILTER_EXPRESSIONS)
    assert command[1:3] == ["tags-filter", "--no-progress"]


def test_pbf_adapter_reports_missing_osmium(tmp_path):
    pbf_path = tmp_path / "region.osm.pbf"
    pbf_path.write_bytes(b"placeholder")

    with pytest.raises(OSError, match="osmium executable not found"):
        load_pbf_dataset(pbf_path, tmp_path / "missing-osmium")


def test_regional_pbf_filter_loads_analysis_objects():
    command = osmium_filter_command(
        Path("region.osm.pbf"),
        expressions=REGIONAL_FILTER_EXPRESSIONS,
    )

    assert command[-len(REGIONAL_FILTER_EXPRESSIONS):] == list(
        REGIONAL_FILTER_EXPRESSIONS
    )
    assert "w/waterway" in command
    assert "n/man_made=mineshaft" in command
    assert "n/waterway=waterfall" in command
    assert "n/barrier=weir" in command
    assert "n/natural=spring" in command
    assert "n/ford" in command
    assert "wr/natural=water" in command
    assert "w/barrier=weir,dam" in command
    assert "r/barrier=weir,dam" in command


def test_structure_relation_is_one_event_and_not_a_catalogue_river(tmp_path):
    dataset = load_dataset_file(FIXTURE)
    dataset.nodes[800] = OsmNode(800, 9.99, 50.005)
    dataset.nodes[801] = OsmNode(801, 10.01, 50.005)
    dataset.nodes[802] = OsmNode(802, 9.99, 50.006)
    dataset.nodes[803] = OsmNode(803, 10.01, 50.006)
    dataset.ways[810] = OsmWay(810, [800, 801], {"building": "yes"})
    dataset.ways[811] = OsmWay(811, [802, 803], {"barrier": "weir"})
    dataset.relations[820] = OsmRelation(
        820,
        {"type": "waterway", "waterway": "weir", "wikidata": "QWEIR", "name": "Sperrwerk"},
        [
            {"type": "way", "ref": 810, "role": "building"},
            {"type": "way", "ref": 811, "role": "wall"},
        ],
    )

    assert [feature["properties"]["wikidata_id"] for feature in build_catalogue(dataset)["features"] if feature["properties"]["wikidata_id"]] == ["QTEST"]
    assert not any(finding.wikidata_id == "QWEIR" for finding in collect_structural_qa_findings(dataset))
    subset = RegionalDatasetIndex(dataset).subset_for("QTEST")
    assert 820 in subset.relations
    assert {810, 811} <= subset.ways.keys()
    model = build_river_model(subset, build_graph(subset, "QTEST"), "QTEST")
    structures = [event for event in model.events if event.kind == "weir" and event.osm_id in {811, 820}]
    assert len(structures) == 1
    assert structures[0].object_type == "relation"
    assert structures[0].osm_id == 820
    assert structures[0].label == "Sperrwerk"
    assert structures[0].match_method == "geometric_intersection"
    svg_path = tmp_path / "structure.svg"
    render_svg(model, svg_path, debug=True)
    svg = svg_path.read_text(encoding="utf-8")
    assert 'id="event-symbol-relation-820"' in svg
    assert 'href="https://www.openstreetmap.org/relation/820"' in svg


def test_structure_relation_without_crossing_is_not_projected():
    dataset = load_dataset_file(FIXTURE)
    dataset.nodes[800] = OsmNode(800, 10.1, 50.005)
    dataset.nodes[801] = OsmNode(801, 10.2, 50.005)
    dataset.ways[810] = OsmWay(810, [800, 801], {"building": "yes"})
    dataset.relations[820] = OsmRelation(
        820, {"waterway": "security_lock", "wikidata": "QWEIR"},
        [{"type": "way", "ref": 810, "role": "building"}],
    )
    model = build_river_model(dataset, build_graph(dataset, "QTEST"), "QTEST")
    assert not any(event.osm_id == 820 for event in model.events)
    assert all(feature["properties"]["wikidata_id"] != "QWEIR" for feature in build_catalogue(dataset)["features"])


def test_regional_index_excludes_unconnected_waterways():
    dataset = load_dataset_file(FIXTURE)
    dataset.nodes[9991] = OsmNode(9991, 12.0, 52.0)
    dataset.nodes[9992] = OsmNode(9992, 12.1, 52.1)
    dataset.ways[999] = OsmWay(
        999,
        [9991, 9992],
        {"waterway": "stream", "name": "Unconnected"},
    )

    subset = RegionalDatasetIndex(dataset).subset_for("QTEST")

    assert 100 in subset.ways
    assert 999 not in subset.ways
    assert 9991 not in subset.nodes


def test_regional_index_keeps_member_way_shafts_and_underground_sections():
    dataset = load_dataset_file(FIXTURE)
    dataset.nodes[50] = OsmNode(
        50,
        10.001,
        50.015,
        {
            "man_made": "mineshaft",
            "mineshaft_type": "air",
            "disused": "yes",
        },
    )
    dataset.ways[100].node_ids.insert(1, 50)
    dataset.ways[100].tags["tunnel"] = "yes"

    subset = RegionalDatasetIndex(dataset).subset_for("QTEST")
    model = build_river_model(subset, build_graph(subset, "QTEST"), "QTEST")

    assert subset.nodes[50].tags["mineshaft_type"] == "air"
    assert any(
        event.osm_id == 50 and event.kind == "air_shaft"
        for event in model.events
    )
    assert model.metadata["underground_main_sections"]


def test_raw_and_regional_paths_have_same_network_feature_semantics():
    dataset = load_dataset_file(FIXTURE)
    dataset.nodes[50] = OsmNode(
        50,
        10.0,
        50.015,
        {"man_made": "mineshaft", "mineshaft_type": "air", "disused": "yes"},
    )
    dataset.nodes[51] = OsmNode(
        51,
        10.0,
        50.017,
        {"man_made": "mineshaft", "mineshaft_type": "access"},
    )
    dataset.ways[100].node_ids[1:1] = [51, 50]

    direct = build_river_model(dataset, build_graph(dataset, "QTEST"), "QTEST")
    subset = RegionalDatasetIndex(dataset).subset_for("QTEST")
    regional = build_river_model(subset, build_graph(subset, "QTEST"), "QTEST")

    def semantics(model):
        return sorted(
            (event.osm_id, event.kind, round(event.km, 6))
            for event in model.events
            if event.osm_id in {50, 51}
        )

    assert semantics(direct) == semantics(regional)
    assert {(event.osm_id, event.kind) for event in direct.events} >= {
        (50, "air_shaft"),
        (51, "mine_shaft"),
    }


def test_osm_only_render_failures_include_main_way_diagnostics(tmp_path):
    dataset = load_dataset_file(FIXTURE)
    dataset.ways[200].node_ids = [991, 992]
    dataset.ways[401] = OsmWay(401, [4, 5], {"waterway": "weir"})
    dataset.relations[901] = OsmRelation(
        901, {"type": "waterway", "waterway": "stream", "name": "Ghost"},
        [{"type": "way", "ref": 401, "role": "main_stream"}],
    )
    report = build_regional_site(
        dataset, tmp_path / "dist", WEB_DIR,
        wikidata_ids=["R901", "W200"], jobs=1,
    )
    failures = {item["wikidata_id"]: item for item in report["rivers"]}
    assert report["summary"]["failed_rivers"] == 2
    assert failures["R901"]["diagnostics"]["selected_main_way_count"] == 1
    assert failures["R901"]["diagnostics"]["unsupported_way_count"] == 1
    assert failures["R901"]["diagnostics"]["relations"][0]["member_roles"] == {
        "way:main_stream": 1,
    }
    assert failures["W200"]["diagnostics"]["missing_node_count"] == 2
    assert failures["W200"]["diagnostics"]["usable_edge_count"] == 0
    assert any(
        finding["wikidata_id"] == "R901"
        and finding["code"] == "unsupported_main_waterway_type"
        for finding in report["qa"]["findings"]
    )


def test_quiet_status_animates_only_in_a_terminal():
    class Terminal:
        def __init__(self):
            self.parts = []
            self.wrote = threading.Event()

        def isatty(self):
            return True

        def write(self, value):
            self.parts.append(value)
            self.wrote.set()

        def flush(self):
            pass

    terminal = Terminal()
    status = _QuietStatus(terminal)
    status.set_phase("Abschluss: Manifest erstellen …")
    status.start()
    assert terminal.wrote.wait(timeout=1)
    status.stop()
    assert any(part.startswith("\rBuild läuft") for part in terminal.parts)
    assert any("Abschluss: Manifest erstellen" in part for part in terminal.parts)
    assert terminal.parts[-1] == "\r\033[K"
    assert status.worker is None


def test_regional_quiet_cli_prints_summary_without_river_logs(tmp_path, monkeypatch, capsys):
    import riverfahrplan.regional as regional

    def load_fixture(_path, _osmium, expressions):
        if expressions == regional.REGIONAL_FILTER_EXPRESSIONS:
            return load_dataset_file(FIXTURE)
        return OsmDataset()

    monkeypatch.setattr(regional, "load_pbf_dataset", load_fixture)
    monkeypatch.setattr(sys, "argv", [
        "riverfahrplan-regional-build", "--build-engine", "python", "--quiet", "--jobs", "1",
        "--pbf-input", "region.osm.pbf", "--wikidata-id", "QTEST",
        "--output", str(tmp_path / "dist"),
    ])
    assert regional.main() == 0
    output = capsys.readouterr()
    assert "Starte Regional-Build:" in output.out
    assert "Fertig: 1 neu gebaut, 0 wiederverwendet, 0 Fehler, 1 verarbeitet" in output.out
    assert "Gesamtzeit:" in output.out
    assert "Langsamste Gewässer:" in output.out
    assert "Testfluss (QTEST)" in output.out
    assert "Graph: baue" not in output.out
    assert "Build läuft" not in output.err  # Kein animiertes Log ohne TTY.


def test_regional_build_writes_partial_static_site_and_report(tmp_path):
    dataset = load_dataset_file(FIXTURE)
    output_dir = tmp_path / "dist"
    messages = []

    report = build_regional_site(
        dataset,
        output_dir,
        WEB_DIR,
        wikidata_ids=["QTEST", "QMISSING"],
        source_names=["fixture.osm.pbf"],
        region_bbox=(9.9, 49.9, 10.1, 50.1),
        progress=messages.append,
    )

    assert report["summary"] == {
        "catalogue_rivers": 3,
        "requested_rivers": 2,
        "rendered_rivers": 1,
        "newly_rendered_rivers": 1,
        "reused_rivers": 0,
        "failed_rivers": 1,
        "incomplete_catalogue_geometries": 0,
    }
    assert report["sources"] == ["fixture.osm.pbf"]
    assert report["schema_version"] == 2
    assert report["selection"] == {
        "region_bbox": [9.9, 49.9, 10.1, 50.1],
        "source_catalogue_rivers": 3,
    }
    assert report["qa"] == {
        "summary": {"findings": 0, "errors": 0, "warnings": 0},
        "findings": [],
    }
    assert [result["status"] for result in report["rivers"]] == ["error", "ok"]
    assert (output_dir / "manifest.json").is_file()
    assert (output_dir / "catalogue.geojson").is_file()
    assert (output_dir / "build-report.json").is_file()
    metrics = json.loads((output_dir / "build-metrics.json").read_text())
    assert metrics["schema_version"] == 2
    assert metrics["pbf_load_seconds"] is None
    assert metrics["total_run_seconds"] == metrics["total_build_seconds"]
    assert set(metrics) >= {"catalogue_seconds", "structural_qa_seconds",
                             "index_seconds", "rivers_seconds",
                             "finalization_seconds", "total_build_seconds",
                             "parent_peak_rss_mib"}
    assert [item["wikidata_id"] for item in metrics["rivers"]] == ["QMISSING", "QTEST"]
    assert all(
        set(item) >= {
            "wikidata_id", "name", "status", "preparation_seconds",
            "render_seconds", "seconds", "worker_process_peak_rss_mib",
            "phase_seconds",
        }
        for item in metrics["rivers"]
    )
    successful = next(item for item in metrics["rivers"] if item["status"] == "ok")
    assert set(successful["phase_seconds"]) == {
        "graph_seconds", "model_and_qa_seconds", "data_export_seconds",
        "svg_seconds", "model_stages_seconds",
        "metadata_seconds", "qa_seconds",
    }
    assert set(successful["phase_seconds"]["model_stages_seconds"]) == {
        "relation_index_seconds", "main_path_seconds",
        "waterbodies_and_passages_seconds", "events_and_crossings_seconds",
        "mouth_receiver_seconds", "source_waterbody_seconds", "passages_seconds",
        "side_networks_seconds", "branch_classification_seconds",
        "side_features_seconds", "source_and_finalize_seconds",
    }
    assert all(value >= 0 for key, value in successful["phase_seconds"].items()
               if key != "model_stages_seconds")
    subphases = successful["phase_seconds"]["model_stages_seconds"]
    assert abs(subphases["waterbodies_and_passages_seconds"] - sum(
        subphases[key] for key in (
            "mouth_receiver_seconds", "source_waterbody_seconds", "passages_seconds"
        )
    )) <= 0.003
    assert [item["wikidata_id"] for item in metrics["slowest_rivers"]] == [
        item["wikidata_id"]
        for item in sorted(
            metrics["rivers"],
            key=lambda item: (-item["seconds"], item["wikidata_id"]),
        )
    ]
    assert sum(message.startswith("  Fertig:") for message in messages) == 1
    assert sum(message.startswith("  Fehlgeschlagen:") for message in messages) == 1
    assert any(message.startswith("Gesamtzeit: ") for message in messages)
    assert "Langsamste Gewässer:" in messages
    assert (output_dir / "index.html").is_file()
    assert (output_dir / "vendor" / "leaflet.js").is_file()
    case_dir = output_dir / "rivers" / "QTEST"
    assert (case_dir / "river.json").is_file()
    assert (case_dir / "QTEST.geojson").is_file()
    assert (case_dir / "QTEST.svg").is_file()
    assert not (case_dir / "QTEST-embedded.svg").exists()
    assert 'data-embedded="true"' in (case_dir / "QTEST.svg").read_text()
    assert not (case_dir / "QTEST-standalone.svg").exists()
    manifest = json.loads((output_dir / "manifest.json").read_text())
    assert manifest["rivers"][0]["wikidata_id"] == "QTEST"
    catalogue = json.loads((output_dir / "catalogue.geojson").read_text())
    assert catalogue["region_bbox"] == [9.9, 49.9, 10.1, 50.1]
    assert catalogue["features"][0]["properties"]["diagram_available"] is True


def test_standalone_svg_is_optional_and_old_pair_is_migrated_on_resume(tmp_path):
    dataset = load_dataset_file(FIXTURE)
    output = tmp_path / "dist"
    build_regional_site(dataset, output, WEB_DIR, wikidata_ids=["QTEST"],
                        standalone_svg=True)
    case = output / "rivers" / "QTEST"
    web = case / "QTEST.svg"
    export = case / "QTEST-standalone.svg"
    assert 'data-embedded="false"' in export.read_text()
    assert 'data-embedded="true"' in web.read_text()
    assert 'data-waterway-link-mode="standalone"' in export.read_text()
    assert json.loads((output / "manifest.json").read_text())["rivers"][0]["artifacts"]["standalone_svg"].endswith("-standalone.svg")

    web.replace(case / "QTEST-embedded.svg")
    export.replace(web)  # simulate an existing build from the old layout
    report = build_regional_site(dataset, output, WEB_DIR, wikidata_ids=["QTEST"],
                                 resume=True)
    assert report["summary"]["rendered_rivers"] == 1
    assert not (case / "QTEST-embedded.svg").exists()
    assert not export.exists()
    assert 'data-embedded="true"' in web.read_text()
    assert "standalone_svg" not in json.loads((output / "manifest.json").read_text())["rivers"][0]["artifacts"]


def test_regional_parallel_build_matches_serial_artifacts(tmp_path):
    dataset = load_dataset_file(FIXTURE)
    other = json.loads(FIXTURE.read_text(encoding="utf-8"))
    for element in other["elements"]:
        element["id"] += 1000
        if element["type"] == "way":
            element["nodes"] = [node_id + 1000 for node_id in element["nodes"]]
        if element["type"] == "relation":
            for member in element["members"]:
                member["ref"] += 1000
        if element.get("tags", {}).get("wikidata") == "QTEST":
            element["tags"]["wikidata"] = "QSECOND"
    dataset.merge_json(other)
    serial_dir = tmp_path / "serial"
    parallel_dir = tmp_path / "parallel"
    options = {"wikidata_ids": ["QTEST", "QSECOND", "QMISSING"]}
    serial = build_regional_site(dataset, serial_dir, WEB_DIR, jobs=1, **options)
    parallel = build_regional_site(dataset, parallel_dir, WEB_DIR, jobs=2, **options)
    assert {k:v for k,v in serial.items() if k != "slowest_phase"} == {k:v for k,v in parallel.items() if k != "slowest_phase"}
    assert serial["summary"]["rendered_rivers"] == 2
    assert serial["summary"]["failed_rivers"] == 1
    for path in serial_dir.rglob("*"):
        if path.is_file() and path.name not in {"build-metrics.json", "build-metrics-details.json.gz", "build-report.json"}:
            assert path.read_bytes() == (parallel_dir / path.relative_to(serial_dir)).read_bytes()
    metrics = json.loads((parallel_dir / "build-metrics.json").read_text())
    assert metrics["jobs"] == 2
    assert metrics["jobs_requested"] == 2
    assert metrics["job_limits"] == {"mode": "explicit", "requested": 2}
    assert [item["wikidata_id"] for item in metrics["rivers"]] == [
        "QMISSING", "QSECOND", "QTEST",
    ]
    assert all(item["seconds"] >= 0 for item in metrics["rivers"])
    with pytest.raises(ValueError, match="jobs"):
        build_regional_site(dataset, tmp_path / "invalid", WEB_DIR, jobs=0)


def test_slowest_rivers_are_limited_and_deterministic():
    rivers = [
        {
            "wikidata_id": qid,
            "name": f"River {qid}",
            "status": "ok",
            "seconds": seconds,
        }
        for qid, seconds in (
            ("Q6", 1.0), ("Q5", 2.0), ("Q4", 3.0),
            ("Q3", 4.0), ("Q2", 5.0), ("Q1", 5.0),
        )
    ]

    assert [item["wikidata_id"] for item in _slowest_rivers(rivers)] == [
        "Q1", "Q2", "Q3", "Q4", "Q5",
    ]
    assert _format_duration(4.125) == "4.125 s"
    assert _format_duration(65.25) == "1 min 5.2 s"
    assert _format_duration(3725.25) == "1 h 2 min 5.2 s"


def test_auto_jobs_are_bounded_by_memory_cpu_and_tasks(monkeypatch):
    monkeypatch.setattr("riverfahrplan.regional.os.cpu_count", lambda: 16)
    jobs, limits = _resolve_jobs(
        "auto", task_count=20, available_memory_mib=2048,
        worker_memory_mib=512,
    )
    assert jobs == 2
    assert limits["memory_limit"] == 2
    assert limits["hard_limit"] == 4

    jobs, limits = _resolve_jobs(
        "auto", task_count=2, available_memory_mib=None,
    )
    assert jobs == 2
    assert limits["memory_limit"] is None


def test_available_memory_honours_cgroup_limit(tmp_path):
    from riverfahrplan.regional import _available_memory_mib

    meminfo = tmp_path / "meminfo"
    meminfo.write_text("MemAvailable: 8388608 kB\n", encoding="ascii")
    cgroup = tmp_path / "cgroup"
    cgroup.mkdir()
    (cgroup / "memory.max").write_text(str(2 * 1024 ** 3), encoding="ascii")
    (cgroup / "memory.current").write_text(str(512 * 1024 ** 2), encoding="ascii")
    assert _available_memory_mib(meminfo, cgroup) == 1536


def test_auto_jobs_are_recorded_in_build_metrics(tmp_path, monkeypatch):
    monkeypatch.setattr("riverfahrplan.regional.os.cpu_count", lambda: 8)
    dataset = load_dataset_file(FIXTURE)
    output_dir = tmp_path / "auto"
    build_regional_site(
        dataset, output_dir, WEB_DIR, jobs="auto",
        available_memory_mib=1536,
    )
    metrics = json.loads((output_dir / "build-metrics.json").read_text())
    assert metrics["jobs"] == 1
    assert metrics["jobs_requested"] == "auto"
    assert metrics["job_limits"]["memory_limit"] == 1
    assert metrics["job_limits"]["available_memory_mib"] == 1536


def test_jobs_cli_accepts_auto_and_positive_numbers():
    assert _parse_jobs("auto") == "auto"
    assert _parse_jobs("3") == 3
    with pytest.raises(argparse.ArgumentTypeError):
        _parse_jobs("0")
    with pytest.raises(argparse.ArgumentTypeError):
        _parse_jobs("many")
    action = next(action for action in make_parser()._actions
                  if action.dest == "jobs")
    assert action.default == "auto"


def test_regional_site_script_builds_deployable_directory():
    subprocess.run(["bash", "-n", REGIONAL_SITE_SCRIPT], check=True)
    script = REGIONAL_SITE_SCRIPT.read_text(encoding="utf-8")
    assert '--pbf-input "$pbf_input"' in script
    assert "--pbf-input OTHER.osm.pbf" in script
    assert '--manifest "$output_dir/manifest.json"' in script
    assert '--output "$output_dir/catalogue.geojson"' in script
    assert "web_runner=" in script
    assert '"${web_runner[@]}" "$output_dir"' in script


def test_connected_waterways_expands_collected_objects():
    query = QueryLoader(QUERY_DIR).render(
        "connected_waterways.overpass",
        WIKIDATA_ID="Q445057",
    )
    assert 'rel(bw.direct_waterways)["type"="waterway"]' in query
    assert "way(r.waterway_relations)->.relation_member_waterways;" not in query
    assert "way(bn.waterway_nodes_2)" in query
    assert ".waterway_relations out body;" in query
    assert "  .water_relations;\n);\n(._;>;);\nout body;" in query


def test_feature_query_loads_linear_features_and_water_areas():
    query = QueryLoader(QUERY_DIR).render(
        "features.overpass",
        WIKIDATA_ID="Q445057",
    )
    assert 'way(bn.main_nodes)["waterway"~"^(weir|dam|rapids)$"]' in query
    assert 'way(bn.main_nodes)["barrier"~"^(weir|dam)$"]' in query
    assert 'way(bn.main_nodes)["natural"="water"]' in query
    assert 'rel(bw.features)["type"="multipolygon"]["natural"="water"]' in query
    assert ".main_nodes is_in->.containing_areas;" in query
    assert 'way(pivot.containing_areas)["natural"="water"]' in query
    assert 'way(bn.water_boundary_nodes)["waterway"~"^(weir|dam)$"]' in query
    assert 'node.main_nodes["man_made"="mineshaft"]' in query
    assert 'node(r.river_relations)["man_made"="mineshaft"]' in query
    assert 'node.main_nodes["waterway"="waterfall"]' in query
    assert 'node.main_nodes["barrier"="weir"]' in query
    assert 'node.main_nodes["ford"]' in query
    assert 'node.main_nodes["name"]' in query
    assert 'node(r.river_relations)["waterway"="waterfall"]' not in query
    assert "mineshaft_type" not in query
    assert ".containing_waters;" in query
    assert ".water_boundary_features;" in query
    assert "(._;>;);\nout body;" in query


def test_side_stream_relation_query_is_targeted():
    query = QueryLoader(QUERY_DIR).render(
        "side_stream_relations.overpass",
        RELATION_IDS="901,902",
    )
    assert "relation(id:901,902)" in query
    assert "relation(id:0)->.transfer_candidates" in query
    assert "way(r.selected)" in query
    assert "way(bn.transfer_nodes)" in query


def test_osm_qa_finds_clear_main_relation_topology_errors(tmp_path):
    elements = [
        {"type": "node", "id": 1, "lon": 10.0, "lat": 50.00},
        {"type": "node", "id": 2, "lon": 10.0, "lat": 50.01},
        {"type": "node", "id": 3, "lon": 10.0, "lat": 50.02},
        {"type": "node", "id": 4, "lon": 10.0, "lat": 50.03},
        {"type": "node", "id": 10, "lon": 11.0, "lat": 51.00},
        {"type": "node", "id": 11, "lon": 11.0, "lat": 51.001},
        {"type": "way", "id": 100, "nodes": [4, 3], "tags": {"waterway": "river"}},
        # This middle segment is ordered upstream while its neighbours point
        # downstream, so the relation still supplies an unambiguous mouth.
        {"type": "way", "id": 101, "nodes": [2, 3], "tags": {"waterway": "river"}},
        {"type": "way", "id": 102, "nodes": [2, 1], "tags": {"waterway": "river"}},
        {"type": "way", "id": 200, "nodes": [10, 11, 9999], "tags": {"waterway": "river"}},
        {
            "type": "relation",
            "id": 900,
            "tags": {
                "type": "waterway",
                "waterway": "river",
                "wikidata": "QQA",
                "name": "QA-Fluss",
            },
            "members": [
                {"type": "way", "ref": 100, "role": "main_stream"},
                {"type": "way", "ref": 101, "role": "main_stream"},
                {"type": "way", "ref": 102, "role": "main_stream"},
                {"type": "way", "ref": 200, "role": "main_stream"},
                {"type": "way", "ref": 100, "role": "main_stream"},
                {"type": "way", "ref": 999, "role": "main_stream"},
            ],
        },
    ]
    fixture = tmp_path / "qa-errors.json"
    fixture.write_text(json.dumps({"elements": elements}), encoding="utf-8")
    dataset = load_dataset_file(fixture)
    result = build_graph(dataset, "QQA")
    model = build_river_model(dataset, result, "QQA")
    findings = collect_osm_qa_findings(dataset, result, model)
    codes = {finding.code for finding in findings}

    assert "missing_main_relation_members" in codes
    assert "duplicate_main_relation_members" in codes
    assert "missing_main_way_nodes" in codes
    assert "disconnected_main_relation" in codes
    assert "reversed_main_way" in codes

    messages = []
    process(
        "QQA",
        dataset,
        tmp_path / "qa-river.json",
        tmp_path / "qa.svg",
        progress=messages.append,
    )
    assert any(
        message.startswith("QA-Hinweis [disconnected_main_relation]:")
        for message in messages
    )
    river_json = json.loads(
        (tmp_path / "qa-river.json").read_text(encoding="utf-8")
    )
    stored_findings = river_json["metadata"]["qa_findings"]
    assert {finding["code"] for finding in stored_findings} >= {
        "missing_main_relation_members",
        "duplicate_main_relation_members",
        "missing_main_way_nodes",
        "disconnected_main_relation",
        "reversed_main_way",
    }
    reversed_way = next(
        finding
        for finding in stored_findings
        if finding["code"] == "reversed_main_way"
    )
    assert reversed_way["wikidata_id"] == "QQA"
    assert reversed_way["object_type"] == "way"
    assert isinstance(reversed_way["osm_id"], int)


def test_osm_qa_reports_named_waterway_without_wikidata(tmp_path):
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    next(
        element
        for element in data["elements"]
        if element["type"] == "way" and element["id"] == 200
    )["tags"]["name"] = "Schmidtstalbach"
    data["elements"].append(
        {
            "type": "relation",
            "id": 19145558,
            "tags": {
                "type": "waterway",
                "waterway": "stream",
                "name": "Schmidtstalbach",
            },
            "members": [{"type": "way", "ref": 200, "role": ""}],
        }
    )
    fixture = tmp_path / "schmidtstalbach.json"
    fixture.write_text(json.dumps(data), encoding="utf-8")
    dataset = load_dataset_file(fixture)
    result = build_graph(dataset, "QTEST")
    model = build_river_model(dataset, result, "QTEST")

    findings = collect_osm_qa_findings(dataset, result, model)
    candidates = [
        finding
        for finding in findings
        if finding.code == "named_waterway_without_wikidata"
    ]
    schmidtstalbach = [
        finding for finding in candidates if "Schmidtstalbach" in finding.message
    ]
    assert len(schmidtstalbach) == 1
    assert "OSM-Relation 19145558" in schmidtstalbach[0].message

    dataset.ways[200].tags["wikidata"] = "Q123456"
    findings = collect_osm_qa_findings(dataset, result, model)
    assert not any(
        finding.code == "named_waterway_without_wikidata"
        and "Schmidtstalbach" in finding.message
        for finding in findings
    )


def test_structural_qa_reports_relation_without_main_stream(tmp_path):
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    relation = next(
        element
        for element in data["elements"]
        if element["type"] == "relation" and element["id"] == 900
    )
    relation["members"][0]["role"] = "side_stream"
    fixture = tmp_path / "only-side-stream.json"
    fixture.write_text(json.dumps(data), encoding="utf-8")
    dataset = load_dataset_file(fixture)

    findings = collect_structural_qa_findings(dataset, {"QTEST"})

    assert len(findings) == 1
    assert findings[0].as_dict() == {
        "code": "waterway_relation_without_main_stream",
        "severity": "error",
        "message": (
            "OSM-Relation 900 besitzt 1 Nebenlauf-Way-Mitglieder "
            "(1 side_stream), aber keinen Hauptlauf mit leerer Rolle oder "
            "role=main_stream"
        ),
        "wikidata_id": "QTEST",
        "object_type": "relation",
        "osm_id": 900,
        "details": {
            "main_way_members": 0,
            "side_way_members": 1,
            "member_roles": {"side_stream": 1},
        },
    }


def test_structural_qa_reports_member_integrity_problems(tmp_path):
    elements = [
        {"type": "node", "id": 1, "lon": 10.0, "lat": 50.0},
        {"type": "node", "id": 2, "lon": 10.0, "lat": 50.01},
        {
            "type": "way",
            "id": 100,
            "nodes": [2, 1],
            "tags": {"waterway": "river"},
        },
        {
            "type": "way",
            "id": 101,
            "nodes": [2, 999],
            "tags": {"highway": "service"},
        },
        {
            "type": "way",
            "id": 102,
            "nodes": [2, 1],
            "tags": {"waterway": "stream"},
        },
        {
            "type": "relation",
            "id": 900,
            "tags": {
                "type": "waterway",
                "waterway": "river",
                "wikidata": "QQA",
                "name": "QA-Fluss",
            },
            "members": [
                {"type": "way", "ref": 100, "role": "main_stream"},
                {"type": "way", "ref": 100, "role": "main_stream"},
                {"type": "way", "ref": 101, "role": "main_stream"},
                {"type": "way", "ref": 102, "role": "mystery"},
                {"type": "way", "ref": 999, "role": "side_stream"},
            ],
        },
    ]
    fixture = tmp_path / "structural-errors.json"
    fixture.write_text(json.dumps({"elements": elements}), encoding="utf-8")
    dataset = load_dataset_file(fixture)

    findings = collect_structural_qa_findings(dataset, {"QQA"})
    codes = {finding.code for finding in findings}

    assert codes == {
        "duplicate_main_relation_members",
        "missing_main_relation_members",
        "missing_main_way_nodes",
        "unknown_waterway_member_role",
        "unsupported_main_waterway_type",
    }


def test_regional_report_keeps_preflight_finding_for_failed_river(tmp_path):
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    relation = next(
        element
        for element in data["elements"]
        if element["type"] == "relation" and element["id"] == 900
    )
    relation["members"][0]["role"] = "side_stream"
    fixture = tmp_path / "failed-side-stream.json"
    fixture.write_text(json.dumps(data), encoding="utf-8")
    dataset = load_dataset_file(fixture)

    report = build_regional_site(
        dataset,
        tmp_path / "dist",
        WEB_DIR,
        wikidata_ids=["QTEST"],
    )

    assert report["summary"]["rendered_rivers"] == 0
    assert report["summary"]["failed_rivers"] == 1
    assert report["rivers"][0]["message"] == "No main-river edges were found"
    assert report["qa"]["summary"] == {
        "findings": 1,
        "errors": 1,
        "warnings": 0,
    }
    assert report["qa"]["findings"][0]["code"] == (
        "waterway_relation_without_main_stream"
    )


def test_finalization_progress_precedes_the_blocking_operations(tmp_path, monkeypatch):
    import riverfahrplan.regional as regional
    messages = []
    clock = [0.0]
    monkeypatch.setattr(regional.time, 'perf_counter', lambda: clock[0])
    expected = {
        'save_state': 'Abschluss: Cache-Status und Datei-Prüfsummen schreiben',
        'write_manifest': 'Abschluss: Manifest erstellen',
        'write_catalogue': 'Abschluss: Gewässerkatalog und Geometrien erstellen',
        'publish_connected_waterbodies': 'Abschluss: Verbundene stehende Gewässer und Kreisdiagramme aufbereiten',
        'write_web_catalogue': 'Abschluss: Web-Index und Katalogkacheln erstellen',
        'prepare_web_site': 'Abschluss: Website und SEO-Seiten erstellen',
        'write_build_metrics': 'Abschluss: Laufzeitdaten und komprimierte Details schreiben',
    }
    costs = {'save_state': 1, 'write_manifest': 2, 'write_catalogue': 3,
             'publish_connected_waterbodies': 6, 'write_web_catalogue': 4,
             'prepare_web_site': 5, 'write_build_metrics': 7}
    called = []
    for name, phase in expected.items():
        original = getattr(regional, name)
        def checked(*args, _original=original, _name=name, _phase=phase, **kwargs):
            assert messages[-1].startswith(_phase), (messages[-1], _phase)
            called.append(_name)
            result = _original(*args, **kwargs)
            clock[0] += costs[_name]
            return result
        monkeypatch.setattr(regional, name, checked)
    original_index = regional.AreaIndex
    class CheckedAreaIndex(original_index):
        def __init__(self, dataset):
            assert messages[-1].startswith('Abschluss: Bereichsmetadaten zuordnen')
            super().__init__(dataset)
    monkeypatch.setattr(regional, 'AreaIndex', CheckedAreaIndex)
    report = regional.build_regional_site(
        load_dataset_file(FIXTURE), tmp_path/'dist', WEB_DIR,
        wikidata_ids=['QTEST'], jobs=1, boundary_dataset=OsmDataset(),
        progress=messages.append,
    )
    assert report['summary']['rendered_rivers'] == 1
    assert called == list(expected)
    metrics = json.loads((tmp_path/'dist'/'build-metrics.json').read_text())
    assert {key: metrics[key] for key in (
        'cache_state_seconds', 'manifest_seconds', 'catalogue_geometry_seconds',
        'connected_waterbodies_seconds', 'web_catalogue_seconds', 'web_site_seconds',
        'finalization_seconds',
    )} == {
        'cache_state_seconds': 1, 'manifest_seconds': 2, 'catalogue_geometry_seconds': 3,
        'connected_waterbodies_seconds': 6, 'web_catalogue_seconds': 4,
        'web_site_seconds': 5, 'finalization_seconds': 21,
    }
    assert 'Abschluss: Bereichsmetadaten 1/1 Gewässer' in messages
    assert 'Abschluss: Cache-Status 1/1 Gewässer' in messages
    starts = [m for m in messages if m.startswith('Abschluss:')]
    assert starts[0].startswith('Abschluss: Gewässerverarbeitung beendet')
    assert starts.index('Abschluss: Build-Report schreiben …') < starts.index(
        'Abschluss: Laufzeitdaten und komprimierte Details schreiben …')
