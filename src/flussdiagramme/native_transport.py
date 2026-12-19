"""Rust worker transport and native host-library bindings."""
import json
import math
import os
import signal
import subprocess
from pathlib import Path
from functools import lru_cache
from .native_contracts import WGS84_A, WGS84_F, ID_ORDER_CONTRACT

def _run(command, mode, request, timeout, *, decoder=None):
    if command is None:
        from .cli import resolve_rust_command
        command = resolve_rust_command()
    if not command or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("Rust-Graph benötigt Binary und positiven endlichen Timeout")
    from .worker_session import RustWorkerSession
    if isinstance(command, RustWorkerSession):
        return command.run(mode, request, timeout, decoder=decoder or (lambda value: value))
    argv = [os.fspath(command)] if isinstance(command, (str, os.PathLike)) else list(command)
    process = None
    try:
        process = subprocess.Popen([*argv, mode], stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            start_new_session=os.name == "posix")
        output, errors = process.communicate(
            json.dumps(request, ensure_ascii=False, allow_nan=False), timeout=timeout)
    except BaseException as error:
        if process is not None:
            if os.name == "posix":
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            else:
                process.kill()
            process.communicate()
        if isinstance(error, (OSError, subprocess.TimeoutExpired)):
            raise ValueError(f"Rust-Graph fehlgeschlagen: {error}") from error
        raise
    if process.returncode:
        raise ValueError(f"Rust-Graph fehlgeschlagen (Exit {process.returncode}): {errors[:1000]}")
    try:
        return (decoder or (lambda value: value))(json.loads(output))
    except (ValueError, TypeError, KeyError) as error:
        raise ValueError(f"Rust-Graph liefert ungültiges Ergebnis: {error}") from error


def _restore_main_way_ids(main_ids, parts):
    """Validate and preserve the original Python set construction history."""
    def ids(items):
        if type(items) is not list or any(type(n) is not int for n in items) or len(set(items)) != len(items):
            raise ValueError("invalid integer IDs")
        return items
    main_ids = ids(main_ids)
    if parts is None:
        main_set = set(main_ids)
    else:
        if type(parts) is not dict or set(parts) != {"direct", "included", "excluded"} or any(type(v) is not list for v in parts.values()):
            raise ValueError("invalid main way set history")
        main_set = (set(ids(parts["direct"])) - set(ids(parts["excluded"]))) | set(ids(parts["included"]))
        if main_set != set(main_ids):
            raise ValueError("inconsistent main way IDs")
    return main_set


@lru_cache(maxsize=1)
def proj_runtime():
    import pyproj
    root=Path(pyproj.__file__).parent.parent
    candidates=[]
    for directory in (root/"pyproj.libs",Path(pyproj.__file__).parent/".dylibs"):
        if directory.is_dir():candidates.extend(p for p in directory.iterdir() if p.is_file() and p.name.startswith("libproj") and (".so" in p.name or p.name.endswith(".dylib")))
    if len(candidates)!=1:raise ValueError("a unique bundled PyProj PROJ runtime is required")
    return str(candidates[0].resolve()),pyproj.proj_version_str


def geos_runtime(library=None):
    """Resolve the installed reference runtime, never construct a Python geometry."""
    import ctypes.util
    import shapely
    if os.name != "posix":
        raise ValueError("native GEOS polygon proof currently requires POSIX")
    if library is not None:
        return os.fspath(library), shapely.geos_capi_version_string
    package = Path(shapely.__file__).resolve().parent
    candidates = [p for directory in (package.parent / "shapely.libs", package / ".dylibs")
                  for p in directory.glob("libgeos_c*") if p.is_file()]
    if len(candidates) == 1:
        return str(candidates[0]), shapely.geos_capi_version_string
    if candidates:
        raise ValueError("ambiguous bundled GEOS C runtime")
    system = ctypes.util.find_library("geos_c")
    if not system:
        raise ValueError("GEOS C runtime not found")
    return system, shapely.geos_capi_version_string


def geodesic_runtime_contract():
    library, version = proj_runtime()
    return dict(library=library, version=version, a=WGS84_A, f=WGS84_F)

def id_order_contract():
    return ID_ORDER_CONTRACT
