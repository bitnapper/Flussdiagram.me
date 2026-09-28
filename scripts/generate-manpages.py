#!/usr/bin/env python3
"""Regenerate the installed section 1 manpages from the actual CLI parsers."""

import argparse
import importlib
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from riverfahrplan import __version__  # noqa: E402


# Usage and examples describe the workflow; the OPTIONS section is read from
# the real parser, so it cannot silently omit a newly added CLI switch.
PAGES = {
    "riverfahrplan": (
        "cli", "Schematisches SVG für ein Gewässer erzeugen",
        "riverfahrplan [QID] [OPTIONEN]",
        "Lädt OSM-Daten aus Overpass oder einer lokalen Rohdatendatei, baut das Gewässermodell und schreibt River-JSON und SVG. Mit --river-json-input wird nur das SVG erneut gerendert.",
        "riverfahrplan Q445057 --osm-input oder.json --svg-output oder.svg",
    ),
    "riverfahrplan-regional-build": (
        "regional", "Regionale Gewässerseite aus OSM-PBFs erstellen",
        "riverfahrplan-regional-build --pbf-input REGION.osm.pbf --output DIR [OPTIONEN]",
        "Erstellt Gewässerdiagramme, Katalog, Manifest, Weboberfläche und Build-Reports. Mehrere --pbf-input-Argumente werden zu einem Datensatz zusammengeführt. --resume übernimmt vollständige vorhandene Diagramme nur bei unveränderten PBFs und Renderoptionen.",
        "riverfahrplan-regional-build --pbf-input region.osm.pbf --output dist --jobs auto --quiet",
    ),
    "riverfahrplan-catalogue": (
        "catalogue", "Räumlichen Gewässerkatalog erzeugen",
        "riverfahrplan-catalogue --pbf-input REGION.osm.pbf --output KATALOG.geojson [OPTIONEN]",
        "Liest OSM-Rohdaten oder einen regionalen PBF-Extrakt und erzeugt einen GeoJSON-Katalog. Mit --manifest werden die vorhandenen Diagramme als verfügbar gekennzeichnet.",
        "riverfahrplan-catalogue --pbf-input region.osm.pbf --manifest dist/manifest.json --output dist/catalogue.geojson",
    ),
    "riverfahrplan-manifest": (
        "manifest", "Manifest vorhandener Diagramme erstellen",
        "riverfahrplan-manifest --output MANIFEST.json [FALLVERZEICHNIS ...]",
        "Prüft River-JSON, GeoJSON und beide SVG-Versionen jedes Fallverzeichnisses und schreibt die Artefaktpfade in ein Manifest.",
        "riverfahrplan-manifest dist/rivers/Q445057 --output dist/manifest.json",
    ),
    "riverfahrplan-diagnose": (
        "diagnose", "Fehlendes Gewässer im Regional-Build untersuchen",
        "riverfahrplan-diagnose --output-dir DIR (--wikidata-id QID | --osm-relation-id ID | --osm-way-id ID)",
        "Vergleicht Build-Report, Katalog und Manifest und gibt den Status eines OSM-Objekts oder einer Wikidata-ID als JSON aus. Es wird kein Gewässer neu gerendert.",
        "riverfahrplan-diagnose --output-dir dist --osm-relation-id 15704005",
    ),
    "riverfahrplan-web-assets": (
        "web_assets", "Weboberfläche aus vorhandenem Manifest aktualisieren",
        "riverfahrplan-web-assets AUSGABEVERZEICHNIS [--site-url URL]",
        "Kopiert und versioniert die Webdateien und erzeugt SEO-Seiten und Sitemap aus dem vorhandenen Manifest, ohne Gewässerdiagramme neu zu rendern.",
        "riverfahrplan-web-assets dist",
    ),
    "riverfahrplan-wikidata-import": (
        "wikidata_import", "Wikidata-Importvorschläge für Zuflüsse erstellen",
        "riverfahrplan-wikidata-import RIVER.json --output ENTWURF.json [OPTIONEN]",
        "Erzeugt einen privaten, prüfbaren Entwurf für bislang nicht in Wikidata verzeichnete Nebenflüsse. QuickStatements müssen vor dem Import auf Dubletten und Quellen geprüft werden.",
        "riverfahrplan-wikidata-import dist/rivers/Q445057/river.json --output import.json",
    ),
    "riverfahrplan-elevation": (
        "elevation", "Geländeprofil entlang des Hauptlaufs berechnen",
        "riverfahrplan-elevation GEWAESSER.geojson --dem RASTER --source BESCHREIBUNG --output PROFIL.json",
        "Liest das Hauptlauf-GeoJSON und tastet ein lokales georeferenziertes Höhenraster entlang des Wasserwegs ab. Benötigt die optionale Rasterio-Abhängigkeit.",
        "riverfahrplan-elevation river.geojson --dem terrain.tif --source 'Lokales DGM' --output profile.json",
    ),
}

