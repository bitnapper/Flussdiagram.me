#!/usr/bin/env python3
"""Package a finished compact web export as a read-only SquashFS filesystem."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile


def pack(source, destination):
    source = source.resolve(strict=True)
    destination = destination.parent.resolve(strict=True) / destination.name
    if destination.exists() or destination.is_symlink() or source in destination.parents:
        raise ValueError("Choose a new image outside the compact site")
    if not all((source / name).is_file() for name in ("web-index.json", "index.html", "app.js")):
        raise ValueError("Missing web assets")
    if any((source / name).exists() for name in ("manifest.json", ".native-publication-state.json")):
        raise ValueError("Run compact-site.py first")
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
        image = Path(temp) / "site.squashfs"
        subprocess.run([
            "mksquashfs", str(source), str(image), "-noappend", "-exit-on-error",
            "-no-xattrs", "-all-root", "-no-progress", "-processors", "2",
            "-mem", "64M", "-no-duplicates", "-comp", "gzip", "-Xcompression-level", "1",
        ], check=True)
        subprocess.run(["unsquashfs", "-s", str(image)], check=True, stdout=subprocess.DEVNULL)
        # Publish only a complete image and never replace an existing release.
        os.link(image, destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("site", type=Path)
    parser.add_argument("image", type=Path)
    args = parser.parse_args()
    try:
        pack(args.site, args.image)
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        parser.error(str(error))
