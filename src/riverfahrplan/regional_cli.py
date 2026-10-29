"""Lightweight regional entry point; import the selected build engine lazily."""
import argparse
from pathlib import Path
import sys

from .build_options import (DEFAULT_LAYOUT_PRESET, DEFAULT_VERTICAL_SCALE,
                            VERTICAL_SCALE_MODES, LAYOUT_PRESET_NAMES,
                            DEFAULT_SITE_URL, parse_region_bbox, parse_jobs)


def make_parser():
    parser = argparse.ArgumentParser(
        description="Regionale statische Fluss-Webseite aus OSM-PBFs erzeugen"
    )
    parser.add_argument(
        "--pbf-input",
        action="append",
        type=Path,
        required=True,
        help="regionaler OSM-PBF-Extrakt; kann mehrfach angegeben werden",
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--build-engine", choices=["python", "rust"], default="rust",
                        help="Standard rust: nativer Build mit site/-Snapshot; python: ausdrücklicher Referenz-/Fallbackpfad")
    parser.add_argument("--runtime-config", type=Path, help="native GEOS-/PROJ-Hostkonfiguration für --build-engine rust")
    parser.add_argument("--web-assets", type=Path, help="eigener Webressourcenbestand für --build-engine rust")
    parser.add_argument("--review-state", type=Path, help="native Review-State-Datei; Standard neben dem Ausgabeordner")
    parser.add_argument("--osmium-command", default="osmium")
    parser.add_argument("--model-backend", choices=["python", "rust", "compare", "native"], default="python",
                        help="portierte Modell-, QA- und statische Exportstufen (Standard: python)")
    parser.add_argument("--areas-backend", choices=["python", "rust", "compare"],
                        help="Gebietszuordnung: Standard rust bei --model-backend native, sonst python")
    parser.add_argument("--regional-backend", choices=["python", "native"], default="python",
                        help="native: Region einmal im Worker halten; benötigt --model-backend native")
    from .native_memory import parse_budget
    parser.add_argument("--native-cache-mib", type=parse_budget, default="auto",
                        help="Rust-Build: auto aus verfügbarem RAM mit Reserve oder positive MiB-Zahl; "
                             "gemeinsames Schätzbudget, keine RSS-Grenze. Python-Steuerung: auto = bisherige 2048 MiB je Worker")
    parser.add_argument("--native-model-workers", type=int, default=1,
                        help="1–32 Rust-Modellthreads; >1 benötigt aktivierten nativen Modell-Batch (Standard: 1)")
    parser.add_argument("--native-model-batch-size", type=int, default=0,
                        help="experimentell: 1–1024 Modelle je Rust-Batch, benötigt native und jobs=1; 0: aus")
    parser.add_argument("--native-worker-reuse", action="store_true",
                        help="experimentell: private Rust-Worker über parallele native Flussjobs wiederverwenden")
    parser.add_argument("--rust-command", type=Path, help="Pfad zum nativen Worker")
    parser.add_argument("--structural-qa-backend", choices=["python", "rust", "compare"], default="python",
                        help="Strukturprüfung; rust ermöglicht native PBF-Vorbereitung ohne vollständige Python-Region")
    parser.add_argument(
        "--wikidata-id",
        action="append",
        dest="wikidata_ids",
        help="nur diese QID oder OSM-Kennung R123/W123 rendern; kann mehrfach angegeben werden",
    )
    parser.add_argument(
        "--region-bbox",
        type=parse_region_bbox,
        metavar="MIN_LON,MIN_LAT,MAX_LON,MAX_LAT",
        help="nur Gewässer rendern und veröffentlichen, die den Bereich schneiden",
    )
    parser.add_argument(
        "--layout-preset",
        choices=LAYOUT_PRESET_NAMES,
        default=DEFAULT_LAYOUT_PRESET,
        help="SVG-Layout: compact, wide oder metro mit diagonalen Anschlüssen",
    )
    parser.add_argument(
        "--vertical-scale",
        choices=VERTICAL_SCALE_MODES,
        default=DEFAULT_VERTICAL_SCALE,
    )
    parser.add_argument("--stylesheet", type=Path)
    parser.add_argument("--site-url", default=DEFAULT_SITE_URL,
                        help="öffentliche Basis-URL für Canonicals und Sitemap")
    parser.add_argument(
        "--jobs", type=parse_jobs, default="auto", metavar="N|auto",
        help=("parallele Flussprozesse; 'auto' reserviert 1 GiB RAM, rechnet "
              "mit 512 MiB je Worker und verwendet höchstens 4 (Standard: auto)"),
    )
    parser.add_argument("--quiet", action="store_true")
    parser.add_argument("-v", "--verbose", action="store_true",
                        help="Rust: ausführliche Fortschritts-, Zeit- und Speichermeldungen")
    parser.add_argument("--stats", action="store_true",
                        help="Rust: Abschlussstatistik mit Abschnittszeiten und langsamsten Flüssen")
    parser.add_argument(
        "--resume", action="store_true",
        help="vollständige vorhandene Diagramme im Ausgabeordner wiederverwenden; nur mit denselben PBFs und Renderoptionen",
    )
    parser.add_argument("--incremental", action="store_true",
                        help="nur Gewässer mit veränderten OSM-Inhalten, Nachbarschaft, Rendercode oder Einstellungen neu bauen")
    parser.add_argument("--fail-on-render-error", action="store_true")
    parser.add_argument("--standalone-svg", action="store_true",
                        help="zusätzlich eigenständige SVG-Exporte mit direkten Links erzeugen")
    parser.add_argument("--catchments", choices=["nlwkn"], help="optional alle eindeutigen Einzugsgebiete nach dem Rendern importieren")
    parser.add_argument("--catchment-cache", type=Path, default=Path("var/catchments/nlwkn-all.geojson"))
    parser.add_argument("--refresh-catchments", action="store_true", help="amtlichen Cache erneut herunterladen")
    parser.add_argument("--catchment-jobs", type=int, help="parallele Einzugsgebiete, 1 bis 32; Standard höchstens 4 Render-Worker")
    return parser


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    parser = make_parser()
    args = parser.parse_args(argv)
    if args.build_engine == "rust":
        from .regional_native_cli import run
        return run(args, parser, argv)
    from .regional import _run_python
    return _run_python(args, parser)


if __name__ == "__main__":
    raise SystemExit(main())
