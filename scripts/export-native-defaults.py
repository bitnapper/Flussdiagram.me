#!/usr/bin/env python3
"""Regenerate checked-in portable native defaults from the Python reference.

Packaging/development helper only; the installed Rust entry never runs Python.
"""
import importlib.util
import json
from pathlib import Path
from dataclasses import asdict
from riverfahrplan import svg_renderer as svg
from riverfahrplan.build_deferrals import DEFERRALS

ROOT = Path(__file__).resolve().parents[1]


def defaults():
    spec = importlib.util.spec_from_file_location('native_reference_plan', ROOT/'scripts/prepare-native-river-build.py')
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    plan = module.plan([], [], Path('/unused'))
    model = plan['model_configuration']
    # The portable native profile fixes the accepted compensated-sum contract;
    # regeneration must not select a different algorithm on Python 3.10/3.11.
    for stage in ('start', 'transfers', 'side_networks', 'branches'):
        model[stage]['sum_mode'] = 'compensated'
    for stage in ('features', 'branches'):
        model[stage]['geos_library'] = None; model[stage]['geos_version'] = None
    model['start']['geodesic_runtime']['library'] = None
    model['start']['geodesic_runtime']['version'] = None
    return dict(schema_version=1, profile='reference-20261020',
                filters=plan['filters'], casefold=plan['casefold'], whitespace=plan['whitespace'],
                model_configuration=model, svg_request=plan['svg_request'],
                layouts={name:asdict(layout) for name,layout in svg.SVG_LAYOUT_PRESETS.items()},
                review_decisions=DEFERRALS)


if __name__ == '__main__':
    (ROOT/'rust/catalogue-geometry/native-defaults.json').write_text(
        json.dumps(defaults(),ensure_ascii=False,separators=(',', ':'))+'\n', encoding='utf-8')
