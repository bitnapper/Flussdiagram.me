"""Render a standing-water SVG from saved ports and saved geometry, without PBF."""
import argparse
import json
from pathlib import Path

from .cli import resolve_rust_command


def render_saved_waterbody(model_path, geojson_path, output, *, backend='rust', rust_command=None, embedded=True):
    from shapely.geometry import shape
    from .radial_svg_rust import write

    model = json.loads(Path(model_path).read_text(encoding='utf-8'))
    if not isinstance(model, dict) or model.get('entity_kind') != 'waterbody':
        raise ValueError('Ein gespeichertes Modell eines stehenden Gewässers ist erforderlich')
    diagram = model.get('diagram')
    if not isinstance(diagram, dict) or diagram.get('kind') != 'radial' or not isinstance(diagram.get('ports'), list):
        raise ValueError('Gespeicherte radiale Anschlüsse fehlen; zuerst das Gewässermodell neu berechnen')
    geojson = json.loads(Path(geojson_path).read_text(encoding='utf-8'))
    if not isinstance(geojson, dict):
        raise ValueError('Gespeicherte Wasserflächen-Geometrie fehlt')
    features = geojson.get('features') if geojson.get('type') == 'FeatureCollection' else [geojson]
    if not isinstance(features, list):
        raise ValueError('Ungültige gespeicherte Wasserflächen-Geometrie')
    polygons = [f.get('geometry') for f in features
                if isinstance(f, dict) and isinstance(f.get('geometry'), dict)
                and f['geometry'].get('type') in {'Polygon', 'MultiPolygon'}]
    if len(polygons) != 1:
        raise ValueError('Genau eine gespeicherte Wasserflächen-Geometrie erforderlich')
    geometry = shape(polygons[0])
    if geometry.is_empty or not geometry.is_valid:
        raise ValueError('Die gespeicherte Wasserflächen-Geometrie ist leer oder ungültig')
    center = geometry.centroid
    data = {key: model.get(key) for key in ('name', 'river_id', 'waterbody_kind', 'area_m2')}
    if not isinstance(data['name'], str) or not data['name'] or not isinstance(data['river_id'], str):
        raise ValueError('Name oder Kennung des gespeicherten Gewässers fehlt')
    data.update(center=[center.x, center.y], ports=diagram['ports'])
    if backend != 'python':
        rust_command = resolve_rust_command(rust_command, python_option='--backend python')
    Path(output).parent.mkdir(parents=True, exist_ok=True)
    write(data, diagram.get('primary_outflow_id'), Path(output), allow_unresolved=True,
          backend=backend, rust_command=rust_command, embedded=embedded)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model-input', type=Path, required=True)
    parser.add_argument('--geojson-input', type=Path, required=True)
    parser.add_argument('--svg-output', type=Path, required=True)
    parser.add_argument('--rust-command', type=Path)
    parser.add_argument('--backend', choices=['rust', 'python'], default='rust')
    parser.add_argument('--standalone', action='store_true')
    args = parser.parse_args(argv)
    try:
        render_saved_waterbody(args.model_input, args.geojson_input, args.svg_output,
                               backend=args.backend, rust_command=args.rust_command, embedded=not args.standalone)
        print(f'SVG: geschrieben nach {args.svg_output}', flush=True)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(1, f'Fehler: {exc}\n')


if __name__ == '__main__':
    main()
