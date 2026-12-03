"""Shared operational paths, without reading or executing configuration code."""
from pathlib import Path


def default_config_path(project_root=None):
    root = Path(project_root or Path.cwd()).resolve()
    return root / 'config/build.local.conf'
