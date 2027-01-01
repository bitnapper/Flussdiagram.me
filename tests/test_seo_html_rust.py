"""Exact native SEO HTML, prepared Python semantics and publication isolation."""
import hashlib
import json
from pathlib import Path
import pytest
from flussdiagramme import web_assets as web, seo_html_rust as native
from flussdiagramme.worker_session import RustWorkerSession
from test_catalogue_tiles_rust import worker
VERSIONS = {'app.css': 'abc&"<>', 'favicon.svg': 'xyz&"<>'}
SPECIAL = "A & <B> '\" ,: </script>\u2028\u2029\x00\t\n\r\b\f 🦖"
CASES = [[], [{'wikidata_id':'Q1','name':SPECIAL,'length_km':2.675}],
    [{'river_id':'R1','name':'A'},{'river_id':'W2','name':'B','entity_kind':'waterbody'}],
    [{'river_id':'R'+str(i+1),'name':'N'+str(i),'length_km':v} for i,v in enumerate(
        [None,True,False,'12',0,-0.0,1.005,2.675,float('inf'),float('-inf'),float('nan'),10**100])],
    [{'wikidata_id':'Q'+str(i+1),'name':v} for i,v in enumerate([None,True,12,1.5,[],{},['ä'],{'a':'🦖'}])],
    [{'wikidata_id':'Q'+str(i+1),'name':v} for i,v in enumerate(['Straße','STRASSE','İ','i\u0307','Ä','ä'])],
    [{'river_id':'R1','name':'Zulu'},{'river_id':'R1','name':'Alpha'},{'river_id':'R1','name':'Zulu','length_km':4}],
    [{'river_id':'R22','wikidata_id':'Q99','name':'Mixed'},{'river_id':'Qabc_-12','name':'No Wikidata'}],
    [{'wikidata_id':'Q1','name':'Lake','entity_kind':'waterbody','length_km':12.5}],
]

def setup(root, entries):
    root.mkdir(parents=True,exist_ok=True)
    for name in native.TEMPLATES:
        (root/name).write_bytes(f'<!doctype html>\r\n{name}: https://flussdiagram.me/ä\r\nhttps://flussdiagram.me/\rEND'.encode())
    (root/'manifest.json').write_text(json.dumps({'rivers':entries},ensure_ascii=False))
    (root/'rivers').mkdir(exist_ok=True)
    (root/'rivers/Q999.html').write_text('stale generated page')
    (root/'rivers/manual.html').write_text('manual page')
    (root/'rivers/Q777.html').mkdir(exist_ok=True)

def published(root):
    return {p.relative_to(root).as_posix():p.read_bytes() for p in root.rglob('*') if p.is_file() and not p.is_symlink()}

@pytest.mark.parametrize('site', ['HTTP://EXAMPLE.test/base//', 'https://test/;params/', 'https://test/'])
def test_site_urls_and_local_asset_versions(site, worker, tmp_path):
    entries = [{'wikidata_id': 'Q123', 'name': 'Name'}]
    results = []
    for mode in ['rust']:
        root = tmp_path / mode
        setup(root, entries)
        versions = web.copy_web_assets(web.default_web_dir(), root)
        web.build_seo_files(root, versions, site, html_backend=mode, rust_command=worker)
        results.append(published(root))
    assert results and (tmp_path/'rust/sitemap.xml').is_file()

def test_one_native_job_does_not_render_reference_html(worker, tmp_path, monkeypatch):
    entries = [{'river_id': 'R1', 'name': 'River', 'length_km': 12.345}]
    setup(tmp_path, entries)
    calls = []
    run = native._run

    def measured(command, mode, request, timeout, *, decoder):
        assert len(request['records']) == 1 and len(request['templates']) == 3
        assert all((set(t) == {'name', 'path', 'bytes', 'mtime_ns', 'sha256'} for t in request['templates']))
        calls.append(mode)
        return run(command, mode, request, timeout, decoder=decoder)

    def forbidden(*a, **kw):
        raise AssertionError('Python reference HTML executed')
    monkeypatch.setattr(native, '_run', measured)
    for name in ['_river_page', '_description', '_json_ld', '_write_seo_html_python']:
        assert not hasattr(web, name)
    with RustWorkerSession(worker) as command:
        web.build_seo_files(tmp_path, VERSIONS, html_backend='rust', rust_command=command)
    assert calls == ['--seo-html']
    assert '12.35 km' in (tmp_path / 'rivers/R1.html').read_text()

