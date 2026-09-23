"""Access data files that are shipped with the Python package."""

from importlib.resources import files


def default_query_dir():
    """Return the traversable containing the bundled Overpass queries."""
    return files(__package__).joinpath("queries")


def default_web_dir():
    """Return the traversable containing the bundled static web client."""
    return files(__package__).joinpath("web")
