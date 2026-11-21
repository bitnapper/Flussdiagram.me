"""Shared operational paths, without reading or executing configuration code."""
from pathlib import Path


def default_config_path(project_root=None):
    root = Path(project_root or Path.cwd()).resolve()
    preferred = root / 'config/build.local.conf'
    legacy = root / 'build.local.conf'
    return legacy if not preferred.is_file() and legacy.is_file() else preferred
