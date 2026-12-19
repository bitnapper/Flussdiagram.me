import argparse
import json
from pathlib import Path
import re
import pytest
from native_test_api import build_graph
from native_test_api import build_river_model
from flussdiagramme.manifest import MANIFEST_SCHEMA_VERSION, manifest_entry, write_manifest
from native_test_api import process
from flussdiagramme.relation_members import relation_way_ids
from flussdiagramme.resources import default_web_dir
from native_test_api import render_svg
from flussdiagramme.web_assets import copy_web_assets, prepare_web_site
FIXTURE = Path(__file__).parent / "fixtures" / "simple_river.json"
MULTIWAY_FIXTURE = Path(__file__).parent / "fixtures" / "multiway_side_stream.json"
WEB_DIR = default_web_dir()

def _rewrite_json(path, data):
    path.write_text(json.dumps(data), encoding="utf-8")

def test_static_web_app_uses_local_oss_assets_and_generated_indexes():
    html = (WEB_DIR / 'index.html').read_text(encoding='utf-8')
    imprint = (WEB_DIR / 'impressum.html').read_text(encoding='utf-8')
    privacy = (WEB_DIR / 'datenschutz.html').read_text(encoding='utf-8')
    app = (WEB_DIR / 'app.js').read_text(encoding='utf-8')
    metadata = (WEB_DIR / 'metadata.js').read_text(encoding='utf-8')
    osm_editor = (WEB_DIR / 'osm-editor.js').read_text(encoding='utf-8')
    css = (WEB_DIR / 'app.css').read_text(encoding='utf-8')
    config = (WEB_DIR / 'config.js').read_text(encoding='utf-8')
    assert 'href="vendor/leaflet.css"' in html
    assert 'src="vendor/leaflet.js"' in html
    assert 'src="metadata.js"' in html
    assert html.index('src="metadata.js"') < html.index('src="app.js"')
    assert 'href="app.css"' in html
    assert 'href="app.css"' in imprint
    assert 'href="app.css"' in privacy
    assert 'app.css?v=' not in imprint
    assert 'app.css?v=' not in privacy
    assert 'src="app.js"' in html
    assert 'src="river-ids.js"' in html
    assert html.index('src="river-ids.js"') < html.index('src="app.js"')
    assert 'fetch(url, { cache: "no-cache", ...options })' in app
    assert 'riverIds.wikidataHash(qid, window.location.hash)' in app
    assert 'riverIds.resolveHash(window.location.hash, state.manifest.rivers)' in app
    assert 'src="osm-map-link.js"' in html
    assert html.index('src="osm-map-link.js"') < html.index('src="app.js"')
    assert 'id="osm-map-link"' in html
    assert 'target="_blank" rel="noopener noreferrer"' in html
    assert 'map.on("moveend zoomend"' in app
    assert 'updateOsmMapLink();' in app
    assert 'window.location.pathname.endsWith("/index.html")' in app
    assert 'history.replaceState(history.state, "", url)' in app
    assert 'href="./"' in imprint
    assert 'href="./"' in privacy
    assert 'cdn' not in html.lower()
    assert 'fonts.googleapis.com' not in html.lower()
    assert 'fonts.gstatic.com' not in html.lower()
    assert '<link rel="canonical" href="https://flussdiagram.me/">' in html
    assert '<title>Flussdiagram.me – World Wide Waterways</title>' in html
    assert 'href="https://flussdiagram.me/"' in html
    assert 'href="https://www.openstreetmap.org/">OSM</a>' in html
    assert 'href="https://www.wikidata.org/">Wikidata</a>' in html
    assert 'World Wide Waterways:' in html
    assert 'href="impressum.html"' in html
    assert 'href="datenschutz.html"' in html
    assert '<script' not in imprint.lower()
    assert '<script' not in privacy.lower()
    assert '@bitnapper:datenburg.org' in imprint
    assert '@bitnapper:datenburg.org' in privacy
    assert 'privates, nicht-kommerzielles Projekt' in imprint
    assert 'https://tile.openstreetmap.org/' in privacy
    assert 'https://www.wikidata.org/w/api.php' in privacy
    assert 'https://commons.wikimedia.org/' in privacy
    assert 'https://upload.wikimedia.org/' in privacy
    assert 'IP-Adresse' in privacy
    assert 'kein externer Font-Dienst' in privacy
    assert 'aria-current="page"' in imprint
    assert 'aria-current="page"' in privacy
    assert 'Flussfahrplan' not in html
    assert 'manifest.json' in config
    assert 'web-index.json' in config
    assert 'catalogueMinZoom: 13' in config
    assert 'https://www.wikidata.org/w/api.php' in config
    assert 'catalogueMinZoom: 13' in app
    assert 'zoomSnap: 0.25' in config
    assert 'zoomSnap: config.zoomSnap' in app
    assert 'L.geoJSON' in app
    assert 'map.fitBounds' in app
    assert 'const bounds = catalogueBounds(index.bbox)' in app
    assert 'map.setMaxBounds(bounds)' in app
    assert 'maxBoundsViscosity: 1.0' in app
    assert 'maxZoom: identity ? 18 : 22' in app
    assert 'map.invalidateSize' in app
    assert 'featureIntersectsBounds(feature, viewport)' in app
    assert 'riverGeometryByQid: new Map()' in app
    assert 'prefetchVisibleRiverGeometry' not in app
    assert 'loadRiverGeometry(entry)' in app
    assert 'state.riverGeometryByQid.delete(qid)' in app
    assert 'feature.properties?.feature_type === "main_stem"' in app
    assert 'diagramHighlightLayer' in app
    assert 'indexDiagramFeatures(geometry)' in app
    assert 'elements.diagram.addEventListener("pointerover"' in app
    assert 'elements.diagram.addEventListener("focusin"' in app
    assert 'pointToLayer' in app
    assert 'data-wikidata-id' in app
    assert 'DOMParser' in app
    assert 'svg.style.setProperty("--diagram-native-width"' in app
    assert 'id="river-qid"' not in html
    assert 'class="close-button"' in html
    assert 'aria-label="Diagramm schließen"' in html
    assert 'id="debug-button"' in html
    assert 'aria-pressed="false"' in html
    assert 'id="debug-section"' in html
    assert html.index('id="object-section"') < html.index('id="debug-section"')
    assert '#river-view > .debug-section' not in css
    assert '.debug-section {' not in css
    assert 'id="debug-findings"' in html
    assert 'id="debug-name-comparison"' in html
    assert 'elements.debugNameComparison.replaceChildren(' in app
    assert 'https://www.wikidata.org/wiki/' in app
    assert 'wikidataLink(river.wikidata_id)' in app
    assert 'river.metadata?.osm_objects' in app
    assert 'addMetadataRow(elements.riverMetadata, "Namen in OSM"' not in app
    assert 'osmRiverNameObjects(river)' in app
    assert 'renderFactComparison(river, data.facts)' in app
    assert '"Quelle", sourceDescription(river)' in app
    assert 'Zusammenfluss von' in app
    assert '"Feuchtgebiet"' in app
    assert 'osmRecordsForObject(river, record)' in app
    assert 'river.metadata?.qa_findings' in app
    assert 'branch.qa_flags' in app
    assert 'renderQaLayer(findings)' in app
    assert 'state.debugMode' in app
    assert 'setDebugMode(!state.debugMode)' in app
    assert 'https://www.openstreetmap.org/edit?' in osm_editor
    assert 'FLUSSDIAGRAMME_OSM_EDITOR' in app
    assert 'state.expertMode' in app
    assert 'expertNameEditLinks(records)' in app
    assert 'osmEditor.josmRemoteUrl(record)' in app
    assert 'aria-label", "Bearbeitungslinks für abweichende OSM-Namen"' in app
    assert 'src="osm-editor.js"' in html
    assert '.expert-edit-link' in css
    assert 'osmObjectReference(osmRecord, state.debugMode)' in app
    assert '.debug-finding' in css
    assert '.debug-button[aria-pressed="true"]' in css
    assert '.metadata-values' in css
    assert 'wikidataClient.load(river.wikidata_id)' in app
    assert 'link.referrerPolicy = "no-referrer"' in app
    assert 'credentials: "omit"' in metadata
    assert 'referrerPolicy: "no-referrer"' in metadata
    assert 'compareNames' in metadata
    assert 'compareLength' in metadata
    assert 'compareEntityIds' in metadata
    assert 'preferredLanguages' in metadata
    assert 'quantityClaims(entity, "P2043")' in metadata
    assert 'itemFacts(entity, "P885")' in metadata
    assert 'itemFacts(entity, "P403")' in metadata
    assert 'imageClaims(entity, languages)' in metadata
    assert 'stringClaims(entity, "P3866")' in metadata
    assert 'itemFacts(entity, "P974")' in metadata
    assert 'itemFacts(entity, "P469")' in metadata
    assert '"P3871"' in metadata
    assert 'Q27834806: "left"' in metadata
    assert 'Q25303601: "right"' in metadata
    assert 'compareTributarySide' in metadata
    assert '"Orografische Zuflussseite"' in app
    assert 'river.mouth_receiver?.bank' in app
    assert 'Links und rechts beziehen sich auf die Fließrichtung des Mündungsgewässers' in app
    assert 'term.title = explanation' in app
    assert 'term.tabIndex = 0' in app
    assert '.fact-term:focus-visible' in css
    assert '"P2046"' in metadata
    assert '"P2234"' in metadata
    assert '"squareMetres"' in metadata
    assert '"cubicMetres"' in metadata
    assert '"Wasserfläche"' in app
    assert '"Volumen"' in app
    assert '"Fläche (Wikidata)"' not in app
    assert '"Volumen (Wikidata)"' not in app
    assert 'renderWikidataMeasurements(data.facts, river)' in app
    assert '.wikidata-measurements' in css
    assert 'compareCounts' in metadata
    assert 'renderFactComparison(river, data.facts)' in app
    assert 'loadWikidataImage(river, data.facts, requestId)' in app
    assert 'createCommonsClient' in metadata
    assert 'projectIcon(project)' in app
    assert 'document.createElementNS("http://www.w3.org/2000/svg"' in app
    assert '"metadata-link-language"' in app
    assert '.metadata-project-icon' in css
    assert '.metadata-link-language' in css
    assert 'id="river-image"' in html
    assert 'id="river-identifiers"' in html
    assert 'elements.riverImage.replaceChildren' in app
    assert '"Wikidata-ID"' in app
    assert '"OSM-Relation"' in app
    assert '.river-identifiers' in css
    assert 'image.referrerPolicy = "no-referrer"' in app
    assert 'LAWA-Gewässerkennzahl' in app
    assert '"Länge"' in app
    assert '["Quelle", modelSourceFacts(river)' in app
    assert '["Mündung", modelMouthFacts(river)' in app
    assert '--side-panel-max-width: 52rem' in css
    assert 'clamp(var(--side-panel-min-width), 50%, var(--side-panel-max-width))' in css
    assert '--diagram-fallback-width: 800px' in css
    assert 'max-width: var(--diagram-native-width, var(--diagram-fallback-width))' in css
    assert 'width: 100%' in css
    assert 'overflow-x: hidden' in css
    assert '.name-comparison .comparison-result' in css
    assert 'badge.setAttribute("aria-label", label)' in app
    assert 'badge.title = label' in app
    assert '.diagram svg .event-label' in css
    assert 'font-size: 16px' in css
    assert '@media (prefers-color-scheme: dark)' in css
    assert 'color-scheme: light dark' in css
    assert '.diagram svg .background' in css
    assert '.diagram svg text' in css
    assert 'fill: var(--diagram-ink)' in css
    assert '--diagram-symbol-fill' in css
    assert 'linear-gradient(#fff, #f7fbfc)' not in css
    assert 'font-family: "B612"' in css
    assert 'url("fonts/B612-Regular.ttf")' in css
    assert 'url("fonts/B612-Bold.ttf")' in css
    assert css.count('font-display: swap') == 5
    assert 'font-family: "Libertinus Serif", Georgia, serif;' in css
    assert 'fonts.googleapis.com' not in css.lower()
    assert 'fonts.gstatic.com' not in css.lower()
    assert '.site-tagline' in css
    assert '.legal-content' in css
    assert '.legal-nav' in css
    assert '.eyebrow a:hover' in css
    assert 'river-selected' not in app
    assert (WEB_DIR / 'vendor' / 'leaflet.js').is_file()
    assert (WEB_DIR / 'vendor' / 'leaflet.css').is_file()
    licence = (WEB_DIR / 'vendor' / 'LEAFLET-LICENSE').read_text(encoding='utf-8')
    assert 'BSD 2-Clause License' in licence

