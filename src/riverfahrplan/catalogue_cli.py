"""Select the catalogue backend before loading reference code."""
import argparse
import json
from pathlib import Path
import tempfile
from .build_options import parse_region_bbox
from .catalogue_contract import CATALOGUE_SCHEMA_VERSION, manifest_wikidata_ids


def make_parser():
    parser = argparse.ArgumentParser(
        description="Räumlichen Katalog der Gewässer mit Wikidata-ID erzeugen"
    )
    parser.add_argument(
        "--osm-input",
        action="append",
        type=Path,
        default=[],
        help="OSM-Rohdatendatei; kann mehrfach angegeben werden",
    )
    parser.add_argument(
        "--pbf-input",
        action="append",
        type=Path,
        default=[],
        help="regionaler OSM-PBF-Extrakt; kann mehrfach angegeben werden",
    )
    parser.add_argument(
        "--osmium-command",
        default="osmium",
        help="Pfad zum osmium-Executable (Standard: osmium)",
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        help="optionales Artefaktmanifest für diagram_available",
    )
    parser.add_argument(
        "--region-bbox",
        type=parse_region_bbox,
        metavar="MIN_LON,MIN_LAT,MAX_LON,MAX_LAT",
        help="nur Gewässer mit tatsächlicher Geometrie in diesem Bereich",
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--backend", choices=["auto", "python", "rust"], default="auto",
                        help="auto (Standard): Rust für PBF, JSON und Mischdaten; "
                             "Python für leere Kataloge und JSON/Mischdaten mit separatem Geometrie-Backend")
    parser.add_argument("--geometry-backend", choices=["python", "rust", "compare"],
                        default="python", help="optionaler Katalogprototyp; Standard Python")
    parser.add_argument("--rust-command", type=Path, help="Worker-Pfad; sonst Release-Binary im Checkout, danach PATH")
    parser.add_argument("--rust-timeout", type=float, default=300,
                        help="Timeout des Rust-Workers in Sekunden")
    return parser


def _load_dataset(args, load_pbf_dataset):
    from .osm import OsmDataset

    dataset = OsmDataset()
    for path in args.osm_input:
        dataset.merge_json(json.loads(path.read_text(encoding="utf-8")))
    for path in args.pbf_input:
        dataset.merge_dataset(load_pbf_dataset(path, args.osmium_command))
    return dataset


def main(argv=None):
    parser = make_parser()
    args = parser.parse_args(argv)
    if args.backend == "auto":
        use_rust = (args.geometry_backend == "python" if args.osm_input else bool(args.pbf_input))
        args.backend = "rust" if use_rust else "python"
    if args.backend == "rust":
        if not (args.osm_input or args.pbf_input):
            parser.error("--backend rust benötigt mindestens eine --osm-input- oder --pbf-input-Datei")
        if args.geometry_backend != "python":
            parser.error("--backend rust kann nicht mit --geometry-backend rust/compare kombiniert werden")
        from .cli import resolve_rust_command
        try:
            args.rust_command = resolve_rust_command(args.rust_command, python_option="--backend python")
        except ValueError as exc:
            parser.error(str(exc))
    try:
        available = manifest_wikidata_ids(args.manifest) if args.manifest else None
        if args.backend == "rust":
            args.output.parent.mkdir(parents=True, exist_ok=True)
            # Preserve the CLI's overwrite behavior, publish only after success.
            with tempfile.TemporaryDirectory(dir=args.output.parent, prefix="catalogue-cli-") as directory:
                temporary = Path(directory) / "catalogue.geojson"
                if args.osm_input:
                    from .catalogue_rust import write_raw_rust_catalogue
                    from .pbf import load_pbf_dataset
                    result = write_raw_rust_catalogue(
                        _load_dataset(args, load_pbf_dataset), temporary,
                        command=args.rust_command, timeout=args.rust_timeout,
                        diagram_wikidata_ids=available, region_bbox=args.region_bbox,
                    )
                else:
                    from .catalogue_rust import write_pbf_rust_catalogue
                    from .pbf_filters import OSMIUM_FILTER_EXPRESSIONS
                    result = write_pbf_rust_catalogue(
                        args.pbf_input, temporary, command=args.rust_command.resolve(),
                        osmium_command=args.osmium_command, filters=OSMIUM_FILTER_EXPRESSIONS,
                        timeout=args.rust_timeout, diagram_wikidata_ids=available,
                        region_bbox=args.region_bbox,
                    )
                catalogue = json.loads(temporary.read_text(encoding="utf-8"))
                features = catalogue.get("features") if type(catalogue) is dict else None
                if (type(catalogue) is not dict
                        or catalogue.get("type") != "FeatureCollection"
                        or catalogue.get("schema_version") != CATALOGUE_SCHEMA_VERSION
                        or type(features) is not list or len(features) != result["features"]
                        or any(type(feature) is not dict
                               or type(feature.get("properties")) is not dict
                               or type(feature["properties"].get("geometry_complete")) is not bool
                               for feature in features)):
                    raise ValueError("Rust-Katalogausgabe entspricht nicht der Exportbestätigung")
                incomplete = sum(not feature["properties"]["geometry_complete"]
                                 for feature in catalogue["features"])
                temporary.replace(args.output)
                path = args.output
        else:
            from .catalogue import write_catalogue, load_pbf_dataset
            path, catalogue = write_catalogue(
                _load_dataset(args, load_pbf_dataset), args.output, available, args.region_bbox,
                geometry_backend=args.geometry_backend, rust_command=args.rust_command,
                rust_timeout=args.rust_timeout,
            )
        if args.backend == "python":
            incomplete = sum(
                not feature["properties"]["geometry_complete"]
                for feature in catalogue["features"]
            )
        print(
            f"Gewässerkatalog: {len(catalogue['features'])} Gewässer nach {path}; "
            f"{incomplete} unvollständige Geometrien"
        )
        return 0
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"Fehler: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

