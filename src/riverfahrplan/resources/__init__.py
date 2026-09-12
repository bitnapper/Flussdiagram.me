"""Access data files that are shipped with the Python package."""

from importlib.resources import files
from pathlib import Path


def default_query_dir():
    """Return the traversable containing the bundled Overpass queries."""
    return files(__package__).joinpath("queries")


def default_web_dir():
    """Return the traversable containing the bundled static web client."""
    return files(__package__).joinpath("web")


def copy_resource_tree(source, destination):
    """Copy a Traversable or filesystem directory into *destination*."""
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    for item in source.iterdir():
        target = destination / item.name
        if item.is_dir():
            copy_resource_tree(item, target)
        else:
            target.write_bytes(item.read_bytes())