@pytest.mark.parametrize('failure',['schema','boolean_schema','records','boolean_records','pages','boolean_pages',
    'missing','order','path','bytes','boolean_bytes','hash','content','extra','extra_directory',
    'symlink','parent_symlink','result_symlink','oversize'])
def test_bad_reply_preserves_html_generation(failure,worker,tmp_path,monkeypatch):
    entries=[{'river_id':'R1','name':'River'}];setup(tmp_path,entries);before=published(tmp_path);run=native._run
    def corrupted(command,mode,request,timeout,*,decoder):
        def corrupt(value):
            result=Path(request['staging_root'])/'result';row=value['files'][0]
            if failure=='schema':value['schema_version']=115
            elif failure=='boolean_schema':value['schema_version']=True
            elif failure=='records':value['records']+=1
            elif failure=='boolean_records':value['records']=True
            elif failure=='pages':value['pages']+=1
            elif failure=='boolean_pages':value['pages']=True
            elif failure=='missing':value['files'].pop()
            elif failure=='order':value['files'].reverse()
            elif failure=='path':row['path']='../escape.html'
            elif failure=='bytes':row['bytes']+=1
            elif failure=='boolean_bytes':row['bytes']=True
            elif failure=='hash':row['sha256']='0'*64
            elif failure=='content':(result/row['path']).write_bytes(b'x'*row['bytes'])
            elif failure=='extra':(result/'rivers/extra.html').write_text('extra')
            elif failure=='extra_directory':(result/'extra').mkdir()
            elif failure=='symlink':
                p=result/row['path'];p.unlink();p.symlink_to(tmp_path/row['path'])
            elif failure=='parent_symlink':
                (result/'rivers').rename(result/'elsewhere');(result/'rivers').symlink_to(result/'elsewhere',target_is_directory=True)
            elif failure=='result_symlink':
                result.rename(result.with_name('elsewhere'));result.symlink_to(result.with_name('elsewhere'),target_is_directory=True)
            elif failure=='oversize':row['bytes']=native.LIMIT+1
            return decoder(value)
        return run(command,mode,request,timeout,decoder=corrupt)
    monkeypatch.setattr(native,'_run',corrupted)
    with pytest.raises(ValueError):web.build_seo_files(tmp_path,VERSIONS,html_backend='rust',rust_command=worker)
    assert published(tmp_path)==before
    assert not list(tmp_path.rglob('.flussdiagramme-*'))

@pytest.mark.parametrize('failure',['schema','relative_root','relative_stage','nonempty','template_count','template_order',
    'template_path','template_hash','template_size','template_mtime','unknown','id','relative_url','length','wikidata_url','quota','input_limit'])
def test_native_request_errors_clean_stage(failure,worker,tmp_path,monkeypatch):
    entries=[{'river_id':'R1','name':'River'}];setup(tmp_path,entries);before=published(tmp_path);run=native._run
    def invalid(command,mode,request,timeout,*,decoder):
        if failure=='schema':request['schema_version']=115
        elif failure=='relative_root':request['root']='.'
        elif failure=='relative_stage':request['staging_root']='.'
        elif failure=='nonempty':(Path(request['staging_root'])/'existing').write_text('existing')
        elif failure=='template_count':request['templates'].pop()
        elif failure=='template_order':request['templates'].reverse()
        elif failure=='template_path':request['templates'][0]['path']=str(tmp_path.parent/'other')
        elif failure=='template_hash':request['templates'][0]['sha256']='0'*64
        elif failure=='template_size':request['templates'][0]['bytes']+=1
        elif failure=='template_mtime':request['templates'][0]['mtime_ns']+=1
        elif failure=='unknown':request['extra']=True
        elif failure=='id':request['records'][0]['river_id']='../unsafe'
        elif failure=='relative_url':request['records'][0]['relative_url']='../unsafe'
        elif failure=='length':request['records'][0]['length']='<script>'
        elif failure=='wikidata_url':request['records'][0]['wikidata_url']='https://wrong/'
        elif failure=='quota':request['output_limit_bytes']=200
        elif failure=='input_limit':request['input_limit_bytes']=4
        return run(command,mode,request,timeout,decoder=decoder)
    monkeypatch.setattr(native,'_run',invalid)
    with pytest.raises(ValueError):web.build_seo_files(tmp_path,VERSIONS,html_backend='rust',rust_command=worker)
    assert published(tmp_path)==before
    assert not list(tmp_path.rglob('.flussdiagramme-*'))

