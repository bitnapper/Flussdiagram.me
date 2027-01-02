#!/usr/bin/env python3
"""Export explicit runtime/rule/layout settings for the direct Rust river build.

This preparation helper is not invoked by --build-rivers. The resulting plan
contains native library paths and must be prepared for the execution host.
"""
import argparse
from copy import deepcopy
from dataclasses import asdict
import json
import re
from hashlib import sha256
from pathlib import Path

import ijson

from flussdiagramme.native_contracts import unicode_name_contract
from flussdiagramme.pbf_filters import REGIONAL_FILTER_EXPRESSIONS
from flussdiagramme import svg_layout as svg
from flussdiagramme.native_configuration import STAGES, model_configuration


def _installed_renderer(site):
    """Use the active module named by the generated client, ignoring stale assets."""
    app = site / 'app.js'
    if site.is_symlink() or app.is_symlink():
        raise ValueError(f"Replay requires a regular site directory and app.js: {site}")
    if not app.is_file():
        return None
    prefix = b'window.FLUSSDIAGRAMME_RENDERER = '
    with app.open('rb') as stream:
        if stream.read(len(prefix)) != prefix:
            return None
        line = stream.readline(1024 * 1024)
    try:
        config = json.loads(line.rstrip(b';\r\n'))
    except ValueError as exc:
        raise ValueError(f"Invalid renderer configuration in {app}") from exc
    if not isinstance(config, dict) or config.get('compressed') is not True:
        raise ValueError(f"Expected compressed browser diagrams in {app}")
    name = config.get('module')
    if not isinstance(name, str) or not re.fullmatch(r'diagram-[0-9a-f]{12}\.wasm', name):
        raise ValueError(f"Invalid renderer module name in {app}")
    renderer = site / name
    if renderer.is_symlink() or not renderer.is_file():
        raise ValueError(f"Missing or non-regular WASM renderer: {renderer}")
    digest = sha256()
    with renderer.open('rb') as stream:
        header = stream.read(8)
        if header != b'\0asm\x01\0\0\0':
            raise ValueError(f"Invalid WASM header: {renderer}")
        digest.update(header)
        for chunk in iter(lambda: stream.read(65536), b''):
            digest.update(chunk)
    if name != f'diagram-{digest.hexdigest()[:12]}.wasm':
        raise ValueError(f"WASM renderer checksum mismatch: {renderer}")
    return renderer


def _replay_renderer(source):
    """Check all successful river layouts without retaining the regional report."""
    site = source / 'site'
    renderer = _installed_renderer(site)
    app = site / 'app.js'
    report = source / 'build-report.json'
    if report.is_symlink() or not report.is_file():
        raise ValueError(f"Missing or non-regular replay report: {report}")
    with report.open('rb') as stream:
        for row in ijson.items(stream, 'rivers.item'):
            if not isinstance(row, dict):
                raise ValueError(f"Invalid river entry in {report}")
            if row.get('status') != 'ok':
                continue
            river = row.get('river_id')
            files = row.get('files')
            if not isinstance(files, list) or not all(isinstance(f, dict) for f in files):
                raise ValueError(f"Invalid file list for {river} in {report}")
            paths = [f.get('path') for f in files]
            base = f'rivers/{river}/river.'
            if paths == [base + 'json.gz']:
                if renderer is None:
                    raise ValueError(f"{river} uses river.json.gz but {app} has no renderer configuration")
            elif paths == [base + ext for ext in ('json', 'geojson', 'svg')]:
                if renderer is not None:
                    raise ValueError(f"Classic files for {river} conflict with the browser renderer in {app}")
            else:
                raise ValueError(f"Unexpected river files for {river} in {report}: {paths}")
    return renderer


def plan(paths, river_ids, output_path, *, osmium_command='osmium', workers=2, batch_size=4,
         retained_limit_bytes=6144*1024**2, file_limit_bytes=512*1024**2,
         layout_preset='metro', vertical_scale='uniform', incremental=False, areas=False, waterbodies=False, publication=False, website=False, web_assets=None, site_url="https://flussdiagram.me/", finalize_from=None):
    from flussdiagramme.resources import default_web_dir
    from flussdiagramme.web_assets import _site_url
    if finalize_from is not None:
        website = waterbodies = True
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
        source = Path(finalize_from).resolve(strict=True)
        value["finalize_from"] = str(source)
        renderer = _replay_renderer(source)
        if renderer is not None:
            value["website"]["browser_wasm"] = str(renderer)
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
    try:
        value = plan(
            a.pbf_input, a.river_id or [], a.output, osmium_command=a.osmium_command,
            workers=a.workers, batch_size=a.batch_size,
            retained_limit_bytes=a.native_cache_mib * 1024**2,
            file_limit_bytes=a.file_limit_mib * 1024**2, layout_preset=a.layout_preset,
            vertical_scale=a.vertical_scale, incremental=a.incremental, areas=a.areas,
            waterbodies=a.waterbodies, publication=a.publication, website=a.website,
            web_assets=a.web_assets, site_url=a.site_url, finalize_from=a.finalize_from,
        )
    except (OSError, ValueError, ijson.JSONError) as exc:
        p.error(str(exc))
    with a.plan.open('x',encoding='utf-8') as stream:
        json.dump(value,stream,ensure_ascii=False,indent=2);stream.write('\n')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
