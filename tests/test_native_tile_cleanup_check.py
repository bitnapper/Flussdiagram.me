"""The cleanup diagnostic must catch remnants appearing after a successful write."""
from contextlib import nullcontext
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
spec = importlib.util.spec_from_file_location("tile_cleanup_check", ROOT / "scripts/check-native-tile-cleanup.py")
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)


@pytest.fixture
def setup(tmp_path, monkeypatch):
    for name in ("catalogue", "manifest", "worker"):
        (tmp_path / name).write_text("{}")
    monkeypatch.setattr(check, "RustWorkerSession", lambda command: nullcontext())
    def publish(catalogue, manifest, output, **kwargs):
        output.mkdir(parents=True)
        (output / "catalogue-tiles").mkdir()
        (output / "catalogue-tiles/a.geojson").write_bytes(b"tile")
        (output / "web-index.json").write_bytes(b"index")
    monkeypatch.setattr(check, "write_web_catalogue", publish)
    args = ["run", "--catalogue", str(tmp_path / "catalogue"), "--manifest", str(tmp_path / "manifest"),
            "--rust-command", str(tmp_path / "worker"), "--output-root", str(tmp_path / "output"),
            "--report", str(tmp_path / "report.json")]
    return args, publish, tmp_path / "report.json"


def test_clean_repeated_writes_have_stable_artifacts(setup):
    args, _, path = setup
    assert check.main(args) == 0
    report = json.loads(path.read_text())
    assert len(report["runs"]) == 3
    assert len(report["reference_artifacts"]) == 2
    assert all(run["completed"] for run in report["runs"])
    assert check.main(["inspect", "--report", str(path)]) == 0


def test_previous_output_is_rechecked_after_next_write(setup, monkeypatch):
    args, publish, path = setup
    outputs = []
    def late_remnant(catalogue, manifest, output, **kwargs):
        publish(catalogue, manifest, output, **kwargs)
        if outputs:
            stage = outputs[-1] / ".flussdiagramme-tiles-late/catalogue-tiles"
            stage.mkdir(parents=True)
            (stage / "a.geojson").write_bytes(b"tile")
        outputs.append(output)
    monkeypatch.setattr(check, "write_web_catalogue", late_remnant)
    assert check.main(args) == 1
    report = json.loads(path.read_text())
    assert not report["observations"][0]["outputs"][0]["temporary_directories"]
    remnant = report["observations"][1]["outputs"][0]["temporary_directories"][0]
    assert remnant["files"][0]["matches_published"] is True


def test_later_inspection_finds_new_nonmatching_remnant(setup):
    args, _, path = setup
    assert check.main(args) == 0
    report = json.loads(path.read_text())
    output = Path(report["runs"][0]["output"])
    stage = output / ".flussdiagramme-tiles-later/catalogue-tiles"
    stage.mkdir(parents=True)
    (stage / "a.geojson").write_bytes(b"different")
    assert check.main(["inspect", "--report", str(path)]) == 1
    record = json.loads(path.read_text())["observations"][-1]["outputs"][0]
    assert record["temporary_directories"][0]["files"][0]["matches_published"] is False
    assert not record["artifact_differences"]


def test_later_inspection_detects_changed_published_file(setup):
    args, _, path = setup
    assert check.main(args) == 0
    report = json.loads(path.read_text())
    (Path(report["runs"][0]["output"]) / "web-index.json").write_bytes(b"corrupt")
    assert check.main(["inspect", "--report", str(path)]) == 1
    assert json.loads(path.read_text())["observations"][-1]["outputs"][0]["artifact_differences"] == ["web-index.json"]


def test_operation_failure_keeps_a_readable_report(setup, monkeypatch):
    args, _, path = setup
    def fail(*args, **kwargs):
        raise ValueError("worker failure")
    monkeypatch.setattr(check, "write_web_catalogue", fail)
    assert check.main(args) == 2
    report = json.loads(path.read_text())
    assert report["errors"] == [{"type": "ValueError", "message": "worker failure"}]
    assert report["runs"][0]["completed"] is False


def test_existing_report_is_preserved(setup):
    args, _, path = setup
    path.write_bytes(b"keep")
    with pytest.raises(SystemExit) as error:
        check.main(args)
    assert error.value.code == 2
    assert path.read_bytes() == b"keep"


def test_worker_close_is_a_separate_observation_boundary(setup, monkeypatch):
    from contextlib import contextmanager
    args, _, path = setup
    @contextmanager
    def session(command):
        yield None
        report = json.loads(path.read_text())
        (Path(report["runs"][0]["output"]) / ".flussdiagramme-tiles-close").mkdir()
    monkeypatch.setattr(check, "RustWorkerSession", session)
    assert check.main(args) == 1
    report = json.loads(path.read_text())
    at_close = next(s for s in report["observations"] if s["stage"].startswith("after-worker-close:"))
    assert at_close["outputs"][0]["temporary_directories"] == [
        {"path": ".flussdiagramme-tiles-close", "files": []}]


@pytest.mark.parametrize("content", [b"not JSON", b"[]", b'{"schema_version":2}'])
def test_invalid_inspection_report_is_preserved(tmp_path, content):
    path = tmp_path / "invalid.json"
    path.write_bytes(content)
    with pytest.raises(SystemExit) as error:
        check.main(["inspect", "--report", str(path)])
    assert error.value.code == 2
    assert path.read_bytes() == content
