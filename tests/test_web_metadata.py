import json
import shutil
import subprocess
from pathlib import Path

import pytest

from riverfahrplan.resources import default_web_dir


METADATA_JS = default_web_dir() / "metadata.js"
NODE = shutil.which("node")


def _run_node(source):
    completed = subprocess.run(
        [NODE, "-e", source],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(completed.stdout)


@pytest.mark.skipif(NODE is None, reason="Node.js is not available")
def test_metadata_helpers_compare_names_conservatively():
    module = json.dumps(str(METADATA_JS))
    result = _run_node(
        f"""
        require({module});
        const api = globalThis.RIVERFAHRPLAN_METADATA;
        const languages = api.preferredLanguages(["de-DE", "pl"], "de");
        const osm = api.osmNames([{{
          object_type: "relation",
          osm_id: 1,
          tags: {{ name: "Zillier-Bach", alt_name: "Altfluss; Alter Fluss" }}
        }}]);
        const wikidata = [
          {{ value: "Zillierbach", kind: "label", language: "de" }},
          {{ value: "Neufluss", kind: "alias", language: "de" }}
        ];
        console.log(JSON.stringify({{
          languages,
          osmValues: osm.map((entry) => entry.value),
          statuses: api.compareNames(osm, wikidata).map((group) => group.status)
        }}));
        """
    )

    assert result == {
        "languages": ["de-de", "de", "pl", "en"],
        "osmValues": ["Zillier-Bach", "Altfluss", "Alter Fluss"],
        "statuses": ["variant", "osm_only", "osm_only", "wikidata_only"],
    }


@pytest.mark.skipif(NODE is None, reason="Node.js is not available")
def test_metadata_client_caches_inflight_requests_and_allows_retry():
    module = json.dumps(str(METADATA_JS))
    result = _run_node(
        f"""
        require({module});
        const api = globalThis.RIVERFAHRPLAN_METADATA;
        let calls = 0;
        let fail = true;
        const fetchImpl = async () => {{
          calls += 1;
          if (fail) {{
            throw new Error("offline");
          }}
          return {{
            ok: true,
            json: async () => ({{
              entities: {{
                Q1: {{
                  lastrevid: 42,
                  labels: {{ de: {{ value: "Testfluss" }} }},
                  aliases: {{}},
                  claims: {{}},
                  sitelinks: {{}}
                }}
              }}
            }})
          }};
        }};
        const client = api.createClient({{
          endpoint: "https://www.wikidata.org/w/api.php",
          languages: ["de", "en"],
          fetchImpl
        }});
        (async () => {{
          try {{
            await client.load("Q1");
          }} catch (error) {{}}
          fail = false;
          const first = client.load("Q1");
          const second = client.load("Q1");
          const data = await first;
          console.log(JSON.stringify({{
            calls,
            samePromise: first === second,
            revision: data.revision,
            label: data.names[0].value
          }}));
        }})().catch((error) => {{
          console.error(error);
          process.exit(1);
        }});
        """
    )

    assert result == {
        "calls": 2,
        "samePromise": True,
        "revision": 42,
        "label": "Testfluss",
    }
