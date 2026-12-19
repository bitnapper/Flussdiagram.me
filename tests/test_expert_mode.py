import json
import shutil
import subprocess

import pytest

from flussdiagramme.resources import default_web_dir


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js unavailable")
def test_expert_mode_preserves_hash_and_builds_safe_edit_links():
    scripts = default_web_dir()
    code = """
      const ids = require(process.argv[1]);
      const editor = require(process.argv[2]);
      console.log(JSON.stringify({
        selected: ids.wikidataHash("Q1", "#osm=relation%2F100&expert=yes"),
        overview: ids.hashWithoutRiver("#wikidata=Q1&expert=yes"),
        query: ids.optionEnabled("?expert=true", "#wikidata=Q1", "expert"),
        hash: ids.optionEnabled("", "#wikidata=Q1&expert=YES", "expert"),
        disabled: ids.optionEnabled("?expert=1", "", "expert"),
        web: editor.webEditUrl({object_type: "relation", osm_id: 456}),
        josm: editor.josmRemoteUrl({object_type: "way", osm_id: 123}),
        invalid: editor.josmRemoteUrl({object_type: "way", osm_id: "../123"})
      }));
    """
    output = subprocess.check_output([
        "node", "-e", code,
        str(scripts / "river-ids.js"),
        str(scripts / "osm-editor.js"),
    ], text=True)
    assert json.loads(output) == {
        "selected": "wikidata=Q1&expert=yes",
        "overview": "expert=yes",
        "query": True,
        "hash": True,
        "disabled": False,
        "web": "https://www.openstreetmap.org/edit?relation=456",
        "josm": "http://127.0.0.1:8111/load_object?objects=w123",
        "invalid": None,
    }