def test_web_asset_copy_adds_content_versions(tmp_path):
    versions = copy_web_assets(WEB_DIR, tmp_path)
    html = (tmp_path / "index.html").read_text(encoding="utf-8")
    css = (tmp_path / "app.css").read_text(encoding="utf-8")
    imprint = (tmp_path / "impressum.html").read_text(encoding="utf-8")
    privacy = (tmp_path / "datenschutz.html").read_text(encoding="utf-8")

    for asset in (
        "favicon.svg",
        "vendor/leaflet.css",
        "app.css",
        "vendor/leaflet.js",
        "metadata.js",
        "osm-map-link.js",
        "osm-editor.js",
        "river-ids.js",
        "app.js",
    ):
        assert f'{asset}?v={versions[asset]}' in html
        assert re.fullmatch(r"[0-9a-f]{12}", versions[asset])

    for font in (
        "fonts/B612-Regular.ttf",
        "fonts/B612-Bold.ttf",
        "fonts/LibertinusSerif-Regular.otf",
        "fonts/LibertinusSerif-Semibold.otf",
        "fonts/LibertinusSerif-Bold.otf",
    ):
        assert f'{font}?v={versions[font]}' in css
        assert re.fullmatch(r"[0-9a-f]{12}", versions[font])

    assert 'src="config.js"' in html
    assert 'src="config.js?v=' not in html
    assert f'app.css?v={versions["app.css"]}' in imprint
    assert f'app.css?v={versions["app.css"]}' in privacy
    assert "app.css?v=110" not in imprint
    assert "app.css?v=110" not in privacy
    assert (tmp_path / "vendor" / "leaflet.js").read_bytes() == (
        WEB_DIR / "vendor" / "leaflet.js"
    ).read_bytes()

