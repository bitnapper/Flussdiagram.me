import argparse
from pathlib import Path

from .pipeline import (
    load_dataset_file,
    load_osm_data,
    load_river_model_file,
    process,
    write_dataset_file,
)
from .svg_renderer import (
    DEFAULT_LAYOUT_PRESET,
    DEFAULT_VERTICAL_SCALE,
    SVG_LAYOUT_PRESETS,
    VERTICAL_SCALE_MODES,
    render_svg,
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
    input_group = parser.add_mutually_exclusive_group()
    input_group.add_argument(
        "--osm-input",
        "--input-json",
        dest="osm_input",
        type=Path,
        help="gespeicherte OSM-/Overpass-Rohdaten einlesen",
    )
    input_group.add_argument(
        "--river-json-input",
        type=Path,
        help="berechnetes River-Modell ohne OSM-Auswertung nur rendern",
    )
    parser.add_argument(
        "--osm-output",
        "--save-osm-json",
        dest="osm_output",
        type=Path,
        help="zusammengeführte OSM-/Overpass-Rohdaten speichern",
    )
    parser.add_argument(
        "--river-json-output",
        "--json-output",
        dest="river_json_output",
        type=Path,
        default=Path("river.json"),
        help="berechnetes River-Modell speichern (Standard: river.json)",
    )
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
        "--show-fish-passes",
        action="store_true",
        help="Fischpässe im SVG anzeigen (standardmäßig ausgeblendet)",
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
    parser = make_parser()
    args = parser.parse_args()

    def progress(message):
        if not args.quiet:
            print(message, flush=True)

    try:
        if args.river_json_input:
            if args.osm_output or args.no_cache or args.refresh_cache:
                parser.error(
                    "--river-json-input kann nicht mit OSM-/Cache-Optionen "
                    "kombiniert werden"
                )
            model = load_river_model_file(args.river_json_input, progress=progress)
            progress("SVG: rendere gespeichertes River-Modell …")
            render_svg(
                model,
                args.svg_output,
                debug=args.debug,
                show_unnamed_tributaries=args.show_unnamed_tributaries,
                show_fish_passes=args.show_fish_passes,
                legend=args.legend,
                layout_preset=args.layout_preset,
                vertical_scale=args.vertical_scale,
                stylesheet_path=args.stylesheet,
                stylesheet_reference=args.stylesheet_reference,
            )
            progress(f"SVG: geschrieben nach {args.svg_output}")
        else:
            progress(f"Fluss: {args.wikidata_id}")
            dataset = (
                load_dataset_file(args.osm_input, progress=progress)
                if args.osm_input
                else load_osm_data(
                    args.wikidata_id,
                    args.queries,
                    args.cache_dir,
                    not args.no_cache,
                    args.refresh_cache,
                    progress=progress,
                )
            )
            if args.osm_output:
                write_dataset_file(dataset, args.osm_output, progress=progress)

            model = process(
                args.wikidata_id,
                dataset,
                args.river_json_output,
                args.svg_output,
                progress=progress,
                debug=args.debug,
                show_unnamed_tributaries=args.show_unnamed_tributaries,
                show_fish_passes=args.show_fish_passes,
                legend=args.legend,
                layout_preset=args.layout_preset,
                vertical_scale=args.vertical_scale,
                stylesheet_path=args.stylesheet,
                stylesheet_reference=args.stylesheet_reference,
            )
        print(
            f"Fertig: {model.name} ({model.wikidata_id}), "
            f"{model.main_length_km:.1f} km Hauptlauf\n"
            f"River-JSON: "
            f"{(args.river_json_input or args.river_json_output).resolve()}\n"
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
