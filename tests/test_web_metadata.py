import json
import shutil
import subprocess
from pathlib import Path

import pytest

from riverfahrplan.resources import default_web_dir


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
            "http://127.0.0.1:8111/load_object?objects=r456&relation_members=true"
        ),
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
def test_metadata_helpers_keep_osm_waterbody_id_provenance_and_compare_sources():
    module = json.dumps(str(METADATA_JS))
    result = _run_node(
        f"""
        require({module});
        const api = globalThis.RIVERFAHRPLAN_METADATA;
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
        "relatedProps": "labels|claims|info",
        "lengths": [
            {"amount": 102.5, "unitQid": "Q828224", "kilometres": 102.5}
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
        const api = globalThis.RIVERFAHRPLAN_METADATA;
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
        const api = globalThis.RIVERFAHRPLAN_METADATA;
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
        const api = globalThis.RIVERFAHRPLAN_METADATA;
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


def test_web_app_omits_side_breakdown_without_branches():
    app = APP_JS.read_text(encoding="utf-8")

    assert "let branchSummary = `${river.branches.length}`" in app
    assert "if (river.branches.length)" in app
    assert 'branchSummary += ` (${sideCounts.join(", ")})`' in app
    assert '"Nebengewässer",\n      branchSummary' in app


@pytest.mark.skipif(NODE is None, reason="Node.js is not available")
def test_metadata_compares_p131_only_with_linked_osm_areas():
    module = json.dumps(str(METADATA_JS))
    result = _run_node(
        f"""
        require({module});
        const api = globalThis.RIVERFAHRPLAN_METADATA;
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
        const api = globalThis.RIVERFAHRPLAN_METADATA;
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
        const api = globalThis.RIVERFAHRPLAN_METADATA;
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
            {"amount": 1250000, "unitQid": "Q25343", "squareMetres": 1250000},
            {"amount": 25, "unitQid": "Q35852", "squareMetres": 250000},
            {"amount": 1.5, "unitQid": "Q712226", "squareMetres": 1500000},
        ],
        "volumes": [
            {"amount": 24000000, "unitQid": "Q25517", "cubicMetres": 24000000},
            {
                "amount": 0.5,
                "unitQid": "Q4243638",
                "cubicMetres": 500000000,
            },
            {"amount": 7, "unitQid": "Q999", "cubicMetres": None},
        ],
    }


@pytest.mark.skipif(NODE is None, reason="Node.js is not available")
def test_metadata_normalises_and_compares_tributary_orientation():
    module = json.dumps(str(METADATA_JS))
    result = _run_node(
        f"""
        require({module});
        const api = globalThis.RIVERFAHRPLAN_METADATA;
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
const api=globalThis.RIVERFAHRPLAN_METADATA;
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
const api=globalThis.RIVERFAHRPLAN_RIVER_IDS;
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
