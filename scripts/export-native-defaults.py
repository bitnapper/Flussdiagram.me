#!/usr/bin/env python3
"""Regenerate portable native defaults from shared declarative contracts.

Packaging/development helper only; the installed Rust entry never runs Python.
No graph, renderer or host geometry runtime is needed to generate this profile.
"""
from copy import deepcopy
import json
from pathlib import Path
from dataclasses import asdict

from flussdiagramme.build_deferrals import DEFERRALS
from flussdiagramme.native_configuration import STAGES, model_configuration
from flussdiagramme.native_contracts import unicode_name_contract
from flussdiagramme.pbf_filters import REGIONAL_FILTER_EXPRESSIONS
from flussdiagramme.svg_layout import DEFAULT_STYLESHEET, SVG_LAYOUT_PRESETS

ROOT = Path(__file__).resolve().parents[1]


def defaults():
    folds, spaces = unicode_name_contract()
    return deepcopy(dict(schema_version=1, profile='reference-20261020',
                filters=list(REGIONAL_FILTER_EXPRESSIONS), casefold=folds, whitespace=spaces,
                model_configuration={stage: model_configuration(stage, river_id='', portable=True)
                                     for stage in STAGES},
                svg_request=dict(schema_version=125,
                    plan_request=dict(schema_version=73, layout=asdict(SVG_LAYOUT_PRESETS['metro']),
                        debug=False, embedded=False, legend=False, show_unnamed_tributaries=False,
                        show_fish_passes=False, vertical_scale='uniform'),
                    waterway_link_mode='host', component='document',
                    stylesheet=DEFAULT_STYLESHEET.read_text(encoding='utf-8'), stylesheet_reference=None),
                layouts={name: asdict(layout) for name, layout in SVG_LAYOUT_PRESETS.items()},
                review_decisions=DEFERRALS))


if __name__ == '__main__':
    (ROOT/'rust/catalogue-geometry/native-defaults.json').write_text(
        json.dumps(defaults(),ensure_ascii=False,separators=(',', ':'))+'\n', encoding='utf-8')
