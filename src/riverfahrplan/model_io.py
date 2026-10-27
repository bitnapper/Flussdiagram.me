"""Read published river models without importing the build pipeline."""
import json
from pathlib import Path

from .model import RiverModel


def load_river_model_file(path, progress=None):
    progress = progress or (lambda _message: None)
    path = Path(path)
    progress(f"River-JSON: lese {path}")
    model = RiverModel.from_dict(json.loads(path.read_text(encoding="utf-8")))
    progress(
        f"River-JSON: {len(model.events)} Ereignisse, "
        f"{len(model.branches)} Nebenäste, {len(model.passages)} Abschnitte"
    )
    return model
