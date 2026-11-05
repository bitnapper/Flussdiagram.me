import json
from pathlib import Path
import subprocess
import sys

import pytest

from riverfahrplan.cache import JsonCache
from riverfahrplan.cli import (
    default_cache_dir,
    default_svg_output,
    main,
    make_parser,
)
from riverfahrplan.graph import build_graph
from riverfahrplan.hydrology import build_river_model
from riverfahrplan.overpass import DEFAULT_ENDPOINTS
from riverfahrplan.pipeline import load_dataset_file, load_river_model_file
from riverfahrplan.query_loader import QueryLoader
from riverfahrplan.resources import default_query_dir
from riverfahrplan.svg_renderer import render_svg

FIXTURE = Path(__file__).parent / "fixtures" / "simple_river.json"
QUERY_DIR = default_query_dir()
TEST_SERIES_SCRIPT = Path(__file__).parents[1] / "scripts" / "render-test-series.sh"
WHEEL_SMOKE_SCRIPT = Path(__file__).parents[1] / "scripts" / "smoke-test-wheel.sh"
NGINX_CACHE_CONFIG = Path(__file__).parents[1] / "deploy" / "nginx-cache.conf"


def test_query_template(tmp_path):
    (tmp_path / "q.overpass").write_text("{{WIKIDATA_ID}}", encoding="utf-8")
    assert QueryLoader(tmp_path).render("q.overpass", WIKIDATA_ID="Q445057") == "Q445057"


def test_default_queries_are_packaged_resources():
    query = QueryLoader(QUERY_DIR).render(
        "main_river.overpass", WIKIDATA_ID="Q445057"
    )
    assert "Q445057" in query
    assert "{{WIKIDATA_ID}}" not in query


def test_development_cache_default_stays_in_checkout():
    assert default_cache_dir() == Path(__file__).parents[1] / "cache"


def test_render_test_series_script_is_valid_and_has_ten_cases():
    subprocess.run(["bash", "-n", TEST_SERIES_SCRIPT], check=True)
    script = TEST_SERIES_SCRIPT.read_text(encoding="utf-8")
    case_lines = [
        line
        for line in script.splitlines()
        if line
        and not line[0].isspace()
        and line.count("|") == 2
        and line.split("|", 2)[1].startswith("Q")
    ]
    assert len(case_lines) == 10
    assert "rehberger-graben|Q2138905|Rehberger Graben" in case_lines
    assert "sieberstollen|Q19921168|Sieberstollen" in case_lines
    assert "gruenhirscher-stollen|Q21707224|Grünhirscher Stollen" in case_lines
    assert 'runner=(uv run --project "$repo_root" riverfahrplan)' in script
    assert '"$repo_root/.venv/bin/riverfahrplan"' in script
    assert 'runner=(env "PYTHONPATH=$repo_root/src${PYTHONPATH:+:$PYTHONPATH}" riverfahrplan)' in script
    assert script.index("command -v uv") < script.index("command -v riverfahrplan")
    assert '--river-json-output "$case_dir/river.json"' in script
    assert '--osm-output "$case_dir/osm.json"' in script
    assert '--geojson-output "$case_dir/$wikidata_id.geojson"' in script
    assert 'manifest_runner=' in script
    assert 'catalogue_runner=' in script
    assert '--output "$output_dir/manifest.json"' in script
    assert 'manifest_case_dirs+=("$case_dir")' in script
    assert 'catalogue_osm_args+=(--osm-input "$case_dir/osm.json")' in script
    assert '--output "$output_dir/catalogue.geojson"' in script
    assert 'catalogue_args+=(--manifest "$output_dir/manifest.json")' in script
    assert "web_runner=" in script
    assert '"${web_runner[@]}" "$output_dir"' in script
    assert '--river-json-input "$case_dir/river.json"' in script
    assert '--svg-output "$case_dir/$wikidata_id-standalone.svg"' in script
    assert 'svg_path="$case_dir/$wikidata_id.svg"' in script
    assert '--svg-output "$svg_path"' in script
    assert 'embedded --embedded' in script
    assert 'unlinked --waterway-link-mode none' in script
    assert "$case_dir/$mode.json" not in script


def test_wheel_smoke_script_checks_installed_resources():
    subprocess.run(["bash", "-n", WHEEL_SMOKE_SCRIPT], check=True)
    script = WHEEL_SMOKE_SCRIPT.read_text(encoding="utf-8")
    assert "pip wheel --no-deps" in script
    assert 'pip install "${wheels[0]}"' in script
    assert "default_query_dir" in script
    assert "default_web_dir" in script
    assert "copy_web_assets" in script
    assert 'distribution("osm-river-fahrplan").entry_points' in script
    assert 'entry.group == "console_scripts"' in script
    assert 'app.css?v={versions["app.css"]}' in script
    assert "module_path.is_relative_to(repository)" in script
    assert "module_path.is_relative_to(environment)" in script


def test_nginx_cache_config_separates_versioned_assets_from_runtime_data():
    config = NGINX_CACHE_CONFIG.read_text(encoding="utf-8")
    assert "etag on;" in config
    assert "location = /config.js" in config
    assert "html|json|geojson|svg|xml" in config
    assert 'Cache-Control "no-cache"' in config
    assert "css|js|otf|ttf|woff2" in config
    assert 'Cache-Control "public, max-age=31536000, immutable"' in config


