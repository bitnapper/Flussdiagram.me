import json
import shutil
import subprocess
from pathlib import Path

import pytest

from flussdiagramme.resources import default_web_dir


METADATA_JS = default_web_dir() / "metadata.js"
APP_JS = default_web_dir() / "app.js"
OSM_MAP_LINK_JS = default_web_dir() / "osm-map-link.js"
OSM_EDITOR_JS = default_web_dir() / "osm-editor.js"
RIVER_IDS_JS = default_web_dir() / "river-ids.js"
CONFIG_JS = default_web_dir() / "config.js"
PRIVACY_HTML = default_web_dir() / "datenschutz.html"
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
def test_debug_map_marks_main_stem_without_mouth_receiver_as_error():
    source = r'''
const assert = require('node:assert/strict');
const fs = require('node:fs'), vm = require('node:vm');
const app = fs.readFileSync(__APP__, 'utf8');
function extract(name) {
  const start = app.indexOf('  function ' + name + '(');
  return app.slice(start, app.indexOf('\n  function ', start + 10));
}
const context = {};
vm.createContext(context);
vm.runInContext(['featureIdentityKeys', 'findingIdentities', 'qaFeatures'].map(extract).join('\n'), context);
const stem = {properties: {feature_type: 'main_stem', mouth_node_id: 10}};
const branch = {properties: {feature_type: 'branch', osm_node_ids: [20]}};
const geometry = {features: [stem, branch]};
const problem = {code: 'missing_mouth_receiver', severity: 'error', object_type: 'node', osm_id: 10};
const features = context.qaFeatures(geometry, [problem]);
assert.equal(features.length, 1);
assert.equal(features[0].properties.feature_type, 'main_stem');
assert.equal(features[0].properties.qa_severity, 'error');
assert.equal(stem.properties.qa_severity, undefined);
assert.equal(context.qaFeatures(geometry, []).length, 0);
console.log(JSON.stringify(true));
'''
    assert _run_node(source.replace("__APP__", json.dumps(str(APP_JS)))) is True


@pytest.mark.skipif(NODE is None, reason="Node.js is not available")
def test_osm_only_river_hash_resolves_to_internal_diagram_id():
    module = json.dumps(str(RIVER_IDS_JS))
    result = _run_node(
        f"""
        const ids = require({module});
        const entries = [{{ river_id: "R15704005", wikidata_id: null,
          osm_relation_ids: [15704005] }}];
        const hash = ids.osmHash(15704005, "#wikidata=Q1&expert=yes");
        console.log(JSON.stringify({{ hash, match: ids.resolveHash(`#${{hash}}`, entries) }}));
        """
    )
    assert result == {
        "hash": "osm=relation%2F15704005&expert=yes",
        "match": {"status": "found", "qid": "R15704005"},
    }


@pytest.mark.skipif(NODE is None, reason="Node.js is not available")
def test_osm_only_way_hash_resolves_to_grouped_diagram():
    module = json.dumps(str(RIVER_IDS_JS))
    result = _run_node(
        f"""
        const ids = require({module});
        const entries = [{{ river_id: "W200", wikidata_id: null,
          osm_way_ids: [200, 201] }}];
        const hash = ids.osmHash(201, "#expert=yes", "way");
        console.log(JSON.stringify({{ hash, match: ids.resolveHash(`#${{hash}}`, entries) }}));
        """
    )
    assert result == {
        "hash": "osm=way%2F201&expert=yes",
        "match": {"status": "found", "qid": "W200"},
    }


@pytest.mark.skipif(NODE is None, reason="Node.js is not available")
def test_river_links_resolve_identifiers_and_reject_ambiguity():
    module = json.dumps(str(RIVER_IDS_JS))
    result = _run_node(
        f"""
        const ids = require({module});
        const entries = [
          {{ wikidata_id: "Q1", osm_relation_ids: [100], osm_way_ids: [200], lawa_ids: ["0042"] }},
          {{ wikidata_id: "Q2", osm_relation_ids: [101], osm_way_ids: [200], lawa_ids: ["0171"] }}
        ];
        const resolve = (hash) => ids.resolveHash(hash, entries);
        console.log(JSON.stringify({{
          canonical: ids.wikidataHash("Q1"),
          expert: ids.wikidataHash("Q1", "#osm=relation%2F100&expert=yes"),
          withoutRiver: ids.hashWithoutRiver("#wikidata=Q1&expert=yes"),
          queryExpert: ids.optionEnabled("?expert=true", "#wikidata=Q1", "expert"),
          hashExpert: ids.optionEnabled("", "#wikidata=Q1&expert=YES", "expert"),
          disabledExpert: ids.optionEnabled("?expert=1", "#wikidata=Q1", "expert"),
          qid: resolve("#wikidata=Q1"),
          legacy: resolve("#river=Q1"),
          relation: resolve("#osm=relation/100"),
          way: resolve("#osm=way/200"),
          lawa: resolve("#lawa=0042"),
          invalid: resolve("#osm=way/nope"),
          missing: resolve("#lawa=42"),
          overview: resolve("")
        }}));
        """
    )
    found = {"status": "found", "qid": "Q1"}
    assert result == {
        "canonical": "wikidata=Q1",
        "expert": "wikidata=Q1&expert=yes",
        "withoutRiver": "expert=yes",
        "queryExpert": True,
        "hashExpert": True,
        "disabledExpert": False,
        "qid": found,
        "legacy": found,
        "relation": found,
        "way": {
            "status": "ambiguous",
            "reference": {"kind": "osm", "value": "way/200"},
            "qids": ["Q1", "Q2"],
        },
        "lawa": found,
        "invalid": {
            "status": "missing",
            "reference": {"kind": "osm", "value": "way/nope"},
            "qids": [],
        },
        "missing": {
            "status": "missing",
            "reference": {"kind": "lawa", "value": "42"},
            "qids": [],
        },
        "overview": {"status": "overview"},
    }


@pytest.mark.skipif(NODE is None, reason="Node.js is not available")
def test_osm_editor_links_validate_objects_and_only_build_click_targets():
    module = json.dumps(str(OSM_EDITOR_JS))
    result = _run_node(
        f"""
        const editor = require({module});
        console.log(JSON.stringify({{
          webWay: editor.webEditUrl({{ object_type: "way", osm_id: 123 }}),
          webRelation: editor.webEditUrl({{ object_type: "relation", osm_id: "456" }}),
          josmWay: editor.josmRemoteUrl({{ object_type: "way", osm_id: 123 }}),
          josmRelation: editor.josmRemoteUrl({{ object_type: "relation", osm_id: 456 }}),
          josmFinding: editor.josmRemoteUrl([
            {{ object_type: "way", osm_id: 123 }},
            {{ object_type: "relation", osm_id: 456 }},
            {{ object_type: "way", osm_id: 123 }},
            {{ object_type: "area", osm_id: 789 }}
          ]),
          invalidType: editor.webEditUrl({{ object_type: "area", osm_id: 1 }}),
          invalidId: editor.josmRemoteUrl({{ object_type: "node", osm_id: "bad" }})
        }}));
        """
    )
    assert result == {
        "webWay": "https://www.openstreetmap.org/edit?way=123",
        "webRelation": "https://www.openstreetmap.org/edit?relation=456",
        "josmWay": "http://127.0.0.1:8111/load_object?objects=w123",
        "josmRelation": (
            "http://127.0.0.1:8111/load_object?objects=r456&relation_members=false"
        ),
        "josmFinding": "http://127.0.0.1:8111/load_object?objects=w123%2Cr456&relation_members=false",
        "invalidType": None,
        "invalidId": None,
    }


@pytest.mark.skipif(NODE is None, reason="Node.js is not available")
def test_osm_map_link_tracks_view_and_selected_object():
    module = json.dumps(str(OSM_MAP_LINK_JS))
    result = _run_node(
        f"""
        const links = require({module});
        const view = [13.75, 51.6812345, 10.1212345];
        console.log(JSON.stringify({{
          overview: links.mapUrl(...view, null),
          event: links.mapUrl(...view, {{ object_type: "node", osm_id: 123 }}),
          wayEvent: links.mapUrl(...view, {{ object_type: "way", osm_id: 456 }}),
          relation: links.mapUrl(...view, {{ relation_id: 789 }}),
          invalid: links.mapUrl(...view, {{ object_type: "node", osm_id: "bad" }})
        }}));
        """
    )
    view = "#map=14/51.68123/10.12123"
    assert result == {
        "overview": "https://www.openstreetmap.org/" + view,
        "event": "https://www.openstreetmap.org/node/123" + view,
        "wayEvent": "https://www.openstreetmap.org/way/456" + view,
        "relation": "https://www.openstreetmap.org/relation/789" + view,
        "invalid": "https://www.openstreetmap.org/" + view,
    }


def test_name_comparison_is_only_in_debug_for_all_waterways():
    app = APP_JS.read_text(encoding="utf-8")
    html = (APP_JS.parent / "index.html").read_text(encoding="utf-8")

    assert "river-name-summary" not in html
    assert html.index('id="debug-section"') < html.index('id="debug-name-comparison"')
    assert "Abweichende Namen" not in app
    assert "renderNameComparison(osmEntries, data.names)" in app