@pytest.mark.parametrize('kind',['template','directory'])
def test_output_symlinks_rejected_before_publication(kind,worker,tmp_path):
    setup(tmp_path,[]);outside=tmp_path.parent/(tmp_path.name+'-outside');outside.mkdir();(outside/'index.html').write_text('external')
    if kind=='template':
        (tmp_path/'index.html').unlink();(tmp_path/'index.html').symlink_to(outside/'index.html')
    else:
        import shutil
        shutil.rmtree(tmp_path/'rivers');(tmp_path/'rivers').symlink_to(outside,target_is_directory=True)
    with pytest.raises(ValueError):web.build_seo_files(tmp_path,VERSIONS,html_backend='rust',rust_command=worker)
    assert (outside/'index.html').read_text()=='external'

@pytest.mark.parametrize('entry',[{'river_id':'../bad','name':'X'},{'river_id':'R0','name':'X'},{'wikidata_id':'Q1'}])
def test_invalid_manifest_preserves_html_before_worker(entry,worker,tmp_path):
    setup(tmp_path,[entry]);before=published(tmp_path)
    with pytest.raises((ValueError,KeyError)):web.build_seo_files(tmp_path,VERSIONS,html_backend='rust',rust_command=worker)
    assert published(tmp_path)==before


def test_public_statistics_counts_covered_waterbodies_and_links_rankings(worker, tmp_path):
    root = tmp_path / 'stage'
    entries = [
        {'wikidata_id': 'Q1', 'name': 'Langer Fluss', 'length_km': 1000.25},
        {'river_id': 'R2', 'name': 'Bach', 'length_km': 0.25},
        {'wikidata_id': 'Q3', 'name': 'See & Teich', 'entity_kind': 'waterbody'},
        {'river_id': 'W4', 'name': 'Teich', 'entity_kind': 'waterbody'},
    ]
    setup(root, entries)
    models = tmp_path / 'published'
    model = models / 'waterbodies/Q3/waterbody.json'
    model.parent.mkdir(parents=True)
    model.write_text(json.dumps({'area_m2': 2_500_000}))
    (root / 'impressum.html').write_text(
        '<!-- OSM_DATA_START --><h2>OSM-Datenstand</h2><!-- OSM_DATA_END -->'
        '<!-- BUILD_TIME_START --><p>Build-Zeitstempel</p><!-- BUILD_TIME_END -->'
    )
    web.build_seo_files(root, VERSIONS, 'https://test/', rust_command=worker, model_root=models)
    page = (root / 'statistik.html').read_text()
    assert '1.000,5 km' in page
    assert '2,5 km²' in page
    assert 'Flächenangaben für 1 von 2 stehenden Gewässern' in page
    assert 'href="https://test/#wikidata=Q3">See &amp; Teich</a>' in page
    assert 'OSM-Datenstand' in page and 'Build-Zeitstempel' in page
    assert 'https://test/statistik.html' in (root / 'sitemap.xml').read_text()


def test_reuse_identical_pages_only(worker, tmp_path):
    entries = [{'wikidata_id': 'Q1', 'name': 'West'}, {'river_id': 'W2', 'name': 'See', 'entity_kind': 'waterbody'}]
    setup(tmp_path, entries)
    def publish(versions=VERSIONS):
        native.publish(tmp_path, entries, versions, 'https://test/', rust_command=worker)
    publish()
    river, lake = [tmp_path / 'rivers' / name for name in ('Q1.html', 'W2.html')]
    original = tmp_path / 'original.html'
    original.hardlink_to(river)
    saved = tmp_path / 'lake.html'
    saved.hardlink_to(lake)
    stamp = lake.stat().st_mtime_ns
    entries[0]['name'] = 'Nord'
    publish()
    assert lake.samefile(saved) and lake.stat().st_mtime_ns == stamp
    assert not river.samefile(original)
    assert 'Nord' in river.read_text() and 'West' in original.read_text()
    publish({**VERSIONS, 'app.css': 'new'})
    assert not lake.samefile(saved)
    assert 'app.css?v=new' in lake.read_text()
    river.unlink()
    river.symlink_to(original)
    publish()
    assert not river.is_symlink() and 'Nord' in river.read_text()