def test_darkmode_chevrons_use_a_dedicated_high_contrast_colour():
    css = (WEB_DIR / "app.css").read_text(encoding="utf-8")
    svg_css = (Path(__file__).parents[1] / "src" / "flussdiagramme" / "styles" / "default.css").read_text(encoding="utf-8")
    for stylesheet in (css, svg_css):
        assert "--flow-main:#087ea0" in stylesheet
        assert "--flow-chevron:#fff" in stylesheet
        assert "--flow-main:#52cbe7" in stylesheet
        assert "--flow-chevron:#12232e" in stylesheet
        assert "prefers-color-scheme:dark" in stylesheet
        assert "fill:var(--flow-chevron)" in stylesheet

def test_darkmode_underground_outline_uses_a_high_contrast_colour():
    css = (WEB_DIR / "app.css").read_text(encoding="utf-8")
    svg_css = (
        Path(__file__).parents[1]
        / "src" / "flussdiagramme" / "styles" / "default.css"
    ).read_text(encoding="utf-8")
    assert "--diagram-underground-outline: #273744" in css
    assert "--diagram-underground-outline: #d9e5ea" in css
    assert "--underground-outline: var(--diagram-underground-outline)" in css
    assert "stroke: var(--diagram-underground-outline)" in css
    assert "stroke:var(--underground-outline,#273744)" in svg_css
