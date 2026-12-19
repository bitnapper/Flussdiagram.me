"""Resolve inputs for the local Wikidata export commands."""
import json
import os
from pathlib import Path
import subprocess
from .project_paths import default_config_path


def export_site(dist=None):
    """Use the build's trusted shell configuration unless a path was supplied."""
    if dist is None:
        configured = os.environ.get("FLUSSDIAGRAMME_CONFIG")
        config = Path(configured or default_config_path()).absolute()
        if config.is_file() or configured:
            result = subprocess.run(
                ["sh", "-ec", 'repo_root=$PWD; . "$1" >&2; printf "%s" "${BUILD_OUTPUT-dist-germany}"',
                 "flussdiagramme-export", str(config)],
                capture_output=True, text=True, check=False,
            )
            if result.returncode:
                raise ValueError(f"Build-Konfiguration nicht lesbar: {config}: {result.stderr.strip()}")
            if not result.stdout:
                raise ValueError(f"BUILD_OUTPUT ist leer: {config}")
            dist = Path(result.stdout)
        else:
            dist = Path("dist-germany")
    dist = dist.resolve()
    native_site = dist / "site"
    if not (dist / "manifest.json").is_file() and (native_site / "manifest.json").is_file():
        return native_site.resolve()
    return dist


def export_model_path(site, qid):
    """Resolve a QID in the local manifest, with a legacy river path fallback."""
    manifest = site / "manifest.json"
    entries = []
    if manifest.is_file():
        data = json.loads(manifest.read_text(encoding="utf-8"))
        entries = data.get("rivers") if isinstance(data, dict) else None
        if not isinstance(entries, list) or any(not isinstance(entry, dict) for entry in entries):
            raise ValueError(f"Ungültige Gewässerliste im Manifest: {manifest}")
    matches = [entry for entry in entries if entry.get("wikidata_id") == qid]
    if len(matches) > 1:
        raise ValueError(f"Mehrdeutiger Manifest-Eintrag für {qid}")
    artifacts = matches[0].get("artifacts", {}) if matches else {}
    artifact = artifacts.get("river_json") if isinstance(artifacts, dict) else None
    if artifact is not None and not isinstance(artifact, str):
        raise ValueError(f"Ungültiger Artefaktpfad für {qid}")
    path = (site / (artifact or f"rivers/{qid}/river.json")).resolve()
    if not path.is_relative_to(site):
        raise ValueError(f"River-JSON für {qid} liegt außerhalb des Build-Verzeichnisses")
    if not path.is_file():
        raise ValueError(f"River-JSON für {qid} fehlt: {path}")
    return path


def _site_from_model_path(path):
    path = Path(path).resolve()
    if path.parent.parent.name in {'rivers', 'waterbodies'}:
        return path.parents[2]
    return None
