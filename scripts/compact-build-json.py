#!/usr/bin/env python3
"""Compact published build JSON in place without rerendering rivers."""

import argparse
import os
from pathlib import Path
import tempfile


WHITESPACE = b" \t\r\n"


def compact_file(path):
    """Strip insignificant JSON whitespace in bounded memory, atomically."""
    path = Path(path)
    original_size = path.stat().st_size
    written = 0
    quoted = False
    escaped = False
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.",
                                         delete=False) as output:
            temporary = Path(output.name)
            with path.open("rb") as source:
                while chunk := source.read(1024 * 1024):
                    result = bytearray()
                    for byte in chunk:
                        if quoted:
                            result.append(byte)
                            if escaped:
                                escaped = False
                            elif byte == 92:  # backslash
                                escaped = True
                            elif byte == 34:  # quote
                                quoted = False
                        elif byte == 34:
                            quoted = True
                            result.append(byte)
                        elif byte not in WHITESPACE:
                            result.append(byte)
                    output.write(result)
                    written += len(result)
            output.flush()
            os.fsync(output.fileno())
        if quoted:
            raise ValueError(f"Nicht abgeschlossene Zeichenkette: {path}")
        if written == original_size:
            return 0
        os.chmod(temporary, path.stat().st_mode)
        os.replace(temporary, path)
        temporary = None
        return original_size - written
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def build_files(root):
    for name in ("manifest.json", "catalogue.geojson"):
        path = root / name
        if path.is_file() and not path.is_symlink():
            yield path
    for directory in (root / "rivers").iterdir():
        if not directory.is_dir() or directory.is_symlink():
            continue
        for name in ("river.json", f"{directory.name}.geojson"):
            path = directory / name
            if path.is_file() and not path.is_symlink():
                yield path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build_dir", type=Path)
    args = parser.parse_args(argv)
    root = args.build_dir
    if not (root / "rivers").is_dir() or not (root / "manifest.json").is_file():
        parser.error("Erwartet einen fertigen Regional-Build mit rivers/ und manifest.json")
    total = 0
    count = 0
    try:
        for path in build_files(root):
            total += compact_file(path)
            count += 1
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(f"{count} JSON/GeoJSON-Dateien geprüft; {total / 1024 / 1024:.1f} MiB eingespart")


if __name__ == "__main__":
    main()