def test_website_refresh_keeps_unchanged_detail_page(worker, tmp_path, monkeypatch):
    from flussdiagramme.website_refresh import refresh
    root = tmp_path / 'build'
    site = root / 'site'
    setup(site, [{'wikidata_id': 'Q1', 'name': 'West'}])
    (root / '.native-build.json').write_text('{}')
    (site / 'impressum.html').write_text('<!-- OSM_DATA_START -->alt<!-- OSM_DATA_END -->')
    refresh(root, rust_command=worker)
    page = site / 'rivers/Q1.html'
    saved = tmp_path / 'before.html'
    saved.hardlink_to(page)
    stamp = page.stat().st_mtime_ns
    from flussdiagramme import website_refresh
    install = website_refresh._install_tree

    def check_stage(stage, destination, *, validate):
        if destination == site:
            assert not (stage / 'manifest.json').exists()
            assert not (stage / 'rivers/Q1.html').exists()
        install(stage, destination, validate=validate)

    monkeypatch.setattr(website_refresh, '_install_tree', check_stage)
    refresh(root, rust_command=worker)
    assert page.samefile(saved) and page.stat().st_mtime_ns == stamp


def test_refresh_matches_full_seo_and_only_replaces_changed_pages(worker, tmp_path):
    import gzip
    from flussdiagramme.website_refresh import refresh

    root = tmp_path / 'build'
    site = root / 'site'
    entries = [
        {'river_id': 'R2', 'name': 'Alter Name'},
        {'wikidata_id': 'Q1', 'name': 'Straße', 'length_km': 2.675, 'osm_way_ids': list(range(10000))},
        {'river_id': 'R2', 'name': 'STRASSE', 'entity_kind': 'waterbody'},
    ]
    setup(site, entries)
    (root / '.native-build.json').write_text('{}')
    (site / 'impressum.html').write_text('<!-- OSM_DATA_START -->alt<!-- OSM_DATA_END -->')
    model = site / 'waterbodies/R2/waterbody.json.gz'
    model.parent.mkdir(parents=True)
    model.write_bytes(gzip.compress(b'{"area_m2":1234567}'))
    url = 'https://example.org/fluesse/'
    reference = tmp_path / 'reference'
    reference.mkdir()
    (reference / 'manifest.json').write_bytes((site / 'manifest.json').read_bytes())
    versions = web.copy_web_assets(web.default_web_dir(), reference,
                                   legal_metadata=web.read_legal_metadata(site / 'impressum.html'))
    web.build_seo_files(reference, versions, url, rust_command=worker, model_root=site)
    assert refresh(root, site_url=url, rust_command=worker) == 2
    for name in ('rivers/Q1.html', 'rivers/R2.html', 'rivers.html', 'statistik.html',
                 'sitemap.xml', 'robots.txt', 'index.html', 'impressum.html'):
        assert (site / name).read_bytes() == (reference / name).read_bytes(), name
    saved = tmp_path / 'saved'
    saved.hardlink_to(site / 'rivers/R2.html')
    entries[1]['name'] = 'Neuer Name'
    (site / 'manifest.json').write_text(json.dumps({'rivers': entries}))
    assert refresh(root, site_url=url, rust_command=worker) == 2
    assert (site / 'rivers/R2.html').samefile(saved)
    assert 'Neuer Name' in (site / 'rivers/Q1.html').read_text()
    assert (site / 'rivers/manual.html').read_text() == 'manual page'


@pytest.mark.parametrize('bad', ['manifest', 'identity', 'symlink'])
def test_refresh_rejects_bad_inputs_before_installing_assets(worker, tmp_path, bad):
    import subprocess
    from flussdiagramme.website_refresh import refresh

    root = tmp_path / 'build'
    site = root / 'site'
    setup(site, [{'wikidata_id': 'Q1', 'name': 'Test'}])
    (root / '.native-build.json').write_text('{}')
    (site / 'impressum.html').write_text('<!-- OSM_DATA_START -->alt<!-- OSM_DATA_END -->')
    if bad == 'manifest':
        (site / 'manifest.json').write_text('{"rivers":[]}trailing')
    elif bad == 'identity':
        (site / 'manifest.json').write_text('{"rivers":[{"river_id":"../escape","name":"x"}]}')
    else:
        (site / 'rivers/Q1.html').symlink_to(tmp_path / 'outside')
    with pytest.raises((ValueError, subprocess.CalledProcessError)):
        refresh(root, rust_command=worker)
    assert not (site / 'app.js').exists()
    assert not (tmp_path / 'outside').exists()
    assert not list(root.glob('.website-refresh-*'))


