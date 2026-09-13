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
          statuses: api.compareNames(osm, wikidata).map((group) => group.status),
          differences: api.differingNames(osm, wikidata)
        }}));
        """
    )

    assert result == {
        "languages": ["de-de", "de", "pl", "en"],
        "osmValues": ["Zillier-Bach", "Altfluss", "Alter Fluss"],
        "statuses": ["variant", "osm_only", "osm_only", "wikidata_only"],
        "differences": {
            "osm": ["Zillier-Bach", "Altfluss", "Alter Fluss"],
            "wikidata": ["Zillierbach", "Neufluss"],
        },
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


@pytest.mark.skipif(NODE is None, reason="Node.js is not available")
def test_metadata_client_normalises_length_source_and_mouth():
    module = json.dumps(str(METADATA_JS))
    result = _run_node(
        f"""
        require({module});
        const api = globalThis.RIVERFAHRPLAN_METADATA;
        let calls = 0;
        const fetchImpl = async (url) => {{
          calls += 1;
          const ids = url.searchParams.get("ids");
          if (ids === "Q1") {{
            return {{
              ok: true,
              json: async () => ({{
                entities: {{
                  Q1: {{
                    lastrevid: 43,
                    labels: {{ de: {{ value: "Testfluss" }} }},
                    aliases: {{}},
                    claims: {{
                      P2043: [{{
                        rank: "normal",
                        mainsnak: {{
                          snaktype: "value",
                          datavalue: {{ value: {{
                            amount: "+102.5",
                            unit: "http://www.wikidata.org/entity/Q828224"
                          }} }}
                        }}
                      }}],
                      P885: [{{
                        rank: "preferred",
                        mainsnak: {{
                          snaktype: "value",
                          datavalue: {{ value: {{ id: "Q2" }} }}
                        }}
                      }}],
                      P403: [{{
                        rank: "normal",
                        mainsnak: {{
                          snaktype: "value",
                          datavalue: {{ value: {{ id: "Q3" }} }}
                        }}
                      }}],
                      P18: [{{
                        rank: "normal",
                        mainsnak: {{
                          snaktype: "value",
                          datavalue: {{ value: "Testfluss.jpg" }}
                        }}
                      }}],
                      P3866: [{{
                        rank: "normal",
                        mainsnak: {{
                          snaktype: "value",
                          datavalue: {{ value: "123456" }}
                        }}
                      }}]
                    }},
                    sitelinks: {{}}
                  }}
                }}
              }})
            }};
          }}
          return {{
            ok: true,
            json: async () => ({{
              entities: {{
                Q2: {{ labels: {{ de: {{ value: "Testquelle" }} }} }},
                Q3: {{ labels: {{ de: {{ value: "Testsee" }} }} }}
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
          const data = await client.load("Q1");
          console.log(JSON.stringify({{
            calls,
            lengths: data.facts.lengths,
            sources: data.facts.sources,
            mouths: data.facts.mouths,
            images: data.facts.images,
            waterbodyIds: data.facts.waterbodyIds,
            close: api.compareLength(100, data.facts.lengths),
            different: api.compareLength(80, data.facts.lengths).status,
            sourceMatch: api.compareEntityIds(["Q2"], data.facts.sources),
            mouthMismatch: api.compareEntityIds(["Q4"], data.facts.mouths)
          }}));
        }})().catch((error) => {{
          console.error(error);
          process.exit(1);
        }});
        """
    )

    assert result == {
        "calls": 2,
        "lengths": [
            {"amount": 102.5, "unitQid": "Q828224", "kilometres": 102.5}
        ],
        "sources": [{"qid": "Q2", "label": "Testquelle"}],
        "mouths": [{"qid": "Q3", "label": "Testsee"}],
        "images": ["Testfluss.jpg"],
        "waterbodyIds": ["123456"],
        "close": {
            "status": "close",
            "differencePercent": 2.5,
            "wikidataKilometres": 102.5,
        },
        "different": "different",
        "sourceMatch": "exact",
        "mouthMismatch": "different",
    }
