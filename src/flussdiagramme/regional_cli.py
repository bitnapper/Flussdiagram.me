"""Regional entry point for the Rust build."""
import argparse
from pathlib import Path
import sys
from .build_options import DEFAULT_LAYOUT_PRESET, DEFAULT_VERTICAL_SCALE, VERTICAL_SCALE_MODES, LAYOUT_PRESET_NAMES, DEFAULT_SITE_URL, parse_region_bbox, parse_jobs

def make_parser():
    parser = argparse.ArgumentParser(description='Regionale statische Fluss-Webseite aus OSM-PBFs erzeugen')
    parser.add_argument('--pbf-input', action='append', type=Path, required=True, help='regionaler OSM-PBF-Extrakt; kann mehrfach angegeben werden')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--build-engine', choices=['rust'], default='rust', help='Nativer Build mit site/-Snapshot')
    parser.add_argument('--runtime-config', type=Path, help='native GEOS-/PROJ-Hostkonfiguration für --build-engine rust')
    parser.add_argument('--web-assets', type=Path, help='eigener Webressourcenbestand für --build-engine rust')
    parser.add_argument('--review-state', type=Path, help='native Review-State-Datei; Standard neben dem Ausgabeordner')
    parser.add_argument('--osmium-command', default='osmium')
    from .native_memory import parse_budget
    parser.add_argument('--native-cache-mib', type=parse_budget, default='auto', help='Rust-Build: auto aus verfügbarem RAM mit Reserve oder positive MiB-Zahl; gemeinsames Schätzbudget, keine RSS-Grenze. ')
    parser.add_argument('--file-limit-mib', type=int, help='MiB je Einzeldatei des Rust-Builds (Standard 512)')
    parser.add_argument('--publication-limit-mib', type=int, help='MiB je Gesamtkatalog, Stillgewässerindex und Manifest sowie für die HTML-Ausgabe insgesamt (Standard 8192, HTML höchstens 8192)')
    parser.add_argument('--native-model-batch-size', type=int, default=0, help='Rust-Engine: 0 nutzt den Standard 4, sonst 1–1024. ')
    parser.add_argument('--rust-command', type=Path, help='Pfad zum nativen Worker')
    parser.add_argument('--wikidata-id', action='append', dest='wikidata_ids', help='nur diese QID oder OSM-Kennung R123/W123 rendern; kann mehrfach angegeben werden')
    parser.add_argument('--region-bbox', type=parse_region_bbox, metavar='MIN_LON,MIN_LAT,MAX_LON,MAX_LAT', help='nur Gewässer rendern und veröffentlichen, die den Bereich schneiden')
    parser.add_argument('--layout-preset', choices=LAYOUT_PRESET_NAMES, default=DEFAULT_LAYOUT_PRESET, help='SVG-Layout: compact, wide oder metro mit diagonalen Anschlüssen')
    parser.add_argument('--vertical-scale', choices=VERTICAL_SCALE_MODES, default=DEFAULT_VERTICAL_SCALE)
    parser.add_argument('--site-url', default=DEFAULT_SITE_URL, help='öffentliche Basis-URL für Canonicals und Sitemap')
    parser.add_argument('--jobs', type=parse_jobs, default='auto', metavar='N|auto', help="parallele Flussprozesse; 'auto' reserviert 1 GiB RAM, rechnet mit 512 MiB je Worker und verwendet höchstens 4 (Standard: auto)")
    parser.add_argument('--quiet', action='store_true')
    parser.add_argument('-v', '--verbose', action='store_true', help='Rust: ausführliche Fortschritts-, Zeit- und Speichermeldungen')
    parser.add_argument('--stats', action='store_true', help='Rust: Abschlussstatistik mit Abschnittszeiten und langsamsten Flüssen')
    parser.add_argument('--incremental', action='store_true', help='nur Gewässer mit veränderten OSM-Inhalten, Nachbarschaft, Rendercode oder Einstellungen neu bauen')
    parser.add_argument('--fail-on-render-error', action='store_true')
    return parser

def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    parser = make_parser()
    args = parser.parse_args(argv)
    from .regional_native_cli import run
    return run(args, parser, argv)
if __name__ == '__main__':
    raise SystemExit(main())
