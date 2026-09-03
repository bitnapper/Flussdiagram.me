import argparse
from pathlib import Path

from .pipeline import load_dataset_file, load_osm_data, process, write_dataset_file
from .svg_renderer import (
    DEFAULT_LAYOUT_PRESET,
    DEFAULT_VERTICAL_SCALE,
    SVG_LAYOUT_PRESETS,
    VERTICAL_SCALE_MODES,
)


DEFAULT_WIKIDATA_ID = "Q445057"


def project_root():
    return Path(__file__).resolve().parents[2]


def make_parser():
    parser = argparse.ArgumentParser(
        description="OSM-Flusssystem als eigenständigen SVG-Fahrplan erzeugen"
    )
    parser.add_argument("wikidata_id", nargs="?", default=DEFAULT_WIKIDATA_ID)
    parser.add_argument("--queries", type=Path, default=project_root() / "queries")
    parser.add_argument("--cache-dir", type=Path, default=project_root() / "cache")
    parser.add_argument("--no-cache", action="store_true")
    parser.add_argument("--refresh-cache", action="store_true")
    parser.add_argument("--input-json", type=Path)
    parser.add_argument("--save-osm-json", type=Path)
    parser.add_argument("--json-output", type=Path, default=Path("river.json"))
    parser.add_argument("--svg-output", type=Path, default=Path("river.svg"))
    parser.add_argument("--quiet", action="store_true", help="Statusmeldungen unterdrücken")
    parser.add_argument(
        "--debug",
        action="store_true",
        help="OSM-Node-/Way-IDs im SVG anzeigen",
    )
    parser.add_argument(
        "--show-unnamed-tributaries",
        action="store_true",
        help="auch unbenannte Zuflüsse im SVG anzeigen",
    )
    parser.add_argument(
        "--legend",
        action="store_true",
        help="Legende im SVG anzeigen",
    )
    parser.add_argument(
        "--layout-preset",
        choices=sorted(SVG_LAYOUT_PRESETS),
        default=DEFAULT_LAYOUT_PRESET,
        help="SVG-Abmessungen und Astlängen (Standard: compact)",
    )
    parser.add_argument(
        "--vertical-scale",
        choices=VERTICAL_SCALE_MODES,
        default=DEFAULT_VERTICAL_SCALE,
        help="vertikale Punktverteilung (Standard: uniform)",
    )
    stylesheet_group = parser.add_mutually_exclusive_group()
    stylesheet_group.add_argument(
        "--stylesheet",
        type=Path,
        help="alternative CSS-Vorlage, die in das Standalone-SVG eingebettet wird",
    )
    stylesheet_group.add_argument(
        "--stylesheet-reference",
        help="CSS-Pfad oder -URL referenzieren, statt CSS in das SVG einzubetten",
    )
    return parser


def main():
    args = make_parser().parse_args()

    def progress(message):
        if not args.quiet:
            print(message, flush=True)

    try:
        progress(f"Fluss: {args.wikidata_id}")
        dataset = (
            load_dataset_file(args.input_json, progress=progress)
            if args.input_json
            else load_osm_data(
                args.wikidata_id,
                args.queries,
                args.cache_dir,
                not args.no_cache,
                args.refresh_cache,
                progress=progress,
            )
        )
        if args.save_osm_json:
            write_dataset_file(dataset, args.save_osm_json, progress=progress)

        model = process(
            args.wikidata_id,
            dataset,
            args.json_output,
            args.svg_output,
            progress=progress,
            debug=args.debug,
            show_unnamed_tributaries=args.show_unnamed_tributaries,
            legend=args.legend,
            layout_preset=args.layout_preset,
            vertical_scale=args.vertical_scale,
            stylesheet_path=args.stylesheet,
            stylesheet_reference=args.stylesheet_reference,
        )
        print(
            f"Fertig: {model.name} ({model.wikidata_id}), "
            f"{model.main_length_km:.1f} km Hauptlauf\n"
            f"River-JSON: {args.json_output.resolve()}\n"
            f"SVG: {args.svg_output.resolve()}",
            flush=True,
        )
        return 0
    except KeyboardInterrupt:
        print("\nAbgebrochen.", flush=True)
        return 130
    except Exception as exc:
        print(f"Fehler: {exc}", flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
