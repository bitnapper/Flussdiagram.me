"""Sitemap protocol, exact XML/robots output and isolated publication failures."""
import hashlib
import json
from pathlib import Path

import pytest

from riverfahrplan import web_assets as web, sitemap_rust as native
from riverfahrplan.worker_session import RustWorkerSession
from test_object_index_rust import worker


def files(root):
    return {p.name: p.read_bytes() for p in root.iterdir() if p.is_file()}


@pytest.mark.parametrize('backend', ['rust', 'compare'])
@pytest.mark.parametrize('session', [False, True])
@pytest.mark.parametrize('urls', [[], ['https://test/ä🦖?a=1&b=<x>\'"'],
    ['https://test/' + str(i) for i in range(8)], ['🦖' * 2047]])
def test_exact_sitemap_and_robots_bytes(backend, session, urls, worker, tmp_path, monkeypatch):
    monkeypatch.setattr(web, 'SITEMAP_MAX_URLS', 3)
    expected = tmp_path / 'python'; actual = tmp_path / 'native'
    expected.mkdir(); actual.mkdir()
    site = 'https://example.test/water/'
    web._write_sitemaps(expected, urls, site); web._write_robots(expected, site)
    assert (expected / 'robots.txt').read_bytes() == (
        b'User-agent: *\nAllow: /\nSitemap: https://example.test/water/sitemap.xml\n'
        b'\nUser-Agent: __usage_ai-training\nDisallow: /\n\nUser-Agent: GPTBot\nUser-Agent: ClaudeBot\nDisallow: /\n'
    )
    command = RustWorkerSession(worker) if session else worker
    try:
        web._write_sitemaps(actual, iter(urls), site, backend=backend, rust_command=command)
        assert files(actual) == files(expected)
        assert not list(actual.glob('.riverfahrplan-*'))
    finally:
        if session: command.close()


@pytest.mark.parametrize('backend', ['rust', 'compare'])
def test_utf8_bytes_and_stale_owned_parts(backend, worker, tmp_path, monkeypatch):
    monkeypatch.setattr(web, 'SITEMAP_MAX_BYTES', 500)
    urls = [f'https://test/{"ä🦖" * 24}?a=<&b={i}' for i in range(5)]
    outputs = []
    for mode in ['python', backend]:
        root = tmp_path / mode; root.mkdir()
        (root / 'sitemap-custom.xml').write_text('manual')
        (root / 'sitemap-00001.xml').write_text('old')
        web._write_sitemaps(root, urls, 'https://test/', backend=mode, rust_command=worker)
        if mode == 'python': web._write_robots(root, 'https://test/')
        assert len(list(root.glob('sitemap-*.xml'))) == 6
        assert all(p.stat().st_size <= 500 for p in root.glob('sitemap-0*.xml'))
        web._write_sitemaps(root, urls[:1], 'https://test/', backend=mode, rust_command=worker)
        assert not list(root.glob('sitemap-0*.xml'))
        assert (root / 'sitemap-custom.xml').read_text() == 'manual'
        outputs.append(files(root))
    assert outputs[0] == outputs[1]


@pytest.mark.parametrize('backend', ['rust', 'compare'])
def test_full_seo_output_keeps_unicode_order_links_and_pages(backend, worker, tmp_path):
    values = []
    for mode in ['python', backend]:
        root = tmp_path / mode; root.mkdir()
        versions = web.copy_web_assets(web.default_web_dir(), root)
        (root / 'manifest.json').write_text(json.dumps({'rivers': [
            {'river_id':'R12','name':'Straße & <A>','length_km':12.345},
            {'wikidata_id':'Q3','name':'STRASSE','entity_kind':'waterbody'},
            {'river_id':'W4','name':'Ä🦖','length_km':None}]}))
        assert web.build_seo_files(root, versions, 'https://test/water/',
                                  sitemap_backend=mode, rust_command=worker) == 3
        values.append({str(p.relative_to(root)): p.read_bytes() for p in root.rglob('*') if p.is_file()})
    assert values[0] == values[1]


@pytest.mark.parametrize('failure', ['schema', 'boolean_schema', 'count', 'boolean_count', 'missing',
    'order', 'path', 'bytes', 'boolean_bytes', 'hash', 'content', 'extra', 'symlink', 'result_symlink', 'bound_url'])
def test_bad_ack_preserves_published_files(failure, worker, tmp_path, monkeypatch):
    (tmp_path / 'sitemap.xml').write_text('previous sitemap')
    (tmp_path / 'robots.txt').write_text('previous robots')
    (tmp_path / 'sitemap-0001.xml').write_text('previous part')
    before = files(tmp_path)
    run = native._run
    def corrupted(command, mode, request, timeout, *, decoder):
        def corrupt(value):
            result = Path(request['staging_root']) / 'result'
            if failure == 'schema': value['schema_version'] = 114
            elif failure == 'boolean_schema': value['schema_version'] = True
            elif failure == 'count': value['urls'] += 1
            elif failure == 'boolean_count': value['urls'] = True
            elif failure == 'missing': value['files'].pop()
            elif failure == 'order': value['files'].reverse()
            elif failure == 'path': value['files'][0]['path'] = '../sitemap.xml'
            elif failure == 'bytes': value['files'][0]['bytes'] += 1
            elif failure == 'boolean_bytes': value['files'][0]['bytes'] = True
            elif failure == 'hash': value['files'][0]['sha256'] = '0'*64
            elif failure == 'content': (result / 'sitemap.xml').write_bytes(b'x' * value['files'][0]['bytes'])
            elif failure == 'extra': (result / 'extra').write_text('extra')
            elif failure == 'symlink':
                (result / 'sitemap.xml').unlink(); (result / 'sitemap.xml').symlink_to(tmp_path / 'sitemap.xml')
            elif failure == 'result_symlink':
                result.rename(result.with_name('other')); result.symlink_to(result.with_name('other'), target_is_directory=True)
            elif failure == 'bound_url':
                p = result / 'sitemap.xml'; content = p.read_bytes().replace(b'/abc', b'/xyz'); p.write_bytes(content)
                value['files'][0].update(bytes=len(content),sha256=hashlib.sha256(content).hexdigest())
            return decoder(value)
        return run(command, mode, request, timeout, decoder=corrupt)
    monkeypatch.setattr(native, '_run', corrupted)
    with pytest.raises(ValueError):
        web._write_sitemaps(tmp_path, ['https://test/abc'], 'https://test/',backend='rust',rust_command=worker)
    assert files(tmp_path) == before
    assert not list(tmp_path.glob('.riverfahrplan-*'))


