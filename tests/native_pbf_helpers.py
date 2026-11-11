"""Helpers for exercising the native PBF graph and dataset proof commands."""

import json
import os
from pathlib import Path
import tempfile

from riverfahrplan import graph_rust
from riverfahrplan.catalogue_rust import _finite_number, _run_pbf_worker
from riverfahrplan.native_contracts import unicode_name_contract
from riverfahrplan.pbf import REGIONAL_FILTER_EXPRESSIONS


def read_pbf_graph_rust(paths, river_id, *, command, osmium_command="osmium", filters=None, timeout=1800):
    """Import PBF and construct graph in the same Rust process/dataset."""
    if os.name != "posix":
        raise ValueError("Rust-PBF-Graph benötigt POSIX-Prozessgruppen")
    folds, spaces = unicode_name_contract()
    request = {"schema_version": 33, "river_id": river_id, "geodesic_runtime":graph_rust.geodesic_runtime_contract(),
        "paths": [str(Path(p).resolve(strict=True)) for p in paths],
        "osmium_command": str(osmium_command),
        "filters": list(REGIONAL_FILTER_EXPRESSIONS if filters is None else filters),
        "casefold": folds, "whitespace": spaces}
    return graph_rust._run(command, "--pbf-graph", request, timeout)


def write_pbf_rust_dataset(paths, path, *, command, osmium_command='osmium',
                           filters=None, timeout=1800):
    """Experimental full dataset proof artifact, never a production Python handoff."""
    if os.name != 'posix': raise ValueError('Rust-PBF-Datensatz benötigt POSIX-Prozessgruppen')
    if not command or not _finite_number(timeout) or timeout <= 0:
        raise ValueError('Rust-PBF-Datensatz benötigt Binary und positiven endlichen Timeout')
    if not paths: raise ValueError('Rust-PBF-Datensatz benötigt Eingaben')
    paths = [str(Path(p).resolve(strict=True)) for p in paths]
    request = {'schema_version':5,'paths':paths,'osmium_command':str(osmium_command),
               'filters':list(REGIONAL_FILTER_EXPRESSIONS if filters is None else filters)}
    encoded = json.dumps(request,ensure_ascii=False,allow_nan=False)
    path = Path(path)
    if path.exists(): raise ValueError('Rust-PBF-Datensatzausgabe existiert bereits')
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent,prefix='dataset-pbf-') as directory:
        temporary = Path(directory)/'dataset.json'
        process, output, errors = _run_pbf_worker(command,'--pbf-dataset-output',temporary,
            encoded,timeout,'Rust-PBF-Datensatz')
        if process.returncode:
            raise ValueError(f'Rust-PBF-Datensatz fehlgeschlagen (Exit {process.returncode}): {errors[:1000]}')
        try: result=json.loads(output)
        except ValueError as error: raise ValueError('Rust-PBF-Datensatz liefert ungültiges JSON') from error
        if (type(result) is not dict or set(result)!={'schema_version','dataset_counts','bytes'}
                or type(result['schema_version']) is not int or result['schema_version']!=1
                or type(result['bytes']) is not int or not temporary.is_file()
                or result['bytes']<=0 or result['bytes']!=temporary.stat().st_size):
            raise ValueError('Rust-PBF-Datensatz liefert eine ungültige Exportbestätigung')
        counts=result['dataset_counts']
        if (type(counts) is not dict or set(counts)!={'nodes','ways','relations'}
                or any(type(v) is not int or v<0 for v in counts.values())):
            raise ValueError('Rust-PBF-Datensatz liefert ungültige Objektzahlen')
        temporary.replace(path)
    return result
