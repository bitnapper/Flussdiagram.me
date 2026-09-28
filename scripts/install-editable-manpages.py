#!/usr/bin/env python3
"""Link checked-in manpages into the active virtual environment."""

import os
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]


def install(prefix, source=ROOT / "man"):
    destination = Path(prefix) / "share" / "man" / "man1"
    destination.mkdir(parents=True, exist_ok=True)
    installed = 0
    for page in sorted(Path(source).glob("riverfahrplan*.1")):
        link = destination / page.name
        if link.is_symlink() and link.resolve() == page.resolve():
            continue
        if link.exists() or link.is_symlink():
            raise FileExistsError(f"Handbuchseite existiert bereits: {link}")
        link.symlink_to(os.path.relpath(page, destination))
        installed += 1
    return installed, destination


def main():
    if sys.prefix == sys.base_prefix:
        raise SystemExit("Bitte mit dem Python-Interpreter der virtuellen Umgebung aufrufen")
    count, destination = install(sys.prefix)
    print(f"{count} Manpages verlinkt in {destination}")


if __name__ == "__main__":
    main()