@pytest.mark.skipif(NODE is None, reason="Node.js is not available")
def test_metadata_helpers_compare_names_conservatively():
    module = json.dumps(str(METADATA_JS))
    result = _run_node(
        f"""
        require({module});
        const api = globalThis.FLUSSDIAGRAMME_METADATA;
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
def test_metadata_helpers_keep_osm_waterbody_id_provenance_and_compare_sources():
    module = json.dumps(str(METADATA_JS))
    result = _run_node(
        f"""
        require({module});
        const api = globalThis.FLUSSDIAGRAMME_METADATA;
        const records = [
          {{ object_type: "relation", osm_id: 1, roles: ["main"],
             tags: {{ "ref:fgkz": "0042; 0171" }} }},
          {{ object_type: "way", osm_id: 2, roles: ["main"],
             tags: {{ "ref:fgkz": "0042" }} }},
          {{ object_type: "way", osm_id: 3, roles: ["branch"],
             tags: {{ "ref:fgkz": "9999" }} }},
          {{ object_type: "node", osm_id: 4, roles: ["main"],
             tags: {{ "ref:fgkz": "8888" }} }}
        ];
        const osm = api.osmWaterbodyIds(records);
        console.log(JSON.stringify({{
          values: osm.map((entry) => entry.value),
          sources: osm.map((entry) => `${{entry.record.object_type}}/${{entry.record.osm_id}}`),
          exact: api.compareWaterbodyIds(osm, ["0042", "0171"]),
          partial: api.compareWaterbodyIds(osm, ["0042"]),
          different: api.compareWaterbodyIds(osm, ["9999"]),
          missing: api.compareWaterbodyIds(osm, []),
          fallback: api.compareWaterbodyIds([], ["0042"])
        }}));
        """
    )

    assert result == {
        "values": ["0042", "0171", "0042"],
        "sources": ["relation/1", "relation/1", "way/2"],
        "exact": "exact",
        "partial": "partial",
        "different": "different",
        "missing": "missing",
        "fallback": "unverified",
    }


def test_app_displays_osm_waterbody_ids_with_wikidata_fallback_and_comparison():
    app = APP_JS.read_text(encoding="utf-8")

    assert app.count('"LAWA-Gewässerkennzahl"') == 3
    assert "metadataApi.compareWaterbodyIds" in app
    assert 'waterbodyIdentifierCell(osmWaterbodyIds)' in app
    assert 'waterbodyIdentifierCell(wikidataWaterbodyIds)' in app
    assert 'document.createTextNode(`P3866=${identifier}`)' not in app


@pytest.mark.skipif(NODE is None, reason="Node.js is not available")
def test_metadata_client_caches_inflight_requests_and_allows_retry():
    module = json.dumps(str(METADATA_JS))
    result = _run_node(
        f"""
        require({module});
        const api = globalThis.FLUSSDIAGRAMME_METADATA;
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
        const api = globalThis.FLUSSDIAGRAMME_METADATA;
        let calls = 0;
        let relatedProps = null;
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
                        }},
                        qualifiers: {{
                          P2096: [{{
                            snaktype: "value",
                            datavalue: {{ value: {{
                              text: "Testfluss am Wehr",
                              language: "de"
                            }} }}
                          }}]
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
          relatedProps = url.searchParams.get("props");
          return {{
            ok: true,
            json: async () => ({{
              entities: {{
                Q2: {{ labels: {{ de: {{ value: "Testquelle" }} }} }},
                Q3: {{
                  labels: {{ de: {{ value: "Testsee" }} }},
                  claims: {{
                    P974: [
                      {{
                        rank: "preferred",
                        mainsnak: {{
                          snaktype: "value",
                          datavalue: {{ value: {{ id: "Q9" }} }}
                        }},
                        qualifiers: {{
                          P3871: [{{
                            snaktype: "value",
                            datavalue: {{ value: {{ id: "Q27834806" }} }}
                          }}]
                        }}
                      }},
                      {{
                        rank: "normal",
                        mainsnak: {{
                          snaktype: "value",
                          datavalue: {{ value: {{ id: "Q1" }} }}
                        }},
                        qualifiers: {{
                          P3871: [{{
                            snaktype: "value",
                            datavalue: {{ value: {{ id: "Q25303601" }} }}
                          }}]
                        }}
                      }}
                    ]
                  }}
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
          const data = await client.load("Q1");
          console.log(JSON.stringify({{
            calls,
            relatedProps,
            lengths: data.facts.lengths,
            sources: data.facts.sources,
            mouths: data.facts.mouths,
            images: data.facts.images,
            waterbodyIds: data.facts.waterbodyIds,
            tributarySides: data.facts.tributarySides,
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
        "relatedProps": "labels|claims|info|sitelinks/urls",
        "lengths": [
            {"amount": 102.5, "unitQid": "Q828224", "kilometres": 102.5, "resolution": 0.1}
        ],
        "sources": [{"qid": "Q2", "label": "Testquelle"}],
        "mouths": [{"qid": "Q3", "label": "Testsee"}],
        "images": [
            {"filename": "Testfluss.jpg", "caption": "Testfluss am Wehr"}
        ],
        "waterbodyIds": ["123456"],
        "tributarySides": [{"qid": "Q25303601", "side": "right"}],
        "close": {
            "status": "close",
            "differencePercent": 2.5,
            "wikidataKilometres": 102.5,
        },
        "different": "different",
        "sourceMatch": "exact",
        "mouthMismatch": "different",
    }


@pytest.mark.skipif(NODE is None, reason="Node.js is not available")
def test_commons_client_loads_attribution_and_caches_requests():
    module = json.dumps(str(METADATA_JS))
    result = _run_node(
        f"""
        require({module});
        const api = globalThis.FLUSSDIAGRAMME_METADATA;
        let calls = 0;
        let request = null;
        const fetchImpl = async (url, options) => {{
          calls += 1;
          request = {{
            action: url.searchParams.get("action"),
            prop: url.searchParams.get("prop"),
            properties: url.searchParams.get("iiprop"),
            titles: url.searchParams.get("titles"),
            width: url.searchParams.get("iiurlwidth"),
            language: url.searchParams.get("iiextmetadatalanguage"),
            filter: url.searchParams.get("iiextmetadatafilter"),
            origin: url.searchParams.get("origin"),
            credentials: options.credentials,
            referrerPolicy: options.referrerPolicy
          }};
          return {{
            ok: true,
            json: async () => ({{
              query: {{
                pages: {{
                  12: {{
                    title: "File:Testfluss.jpg",
                    imageinfo: [{{
                      width: 1200,
                      height: 800,
                      thumburl: "https://upload.wikimedia.org/thumb.jpg",
                      url: "https://upload.wikimedia.org/original.jpg",
                      descriptionurl: "https://commons.wikimedia.org/wiki/File:Testfluss.jpg",
                      extmetadata: {{
                        Artist: {{ value: "<a href=\\\"/wiki/User:River\\\">River</a>" }},
                        Credit: {{ value: "Eigenes Werk" }},
                        LicenseShortName: {{ value: "CC BY-SA 4.0" }},
                        LicenseUrl: {{ value: "https://creativecommons.org/licenses/by-sa/4.0/" }}
                      }}
                    }}]
                  }}
                }}
              }}
            }})
          }};
        }};
        const client = api.createCommonsClient({{
          endpoint: "https://commons.wikimedia.org/w/api.php",
          language: "de",
          fetchImpl
        }});
        (async () => {{
          const first = client.load("Testfluss.jpg");
          const second = client.load("Testfluss.jpg");
          const image = await first;
          console.log(JSON.stringify({{
            calls,
            samePromise: first === second,
            request,
            image
          }}));
        }})().catch((error) => {{
          console.error(error);
          process.exit(1);
        }});
        """
    )

    assert result == {
        "calls": 1,
        "samePromise": True,
        "request": {
            "action": "query",
            "prop": "imageinfo",
            "properties": "url|size|extmetadata",
            "titles": "File:Testfluss.jpg",
            "width": "720",
            "language": "de",
            "filter": "Artist|Credit|LicenseShortName|LicenseUrl",
            "origin": "*",
            "credentials": "omit",
            "referrerPolicy": "no-referrer",
        },
        "image": {
            "filename": "Testfluss.jpg",
            "caption": None,
            "width": 1200,
            "height": 800,
            "thumbUrl": "https://upload.wikimedia.org/thumb.jpg",
            "originalUrl": "https://upload.wikimedia.org/original.jpg",
            "descriptionUrl": (
                "https://commons.wikimedia.org/wiki/File:Testfluss.jpg"
            ),
            "artistHtml": '<a href="/wiki/User:River">River</a>',
            "creditHtml": "Eigenes Werk",
            "licenseName": "CC BY-SA 4.0",
            "licenseUrl": "https://creativecommons.org/licenses/by-sa/4.0/",
        },
    }


@pytest.mark.skipif(NODE is None, reason="Node.js is not available")
def test_commons_client_batches_candidates_and_prefers_landscape():
    module = json.dumps(str(METADATA_JS))
    result = _run_node(
        f"""
        require({module});
        const api = globalThis.FLUSSDIAGRAMME_METADATA;
        let calls = 0;
        const fetchImpl = async (url) => {{
          calls += 1;
          return {{
            ok: true,
            json: async () => ({{
              query: {{ pages: {{
                1: {{
                  title: "File:Portrait.jpg",
                  imageinfo: [{{
                    width: 800, height: 1200,
                    thumburl: "https://upload.wikimedia.org/portrait.jpg",
                    descriptionurl: "https://commons.wikimedia.org/wiki/File:Portrait.jpg",
                    extmetadata: {{}}
                  }}]
                }},
                2: {{
                  title: "File:Landscape.jpg",
                  imageinfo: [{{
                    width: 1600, height: 900,
                    thumburl: "https://upload.wikimedia.org/landscape.jpg",
                    descriptionurl: "https://commons.wikimedia.org/wiki/File:Landscape.jpg",
                    extmetadata: {{}}
                  }}]
                }}
              }} }}
            }})
          }};
        }};
        const client = api.createCommonsClient({{
          endpoint: "https://commons.wikimedia.org/w/api.php",
          language: "de",
          fetchImpl
        }});
        (async () => {{
          const images = await client.loadMany([
            {{ filename: "Portrait.jpg", caption: "Hochformat" }},
            {{ filename: "Landscape.jpg", caption: "Querformat" }}
          ]);
          console.log(JSON.stringify({{
            calls,
            order: images.map((image) => image.filename),
            selected: api.choosePreferredImage(images)
          }}));
        }})().catch((error) => {{
          console.error(error);
          process.exit(1);
        }});
        """
    )

    assert result["calls"] == 1
    assert result["order"] == ["Portrait.jpg", "Landscape.jpg"]
    assert result["selected"]["filename"] == "Landscape.jpg"
    assert result["selected"]["caption"] == "Querformat"


def test_commons_attribution_is_rendered_safely_and_documented():
    app = APP_JS.read_text(encoding="utf-8")
    config = CONFIG_JS.read_text(encoding="utf-8")
    privacy = PRIVACY_HTML.read_text(encoding="utf-8")

    assert 'commonsApiUrl: "https://commons.wikimedia.org/w/api.php"' in config
    assert "metadataApi.createCommonsClient" in app
    assert "appendSafeAttribution" in app
    assert 'url.protocol === "https:"' in app
    assert '["SCRIPT", "STYLE"].includes(node.tagName)' in app
    assert '"Foto: "' in app
    assert "imageData.licenseName" in app
    assert 'image.referrerPolicy = "no-referrer"' in app
    assert "https://commons.wikimedia.org/w/api.php" in privacy
    assert "Angaben zu Urheber und Lizenz" in privacy


@pytest.mark.skipif(NODE is None, reason="Node.js is not available")
def test_metadata_normalises_and_compares_waterway_counts():
    module = json.dumps(str(METADATA_JS))
    result = _run_node(
        f"""
        require({module});
        const api = globalThis.FLUSSDIAGRAMME_METADATA;
        const statement = (qid) => ({{
          rank: "normal",
          mainsnak: {{
            snaktype: "value",
            datavalue: {{ value: {{ id: qid }} }}
          }}
        }});
        const data = api.normaliseEntity({{
          entities: {{
            Q1: {{
              labels: {{}},
              aliases: {{}},
              sitelinks: {{}},
              claims: {{
                P974: [statement("Q10"), statement("Q11"), statement("Q10")],
                P469: [statement("Q20")]
              }}
            }}
          }}
        }}, "Q1", ["de", "en"]);
        console.log(JSON.stringify({{
          tributaries: data.facts.tributaries,
          throughWaterbodies: data.facts.throughWaterbodies,
          exact: api.compareCounts(2, data.facts.tributaries),
          different: api.compareCounts(3, data.facts.tributaries),
          missing: api.compareCounts(0, [])
        }}));
        """
    )

    assert result == {
        "tributaries": [
            {"qid": "Q10", "label": "Q10"},
            {"qid": "Q11", "label": "Q11"},
        ],
        "throughWaterbodies": [{"qid": "Q20", "label": "Q20"}],
        "exact": "exact",
        "different": "different",
        "missing": "missing",
    }


def test_web_app_counts_only_rendered_tributaries_and_waterbodies():
    app = APP_JS.read_text(encoding="utf-8")

    assert 'branch.kind === "tributary"' in app
    for kind in ("lake", "pond", "reservoir", "basin", "water"):
        assert f'"{kind}"' in app
    assert '"Direkte Nebenflüsse"' in app
    assert '"Durchflossene Gewässer"' in app
    assert "metadataApi.compareCounts" in app


@pytest.mark.skipif(NODE is None, reason="Node.js is not available")
def test_river_metadata_and_fact_comparison_omit_empty_counts():
    source = r'''
const assert = require('node:assert/strict');
const fs = require('node:fs'), vm = require('node:vm');
const app = fs.readFileSync(__APP__, 'utf8');
require(__MODULE__);
function extract(name) {
  const start = app.indexOf('  function ' + name + '(');
  return app.slice(start, app.indexOf('\n  function ', start + 10));
}
class Element {
  constructor(tag) { this.tag = tag; this.replaceChildren(); }
  append(...items) { this.children.push(...items); }
  replaceChildren() { this.children = []; }
  setAttribute(key, value) { this[key] = value; }
}
const elements = {
  riverIdentifiers: new Element('dl'),
  riverMetadata: new Element('dl'),
};
const context = {
  elements,
  document: {createElement: tag => new Element(tag), createTextNode: value => value},
  state: {manifest: {rivers: []}},
  metadataApi: globalThis.FLUSSDIAGRAMME_METADATA,
  addMetadataRow: (list, label, value) => list.append([label, value]),
  sourceDescription: () => '',
  renderRiverElevations: () => {},
  renderDibavodIdentifier: () => {},
  osmWaterbodyIdentifiers: () => [],
  waterbodyIdentifierCell: () => '—',
  modelSourceFacts: () => [],
  modelMouthFacts: () => [],
  linkedFact: item => item.label,
  tributarySideValue: item => item.label,
  metadataValueList: () => '—',
  factStatus: (status, label) => label,
  formatNumber: String,
  osmRiverNameObjects: () => [],
};
vm.createContext(context);
vm.runInContext([
  'displayedOsmWayIds', 'renderRiverMetadata', 'addFactRow', 'directTributaryCount',
  'osmMetadataObjects', 'osmSwissWaterbodyIdentifiers', 'dibavodComparison',
  'throughWaterbodyCount', 'administrativeAreaCell', 'renderFactComparison',
  'appendStructuredFactRow', 'appendFlowFactRows', 'formatFactLength', 'lengthFactResult',
].map(extract).join('\n'), context);

const river = {main_length_km: 1, events: [], branches: [], passages: []};
function branchRow(branches) {
  context.renderRiverMetadata({}, {...river, branches});
  return elements.riverMetadata.children.find(([label]) => label === 'Nebengewässer');
}
assert.equal(branchRow([]), undefined);
assert.deepEqual(branchRow([{side: 'left'}, {}]),
                 ['Nebengewässer', '2 (links: 1, rechts: 0, Seite unbekannt: 1)']);

context.waterbodyIdentifierCell = entries => Array.from(new Set(entries.map(entry => entry.value))).join(', ');
context.renderRiverMetadata({}, {...river, metadata: {osm_objects: [
  {object_type: 'way', roles: ['main'], tags: {'ref:gewiss': '001;002'}},
  {object_type: 'relation', roles: ['main'], tags: {'ref:gewiss': '001', 'ref:gwlnr': 'CH0000010000'}},
  {object_type: 'way', roles: ['tributary'], tags: {'ref:gewiss': '999'}},
]}});
assert.deepEqual(elements.riverIdentifiers.children, [
  ['GEWISS (Schweiz)', '001, 002'],
  ['GWLNR (Schweiz)', 'CH0000010000'],
]);

const czechRiver = {metadata: {osm_objects: [
  {object_type: 'way', roles: ['main'], tags: {'dibavod:id': '405600000100'}},
  {object_type: 'way', roles: ['tributary'], tags: {'dibavod:id': '001'}},
]}};
const dibavod = context.dibavodComparison(czechRiver, ['405600000100.0', '00042']);
assert.deepEqual(JSON.parse(JSON.stringify(dibavod.values)), [
  {value: '405600000100', osm: true, wikidata: true},
  {value: '00042', osm: false, wikidata: true},
]);

function countRows(model, facts) {
  const comparison = context.renderFactComparison(model, facts);
  assert.equal(comparison.tag, 'details');
  assert.equal(comparison.open, undefined);
  const [summary, table] = comparison.children;
  assert.equal(summary.tag, 'summary');
  assert.equal(summary.textContent, 'Faktenabgleich');
  assert.equal(table['aria-label'], summary.textContent);
  return table.children.find(node => node.tag === 'tbody').children
    .filter(row => ['Direkte Nebenflüsse', 'Durchflossene Gewässer'].includes(row.children[0].textContent))
    .map(row => [row.children[0].textContent, row.children[1].children[0], row.children[2].children[0]]);
}
const riverWithCounts = {...river, branches: [{kind: 'tributary'}, {kind: 'side_stream'}],
                        passages: [{kind: 'lake'}, {kind: 'weir'}]};
const facts = {tributaries: [{qid: 'Q2'}], throughWaterbodies: [{qid: 'Q3'}]};
assert.deepEqual(countRows(river, {}), []);
assert.deepEqual(countRows(river, {tributaries: facts.tributaries}), [
  ['Direkte Nebenflüsse', '0', '1'],
]);
assert.deepEqual(countRows(river, facts), [
  ['Direkte Nebenflüsse', '0', '1'], ['Durchflossene Gewässer', '0', '1'],
]);
assert.deepEqual(countRows(riverWithCounts, {}), [
  ['Direkte Nebenflüsse', '1', '—'], ['Durchflossene Gewässer', '1', '—'],
]);
'''.replace('__APP__', json.dumps(str(APP_JS))).replace('__MODULE__', json.dumps(str(METADATA_JS)))
    subprocess.run([NODE, "-e", source], check=True)


@pytest.mark.skipif(NODE is None, reason="Node.js is not available")
def test_metadata_compares_p131_only_with_linked_osm_areas():
    module = json.dumps(str(METADATA_JS))
    result = _run_node(
        f"""
        require({module});
        const api = globalThis.FLUSSDIAGRAMME_METADATA;
        const areas = [
          {{ category: "administrative", wikidata_id: "Q10" }},
          {{ category: "administrative", wikidata_id: "Q12" }},
          {{ category: "protected", wikidata_id: "Q11" }}
        ];
        const item = (qid) => ({{ qid, label: qid }});
        console.log(JSON.stringify({{
          exact: api.compareAdministrativeEntities(areas, [item("Q10")]),
          partial: api.compareAdministrativeEntities(
            areas, [item("Q10"), item("Q11")]
          ),
          unmatched: api.compareAdministrativeEntities(areas, [item("Q11")]),
          unverified: api.compareAdministrativeEntities(
            [{{ category: "administrative", wikidata_id: null }}],
            [item("Q10")]
          ),
          missing: api.compareAdministrativeEntities(areas, [])
        }}));
        """
    )

    assert result == {
        "exact": {
            "status": "exact",
            "matchedQids": ["Q10"],
            "unmatchedQids": [],
        },
        "partial": {
            "status": "partial",
            "matchedQids": ["Q10"],
            "unmatchedQids": ["Q11"],
        },
        "unmatched": {
            "status": "unverified",
            "matchedQids": [],
            "unmatchedQids": ["Q11"],
        },
        "unverified": {
            "status": "unverified",
            "matchedQids": [],
            "unmatchedQids": ["Q10"],
        },
        "missing": {
            "status": "missing",
            "matchedQids": [],
            "unmatchedQids": [],
        },
    }


@pytest.mark.skipif(NODE is None, reason="Node.js is not available")
def test_metadata_client_resolves_p131_labels():
    module = json.dumps(str(METADATA_JS))
    result = _run_node(
        f"""
        require({module});
        const api = globalThis.FLUSSDIAGRAMME_METADATA;
        const statement = (qid) => ({{
          rank: "normal",
          mainsnak: {{
            snaktype: "value",
            datavalue: {{ value: {{ id: qid }} }}
          }}
        }});
        const requests = [];
        const fetchImpl = async (url) => {{
          const ids = url.searchParams.get("ids");
          requests.push(ids);
          return {{
            ok: true,
            json: async () => ids === "Q1" ? ({{ entities: {{ Q1: {{
              labels: {{}}, aliases: {{}}, sitelinks: {{}},
              claims: {{ P131: [statement("Q10")] }}
            }} }} }}) : ({{ entities: {{ Q10: {{
              labels: {{ de: {{ value: "Teststadt" }} }}, claims: {{}}
            }} }} }})
          }};
        }};
        const client = api.createClient({{
          endpoint: "https://www.wikidata.org/w/api.php",
          languages: ["de", "en"],
          fetchImpl
        }});
        client.load("Q1").then((data) => console.log(JSON.stringify({{
          requests,
          administrativeEntities: data.facts.administrativeEntities
        }}))).catch((error) => {{
          console.error(error);
          process.exit(1);
        }});
        """
    )

    assert result == {
        "requests": ["Q1", "Q10"],
        "administrativeEntities": [{"qid": "Q10", "label": "Teststadt"}],
    }


def test_web_app_explains_asymmetric_administrative_comparison():
    app = APP_JS.read_text(encoding="utf-8")

    assert '"Gebietszuordnung"' in app
    assert "metadataApi.compareAdministrativeEntities" in app
    assert 'wikidataLink(entity.qid, entity.label)' in app
    assert "P131 beschreibt eine Gebietszuordnung" in app
    assert "administrativeIds" not in app


@pytest.mark.skipif(NODE is None, reason="Node.js is not available")
def test_metadata_normalises_area_and_volume_units():
    module = json.dumps(str(METADATA_JS))
    result = _run_node(
        f"""
        require({module});
        const api = globalThis.FLUSSDIAGRAMME_METADATA;
        const quantity = (amount, unit) => ({{
          rank: "normal",
          mainsnak: {{
            snaktype: "value",
            datavalue: {{
              value: {{
                amount,
                unit: `http://www.wikidata.org/entity/${{unit}}`
              }}
            }}
          }}
        }});
        const data = api.normaliseEntity({{
          entities: {{
            Q1: {{
              labels: {{}},
              aliases: {{}},
              sitelinks: {{}},
              claims: {{
                P2046: [
                  quantity("+1250000", "Q25343"),
                  quantity("+25", "Q35852"),
                  quantity("+1.5", "Q712226")
                ],
                P2234: [
                  quantity("+24000000", "Q25517"),
                  quantity("+0.5", "Q4243638"),
                  quantity("+7", "Q999")
                ]
              }}
            }}
          }}
        }}, "Q1", ["de"]);
        console.log(JSON.stringify({{
          areas: data.facts.areas,
          volumes: data.facts.volumes
        }}));
        """
    )

    assert result == {
        "areas": [
            {"amount": 1250000, "unitQid": "Q25343", "squareMetres": 1250000, "resolution": 1},
            {"amount": 25, "unitQid": "Q35852", "squareMetres": 250000, "resolution": 10000},
            {"amount": 1.5, "unitQid": "Q712226", "squareMetres": 1500000, "resolution": 100000},
        ],
        "volumes": [
            {"amount": 24000000, "unitQid": "Q25517", "cubicMetres": 24000000, "resolution": 1},
            {
                "amount": 0.5,
                "unitQid": "Q4243638",
                "cubicMetres": 500000000, "resolution": 100000000,
            },
            {"amount": 7, "unitQid": "Q999", "cubicMetres": None, "resolution": 1},
        ],
    }


@pytest.mark.skipif(NODE is None, reason="Node.js is not available")
def test_metadata_normalises_and_compares_tributary_orientation():
    module = json.dumps(str(METADATA_JS))
    result = _run_node(
        f"""
        require({module});
        const api = globalThis.FLUSSDIAGRAMME_METADATA;
        const statement = (qid) => ({{
          rank: "normal",
          mainsnak: {{
            snaktype: "value",
            datavalue: {{ value: {{ id: qid }} }}
          }}
        }});
        const data = api.normaliseEntity({{
          entities: {{
            Q1: {{
              labels: {{}},
              aliases: {{}},
              sitelinks: {{}},
              claims: {{
                P3871: [
                  statement("Q27834806"),
                  statement("Q25303601"),
                  statement("Q999")
                ]
              }}
            }}
          }}
        }}, "Q1", ["de"]);
        const mouthData = api.normaliseEntity({{
          entities: {{
            Q2: {{
              labels: {{}},
              aliases: {{}},
              sitelinks: {{}},
              claims: {{
                P403: [{{
                  ...statement("Q3"),
                  qualifiers: {{
                    P3871: [{{
                      snaktype: "value",
                      datavalue: {{ value: {{ id: "Q27834806" }} }}
                    }}]
                  }}
                }}]
              }}
            }}
          }}
        }}, "Q2", ["de"]);
        console.log(JSON.stringify({{
          sides: data.facts.tributarySides,
          mouthSides: mouthData.facts.tributarySides,
          exact: api.compareTributarySide("left", [
            {{ qid: "Q27834806", side: "left" }}
          ]),
          different: api.compareTributarySide("right", [
            {{ qid: "Q27834806", side: "left" }}
          ]),
          partial: api.compareTributarySide("left", data.facts.tributarySides),
          unsupported: api.compareTributarySide("left", [
            {{ qid: "Q999", side: null }}
          ]),
          missing: api.compareTributarySide("left", []),
          unverified: api.compareTributarySide(null, data.facts.tributarySides)
        }}));
        """
    )

    assert result == {
        "sides": [
            {"qid": "Q27834806", "side": "left"},
            {"qid": "Q25303601", "side": "right"},
            {"qid": "Q999", "side": None},
        ],
        "mouthSides": [{"qid": "Q27834806", "side": "left"}],
        "exact": "exact",
        "different": "different",
        "partial": "partial",
        "unsupported": "unsupported",
        "missing": "missing",
        "unverified": "unverified",
    }


@pytest.mark.skipif(NODE is None, reason='node is required')
def test_winter_image_claims_and_hemisphere_selection():
    result = _run_node(f'''
require({json.dumps(str(METADATA_JS))});
const api=globalThis.FLUSSDIAGRAMME_METADATA;
const claim=(filename)=>({{rank:'normal',mainsnak:{{snaktype:'value',datavalue:{{value:filename}}}}}});
const data=api.normaliseEntity({{entities:{{Q1:{{id:'Q1',claims:{{P18:[claim('Normal.jpg')],P5252:[claim('Winter.jpg')]}}}}}}}}, 'Q1', ['de']);
const facts=data.facts;
console.log(JSON.stringify({{
  winter:facts.winterImages,
  northWinter:api.imageCandidateGroups(facts,52,new Date(2026,11,15)),
  northSummer:api.imageCandidateGroups(facts,52,new Date(2026,6,15)),
  southWinter:api.imageCandidateGroups(facts,-40,new Date(2026,6,15)),
  unknown:api.imageCandidateGroups(facts,null,new Date(2026,11,15)),
  tropical:api.imageCandidateGroups(facts,5,new Date(2026,11,15)),
  absent:api.imageCandidateGroups({{images:facts.images}},52,new Date(2026,11,15))
}}));
''')
    assert result['winter'][0]['filename']=='Winter.jpg'
    assert result['northWinter'][0][0]['filename']=='Winter.jpg'
    assert result['northWinter'][1][0]['filename']=='Normal.jpg'
    assert result['southWinter'][0][0]['filename']=='Winter.jpg'
    for key in ['northSummer','unknown','tropical','absent']:
        assert result[key][0][0]['filename']=='Normal.jpg'


@pytest.mark.skipif(NODE is None, reason='node is required')
def test_waterbody_web_index_has_detail_json_and_no_svg():
    result=_run_node(f'''
require({json.dumps(str(RIVER_IDS_JS))});
const api=globalThis.FLUSSDIAGRAMME_RIVER_IDS;
console.log(JSON.stringify(api.entriesFromWebIndex({{rivers:[['Q2','See',[],[20],[],'waterbodies/Q2','waterbody']]}})[0]));
''')
    assert result['entity_kind']=='waterbody'
    assert result['artifacts']['river_json']=='waterbodies/Q2/waterbody.json'
    assert 'svg' not in result['artifacts']


@pytest.mark.skipif(NODE is None, reason="Node required")
def test_waterbody_diagram_navigation_uses_available_osm_identity():
    result = _run_node(f'''
const api = require({json.dumps(str(RIVER_IDS_JS))});
const entries = api.entriesFromWebIndex({{rivers: [
  ['Q445057', 'Oder', [], [10], []],
  ['Q200', 'Oderteich', [], [896062955], [], 'waterbodies/Q200', 'waterbody', ['Q445057']],
  ['R44', 'Teich', [44], [], [], 'waterbodies/R44', 'waterbody', ['Q445057']]
]}});
const lake = api.waterbodyForObject(entries, {{osmWayId:'896062955'}});
const osmLake = api.waterbodyForObject(entries, {{osmRelationId:'44'}});
console.log(JSON.stringify({{
  lake: lake.wikidata_id,
  osmLake: osmLake.river_id,
  river: api.waterbodyForObject(entries, {{osmWayId:'10'}}),
  missing: api.waterbodyForObject(entries, {{osmWayId:'999'}}),
  ambiguous: api.waterbodyForObject([...entries, {{...lake, river_id:'W2'}}], {{osmWayId:'896062955'}}),
  hash: api.resolveHash('#osm=relation/44', entries).qid
}}));
''')
    assert result == {'lake': 'Q200', 'osmLake': 'R44', 'river': None,
                      'missing': None, 'ambiguous': None, 'hash': 'R44'}
    assert 'riverIds.waterbodyForObject(state.manifest.rivers, objectElement.dataset)' in APP_JS.read_text()


@pytest.mark.skipif(NODE is None, reason="Node required")
def test_catalogue_viewport_selects_polygon_surfaces_and_respects_holes():
    source = APP_JS.read_text()
    geometry_functions = source[source.index('  function pointInBounds('):
                                source.index('  function visibleFeatures(')]
    result = _run_node(geometry_functions + '''
const bounds = (w,s,e,n) => ({getWest:()=>w,getSouth:()=>s,getEast:()=>e,getNorth:()=>n});
const outer = [[0,0],[10,0],[10,10],[0,10],[0,0]];
const hole = [[4,4],[6,4],[6,6],[4,6],[4,4]];
const lake = {geometry:{type:'Polygon',coordinates:[outer,hole]}};
const intersects = box => featureIntersectsBounds(lake, bounds(...box));
console.log(JSON.stringify({
  containsLake:intersects([-1,-1,11,11]),
  insideWater:intersects([1,1,2,2]),
  crossesEdge:intersects([-1,2,1,3]),
  insideIsland:intersects([4.5,4.5,5.5,5.5]),
  crossesIsland:intersects([3.5,4.5,4.5,5.5]),
  outside:intersects([11,11,12,12]),
  multi:featureIntersectsBounds({geometry:{type:'MultiPolygon',coordinates:[[outer,hole]]}},bounds(1,1,2,2)),
  line:featureIntersectsBounds({geometry:{type:'LineString',coordinates:[[-1,1],[3,1]]}},bounds(0,0,2,2)),
  distantLine:featureIntersectsBounds({geometry:{type:'MultiLineString',coordinates:[[[20,20],[21,21]]]}},bounds(0,0,2,2))
}));
''')
    assert result == {'containsLake': True, 'insideWater': True, 'crossesEdge': True,
                      'insideIsland': False, 'crossesIsland': True, 'outside': False,
                      'multi': True, 'line': True, 'distantLine': False}


@pytest.mark.skipif(NODE is None, reason="Node.js is not available")
def test_waterbody_properties_preserve_dates_units_and_relation_precedence():
    module=json.dumps(str(METADATA_JS))
    result=_run_node(f'''
require({module});
const api=globalThis.FLUSSDIAGRAMME_METADATA;
const claim=(value,rank='normal')=>({{rank,mainsnak:{{snaktype:'value',datavalue:{{value}}}}}});
const date=(time,precision)=>claim({{time,precision,calendarmodel:'http://www.wikidata.org/entity/Q1985727'}});
const quantity=(amount,unit)=>claim({{amount,unit:'http://www.wikidata.org/entity/'+unit}});
const data=api.normaliseEntity({{entities:{{Q1:{{claims:{{
 P729:[date('+1943-00-00T00:00:00Z',9)],
 P571:[date('+1942-07-00T00:00:00Z',10)],
 P2044:[quantity('+0.42','Q828224')],P2043:[quantity('+1500','Q11573')],
 P2234:[quantity('+2','Q25517')],P137:[claim({{id:'Q2'}})],P1435:[claim({{id:'Q3'}})],
 P402:[claim('10'),claim('99','deprecated')],P10689:[claim('20')]
}}}}}}}},'Q1',['de']);
const records=[{{object_type:'relation',osm_id:10,tags:{{start_date:'1943',ele:'420 m',length:'1.5 km',volume:'2000 l',operator:'Betrieb', 'operator:wikidata':'Q2',heritage:'2'}}}}];
const rows=api.waterbodyFactRows(records,data.facts);
console.log(JSON.stringify({{facts:{{service:data.facts.serviceDates,inception:data.facts.inceptionDates,elevation:data.facts.elevations}},
 operator:api.operatorFactRow(records,data.facts.operators).status,
 relation:api.osmRelationFactRow(records,data.facts),
 rows:rows.map(r=>({{label:r.label,status:r.status,result:r.labelResult}}))}}));
''')
    assert result['facts']['service'][0]['iso']=='1943'
    assert result['facts']['inception'][0]['iso']=='1942-07'
    assert result['facts']['elevation'][0]['metres']==420
    rows=result['rows']
    assert len(rows)==6
    assert rows[0]['status']=='unverified' and 'vereinbar' in rows[0]['result']
    assert rows[1]['status']=='different'
    assert rows[2]['status']=='exact'
    assert rows[3]['status']=='close'
    assert rows[4]['status']=='exact'
    assert rows[5]['status']=='unverified'  # heritage code is not a WD category ID
    assert result['operator']=='exact'
    assert result['relation']['label']=='OSM-Relation' and result['relation']['status']=='exact'


@pytest.mark.skipif(NODE is None, reason="Node.js is not available")
def test_waterbody_ignores_deprecated_relation_and_capacity_is_not_volume():
    module=json.dumps(str(METADATA_JS))
    result=_run_node(f'''
require({module});const api=globalThis.FLUSSDIAGRAMME_METADATA;
const claim=(value,rank='normal')=>({{rank,mainsnak:{{snaktype:'value',datavalue:{{value}}}}}});
const facts=api.normaliseEntity({{entities:{{Q1:{{claims:{{P402:[claim('10','deprecated')],P10689:[claim('20'),claim('invalid')],
 P2234:[claim({{amount:'+100',unit:'http://www.wikidata.org/entity/Q25517'}})]}}}}}}}},'Q1',['de']).facts;
const rows=api.waterbodyFactRows([{{object_type:'way',osm_id:20,tags:{{capacity:'100',ele:'~420',operator:'Foo'}}}}],facts);
console.log(JSON.stringify({{relation:api.osmRelationFactRow([],facts),ways:facts.osmWayIds,volume:rows.find(r=>r.label.startsWith('Volumen')),measurements:[
 api.parseOsmMeasurement('12 ft','length'),api.parseOsmMeasurement('3500 l','volume'),api.parseOsmMeasurement('1,000','length'),
 api.compareMeasurements([1,2],[1]),api.compareMeasurements([1],[1,null]),api.compareMeasurements([1],[1,2])
]}}));
''')
    assert result['relation'] is None
    assert result['ways']==['20']
    assert result['volume']['status']=='unverified' and 'Kapazität' in result['volume']['labelResult']
    assert result['volume']['osm'][0]['key']=='capacity'
    assert result['measurements'][:3]==[3.6576000000000004,3.5,None]
    assert [r['status'] for r in result['measurements'][3:]]==['unverified','unsupported','partial']


@pytest.mark.skipif(NODE is None, reason="Node.js is not available")
def test_waterbody_related_operator_and_heritage_labels_are_resolved():
    module=json.dumps(str(METADATA_JS))
    result=_run_node(f'''
require({module});const api=globalThis.FLUSSDIAGRAMME_METADATA;
const claim=(id)=>({{mainsnak:{{datavalue:{{value:{{id}}}}}}}});
const calls=[];
const client=api.createClient({{endpoint:'https://www.wikidata.org/w/api.php',languages:['de'],fetchImpl:async url=>{{calls.push(String(url));
 const related=new URL(url).searchParams.get('ids')!=='Q1';
 return {{ok:true,json:async()=>related ? {{entities:{{Q2:{{labels:{{de:{{value:'Betreiber'}}}}}},Q3:{{labels:{{de:{{value:'Baudenkmal'}}}}}}}}}} :
 {{entities:{{Q1:{{claims:{{P137:[claim('Q2')],P1435:[claim('Q3')]}}}}}}}}}};
}}}});
client.load('Q1').then(d=>console.log(JSON.stringify({{calls,operators:d.facts.operators,heritage:d.facts.heritageDesignations}})));
''')
    assert len(result['calls'])==2
    assert result['operators'][0]['label']=='Betreiber'
    assert result['heritage'][0]['label']=='Baudenkmal'


@pytest.mark.skipif(NODE is None, reason="Node.js is not available")
def test_waterbody_comparison_table_renders_facts_without_duplicate_way():
    source=r'''
const fs=require('node:fs');const vm=require('node:vm');
require(__MODULE__);
const app=fs.readFileSync(__APP__,'utf8');
function extract(name) {
 const start=app.indexOf('  function '+name+'(');
 const end=app.indexOf('\n  function ',start+10);
 return app.slice(start,end);
}
class Node {
 constructor(tag,text=''){this.tag=tag;this.children=[];this.text=text;this.attributes={};}
 append(...items){this.children.push(...items);}
 setAttribute(key,value){this.attributes[key]=value;}
 get textContent(){return this.text+this.children.map(n=>typeof n==='string'?n:n.textContent).join('');}
 set textContent(value){this.text=value;this.children=[];}
}
const document={createElement:t=>new Node(t),createTextNode:t=>new Node('#text',t),createDocumentFragment:()=>new Node('#fragment')};
const link=(url,label)=>{const node=new Node('a',label);node.attributes.href=url;return node;};
const sandbox={document,metadataApi:globalThis.FLUSSDIAGRAMME_METADATA,
 osmRiverNameObjects:r=>r.metadata.osm_objects,
 externalLink:link,wikidataLink:(id,label)=>link('https://www.wikidata.org/wiki/'+id,label),
 osmObjectLink:r=>link('https://www.openstreetmap.org/'+r.object_type+'/'+r.osm_id,String(r.osm_id)),
 factStatus:(status,label)=>new Node('status',label),
 osmWaterbodyIdentifiers:()=>[],formatNumber:n=>new Intl.NumberFormat('de').format(n)};
vm.createContext(sandbox);
vm.runInContext(['metadataValueList','structuredFactValue','appendStructuredFactRow',
 'formatFactLength','lengthFactResult','addFactRow','renderFactComparison'].map(extract).join('\n'),sandbox);
const facts={serviceDates:[{label:'1943',iso:'1943'}],inceptionDates:[{label:'1942',iso:'1942'}],
 elevations:[{amount:420,unitQid:'Q11573',metres:420}],lengths:[{amount:1.5,unitQid:'Q828224',kilometres:1.5}],
 volumes:[{amount:100,unitQid:'Q25517',cubicMetres:100}],operators:[{qid:'Q2',label:'Betreibername'}],
 heritageDesignations:[{qid:'Q3',label:'Baudenkmal'}],osmRelationIds:[],osmWayIds:['20']};
const table=sandbox.renderFactComparison({entity_kind:'waterbody',metadata:{osm_objects:[{object_type:'way',osm_id:20,
 tags:{start_date:'1943',ele:'420',length:'1500',volume:'100',operator:'Betreibername','operator:wikidata':'Q2'}}]}},facts);
const body=table.children[1].children.find(n=>n.tag==='tbody');
const links=[];function walk(n){if(n.tag==='a')links.push(n.attributes.href);for(const c of n.children||[])if(typeof c!=='string')walk(c);}walk(table);
console.log(JSON.stringify({rows:body.children.map(r=>r.textContent),links}));
'''.replace('__MODULE__',json.dumps(str(METADATA_JS))).replace('__APP__',json.dumps(str(APP_JS)))
    result=_run_node(source)
    assert len(result['rows'])==7
    assert 'Inbetriebnahme' in result['rows'][1]
    assert 'Länge' in result['rows'][4] and '1,5 km' in result['rows'][4]
    assert 'https://www.wikidata.org/wiki/Q2' in result['links']
    assert 'https://www.openstreetmap.org/way/20' not in result['links']
    assert not any('OSM-Way' in row for row in result['rows'])
    assert not any('P729' in row or 'P2043' in row or 'start_date=' in row or 'way 20' in row for row in result['rows'])
    assert not any('Mündung' in row or 'Quelle' in row for row in result['rows'])


@pytest.mark.skipif(NODE is None, reason="Node.js is not available")
def test_waterbody_unknown_units_calendar_and_invalid_preferred_osm_id_remain_reviewable():
    module=json.dumps(str(METADATA_JS))
    result=_run_node(f'''
require({module});const api=globalThis.FLUSSDIAGRAMME_METADATA;
const c=(value,rank='normal')=>({{rank,mainsnak:{{datavalue:{{value}}}}}});
const facts=api.normaliseEntity({{entities:{{Q1:{{claims:{{
 P402:[c('invalid','preferred'),c('10')],P10689:[c('20')],
 P729:[c({{time:'+1943-01-01T00:00:00Z',precision:11,calendarmodel:'http://www.wikidata.org/entity/Q1985786'}})],
 P2044:[c({{amount:'+420',unit:'http://www.wikidata.org/entity/Q999'}})]
}}}}}}}},'Q1',['de']).facts;
const rows=api.waterbodyFactRows([{{object_type:'way',osm_id:20,tags:{{start_date:'1943',ele:'420'}}}}],facts);
console.log(JSON.stringify({{date:rows[0],elevation:rows[2],relations:facts.osmRelationIds,ways:facts.osmWayIds}}));
''')
    assert result['date']['status']=='unverified' and 'Kalender' in result['date']['labelResult']
    assert 'Q1985786' in result['date']['wikidata'][0]['label']
    assert result['elevation']['status']=='unsupported' and 'Q999' in result['elevation']['wikidata'][0]['label']
    assert result['relations']==[]
    assert result['ways']==['20']


@pytest.mark.skipif(NODE is None, reason="Node.js is not available")
def test_additional_water_measurements_and_perimeter_comparison():
    result = _run_node('''
require(__MODULE__);const api=globalThis.FLUSSDIAGRAMME_METADATA;
const quantity=(amount,unit)=>({mainsnak:{datavalue:{value:{amount,unit:'http://www.wikidata.org/entity/'+unit}}}});
const data=api.normaliseEntity({entities:{Q1:{claims:{P1183:[{mainsnak:{datavalue:{value:'482'}}}],
 P3020:[quantity('+3','Q5151')],P4511:[quantity('+20','Q11573')],P2547:[quantity('+2','Q828224')],P2053:[quantity('+5','Q712226')]}}}},'Q1',['de']);
const rows=api.waterbodyFactRows([],data.facts,{perimeter_m:2000});
const perimeter=rows.find(r=>r.label==='Umfang (P2547)');
console.log(JSON.stringify({facts:data.facts,perimeter}));
'''.replace('__MODULE__',json.dumps(str(METADATA_JS))))
    assert result['facts']['drainageCodes']==['482']
    assert result['facts']['residenceTimes'][0]['unitQid']=='Q5151'
    assert result['facts']['depths'][0]['metres']==20
    assert result['facts']['watershedAreas'][0]['squareMetres']==5000000
    assert result['perimeter']['status']=='exact'


@pytest.mark.skipif(NODE is None, reason="Node.js is not available")
def test_measurements_are_added_to_water_data_without_duplicates():
    source = r'''
const fs=require('node:fs'),vm=require('node:vm');const app=fs.readFileSync(__APP__,'utf8');
const start=app.indexOf('  function renderWikidataMeasurements('),end=app.indexOf('\n  function ',start+10);
const target={children:[],querySelectorAll(){return this.children.filter(n=>n.marked)}};
require(__MODULE__);const ctx={metadataApi:globalThis.FLUSSDIAGRAMME_METADATA,elements:{riverMetadata:target},document:{createTextNode:text=>text},formatNumber:n=>String(n),roundUpTwo:n=>Math.ceil(n*100)/100,formatWaterArea:n=>n+' m²',formatArea:e=>e.squareMetres+' m²',formatVolume:e=>e.cubicMetres+' m³',metadataValueList:(values,format)=>values.map(format).join(';'),
addMetadataRow:(node,label,value)=>{for(const text of [label,value]){const child={text,marked:false,classList:{add(){child.marked=true}},remove(){node.children=node.children.filter(n=>n!==child)}};node.children.push(child)}}};
vm.createContext(ctx);vm.runInContext(app.slice(start,end),ctx);
const facts={lengths:[{kilometres:2}],residenceTimes:[{amount:3,unitQid:'Q5151'}],depths:[{amount:8,unitQid:'QUNKNOWN',metres:null}],areas:[{squareMetres:10}],volumes:[{cubicMetres:20}]};
ctx.renderWikidataMeasurements(facts,{main_length_km:7.371});ctx.renderWikidataMeasurements(facts,{main_length_km:7.371});
console.log(JSON.stringify(target.children.map(n=>n.text)));
'''.replace('__APP__',json.dumps(str(APP_JS))).replace('__MODULE__',json.dumps(str(METADATA_JS)))
    result=_run_node(source)
    assert len(result)==10
    assert '3 Monate' in result
    assert '8 QUNKNOWN' in result
    assert 'Wasserfläche' in result and 'Volumen' in result
    assert result.count('Länge') == 1
    assert any('7,38 km' in value for value in result)
    assert not any('7.371' in value for value in result)
    assert 'Länge des Hauptlaufs' not in result
    assert not any('(' in value for value in result)


@pytest.mark.skipif(NODE is None, reason="Node.js is not available")
def test_measurement_precision_deduplication_sort_and_wikidata_ranks():
    result=_run_node(r'''
require(__MODULE__);const api=globalThis.FLUSSDIAGRAMME_METADATA;
const q=(amount,rank='normal',unit='Q828224')=>({rank,mainsnak:{snaktype:'value',datavalue:{value:{amount,unit:'http://www.wikidata.org/entity/'+unit}}}});
const read=claims=>api.normaliseEntity({entities:{Q1:{claims:{P2043:claims}}}},'Q1',['de']).facts.lengths;
const preferred=read([q('+100','normal'),q('+10.2','preferred'),q('+10.234','preferred'),q('+10.234','preferred'),q('+2','preferred'),q('+50','deprecated')]);
const merged=api.mergeMeasurements(preferred,'kilometres');
const mixed=api.mergeMeasurements(read([q('+10234','normal','Q11573'),q('+10.234'),q('+10.2')]),'kilometres');
console.log(JSON.stringify({values:merged.map(e=>e.kilometres),mixed:mixed.map(e=>e.kilometres),
 normal:read([q('+1'),q('+2','deprecated')]).map(e=>e.kilometres),
 unknown:read([q('+1'),{rank:'preferred',mainsnak:{snaktype:'somevalue'}}])}));
'''.replace('__MODULE__',json.dumps(str(METADATA_JS))))
    assert result['values']==[2,10.234]
    assert result['mixed']==[10.234]
    assert result['normal']==[1]
    assert result['unknown']==[]


@pytest.mark.skipif(NODE is None, reason="Node.js is not available")
def test_water_area_and_perimeter_round_up_two_decimals():
    result=_run_node(r'''
const fs=require('node:fs'),vm=require('node:vm');const app=fs.readFileSync(__APP__,'utf8');
const extract=name=>{const start=app.indexOf('  function '+name+'(');return app.slice(start,app.indexOf('\n  function ',start+10))};
const ctx={formatNumber:n=>String(n)};vm.createContext(ctx);
vm.runInContext(extract('roundUpTwo')+'\n'+extract('formatWaterArea'),ctx);
console.log(JSON.stringify({perimeter:ctx.roundUpTwo(7.378987258),exact:ctx.roundUpTwo(1.23),area:ctx.formatWaterArea(1234567),zero:ctx.formatWaterArea(0),missing:ctx.formatWaterArea(null)}));
'''.replace('__APP__',json.dumps(str(APP_JS))))
    assert result=={'perimeter':7.38,'exact':1.23,'area':'1.24 km²','zero':None,'missing':None}


@pytest.mark.skipif(NODE is None, reason="Node.js is not available")
def test_water_area_fact_comparison_uses_model_area_and_wikidata():
    result=_run_node(r'''
require(__MODULE__);const api=globalThis.FLUSSDIAGRAMME_METADATA;
const rows=api.waterbodyFactRows([], {areas:[{amount:1.234567,unitQid:'Q712226',squareMetres:1234567,resolution:.000001}]}, {area_m2:1234567});
const area=rows.find(row=>row.label==='Wasserfläche');
const missing=api.waterbodyFactRows([],{},{}).some(row=>row.label==='Wasserfläche');
const different=api.waterbodyFactRows([],{areas:[{amount:2,unitQid:'Q712226',squareMetres:2000000}]},{area_m2:1234567}).find(row=>row.label==='Wasserfläche');
console.log(JSON.stringify({area,missing,different}));
'''.replace('__MODULE__',json.dumps(str(METADATA_JS))))
    assert result['area']['status']=='exact'
    assert result['area']['osm']==[{'label':'1,24 km²'}]
    assert result['area']['wikidata']==[{'label':'1,24 km²'}]
    assert result['different']['status']=='different'
    assert result['missing'] is False

@pytest.mark.skipif(NODE is None, reason="Node.js is not available")
@pytest.mark.parametrize('browser,sitelinks,expected', [
    (['fr-CH'], {'frwiki': {'title': 'Opérateur A'}, 'enwiki': {'title': 'Operator'}}, 'https://fr.wikipedia.org/wiki/Op%C3%A9rateur_A'),
    (['en'], {'dewiki': {'title': 'Betreiber'}, 'enwiki': {'title': 'Operator'}}, 'https://en.wikipedia.org/wiki/Operator'),
    (['fr'], {'dewiki': {'title': 'Betreiber'}, 'enwiki': {'title': 'Operator'}}, 'https://en.wikipedia.org/wiki/Operator'),
    (['fr'], {'dewiki': {'title': 'Betreiber'}}, 'https://www.wikidata.org/wiki/Q2'),
    (['de'], {'dewiki': {'title': 'A', 'url': 'javascript:alert(1)'}}, 'https://de.wikipedia.org/wiki/A'),
])
def test_operator_links_use_browser_language_then_english_then_wikidata(browser, sitelinks, expected):
    main = {'Q1': {'claims': {'P137': [{'rank':'normal', 'mainsnak': {'snaktype':'value', 'datavalue': {'value': {'id':'Q2'}}}}]}}}
    related = {'Q2': {'labels': {'en': {'value':'Operator'}}, 'sitelinks': sitelinks}}
    result = _run_node(f'''
      require({json.dumps(str(METADATA_JS))});
      const api = globalThis.FLUSSDIAGRAMME_METADATA;
      const requests = [];
      const client = api.createClient({{endpoint:'https://www.wikidata.org/w/api.php',
        languages:['fr', 'de', 'en'], browserLanguages:{json.dumps(browser)},
        fetchImpl: async url => {{
          requests.push(String(url));
          const entities = requests.length === 1 ? {json.dumps(main)} : {json.dumps(related)};
          return {{ok:true, json:async()=>({{entities}})}};
        }} }});
      client.load('Q1').then(data=>console.log(JSON.stringify({{item:data.facts.operators[0], requests}})));
    ''')
    assert result['item']['url'] == expected
    assert 'sitelinks%2Furls' in result['requests'][1]


@pytest.mark.skipif(NODE is None, reason="Node.js is not available")
@pytest.mark.parametrize("kind,river_id,relations,ways,expected", [
    ("waterbody", "Q42", [], [101], [("OSM-Way", "101", "way/101")]),
    ("waterbody", "W101", [], [101], [("OSM-Way", "101", "way/101")]),
    ("waterbody", "Q42", [], [101, 102, 101], [("OSM-Way", "101, 102", "way/101,way/102")]),
    ("waterbody", "Q42", [50], [101], [("OSM-Relation", "50", "relation/50")]),
    ("waterbody", "W101", [50], [101], [("OSM-Relation", "50", "relation/50")]),
    ("waterbody", "Q42", [], [], []),
    ("waterbody", "Q42", None, [101], [("OSM-Way", "101", "way/101")]),
    ("river", "Q42", [], [101], []),
    ("river", "W101", [], [101, 102], [("OSM-Way", "101", "way/101")]),
])
def test_waterbody_way_identifiers_without_relation(kind, river_id, relations, ways, expected):
    source = r'''
const fs=require('node:fs'), vm=require('node:vm');
const app=fs.readFileSync(__APP__, 'utf8');
function extract(name) {
 const start=app.indexOf('  function '+name+'(');
 return app.slice(start,app.indexOf('\n  function ',start+10));
}
class Node {
 constructor(){this.children=[];this.text='';}
 append(...values){this.children.push(...values);}
 replaceChildren(){this.children=[];this.text='';}
 set textContent(value){this.text=value;this.children=[];}
 get textContent(){return this.text+this.children.map(v=>typeof v==='string'?v:v.textContent).join('');}
}
const document={createElement:()=>new Node(), createDocumentFragment:()=>new Node()};
const rows=[];
const ctx={document,elements:{riverIdentifiers:new Node(),riverMetadata:new Node()},
 addMetadataRow:(list,label,value)=>rows.push({label,value})};
vm.createContext(ctx);
const render=extract('renderRiverMetadata').split('    const osmWaterbodyIds =')[0]+'\n  }';
vm.runInContext(extract('osmObjectLink')+extract('osmRelationLinks')+extract('displayedOsmWayIds')+render,ctx);
ctx.renderRiverMetadata(__ENTRY__, {entity_kind:__KIND__});
function links(n){return (n.href?[n]:[]).concat(...n.children.filter(v=>typeof v!=='string').map(links));}
console.log(JSON.stringify(rows.map(({label,value})=>({label,text:value.textContent,
 links:links(value).map(n=>({href:n.href,target:n.target,rel:n.rel}))}))));
'''
    entry = dict(river_id=river_id, osm_relation_ids=relations, osm_way_ids=ways)
    result = _run_node(source.replace('__APP__', json.dumps(str(APP_JS)))
                       .replace('__ENTRY__', json.dumps(entry)).replace('__KIND__', json.dumps(kind)))
    assert result == [dict(label=label, text=text, links=[
        dict(href='https://www.openstreetmap.org/'+path, target='_blank', rel='noreferrer')
        for path in paths.split(',')]) for label, text, paths in expected]


@pytest.mark.skipif(NODE is None, reason="Node.js is not available")
def test_wikidata_statement_and_osm_way_findings_in_debug_view():
    source = r'''
const assert = require('node:assert/strict');
const fs = require('node:fs'), vm = require('node:vm');
require(__MODULE__);
const app = fs.readFileSync(__APP__, 'utf8');
const api = globalThis.FLUSSDIAGRAMME_METADATA;
const claim = (id, rank = 'normal') => ({rank, mainsnak: {snaktype: 'value', datavalue: {value: {id}}}});
const normalise = claims => api.normaliseEntity({entities: {Q1: {claims}}}, 'Q1', ['de']);
const properties = claims => normalise(claims).missingWaterwayStatements.map(item => item.property);
assert.deepEqual(properties({}), ['P31', 'P17', 'P403']);
assert.deepEqual(properties({
  P31: [claim('Q2', 'deprecated')],
  P17: [claim('Q3')],
  P403: [{rank: 'preferred', mainsnak: {snaktype: 'novalue'}}]
}), ['P31']);
assert.deepEqual(properties({
  P31: [claim('Q2')],
  P17: [{mainsnak: {snaktype: 'somevalue'}}],
  P403: [claim('invalid')]
}), ['P403']);
assert.throws(() => api.normaliseEntity({entities: {Q1: {missing: ''}}}, 'Q1', ['de']));

const existing = {code: 'existing', message: 'Existing QA'};
const river = {wikidata_id: 'Q1', metadata: {qa_findings: [existing]}};
const lake = {wikidata_id: 'Q1', entity_kind: 'waterbody'};
const state = {selectedRiver: river, wikidataQaFindings: [], wikidataOperators: [], debugMode: false,
  selectedRiverId: 'Q1', manifestByQid: new Map()};
let renders = 0;
const stub = () => {};
const nameTable = {};
const publicContent = [];
const debugContent = [];
const context = {
  state, metadataApi: api,
  elements: {
    wikidataMetadata: {
      replaceChildren: () => { publicContent.length = 0; },
      append: (...nodes) => publicContent.push(...nodes)
    },
    debugNameComparison: {
      replaceChildren: (...nodes) => debugContent.splice(0, debugContent.length, ...nodes)
    }
  },
  document: {createElement: () => ({})}, renderDebugFindings: () => { ++renders; },
  renderNameComparison: () => nameTable,
};
for (const name of [
  'osmNameTags',
  'renderWikidataIdentifiers', 'renderDibavodIdentifier', 'loadWikidataImage', 'renderWikidataMeasurements',
  'renderRiverElevations', 'renderDrainageChain',
  'renderMetadataLinks', 'renderFactComparison',
]) context[name] = stub;
function extract(name) {
  const start = app.indexOf('  function ' + name + '(');
  return app.slice(start, app.indexOf('\n  function ', start + 10));
}
vm.createContext(context);
vm.runInContext(['groupWaterwayFindings', 'operatorQaFindings', 'riverQaFindings', 'osmMetadataObjects', 'osmRiverNameObjects',
  'displayedOsmWayIds', 'wikidataWayFinding', 'tributarySideLabel', 'renderWikidataResult'].map(extract).join('\n'), context);
const result = normalise({P31: [claim('Q2')], P17: [claim('Q3')]});
assert.equal(context.riverQaFindings(river).length, 1);
context.renderWikidataResult(river, result, 1);
assert.deepEqual(debugContent, [nameTable]);
assert.ok(!publicContent.includes(nameTable));
assert.equal(renders, 0);
const findings = context.riverQaFindings(river);
assert.equal(findings.length, 2);
assert.equal(findings[1].code, 'missing_wikidata_statement');
assert.match(findings[1].message, /Mündungsgewässer.*P403/);
assert.equal(context.riverQaFindings(lake).length, 0);
state.debugMode = true;
context.renderWikidataResult(river, result, 1);
assert.equal(renders, 1);
state.selectedRiver = lake;
state.wikidataQaFindings = [];
context.renderWikidataResult(lake, result, 2);
assert.deepEqual(debugContent, [nameTable]);
assert.ok(!publicContent.includes(nameTable));
assert.equal(renders, 2);
assert.equal(context.riverQaFindings(lake).length, 0);
state.manifestByQid.set('Q1', {river_id: 'Q1', osm_way_ids: [20, 21]});
context.renderWikidataResult(lake, result, 2);
const [missing] = context.riverQaFindings(lake);
assert.equal(missing.code, 'wikidata_osm_way_mismatch');
assert.equal(missing.wikidata_id, 'Q1');
assert.match(missing.message, /fehlt.*P10689.*20, 21/);
const way = value => ({mainsnak: {snaktype: 'value', datavalue: {value}}});
context.renderWikidataResult(lake, normalise({P10689: [way('20'), way('22')]}), 2);
assert.match(context.riverQaFindings(lake)[0].message, /weicht ab.*20, 21.*20, 22/);
context.renderWikidataResult(lake, normalise({P10689: [way('20')]}), 2);
assert.match(context.riverQaFindings(lake)[0].message, /weicht ab/);
context.renderWikidataResult(lake, normalise({P10689: [way('21'), way('20')]}), 2);
assert.equal(context.riverQaFindings(lake).length, 0);
state.manifestByQid.get('Q1').osm_relation_ids = [10];
context.renderWikidataResult(lake, result, 2);
assert.equal(context.riverQaFindings(lake).length, 0);
lake.metadata = {osm_objects: [
  {object_type: 'relation', osm_id: 10, roles: ['main'], tags: {operator: 'Gemeinde'}}
]};
context.renderWikidataResult(lake, normalise({P137: [claim('Q7')]}), 2);
assert.match(context.riverQaFindings(lake)[0].message, /operator:wikidata=Q7\./);
context.renderWikidataResult(lake, result, 2);
assert.doesNotMatch(context.riverQaFindings(lake)[0].message, /Q7/);
state.selectedRiver = river;
river.name = 'Oder';
river.mouth_receiver = {wikidata_id: 'Q2', bank: 'left', name: 'Rhume'};
const sides = [{side: 'right'}];
const withSide = {...result, facts: {...result.facts, mouths: [{qid: 'Q2'}], tributarySides: sides}};
context.renderWikidataResult(river, withSide, 3);
const ordered = context.riverQaFindings(river);
assert.equal(ordered[0].severity, 'error');
assert.equal(ordered[0].code, 'wikidata_tributary_side_mismatch');
assert.match(ordered[0].message, /Oder → Rhume:.*P3871.*Fließrichtung.*Rhume.*OSM-Modell „links“.*Wikidata gibt „rechts“/);
assert.match(ordered[0].message, /ändere P3871 in Wikidata auf „links“/);
assert.equal(ordered[0].receiver_wikidata_id, 'Q2');
assert.equal(ordered[1].code, 'existing');
assert.equal(ordered[2].severity, 'warning');
context.renderWikidataResult(river, {...withSide, facts: {...withSide.facts,
  tributarySides: [...sides, {side: 'left'}]}}, 4);
assert.ok(!context.riverQaFindings(river).some(finding => finding.severity === 'error'));
console.log(JSON.stringify(true));
'''
    assert _run_node(source.replace("__MODULE__", json.dumps(str(METADATA_JS)))
                           .replace("__APP__", json.dumps(str(APP_JS)))) is True


@pytest.mark.skipif(NODE is None, reason="Node.js is not available")
def test_debug_checks_osm_operator_tags_and_suggests_unique_wikidata_operator():
    source = r'''
const assert = require('node:assert/strict');
const fs = require('node:fs'), vm = require('node:vm');
require(__MODULE__);
const api = globalThis.FLUSSDIAGRAMME_METADATA;
const app = fs.readFileSync(__APP__, 'utf8');
function extract(name) {
  const start = app.indexOf('  function ' + name + '(');
  return app.slice(start, app.indexOf('\n  function ', start + 10));
}
const record = (id, tags, roles = ['main']) => ({
  object_type: 'way', osm_id: id, roles, tags
});
const river = {metadata: {osm_objects: [
  record(10, {operator: 'Wasserverband'}),
  record(11, {operator: 'Wasserverband', 'operator:wikidata': 'Q2'}),
  record(12, {'operator:wikidata': 'Q3'}),
  record(13, {}),
  record(14, {operator: 'Nebenflussverband'}, ['branch'])
]}};
const lake = {entity_kind: 'waterbody', metadata: {osm_objects: [
  record(20, {operator: 'Gemeinde', 'operator:wikidata': ' '})
]}};
const state = {selectedRiver: river, wikidataQaFindings: [], wikidataOperators: []};
const context = {state};
vm.createContext(context);
vm.runInContext(['groupWaterwayFindings', 'operatorQaFindings', 'riverQaFindings', 'osmMetadataObjects',
  'osmRiverNameObjects'].map(extract).join('\n'), context);

const finding = context.riverQaFindings(river);
assert.equal(finding.length, 1);
assert.equal(finding[0].code, 'missing_operator_wikidata');
assert.equal(finding[0].object_type, 'way');
assert.equal(finding[0].osm_id, 10);
assert.equal(finding[0].message, 'Für „Wasserverband“ fehlt in OSM operator:wikidata.');

const claim = id => ({rank: 'normal', mainsnak: {snaktype: 'value', datavalue: {value: {id}}}});
function operators(...ids) {
  return api.normaliseEntity({entities: {Q1: {claims: {P137: ids.map(claim)}}}}, 'Q1', ['de']).facts.operators;
}
state.wikidataOperators = operators('Q2', 'Q2');
assert.match(context.riverQaFindings(river)[0].message, /P137.*operator:wikidata=Q2\./);
assert.doesNotMatch(context.riverQaFindings(lake)[0].message, /Q2/);
state.wikidataOperators = operators('Q2', 'Q3');
assert.equal(context.riverQaFindings(river)[0].message, finding[0].message);
state.selectedRiver = lake;
state.wikidataOperators = operators('Q4');
assert.match(context.riverQaFindings(lake)[0].message, /Gemeinde.*operator:wikidata=Q4\./);
console.log(JSON.stringify(true));
'''
    assert _run_node(source.replace("__MODULE__", json.dumps(str(METADATA_JS)))
                           .replace("__APP__", json.dumps(str(APP_JS)))) is True


@pytest.mark.skipif(NODE is None, reason="Node.js is not available")
def test_wikidata_tributary_side_correction_requires_unambiguous_conflict():
    source = r'''
const assert = require('node:assert/strict');
const fs = require('node:fs');
require(__MODULE__);
const api = globalThis.FLUSSDIAGRAMME_METADATA;
const app = fs.readFileSync(__APP__, 'utf8');
const receiver = {bank: 'left', wikidata_id: 'Q2'};
const left = {side: 'left'}, right = {side: 'right'}, unsupported = {side: null};
const facts = {mouths: [{qid: 'Q2'}], tributarySides: [right]};
const correction = api.tributarySideCorrection;
assert.equal(correction(receiver, facts), 'left');
assert.equal(correction({...receiver, bank: 'right'}, {...facts, tributarySides: [left]}), 'right');
for (const sides of [[], [left], [left, right], [right, unsupported], [unsupported]]) {
  assert.equal(correction(receiver, {...facts, tributarySides: sides}), null);
}
for (const mouths of [[], [{qid: 'Q3'}], [{qid: 'Q2'}, {qid: 'Q3'}]]) {
  assert.equal(correction(receiver, {...facts, mouths}), null);
}
assert.equal(correction({bank: 'left'}, facts), null);
assert.equal(correction({...receiver, bank: null}, facts), null);

const start = app.indexOf('    const modelSide = river.mouth_receiver');
const end = app.indexOf('    const countLabels', start);
const renderSideRow = new Function('river', 'facts', 'metadataApi', 'document', 'body',
  'addFactRow', 'metadataValueList', 'tributarySideValue', 'tributarySideLabel', 'factStatus',
  app.slice(start, end));
function sideStatus(receiver, facts) {
  let output;
  renderSideRow({mouth_receiver: receiver}, facts, api, {createTextNode: value => value}, null,
    (body, label, osm, wd, status) => { output = status; },
    values => values, value => value, side => ({left: 'Links', right: 'Rechts'})[side],
    (status, label) => [status, label]);
  return output;
}
assert.deepEqual(sideStatus(receiver, facts), ['different', 'Wikidata-Korrektur (P3871) nach OSM: Links']);
assert.deepEqual(sideStatus(receiver, {...facts, mouths: [{qid: 'Q3'}]}), ['different', 'abweichend']);
console.log(JSON.stringify(true));
'''
    assert _run_node(source.replace("__MODULE__", json.dumps(str(METADATA_JS)))
                           .replace("__APP__", json.dumps(str(APP_JS)))) is True


@pytest.mark.skipif(NODE is None, reason="Node.js is not available")
def test_osm_names_exclude_source_tags():
    module = json.dumps(str(METADATA_JS))
    result = _run_node(
        f"""
        require({module});
        const osm = globalThis.FLUSSDIAGRAMME_METADATA.osmNames([{{
          object_type: "way",
          osm_id: 1,
          tags: {{
            name: "Testbach",
            alt_name: "Alter Bach",
            "name:en": "Test Brook",
            "name:source": "Messtischblatt 4129: Bad Harzburg (Auflage 1934).",
            "name:de:source": "Karte",
            "name:source:date": "1934",
            "alt_name:source": "Archiv"
          }}
        }}]);
        console.log(JSON.stringify(osm.map((entry) => [entry.key, entry.value])));
        """
    )
    assert result == [
        ["name", "Testbach"],
        ["alt_name", "Alter Bach"],
        ["name:en", "Test Brook"],
    ]


@pytest.mark.skipif(NODE is None, reason="Node.js is not available")
def test_calculated_distances_round_up_consistently_without_changing_comparison():
    result = _run_node(r'''
require(__MODULE__);
const api = globalThis.FLUSSDIAGRAMME_METADATA;
const values = [0, 0.001, 1, 1.23, 1.23001, 7.371, 1.2300000000000002];
const model = {perimeter_m: 1230.01};
const facts = {perimeters: [{kilometres: 1.23001}]};
const row = api.waterbodyFactRows([], facts, model).find(row => row.label === 'Umfang (P2547)');
console.log(JSON.stringify({
    labels: values.map(api.formatCalculatedKilometres),
    invalid: [null, -1, NaN, Infinity].map(api.formatCalculatedKilometres),
    row,
    original: model.perimeter_m
}));
'''.replace('__MODULE__', json.dumps(str(METADATA_JS))))
    assert result["labels"] == ["0,00 km", "0,01 km", "1,00 km", "1,23 km", "1,24 km", "7,38 km", "1,23 km"]
    assert result["invalid"] == ["—"] * 4
    assert result["row"]["osm"][0]["label"] == "1,24 km"
    assert result["row"]["status"] == "exact"
    assert result["original"] == 1230.01

@pytest.mark.skipif(NODE is None, reason="Node.js is not available")
def test_gallery_collects_all_image_types_ranks_and_osm_without_panoramas():
    result = _run_node(r'''
require(__MODULE__);
const api=globalThis.FLUSSDIAGRAMME_METADATA;
const claim=(filename,rank='normal',datatype='commonsMedia')=>({
    rank,mainsnak:{snaktype:'value',datatype,datavalue:{value:filename}}
});
const entity={id:'Q1',claims:{
    P18:[claim('Ordinary.jpg'),claim('Preferred.jpg','preferred'),claim('Rejected.jpg','deprecated')],
    P5252:[claim('Winter.jpg')],
    P8592:[claim('Aerial.jpg')],
    P99999:[claim('Other.png'),claim('Sound.ogg'),claim('Foreign.jpg','normal','string')],
    P4291:[claim('Panorama.jpg')],
    P4640:[claim('Sphere.jpg')]
}};
const facts=api.normaliseEntity({entities:{Q1:entity}},'Q1',['de']).facts;
const files=groups=>groups.flat().map(image=>image.filename);
const osm=['Ordinary.jpg','OSM.jpg','Panorama.jpg','Sphere.jpg'];
console.log(JSON.stringify({
    summer:files(api.galleryCandidateGroups(facts,52,osm,new Date(2026,6,1))),
    winter:files(api.galleryCandidateGroups(facts,52,osm,new Date(2026,11,1))),
    onlyOsm:files(api.galleryCandidateGroups({},null,['OSM.jpg','OSM.jpg']))
}));
'''.replace('__MODULE__',json.dumps(str(METADATA_JS))))
    assert result["summer"] == ["Preferred.jpg", "Ordinary.jpg", "Winter.jpg", "Aerial.jpg", "Other.png", "OSM.jpg"]
    assert result["winter"] == ["Winter.jpg", "Preferred.jpg", "Ordinary.jpg", "Aerial.jpg", "Other.png", "OSM.jpg"]
    assert result["onlyOsm"] == ["OSM.jpg"]


@pytest.mark.skipif(NODE is None, reason="Node.js is not available")
def test_river_elevations_discharge_and_drainage_chain():
    source = r'''
require(__MODULE__);
const assert = require('node:assert/strict');
const api = globalThis.FLUSSDIAGRAMME_METADATA;
const item = id => ({datavalue: {value: {id}}});
const quantity = (amount, unit) => ({datavalue: {value: {amount, unit}}});
const claim = mainsnak => ({rank: 'normal', mainsnak});
const entity = {claims: {
  P885: [{...claim(item('Q2')), qualifiers:{P2044:[quantity('+800','Q11573')]}}],
  P403: [{...claim(item('Q3')), qualifiers:{P2044:[quantity('+200','Q11573')]}}],
  P2225: [claim(quantity('+3.4','Q794261'))]
}};
const data = api.normaliseEntity({entities:{Q1:entity}}, 'Q1', ['de']);
assert.equal(data.facts.discharges[0].cubicMetresPerSecond, 3.4);
const river = {source_node_id:11,mouth_node_id:12,main_length_km:50};
assert.deepEqual(api.riverElevations(river, data.facts), {
  source:{metres:800,source:'Wikidata'}, mouth:{metres:200,source:'Wikidata'},
  difference:600, gradient:12
});
river.metadata = {osm_objects:[{object_type:'node',osm_id:11,tags:{ele:'900 m'}}]};
assert.equal(api.riverElevations(river, data.facts).source.metres, 900);
assert.equal(api.riverElevations(river).gradient, null);

const receivers = {
  Q3:{labels:{de:{value:'Rhume'}},sitelinks:{dewiki:{title:'Rhume'}},claims:{P403:[claim(item('Q4'))]}},
  Q4:{labels:{de:{value:'Leine'}},claims:{P403:[claim(item('Q1'))]}}
};
let requests = 0;
const client = api.createClient({endpoint:'https://example.test',languages:['de'],fetchImpl:async url => {
  ++requests;
  const id = url.searchParams.get('ids');
  return {ok:true,json:async () => ({entities:{[id]:receivers[id]}})};
}});
(async () => {
  const chain = await client.loadDrainage('Q1', data.facts.mouths);
  assert.deepEqual(chain.map(item => item.label), ['Rhume','Leine']);
  assert.equal(chain[0].url, 'https://de.wikipedia.org/wiki/Rhume');
  await client.loadDrainage('Q1', data.facts.mouths);
  assert.equal(requests, 2);
  assert.deepEqual(await client.loadDrainage('Q1', [{qid:'Q3'},{qid:'Q4'}]), []);
  console.log(JSON.stringify(true));
})().catch(error => { console.error(error); process.exitCode = 1; });
'''
    assert _run_node(source.replace("__MODULE__", json.dumps(str(METADATA_JS))))

@pytest.mark.skipif(NODE is None, reason="Node.js is not available")
def test_metadata_source_uses_one_accessible_control_for_all_sources():
    source = r'''
const assert = require('node:assert/strict');
const fs = require('node:fs'), vm = require('node:vm');
const app = fs.readFileSync(__APP__, 'utf8');
class Element {
  constructor(tag) { this.tag = tag; this.children = []; this.attributes = {}; }
  append(...children) { this.children.push(...children); }
  setAttribute(name, value) { this.attributes[name] = value; }
}
const context = {document: {
  createElement: tag => new Element(tag), createDocumentFragment: () => new Element('fragment')
}};
vm.createContext(context);
for (const name of ['externalLink', 'valueWithSource']) {
  const start = app.indexOf('  function ' + name + '(');
  vm.runInContext(app.slice(start, app.indexOf('\n  function ', start + 10)), context);
}
const result = context.valueWithSource('405600000100', {label: 'OpenStreetMap'},
  {label: 'Wikidata', url: 'https://www.wikidata.org/wiki/Q854608#P7227'});
const [value, , marker] = result.children;
assert.equal(value, '405600000100');
const [button, tooltip, popover] = marker.children;
assert.equal(button.tag, 'button');
assert.equal(button.attributes['aria-label'], 'Quelle: OpenStreetMap · Wikidata');
assert.equal(button.children[0].textContent, 'i');
assert.equal(tooltip.textContent, 'OpenStreetMap · Wikidata');
assert.equal(button.popoverTargetElement, popover);
assert.equal(popover.attributes.popover, 'auto');
assert.equal(popover.children[1].children[1].href, 'https://www.wikidata.org/wiki/Q854608#P7227');
const calculated = context.valueWithSource('574 m', {label: 'Berechnet', detail: 'Quellhöhe minus Mündungshöhe.'});
assert.equal(calculated.children[2].children[2].children[0].children[1], 'Quellhöhe minus Mündungshöhe.');
console.log(JSON.stringify(true));
'''
    assert _run_node(source.replace("__APP__", json.dumps(str(APP_JS)))) is True


@pytest.mark.skipif(not NODE, reason="Node.js required")
def test_waterway_josm_groups_old_findings_and_loads_role_segments():
    source = r"""
const app = require('fs').readFileSync(__APP__, 'utf8');
const editor = require(__EDITOR__);
const vm = require('vm');
const context = {osmEditor: editor};
for (const name of ['groupWaterwayFindings', 'findingIdentities', 'findingJosmUrl']) {
  const start = app.indexOf('  function ' + name + '(');
  vm.runInNewContext(app.slice(start, app.indexOf('\n  function ', start + 10)), context);
}
const legacy = (relation, way) => ({
  code: 'incomplete_waterway_relation', object_type: 'way', osm_id: way,
  details: {relation_ids: [relation]}
});
const groups = context.groupWaterwayFindings([
  legacy(42, 9), legacy(43, 7), legacy(42, 8), legacy(42, 9)
]);
groups.push(
  {code: 'missing_mouth_relation_member', object_type: 'relation', osm_id: 44,
   details: {mouth_node_id: 11, way_ids: [12]}},
  {code: 'missing_spring_relation_members', object_type: 'relation', osm_id: 45,
   details: {spring_node_ids: [21, 22], way_ids: [23, 24]}}
);
console.log(JSON.stringify(groups.map(group => context.findingJosmUrl(
  group, context.findingIdentities(group)
))));
"""
    assert _run_node(source.replace("__APP__", json.dumps(str(APP_JS)))
                           .replace("__EDITOR__", json.dumps(str(OSM_EDITOR_JS)))) == [
        "http://127.0.0.1:8111/load_object?objects=r42%2Cw8%2Cw9&relation_members=true",
        "http://127.0.0.1:8111/load_object?objects=r43%2Cw7&relation_members=true",
        "http://127.0.0.1:8111/load_object?objects=r44%2Cn11%2Cw12&relation_members=false",
        "http://127.0.0.1:8111/load_object?objects=r45%2Cn21%2Cn22%2Cw23%2Cw24&relation_members=false",
    ]
