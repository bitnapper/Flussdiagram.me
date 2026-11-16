"""Native manifest file validation, LAWA metadata, paths and exact export bytes."""
import json
from pathlib import Path
import shutil
import subprocess
import pytest
from riverfahrplan import manifest
from riverfahrplan.pipeline import load_dataset_file, process
from test_passage_nodes_rust import fixtures

worker = fixtures.worker


def complete(root, identity="QTEST", folder="Fluss Straße"):
    dataset = load_dataset_file(fixtures.ROOT / "tests/fixtures/simple_river.json")
    if identity != "QTEST":
        for obj in list(dataset.ways.values()) + list(dataset.relations.values()):
            if obj.tags.get("wikidata") == "QTEST": obj.tags["wikidata"] = identity
    case = root / folder
    process(identity, dataset, case / "river.json", case / (identity + ".svg"),
            geojson_path=case / (identity + ".geojson"), embedded=True)
    return case


@pytest.mark.parametrize("case", ["base", "standalone", "lawa", "duplicate_way", "missing_optional", "osm_identity", "mouth_way", "backslash", "float_schema"])
@pytest.mark.parametrize("backend", ["rust", "compare"])
def test_manifest_entry_and_file_bytes(case, backend, worker, tmp_path):
    root = tmp_path
    directory = complete(root, folder="literal\\folder" if case == "backslash" else "Fluss Straße")
    model_path = directory / "river.json"
    model = json.loads(model_path.read_text())
    geo_path = directory / "QTEST.geojson"
    geo = json.loads(geo_path.read_text())
    if case == "standalone": shutil.copyfile(directory / "QTEST.svg", directory / "QTEST-standalone.svg")
    if case == "lawa":
        model["metadata"]["osm_objects"] += [
            {"object_type": "way", "osm_id": 100, "roles": ["main"], "tags": {"ref:fgkz": " 123 ;  456;123;\u001c789\u001c"}},
            {"object_type": "relation", "osm_id": 900, "roles": ["main"], "tags": {"ref:fgkz": "456;Straße 🦦"}},
            {"object_type": "way", "osm_id": 999, "roles": ["branch"], "tags": {"ref:fgkz": "ignore"}}]
    if case == "duplicate_way": model["metadata"]["osm_objects"] *= 2
    if case == "lawa":
        model["mouth_receiver"] = {"name": "Große Aller"}
        model["metadata"]["osm_objects"] += [
            {
                "object_type": "way", "osm_id": 100, "roles": ["main"],
                "tags": {
                    "name": model["name"], "name:de": "Testbach",
                    "name:en": "Test Brook", "nickname": "Kurzbach",
                    "full_name": "Der Testbach", "short_name": "TB",
                    "alt_name": " Probebach ; Versuchsbach; Probebach ",
                    "old_name": "Alter Testbach", "official_name": "Amtlicher Testbach",
                    "loc_name": "Lokalbach", "reg_name": "Regionalbach",
                    "nat_name": "Landesbach", "int_name": "International Brook",
                    "name:source": "Messtischblatt", "name:de:source": "Karte",
                    "alt_name:source": "Archiv", "name:fr": "Ruisseau",
                },
            },
            {
                "object_type": "way", "osm_id": 998, "roles": ["branch"],
                "tags": {"alt_name": "Nebenbach"},
            },
        ]
    if case == "missing_optional":
        for key in ["main_length_km", "source_kind"]: model.pop(key, None)
        model.pop("metadata", None)
        geo["features"][0]["properties"].pop("osm_relation_ids", None)
    if case in {"osm_identity", "mouth_way"}:
        identity = "W100" if case == "mouth_way" else "R900"
        if case == "mouth_way":
            model["metadata"]["mouth_way_id"] = 100
        model["river_id"] = identity
        model["wikidata_id"] = None
        geo["features"][0]["properties"]["river_id"] = identity
        geo["features"][0]["properties"]["wikidata_id"] = None
        for suffix in ["svg", "geojson"]:
            (directory / ("QTEST." + suffix)).rename(directory / f"{identity}.{suffix}")
        geo_path = directory / f"{identity}.geojson"
    if case == "float_schema": geo["schema_version"] = 2.0
    model_path.write_text(json.dumps(model), encoding="utf-8")
    geo_path.write_text(json.dumps(geo), encoding="utf-8")
    expected = manifest.manifest_entry(directory, root)
    actual = manifest.manifest_entry(directory, root, backend=backend, rust_command=worker)
    if case == "lawa":
        assert expected["mouth_receiver_name"] == "Große Aller"
        assert expected["search_names"] == [
            "Alter Testbach", "Amtlicher Testbach", "Der Testbach",
            "International Brook", "Kurzbach", "Landesbach", "Lokalbach",
            "Probebach", "Regionalbach", "TB", "Test Brook", "Testbach", "Versuchsbach",
        ]
    if case == "mouth_way":
        assert expected["mouth_way_id"] == 100
    assert actual == expected
    assert json.dumps(actual, ensure_ascii=False) == json.dumps(expected, ensure_ascii=False)
    py_path, _ = manifest.write_manifest([directory], root / "python.json")
    rust_path, _ = manifest.write_manifest(iter([directory]), root / "rust.json", backend=backend, rust_command=worker)
    assert rust_path.read_bytes() == py_path.read_bytes()


