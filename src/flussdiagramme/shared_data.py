"""Declarative data read by Python and embedded unchanged in the Rust binary."""
from importlib.resources import files
import json


def _read(name):
    value = json.loads(files('flussdiagramme.resources').joinpath(name).read_text(encoding='utf-8'))
    if type(value.get('schema_version')) is not int or value['schema_version'] != 1:
        raise ValueError(f'Unsupported shared resource schema: {name}')
    return value


PAINT = _read('diagram-paint.json')
WATER_RULES = _read('water-feature-rules.json')
RADIAL_CSS = files('flussdiagramme').joinpath('styles/radial.css').read_text(encoding='utf-8')
