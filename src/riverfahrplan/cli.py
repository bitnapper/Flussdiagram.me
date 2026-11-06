from .backend_selection import model_adapter_backend
import argparse
import os
import shutil
from pathlib import Path

from .resources import default_query_dir
from .build_options import (
    DEFAULT_LAYOUT_PRESET,
    DEFAULT_VERTICAL_SCALE,
    LAYOUT_PRESET_NAMES,
    VERTICAL_SCALE_MODES,
    WATERWAY_LINK_MODES,
)


DEFAULT_WIKIDATA_ID = "Q445057"


def default_svg_output(wikidata_id, debug=False, embedded=False, link_mode="direct"):
    suffixes = []
    if embedded:
        suffixes.append("embedded")
    elif link_mode == "host":
        suffixes.append("host")
    elif link_mode == "none":
        suffixes.append("unlinked")
    if debug:
        suffixes.append("debug")
    suffix = "" if not suffixes else "-" + "-".join(suffixes)
    return Path(f"{wikidata_id}{suffix}.svg")


def project_root():
    return Path(__file__).resolve().parents[2]


def default_cache_dir():
    root = project_root()
    if (root / "pyproject.toml").is_file():
        return root / "cache"
    cache_home = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    return cache_home / "osm-river-fahrplan"



def resolve_rust_command(command=None, *, python_option="--model-backend python"):
    """Resolve an executable without building it or falling back to Python."""
    name = "riverfahrplan-catalogue-geometry"
    if command is not None:
        candidate = Path(command).expanduser()
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate.resolve()
        # A bare command name may refer to an installed executable.
        found = shutil.which(str(command)) if candidate.parent == Path(".") else None
        if found:
            return Path(found).resolve()
        raise ValueError(f"Rust-Worker nicht ausführbar oder nicht gefunden: {command}")
    candidate = project_root() / "rust" / "catalogue-geometry" / "target" / "release" / name
    if candidate.is_file() and os.access(candidate, os.X_OK):
        return candidate.resolve()
    found = shutil.which(name)
    if found:
        return Path(found).resolve()
    raise ValueError(
        "Rust-Worker fehlt. --rust-command /pfad/zum/riverfahrplan-catalogue-geometry "
        "angeben, das Release-Binary im Checkout bauen oder den Worker in PATH installieren. "
        f"Python-Referenz ausdrücklich mit {python_option} wählen."
    )


def make_parser():
    parser = argparse.ArgumentParser(
        description="OSM-Flusssystem als schematischen SVG-Fahrplan erzeugen"
    )
    parser.add_argument("wikidata_id", nargs="?", default=DEFAULT_WIKIDATA_ID)
    parser.add_argument("--queries", type=Path, default=default_query_dir())
    parser.add_argument("--cache-dir", type=Path, default=default_cache_dir())
    parser.add_argument("--no-cache", action="store_true")
    parser.add_argument("--refresh-cache", action="store_true")
    parser.add_argument("--model-backend", choices=["python", "rust", "compare", "native"], default="native",
                        help="native = gehaltene Gesamtkomposition (Standard); python = Referenz; rust/compare = Fachadapter")
    parser.add_argument("--rust-command", type=Path, help="Worker-Pfad; sonst Release-Binary im Checkout, danach PATH")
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
    parser.add_argument(
        "--svg-output",
        type=Path,
        help="SVG-Zieldatei (Standard aus Wikidata-ID und Modus)",
    )
    parser.add_argument(
        "--geojson-output",
        type=Path,
        help=(
            "Karten-Geometrien für Hauptlauf und Diagrammobjekte als GeoJSON speichern; "
            "benötigt OSM-Rohdaten"
        ),
    )
    parser.add_argument("--quiet", action="store_true", help="Statusmeldungen unterdrücken")
    parser.add_argument(
        "--debug",
        action="store_true",
        help="OSM-Node-/Way-IDs im SVG anzeigen",
    )
    parser.add_argument(
        "--embedded",
        action="store_true",
        help="sichtbare SVG-Überschrift ausblenden und standardmäßig Host-Links verwenden",
    )
    parser.add_argument(
        "--waterway-link-mode",
        choices=WATERWAY_LINK_MODES,
        help=(
            "Gewässernavigation: direct, host oder none "
            "(Standard: direct; mit --embedded: host)"
        ),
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
        choices=sorted(LAYOUT_PRESET_NAMES),
        default=DEFAULT_LAYOUT_PRESET,
        help="SVG-Layout: compact, wide oder metro mit diagonalen Anschlüssen (Standard: compact)",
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
    if args.model_backend != "python":
        try:
            args.rust_command = resolve_rust_command(args.rust_command)
        except ValueError as exc:
            parser.error(str(exc))

    def progress(message):
        if not args.quiet:
            print(message, flush=True)

    try:
        link_mode = args.waterway_link_mode or (
            "host" if args.embedded else "direct"
        )
        if args.river_json_input:
            if (
                args.osm_output
                or args.geojson_output
                or args.no_cache
                or args.refresh_cache
            ):
                parser.error(
                    "--river-json-input kann nicht mit OSM-, GeoJSON- oder "
                    "Cache-Optionen kombiniert werden"
                )
            from .model_io import load_river_model_file
            if args.model_backend in {'rust', 'native'}:
                from .native_svg import render_saved_svg as render_svg
            else:
                from .svg_renderer import render_svg

            model = load_river_model_file(args.river_json_input, progress=progress)
            if args.svg_output is None:
                args.svg_output = default_svg_output(
                    model.wikidata_id,
                    debug=args.debug,
                    embedded=args.embedded,
                    link_mode=link_mode,
                )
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
                embedded=args.embedded,
                waterway_link_mode=link_mode,
                **({} if args.model_backend == "python" else {"backend": model_adapter_backend(args.model_backend), "rust_command": args.rust_command}),
            )
            progress(f"SVG: geschrieben nach {args.svg_output}")
        else:
            from .osm_acquisition import (
                load_dataset_file, load_osm_data, write_dataset_file,
            )

            progress(f"Fluss: {args.wikidata_id}")
            if args.svg_output is None:
                args.svg_output = default_svg_output(
                    args.wikidata_id,
                    debug=args.debug,
                    embedded=args.embedded,
                    link_mode=link_mode,
                )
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

            if args.model_backend == "native":
                from .native_publication import process_single as process
            else:
                from .pipeline import process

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
                embedded=args.embedded,
                waterway_link_mode=link_mode,
                geojson_path=args.geojson_output,
                **({} if args.model_backend == "python" else
                   ({"rust_command": args.rust_command} if args.model_backend == "native" else
                    {"model_backend": args.model_backend, "rust_command": args.rust_command})),
            )
        outputs = [
            f"Fertig: {model.name} ({model.wikidata_id}), "
            f"{model.main_length_km:.1f} km Hauptlauf",
            "River-JSON: "
            f"{(args.river_json_input or args.river_json_output).resolve()}",
            f"SVG: {args.svg_output.resolve()}",
        ]
        if args.geojson_output:
            outputs.append(f"GeoJSON: {args.geojson_output.resolve()}")
        print("\n".join(outputs), flush=True)
        return 0
    except KeyboardInterrupt:
        print("\nAbgebrochen.", flush=True)
        return 130
    except Exception as exc:
        print(f"Fehler: {exc}", flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