@pytest.mark.parametrize("backend", ["rust", "compare"])
def test_collection_sort_and_empty_cases(backend, worker, tmp_path):
    first = complete(tmp_path, "QZZ", "z")
    second = complete(tmp_path, "QAA", "a")
    expected = manifest.build_manifest([first, second], tmp_path)
    actual = manifest.build_manifest(iter([first, second]), tmp_path, backend=backend, rust_command=worker)
    assert actual == expected and actual["rivers"][0]["wikidata_id"] == "QAA"
    assert manifest.build_manifest([], tmp_path / "missing", backend=backend, rust_command=worker)["rivers"] == []


@pytest.mark.parametrize("case,match", [("model", "River-JSON fehlt"), ("name", "ohne wikidata_id oder name"),
    ("svg", "Unvollständige Artefakte"), ("embedded", "nicht eingebettet"), ("schema", "Schemaversion"),
    ("main_type", "feature_type=main_stem"), ("object_type", "diagram_object_type"),
    ("identity_list", "als Liste"), ("identity_bad", "ungültige OSM-IDs"),
    ("identity_duplicate", "doppelte OSM-IDs"), ("identity_empty", "keine OSM-Identität"),
    ("bbox", "gültige bbox"), ("mismatch", "QID stimmt"), ("outside", "außerhalb"),
    ("duplicate", "mehrfach im Manifest"), ("late_marker", "nicht eingebettet")])
@pytest.mark.parametrize("backend", ["python", "rust"])
def test_rejects_incomplete_or_inconsistent_artifacts(case, match, backend, worker, tmp_path):
    directory = complete(tmp_path)
    model_path = directory / "river.json"; geo_path = directory / "QTEST.geojson"
    model = json.loads(model_path.read_text()); geo = json.loads(geo_path.read_text())
    if case == "name": model["name"] = ""
    if case == "schema": geo["schema_version"] = 3
    if case == "main_type": geo["features"][0]["properties"]["feature_type"] = "diagram_object"
    if case == "object_type": del geo["features"][1]["properties"]["diagram_object_type"]
    if case == "identity_list": geo["features"][1]["properties"]["osm_way_ids"] = None
    if case == "identity_bad": geo["features"][1]["properties"]["osm_node_ids"] = [True]
    if case == "identity_duplicate": geo["features"][1]["properties"]["osm_node_ids"] = [1, 1]
    if case == "identity_empty":
        for key in manifest.DIAGRAM_IDENTITY_KEYS: geo["features"][1]["properties"][key] = []
    if case == "bbox": geo["bbox"] = [1]
    if case == "mismatch": geo["features"][0]["properties"]["wikidata_id"] = "QOTHER"
    model_path.write_text(json.dumps(model)); geo_path.write_text(json.dumps(geo))
    if case == "model": model_path.unlink()
    if case == "svg": (directory / "QTEST.svg").unlink()
    if case == "embedded": (directory / "QTEST.svg").write_text("<svg/>")
    if case == "late_marker": (directory / "QTEST.svg").write_bytes(b"x"*(1024*1024)+b'data-embedded="true"')
    base = tmp_path / "other" if case == "outside" else tmp_path
    base.mkdir(exist_ok=True)
    cases = [directory, directory] if case == "duplicate" else [directory]
    with pytest.raises(ValueError, match=match):
        manifest.build_manifest(cases, base, backend=backend, rust_command=worker)


def test_native_reads_and_validates_without_python_helpers(worker, monkeypatch, tmp_path):
    directory = complete(tmp_path)
    expected = manifest.build_manifest([directory], tmp_path)
    def forbidden(*args, **kwargs): raise AssertionError("Python manifest algorithm executed")
    for name in ["manifest_entry_python", "build_manifest_python", "_read_json", "_relative_path", "_validate_river_geojson", "_validate_diagram_identities", "_main_osm_objects", "_lawa_ids"]:
        monkeypatch.setattr(manifest, name, forbidden)
    assert manifest.build_manifest([directory], tmp_path, backend="rust", rust_command=worker) == expected


def test_default_and_unknown_backends(tmp_path):
    directory = complete(tmp_path)
    assert manifest.manifest_entry(directory, tmp_path, rust_command="missing")
    with pytest.raises(ValueError, match="backend"):
        manifest.build_manifest([directory], tmp_path, backend="invalid")


@pytest.mark.parametrize("backend", ["python", "rust"])
def test_symlink_artifact_cannot_escape_base(backend, worker, tmp_path):
    root = tmp_path / "site"
    directory = complete(root)
    target = tmp_path / "outside.geojson"
    source = directory / "QTEST.geojson"
    source.rename(target)
    source.symlink_to(target)
    with pytest.raises(ValueError, match="außerhalb"):
        manifest.manifest_entry(directory, root, backend=backend, rust_command=worker)