OPTION_HELP = {
    "cli": {
        "wikidata_id": "Wikidata-ID des Gewässers; Standard: Q445057 (Oder).",
        "queries": "Verzeichnis der Overpass-Abfragevorlagen.",
        "cache_dir": "Verzeichnis für zwischengespeicherte Overpass-Antworten.",
        "no_cache": "Overpass-Abfragen ohne Zwischenspeicherung ausführen.",
        "refresh_cache": "Zwischengespeicherte Antworten neu laden.",
    },
    "catalogue": {"output": "Pfad der GeoJSON-Ausgabedatei."},
    "regional": {
        "output": "Verzeichnis für Weboberfläche, Diagramme und Build-Reports.",
        "osmium_command": "Ausführbare osmium-Datei (Standard: osmium).",
        "layout_preset": "SVG-Layout auswählen (Standard: compact).",
        "vertical_scale": "Vertikale Abstände der Ereignisse (uniform oder proportional).",
        "stylesheet": "Eigene CSS-Datei für die erzeugten SVGs.",
        "quiet": "Nur Start, laufende Terminalanimation und Abschlussbericht ausgeben.",
        "fail_on_render_error": "Exit-Status 1, falls mindestens ein Gewässer nicht gerendert wurde.",
    },
    "wikidata_import": {
        "river_json": "Berechnetes River-JSON des betrachteten Gewässers.",
        "output": "Pfad zum prüfbaren JSON-Entwurf.",
        "language": "Sprache für Wikidata-Beschriftungen (Standard: de).",
    },
    "diagnose": {
        "wikidata_id": "Gesuchte Wikidata-ID.",
        "osm_relation_id": "Gesuchte OSM-Relations-ID.",
        "osm_way_id": "Gesuchte OSM-Way-ID.",
    },
}


def roff(value):
    """Escape user-facing text for the beginning and body of a man line."""
    value = str(value).replace("\\", r"\e").replace("-", r"\-")
    if value.startswith((".", "'")):
        value = r"\&" + value
    return value


def option_label(action):
    if action.option_strings:
        names = ", ".join(action.option_strings)
        if action.nargs != 0:
            names += " " + (action.metavar or action.dest.upper().replace("_", "-"))
        return names
    return action.metavar or action.dest.upper()


def render_page(command, spec):
    module_name, title, synopsis, description, example = spec
    parser = importlib.import_module(f"riverfahrplan.{module_name}").make_parser()
    lines = [
        f'.TH {command.upper()} 1 "2026-09-28" "osm-river-fahrplan {__version__}"',
        ".SH NAME", f"{roff(command)} \\- {roff(title)}",
        ".SH SYNOPSIS", ".nf", roff(synopsis), ".fi",
        ".SH DESCRIPTION", roff(description), ".SH OPTIONS",
    ]
    for action in parser._actions:
        if action.help == argparse.SUPPRESS:
            continue
        help_text = action.help or OPTION_HELP.get(module_name, {}).get(action.dest)
        if not help_text:
            raise ValueError(f"Undokumentierte Option: {command} {action.dest}")
        lines.extend((".TP", f".B {roff(option_label(action))}",
                      roff(help_text)))
    lines.extend((".SH EXAMPLE", ".nf", roff(example), ".fi", ".SH SEE ALSO"))
    other = [name for name in PAGES if name != command]
    lines.append(", ".join(f"{roff(name)}(1)" for name in other))
    return "\n".join(lines) + "\n"


def main():
    target = ROOT / "man"
    target.mkdir(exist_ok=True)
    for command, spec in PAGES.items():
        (target / f"{command}.1").write_text(
            render_page(command, spec), encoding="utf-8",
        )
    print(f"{len(PAGES)} Manpages erzeugt in {target}")


if __name__ == "__main__":
    main()