def test_cache_roundtrip(tmp_path):
    cache = JsonCache(tmp_path)
    data = {"elements": []}
    cache.save("Q1", "q", "abc", data)
    assert cache.load("Q1", "q", "abc") == data


def test_river_model_json_roundtrip_can_be_rendered_without_osm(tmp_path):
    dataset = load_dataset_file(FIXTURE)
    model = build_river_model(dataset, build_graph(dataset, "QTEST"), "QTEST")
    model_path = tmp_path / "river.json"
    model_path.write_text(
        json.dumps(model.as_dict(), ensure_ascii=False),
        encoding="utf-8",
    )

    restored = load_river_model_file(model_path)
    assert restored == model
    output = tmp_path / "debug.svg"
    render_svg(restored, output, debug=True)
    assert 'id="debug-card-layer"' in output.read_text(encoding="utf-8")


def test_overpass_api_de_is_first_endpoint():
    assert DEFAULT_ENDPOINTS[0] == "https://overpass-api.de/api/interpreter"


def test_cli_presentation_options_default_off():
    args = make_parser().parse_args(["QTEST"])
    assert not args.show_unnamed_tributaries
    assert not args.show_fish_passes
    assert not args.legend
    assert args.layout_preset == "compact"
    assert args.vertical_scale == "uniform"
    assert args.stylesheet is None
    assert args.stylesheet_reference is None
    assert args.geojson_output is None

    args = make_parser().parse_args(
        [
            "QTEST",
            "--show-unnamed-tributaries",
            "--show-fish-passes",
            "--legend",
            "--layout-preset",
            "wide",
            "--vertical-scale",
            "proportional",
            "--stylesheet",
            "custom.css",
        ]
    )
    assert args.show_unnamed_tributaries
    assert args.show_fish_passes
    assert args.legend
    assert args.layout_preset == "wide"
    assert args.vertical_scale == "proportional"
    assert args.stylesheet == Path("custom.css")
    assert args.stylesheet_reference is None

    referenced = make_parser().parse_args(
        ["QTEST", "--stylesheet-reference", "https://example.org/river.css"]
    )
    assert referenced.stylesheet is None
    assert referenced.stylesheet_reference == "https://example.org/river.css"

    with pytest.raises(SystemExit):
        make_parser().parse_args(
            [
                "QTEST",
                "--stylesheet",
                "custom.css",
                "--stylesheet-reference",
                "river.css",
            ]
        )


def test_cli_json_names_are_explicit_and_old_names_remain_aliases():
    explicit = make_parser().parse_args(
        [
            "QTEST",
            "--osm-input",
            "osm.json",
            "--osm-output",
            "merged-osm.json",
            "--river-json-output",
            "river.json",
            "--geojson-output",
            "river.geojson",
        ]
    )
    assert explicit.osm_input == Path("osm.json")
    assert explicit.osm_output == Path("merged-osm.json")
    assert explicit.river_json_output == Path("river.json")
    assert explicit.geojson_output == Path("river.geojson")

    legacy = make_parser().parse_args(
        [
            "QTEST",
            "--input-json",
            "osm.json",
            "--save-osm-json",
            "merged-osm.json",
            "--json-output",
            "river.json",
        ]
    )
    assert legacy.osm_input == explicit.osm_input
    assert legacy.osm_output == explicit.osm_output
    assert legacy.river_json_output == explicit.river_json_output

    rendered = make_parser().parse_args(
        ["--river-json-input", "river.json", "--svg-output", "debug.svg"]
    )
    assert rendered.river_json_input == Path("river.json")
    assert rendered.svg_output == Path("debug.svg")


def test_default_svg_names_use_wikidata_id_and_render_mode():
    assert default_svg_output("Q1234") == Path("Q1234.svg")
    assert default_svg_output("Q1234", debug=True) == Path("Q1234-debug.svg")
    assert default_svg_output("Q1234", embedded=True, link_mode="host") == Path(
        "Q1234-embedded.svg"
    )
    assert default_svg_output("Q1234", link_mode="none") == Path(
        "Q1234-unlinked.svg"
    )


def test_cli_uses_model_wikidata_id_for_default_svg_name(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "riverfahrplan",
            "--model-backend", "python",
            "QTEST",
            "--osm-input",
            str(FIXTURE),
            "--quiet",
        ],
    )
    assert main() == 0
    assert (tmp_path / "QTEST.svg").exists()
    assert (tmp_path / "river.json").exists()

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "riverfahrplan",
            "--model-backend", "python",
            "--river-json-input",
            "river.json",
            "--embedded",
            "--quiet",
        ],
    )
    assert main() == 0
    embedded = tmp_path / "QTEST-embedded.svg"
    assert embedded.exists()
    svg = embedded.read_text(encoding="utf-8")
    assert 'data-embedded="true"' in svg
    assert 'data-waterway-link-mode="host"' in svg
    assert 'id="river-title"' not in svg


def test_load_dataset_file_reports_progress():
    messages = []
    dataset = load_dataset_file(FIXTURE, progress=messages.append)
    assert dataset.nodes
    assert any("OSM-Rohdaten:" in message for message in messages)