def test_regional_native_manifest_and_incremental_reuse(worker, tmp_path):
    from riverfahrplan.regional import build_regional_site
    from riverfahrplan.resources import default_web_dir
    dataset = load_dataset_file(fixtures.ROOT / "tests/fixtures/simple_river.json")
    snapshots = []
    for backend in ["python", "rust"]:
        root = tmp_path / backend
        build_regional_site(dataset, root, default_web_dir(), wikidata_ids=["QTEST"],
                            manifest_backend=backend, rust_command=worker)
        content = (root / "manifest.json").read_bytes()
        report = build_regional_site(dataset, root, default_web_dir(), wikidata_ids=["QTEST"],
                                     incremental=True, manifest_backend=backend, rust_command=worker)
        assert (root / "manifest.json").read_bytes() == content
        assert report["summary"]["reused_rivers"] == 1
        snapshots.append(content)
    assert snapshots[0] == snapshots[1]


@pytest.mark.parametrize("backend", [[], ["--backend", "rust"], ["--backend", "compare"]])
def test_manifest_cli_native_backend(backend, worker, tmp_path, monkeypatch, capsys):
    from riverfahrplan import cli

    directory = complete(tmp_path)
    expected, _ = manifest.write_manifest([directory], tmp_path / "reference.json")
    output = tmp_path / "manifest.json"
    if backend != ["--backend", "compare"]:
        def forbidden(*args, **kwargs):
            pytest.fail("Python manifest algorithm executed")
        monkeypatch.setattr(manifest, "build_manifest_python", forbidden)
    worker_args = ["--rust-command", str(worker)]
    if not backend:
        monkeypatch.setattr(cli, "project_root", lambda: tmp_path)
        release = tmp_path / "rust/catalogue-geometry/target/release/riverfahrplan-catalogue-geometry"
        release.parent.mkdir(parents=True)
        release.symlink_to(Path(worker).resolve())
        worker_args = []
    assert manifest.main([str(directory), "--output", str(output), *worker_args, *backend]) == 0
    assert output.read_bytes() == expected.read_bytes()
    assert "1 Flüsse" in capsys.readouterr().out


def test_manifest_cli_missing_default_worker_preserves_output(tmp_path, monkeypatch, capsys):
    from riverfahrplan import cli

    monkeypatch.setattr(cli, "project_root", lambda: tmp_path)
    monkeypatch.setenv("PATH", str(tmp_path))
    output = tmp_path / "manifest.json"
    output.write_bytes(b"existing")
    assert manifest.main(["--output", str(output)]) == 1
    assert "--backend python" in capsys.readouterr().out
    assert output.read_bytes() == b"existing"

    assert manifest.main(["--output", str(output), "--backend", "python"]) == 0
    assert json.loads(output.read_bytes())["rivers"] == []


@pytest.mark.parametrize("corruption", ["schema", "fields", "artifacts", "escape", "generator", "order", "duplicate"])
def test_invalid_worker_responses(corruption, monkeypatch, tmp_path):
    from riverfahrplan import manifest_rust
    directory = complete(tmp_path)
    response = {"schema_version": 1, "manifest": manifest.build_manifest([directory], tmp_path)}
    value = response["manifest"]
    if corruption == "schema": response["schema_version"] = True
    if corruption == "fields": value["rivers"][0]["extra"] = 1
    if corruption == "artifacts": del value["rivers"][0]["artifacts"]["svg"]
    if corruption == "escape": value["rivers"][0]["artifacts"]["svg"] = "../outside.svg"
    if corruption == "generator": value["generator"]["version"] = "unknown"
    if corruption == "order":
        from copy import deepcopy
        other = deepcopy(value["rivers"][0]); other["wikidata_id"] = "QAAA"
        value["rivers"].append(other)
    if corruption == "duplicate": value["rivers"] *= 2
    def fake(command, flag, payload, timeout, *, decoder): return decoder(response)
    monkeypatch.setattr(manifest_rust, "_run", fake)
    with pytest.raises(ValueError):
        manifest.build_manifest([directory], tmp_path, backend="rust", rust_command="unused")


@pytest.mark.parametrize("corruption", ["schema", "mode", "entry_count", "extra"])
def test_invalid_worker_requests(corruption, worker, tmp_path):
    payload = {"schema_version": 48, "mode": "build", "case_dirs": [], "base_dir": str(tmp_path), "generator_version": "0.1.0"}
    if corruption == "schema": payload["schema_version"] = 47
    if corruption == "mode": payload["mode"] = "invalid"
    if corruption == "entry_count": payload["mode"] = "entry"
    if corruption == "extra": payload["extra"] = True
    result = subprocess.run([str(worker), "--manifest"], input=json.dumps(payload), text=True, capture_output=True)
    assert result.returncode != 0
