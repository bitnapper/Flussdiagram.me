"""Resolve a local GEOS/PROJ host profile for the Rust regional build."""
import argparse
import ctypes
from ctypes.util import find_library
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile


class DlInfo(ctypes.Structure):
    _fields_ = [
        ("filename", ctypes.c_char_p),
        ("base", ctypes.c_void_p),
        ("symbol_name", ctypes.c_char_p),
        ("symbol_address", ctypes.c_void_p),
    ]


class ProjInfo(ctypes.Structure):
    _fields_ = [
        ("major", ctypes.c_int),
        ("minor", ctypes.c_int),
        ("patch", ctypes.c_int),
        ("release", ctypes.c_char_p),
        ("version", ctypes.c_char_p),
        ("searchpath", ctypes.c_char_p),
        ("paths", ctypes.POINTER(ctypes.c_char_p)),
        ("path_count", ctypes.c_size_t),
    ]


def system_library(name, version_symbol):
    soname = find_library(name)
    if not soname:
        raise OSError(f"Systembibliothek {name} nicht gefunden")
    library = ctypes.CDLL(soname)
    version = getattr(library, version_symbol)
    dladdr = ctypes.CDLL(None).dladdr
    dladdr.argtypes = [ctypes.c_void_p, ctypes.POINTER(DlInfo)]
    dladdr.restype = ctypes.c_int
    info = DlInfo()
    if not dladdr(ctypes.cast(version, ctypes.c_void_p), ctypes.byref(info)) or not info.filename:
        raise OSError(f"Pfad zur Systembibliothek {name} nicht ermittelbar")
    return library, Path(os.fsdecode(info.filename)).resolve(strict=True), version


def geos():
    try:
        library, path, version = system_library("geos_c", "GEOSversion")
        version.restype = ctypes.c_char_p
        return path, version().decode("ascii")
    except (AttributeError, OSError) as error:
        try:
            from flussdiagramme.native_transport import geos_runtime

            library, version = geos_runtime()
            path = Path(library)
            if path.is_absolute():
                return path.resolve(strict=True), version
        except (ImportError, OSError, ValueError):
            pass
        raise ValueError(f"GEOS C nicht ermittelbar: {error}") from error


def proj():
    try:
        library, path, version = system_library("proj", "proj_info")
        version.restype = ProjInfo
        info = version()
        if info.major != 9 or not info.version:
            raise ValueError("der Rust-Worker benötigt PROJ 9")
        return path, info.version.decode("ascii")
    except (AttributeError, OSError, ValueError) as error:
        try:
            from flussdiagramme.native_transport import proj_runtime

            library, version = proj_runtime()
            if version.startswith("9."):
                return Path(library).resolve(strict=True), version
        except (ImportError, OSError, ValueError):
            pass
        raise ValueError(f"PROJ 9 nicht ermittelbar: {error}") from error


def create(output):
    if output.is_file() and output.stat().st_size:
        return False
    if output.exists() or output.is_symlink():
        raise ValueError(f"Vorhandenes Hostprofil ist leer oder keine Datei: {output}")
    geos_path, geos_version = geos()
    proj_path, proj_version = proj()
    profile = {
        "schema_version": 1,
        "geos_library": str(geos_path),
        "geos_version": geos_version,
        "proj_library": str(proj_path),
        "proj_version": proj_version,
    }
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=output.parent) as temporary:
        json.dump(profile, temporary, indent=2)
        temporary.write("\n")
        temporary.flush()
        try:
            os.link(temporary.name, output)
        except FileExistsError:
            if output.is_file() and output.stat().st_size:
                return False
            raise
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        if create(args.output):
            print(f"Rust-Hostprofil erzeugt: {args.output}")
    except (OSError, ValueError) as error:
        parser.exit(2, f"Fehler beim Rust-Hostprofil {args.output}: {error}\n")


if __name__ == "__main__":
    main()
