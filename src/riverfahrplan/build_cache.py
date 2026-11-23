"""Content-based regional render cache, independent of PBF names and mtimes."""
import hashlib
import json
from pathlib import Path
import tempfile
import os
import shutil

SCHEMA_VERSION = 1
STATE_FILE = '.render-state.json'


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()


def file_digest(path):
    result = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            result.update(block)
    return result.hexdigest()


def backend_fingerprint(components, rust_command=None):
    """Include the executable and selected C runtimes in native cache keys."""
    from .backend_selection import validate_backend, validate_model_backend
    for name,backend in components.items():
        (validate_model_backend if name=="model" else validate_backend)(backend, rust_command)
    result = {"components": dict(components), "selection_schema": 1}
    if all(backend == "python" for backend in components.values()):
        return result
    argv = ([os.fspath(rust_command)] if isinstance(rust_command, (str, os.PathLike))
            else list(rust_command))
    executable = shutil.which(argv[0])
    if executable is None:
        raise ValueError(f"Rust worker not found: {argv[0]}")
    result["command"] = argv
    result["worker_sha256"] = file_digest(executable)
    result["argument_files"] = [(arg, file_digest(arg)) for arg in argv[1:] if Path(arg).is_file()]
    if any(components.get(name, "python") != "python" for name in ("model", "connected_waterbodies")):
        from .underground_flags import proj_runtime
        proj_library, proj_version = proj_runtime()
        result["proj"] = {"version": proj_version, "sha256": file_digest(proj_library)}
    if any(components.get(name, "python") != "python" for name in ("model", "areas", "tiles", "connected_waterbodies")):
        from .passage_polygons import geos_runtime
        geos_library, geos_version = geos_runtime()
        result["geos"] = {"version": geos_version, "sha256": file_digest(geos_library),
                          "companions": [(p.name, file_digest(p)) for p in sorted(Path(geos_library).parent.glob("libgeos*")) if p.is_file()]}
    return result


def generator_digest(stylesheet_path=None):
    root = Path(__file__).parent
    files = (sorted(root.glob('*.py')) + sorted((root / 'styles').rglob('*.css'))
             + sorted((root / 'resources').glob('*.json')))
    return digest({'code': [(str(p.relative_to(root)), file_digest(p)) for p in files],
                   'stylesheet': file_digest(stylesheet_path) if stylesheet_path else None})


class DatasetFingerprints:
    """Hash each shared OSM object once during a build; preserve way/member order."""
    def __init__(self):
        self.objects = {}

    def signature(self, dataset, links, options):
        result = hashlib.sha256()
        def encode(value):
            return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()
        # Match the existing canonical JSON byte for byte, including key order.
        result.update(b'{"links":' + encode(links) + b',"objects":[')
        for kind, objects in [('node', dataset.nodes), ('way', dataset.ways), ('relation', dataset.relations)]:
            values = []
            for ident in sorted(objects):
                obj = objects[ident]
                key = (kind, ident)
                if key not in self.objects:
                    data = {'tags': obj.tags}
                    if kind == 'node':
                        data.update(lon=obj.lon, lat=obj.lat)
                    elif kind == 'way':
                        data['nodes'] = obj.node_ids
                    else:
                        data['members'] = obj.members
                    self.objects[key] = encode((ident, digest(data)))
                values.append(self.objects[key])
            if kind != 'node':
                result.update(b',')
            result.update(b'[' + encode(kind) + b',[')
            result.update(b','.join(values))
            result.update(b']]')
        result.update(b'],"options":' + encode(options) + b',"schema":' + encode(SCHEMA_VERSION) + b'}')
        return result.hexdigest()


def artifacts(river_id, standalone_svg=False):
    names = ['river.json', f'{river_id}.svg', f'{river_id}.geojson']
    if standalone_svg:
        names.append(f'{river_id}-standalone.svg')
    return names


def reusable(case_dir, signature, river_id, standalone_svg=False):
    try:
        state = json.loads((Path(case_dir) / STATE_FILE).read_text())
        names = artifacts(river_id, standalone_svg)
        return (state.get('schema_version') == SCHEMA_VERSION and state.get('signature') == signature
                and set(state.get('artifacts', {})) == set(names)
                and all(state['artifacts'][name] == file_digest(Path(case_dir) / name) for name in names))
    except (OSError, ValueError, TypeError, AttributeError):
        return False


def save_state(case_dir, signature, river_id, standalone_svg=False, *, backend_context=None):
    case_dir = Path(case_dir)
    data = {'schema_version': SCHEMA_VERSION, 'signature': signature,
            'artifacts': {name: file_digest(case_dir / name) for name in artifacts(river_id, standalone_svg)}}
    if backend_context is not None:
        data['backends'] = backend_context
    with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=case_dir, delete=False) as stream:
        path = Path(stream.name)
        json.dump(data, stream, sort_keys=True)
    try:
        path.replace(case_dir / STATE_FILE)
    finally:
        path.unlink(missing_ok=True)
