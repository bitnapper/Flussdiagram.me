#!/usr/bin/env python3
"""Export explicit runtime/rule/layout settings for the direct Rust river build.

This preparation helper is not invoked by --build-rivers. The resulting plan
contains native library paths and must be prepared for the execution host.
"""
import argparse
from copy import deepcopy
from dataclasses import asdict
import json
from pathlib import Path

from riverfahrplan.catalogue_rust import unicode_name_contract
from riverfahrplan.pbf import REGIONAL_FILTER_EXPRESSIONS
from riverfahrplan import svg_renderer as svg
from riverfahrplan.worker_session import model_configuration

STAGES = ('start', 'features', 'connections', 'transfers', 'side_networks', 'branches', 'finalize')


def plan(paths, river_ids, output_path, *, osmium_command='osmium', workers=2, batch_size=4,
         retained_limit_bytes=6144*1024**2, file_limit_bytes=512*1024**2,
         layout_preset='metro', vertical_scale='uniform', incremental=False, areas=False, waterbodies=False, publication=False, website=False, web_assets=None, site_url="https://flussdiagram.me/", finalize_from=None):
    from riverfahrplan.resources import default_web_dir
    from riverfahrplan.web_assets import _site_url
    publication = publication or website
    web = dict(assets_path=str(Path(web_assets or str(default_web_dir())).resolve(strict=True)), site_url=_site_url(site_url)) if website else None
    folds, spaces = unicode_name_contract()
    value = deepcopy(dict(schema_version=127, incremental=incremental, areas=areas, waterbodies=waterbodies, publication=publication, website=web, paths=[str(Path(p).resolve(strict=True)) for p in paths],
        osmium_command=str(osmium_command), filters=list(REGIONAL_FILTER_EXPRESSIONS),
        casefold=folds, whitespace=spaces, river_ids=list(river_ids),
        model_configuration={stage:model_configuration(stage,river_id='') for stage in STAGES},
        svg_request=dict(schema_version=125,
            plan_request=dict(schema_version=73,layout=asdict(svg.SVG_LAYOUT_PRESETS[layout_preset]),
                debug=False,embedded=publication,legend=False,show_unnamed_tributaries=False,
                show_fish_passes=False,vertical_scale=vertical_scale),
            waterway_link_mode='host',component='document',
            stylesheet=svg.DEFAULT_STYLESHEET.read_text(encoding='utf-8'),stylesheet_reference=None),
        workers=workers,batch_size=batch_size,retained_limit_bytes=retained_limit_bytes,
        file_limit_bytes=file_limit_bytes,output_path=str(Path(output_path).resolve())))
    if finalize_from is not None:
        value["finalize_from"] = str(Path(finalize_from).resolve(strict=True))
    return value


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--pbf-input',action='append',required=True,type=Path)
    selection = p.add_mutually_exclusive_group(required=True)
    selection.add_argument('--river-id',action='append')
    selection.add_argument('--finalize-from',type=Path,help='Diagnostic replay from a completed native build; output must be new')
    p.add_argument('--output',required=True,type=Path)
    p.add_argument('--plan',required=True,type=Path)
    p.add_argument('--osmium-command',default='osmium')
    p.add_argument('--incremental',action='store_true')
    p.add_argument('--areas',action='store_true',help='Enrich river and branch metadata with administrative/protected areas')
    p.add_argument('--waterbodies',action='store_true',help='Publish a connected standing-water snapshot with radial diagrams')
    p.add_argument('--publication',action='store_true',help='Publish a coherent site data snapshot with embedded river SVGs and browser indexes')
    p.add_argument('--website',action='store_true',help='Publish the complete static website; implies --publication')
    p.add_argument('--web-assets',type=Path,help='Explicit source directory for website resources')
    p.add_argument('--site-url',default='https://flussdiagram.me/')
    p.add_argument('--workers',type=int,default=2)
    p.add_argument('--batch-size',type=int,default=4)
    p.add_argument('--native-cache-mib',type=int,default=6144)
    p.add_argument('--file-limit-mib',type=int,default=512)
    p.add_argument('--layout-preset',choices=svg.SVG_LAYOUT_PRESETS,default='metro')
    p.add_argument('--vertical-scale',choices=('uniform','proportional'),default='uniform')
    a=p.parse_args(argv)
    value=plan(a.pbf_input,a.river_id or [],a.output,osmium_command=a.osmium_command,
        workers=a.workers,batch_size=a.batch_size,retained_limit_bytes=a.native_cache_mib*1024**2,
        file_limit_bytes=a.file_limit_mib*1024**2,layout_preset=a.layout_preset,vertical_scale=a.vertical_scale,incremental=a.incremental,areas=a.areas,waterbodies=a.waterbodies or bool(a.finalize_from),publication=a.publication,website=a.website or bool(a.finalize_from),web_assets=a.web_assets,site_url=a.site_url,finalize_from=a.finalize_from)
    with a.plan.open('x',encoding='utf-8') as stream:
        json.dump(value,stream,ensure_ascii=False,indent=2);stream.write('\n')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