def test_refresh_cleanup_only_removes_verified_stale_files(worker, tmp_path, capsys):
    import shutil
    from flussdiagramme.website_refresh import refresh
    from flussdiagramme.website_cleanup import STATE

    root = tmp_path / 'build'
    site = root / 'site'
    setup(site, [{'wikidata_id': 'Q1', 'name': 'West'}, {'river_id': 'R2', 'name': 'Ost'}])
    (root / '.native-build.json').write_text('{}')
    (site / 'impressum.html').write_text('<!-- OSM_DATA_START -->alt<!-- OSM_DATA_END -->')
    source = tmp_path / 'assets'
    shutil.copytree(web.default_web_dir(), source)
    (source / 'retired.js').write_bytes(b'old')
    (source / 'custom.css').write_bytes(b'old')
    refresh(root, source=source, rust_command=worker)
    refresh(root, source=source, rust_command=worker)
    assert (root / STATE).is_file() and not (site / STATE).exists()
    (source / 'retired.js').unlink()
    (source / 'custom.css').unlink()
    (site / 'custom.css').write_bytes(b'new')
    (site / 'rivers/R2.html').write_bytes(b'edited')
    (site / 'manifest.json').write_text('{"rivers":[]}')
    size = (site / 'rivers/Q1.html').stat().st_size + 3
    capsys.readouterr()
    assert refresh(root, source=source, rust_command=worker) == 0
    assert f'2 Dateien entfernt, {size} Bytes' in capsys.readouterr().out
    assert not (site / 'rivers/Q1.html').exists()
    assert not (site / 'retired.js').exists()
    assert (site / 'custom.css').read_bytes() == b'new'
    assert (site / 'rivers/R2.html').read_bytes() == b'edited'
    assert (site / 'rivers/Q999.html').read_text() == 'stale generated page'
    assert (site / 'rivers/manual.html').read_text() == 'manual page'
    refresh(root, source=source, rust_command=worker)
    assert '0 Dateien entfernt' in capsys.readouterr().out


def test_refresh_uses_native_inventory_after_rebuild_and_preserves_protected_paths(worker, tmp_path):
    from flussdiagramme.website_refresh import refresh

    root = tmp_path / 'build'
    site = root / 'site'
    setup(site, [])
    (root / '.native-build.json').write_text('{}')
    (site / 'impressum.html').write_text('<!-- OSM_DATA_START -->alt<!-- OSM_DATA_END -->')
    refresh(root, rust_command=worker)
    old = ['rivers/Q999.html', 'sitemap-0002.xml', 'old.js']
    keep = ['rivers/Q999/river.json.gz', 'waterbodies/Q1/waterbody.json.gz',
            'catalogue-tiles/old.geojson', 'object-index/000.json', 'catchments/a.json',
            'catchments-custom.json', 'diagram-aa.css', 'diagram-aa.wasm', 'rivers/manual.html',
            '.well-known/example.json', 'old-link.js', 'vendor/custom/file.js']
    outside = tmp_path / 'external'
    outside.mkdir()
    (outside / 'file.js').write_bytes(b'old')
    (site / 'old-link.js').symlink_to(outside / 'file.js')
    (site / 'vendor/custom').symlink_to(outside, target_is_directory=True)
    records = []
    for name in old + keep:
        path = site / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            path.write_bytes(b'old')
        records.append(dict(path='site/' + name, bytes=path.stat().st_size,
                            sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
    records.append(dict(path='site/../external/file.js', sha256=hashlib.sha256(b'old').hexdigest()))
    (site / '.native-publication-state.json').write_text(json.dumps(
        {'schema_version': 1, 'result': {'files': records}}))
    refresh(root, rust_command=worker)
    assert not any((site / name).exists() for name in old)
    assert all((site / name).is_file() for name in keep)
    assert (outside / 'file.js').read_bytes() == b'old'


def test_refresh_install_failure_defers_cleanup(worker, tmp_path, monkeypatch):
    from flussdiagramme import website_refresh, website_cleanup

    root = tmp_path / 'build'
    site = root / 'site'
    setup(site, [{'river_id': 'W7', 'name': 'West'}])
    (root / '.native-build.json').write_text('{}')
    (site / 'impressum.html').write_text('<!-- OSM_DATA_START -->alt<!-- OSM_DATA_END -->')
    website_refresh.refresh(root, rust_command=worker)
    before = (root / website_cleanup.STATE).read_bytes()
    (site / 'manifest.json').write_text('{"rivers":[]}')
    install = website_refresh._install_tree

    def fail(stage, destination, *, validate):
        if not validate:
            raise OSError('installation failed')
        install(stage, destination, validate=validate)

    monkeypatch.setattr(website_refresh, '_install_tree', fail)
    with pytest.raises(OSError, match='installation failed'):
        website_refresh.refresh(root, rust_command=worker)
    assert (site / 'rivers/W7.html').exists()
    assert (root / website_cleanup.STATE).read_bytes() == before
    assert not list(root.glob('.refresh-plan-*'))
