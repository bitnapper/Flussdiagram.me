import json
from pathlib import Path
import runpy


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "compact-build-json.py"


def test_compaction_preserves_strings_across_read_boundaries(tmp_path):
    compact_file = runpy.run_path(str(SCRIPT))["compact_file"]
    value = {"text": " " * (1024 * 1024) + '\\" quoted \\n', "pairs": [[1, 2], [3, 4]]}
    path = tmp_path / "catalogue.geojson"
    path.write_text(json.dumps(value, indent=2), encoding="utf-8")
    before = path.stat().st_size
    saved = compact_file(path)
    assert saved > 0
    assert path.stat().st_size == before - saved
    assert json.loads(path.read_text(encoding="utf-8")) == value
    assert compact_file(path) == 0