@pytest.mark.parametrize('case', ['long', 'bytes', 'parts', 'index', 'aggregate'])
def test_limits_preserve_old_generation(case, worker, tmp_path, monkeypatch):
    (tmp_path / 'sitemap.xml').write_text('previous')
    urls = ['https://test/' + str(i) for i in range(4)]
    if case == 'long': urls = ['🦖' * 2048]
    elif case == 'bytes': monkeypatch.setattr(web,'SITEMAP_MAX_BYTES',140)
    elif case == 'parts':
        monkeypatch.setattr(web,'SITEMAP_MAX_URLS',1); monkeypatch.setattr(web,'SITEMAP_INDEX_MAX_ENTRIES',2)
    elif case == 'index':
        monkeypatch.setattr(web,'SITEMAP_MAX_URLS',1); monkeypatch.setattr(web,'SITEMAP_MAX_BYTES',200)
    else: monkeypatch.setattr(native,'LIMIT',200)
    with pytest.raises(ValueError):
        web._write_sitemaps(tmp_path,urls,'https://test/',backend='rust',rust_command=worker)
    assert files(tmp_path) == {'sitemap.xml':b'previous'}
    assert not list(tmp_path.glob('.riverfahrplan-*'))


def test_native_path_does_not_invoke_reference_writer(worker,tmp_path,monkeypatch):
    def forbidden(*a,**kw): raise AssertionError('reference writer ran')
    monkeypatch.setattr(web,'_write_sitemaps_python',forbidden)
    monkeypatch.setattr(web,'_write_robots',forbidden)
    web._write_sitemaps(tmp_path,['https://test/'],'https://test/',backend='rust',rust_command=worker)
    assert set(files(tmp_path)) == {'sitemap.xml','robots.txt'}


@pytest.mark.parametrize('change', ['schema','relative_root','relative_stage','outside','nonempty','max_urls','max_bytes','max_parts','quota','long','unknown','entry_bytes','parts','index','root_stage'])
def test_native_request_rejection_cleans_stage(change,worker,tmp_path):
    stage=tmp_path/'private';stage.mkdir()
    r=dict(schema_version=115,root=str(tmp_path),staging_root=str(stage),urls=['https://test/'],
           part_url_prefix='https://test/sitemap-',sitemap_url='https://test/sitemap.xml',
           max_urls=50000,max_bytes=52428800,max_parts=50000,output_limit_bytes=native.LIMIT)
    if change == 'schema':r['schema_version']=114
    elif change == 'relative_root':r['root']='.'
    elif change == 'relative_stage':r['staging_root']='private'
    elif change == 'outside':r['root']=str(tmp_path/'other');Path(r['root']).mkdir()
    elif change == 'nonempty':(stage/'existing').write_text('keep')
    elif change in {'max_urls','max_bytes','max_parts'}:r[change]=0
    elif change == 'quota':r.update(output_limit_bytes=300,max_urls=1,urls=['https://test/1','https://test/2'])
    elif change == 'entry_bytes':r['max_bytes']=140
    elif change == 'parts':r.update(max_urls=1,max_parts=2,urls=['https://test/'+str(i) for i in range(4)])
    elif change == 'index':r.update(max_urls=1,max_bytes=200,urls=['https://test/'+str(i) for i in range(4)])
    elif change == 'root_stage':r['root']=str(stage)
    elif change == 'long':r['urls']=['🦖'*2048]
    else:r['extra']=True
    with pytest.raises(ValueError):native._run(worker,'--sitemap',r,10,decoder=lambda v:v)
    assert not (stage/'result').exists()
    assert {p.name for p in stage.iterdir()} == ({'existing'} if change=='nonempty' else set())


def test_compare_adopts_reference_files(worker, tmp_path, monkeypatch):
    original = native.os.replace
    adopted = []
    def replace(source, target):
        adopted.append(Path(source).parent.name)
        return original(source, target)
    monkeypatch.setattr(native.os, 'replace', replace)
    web._write_sitemaps(tmp_path, [], 'https://test/', backend='compare', rust_command=worker)
    assert adopted == ['reference', 'reference']


def test_python_default_requires_no_worker(tmp_path):
    web._write_sitemaps(tmp_path, [], 'https://test/')
    assert (tmp_path / 'sitemap.xml').read_bytes() == native.HEADER + native.FOOTER


@pytest.mark.parametrize('backend', ['unknown', 'RUST'])
def test_unknown_backend_fails_before_publication(backend, tmp_path):
    with pytest.raises(ValueError, match='Unknown sitemap backend'):
        web._write_sitemaps(tmp_path, [], 'https://test/', backend=backend)
    assert files(tmp_path) == {}
