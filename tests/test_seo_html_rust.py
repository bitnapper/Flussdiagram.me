"""Exact native SEO HTML, prepared Python semantics and publication isolation."""
import hashlib
import json
from pathlib import Path

import pytest

from riverfahrplan import web_assets as web, seo_html_rust as native
from riverfahrplan.worker_session import RustWorkerSession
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


@pytest.mark.parametrize('entries',CASES)
@pytest.mark.parametrize('backend',['rust','compare'])
@pytest.mark.parametrize('session',[False,True])
def test_exact_html_sitemap_and_robots(entries,backend,session,worker,tmp_path):
    command=RustWorkerSession(worker) if session else worker
    try:
        results=[]
        for choice in ['python',backend]:
            root=tmp_path/choice;setup(root,entries)
            assert web.build_seo_files(root,VERSIONS,'https://example.test/ä/water/',html_backend=choice,rust_command=command)==len(entries)
            results.append(published(root))
            assert not (root/'rivers/Q999.html').exists()
            assert (root/'rivers/Q777.html').is_dir()
            assert not list(root.rglob('.riverfahrplan-*'))
        assert results[0]==results[1]
    finally:
        if session:command.close()


@pytest.mark.parametrize('site',['HTTP://EXAMPLE.test/base//','https://test/;params/','https://test/'])
def test_site_urls_and_local_asset_versions(site,worker,tmp_path):
    entries=[{'wikidata_id':'Q123','name':'Name'}];results=[]
    for mode in ['python','rust']:
        root=tmp_path/mode;setup(root,entries)
        versions=web.copy_web_assets(web.default_web_dir(),root)
        web.build_seo_files(root,versions,site,html_backend=mode,rust_command=worker)
        results.append(published(root))
    assert results[0]==results[1]


def test_one_native_job_does_not_render_reference_html(worker,tmp_path,monkeypatch):
    entries=[{'river_id':'R1','name':'River','length_km':12.345}];setup(tmp_path,entries)
    calls=[];run=native._run
    def measured(command,mode,request,timeout,*,decoder):
        assert len(request['records'])==1 and len(request['templates'])==3
        assert all(set(t)=={'name','path','bytes','mtime_ns','sha256'} for t in request['templates'])
        calls.append(mode);return run(command,mode,request,timeout,decoder=decoder)
    def forbidden(*a,**kw):raise AssertionError('Python reference HTML executed')
    monkeypatch.setattr(native,'_run',measured)
    for name in ['_river_page','_description','_json_ld','_write_seo_html_python']:monkeypatch.setattr(web,name,forbidden)
    with RustWorkerSession(worker) as command:
        web.build_seo_files(tmp_path,VERSIONS,html_backend='rust',rust_command=command)
    assert calls==['--seo-html']
    assert '12.35 km' in (tmp_path/'rivers/R1.html').read_text()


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
    assert not list(tmp_path.rglob('.riverfahrplan-*'))


def test_compare_detects_rehashed_semantic_difference(worker,tmp_path,monkeypatch):
    entries=[{'river_id':'R1','name':'River'}];setup(tmp_path,entries);before=published(tmp_path);run=native._run
    def corrupting(command,mode,request,timeout,*,decoder):
        def corrupt(value):
            p=Path(request['staging_root'])/'result/rivers/R1.html';data=p.read_bytes().replace(b'River',b'Other');p.write_bytes(data)
            row=next(r for r in value['files'] if r['path']=='rivers/R1.html');row.update(bytes=len(data),sha256=hashlib.sha256(data).hexdigest())
            return decoder(value)
        return run(command,mode,request,timeout,decoder=corrupt)
    monkeypatch.setattr(native,'_run',corrupting)
    with pytest.raises(ValueError,match='byte mismatch'):web.build_seo_files(tmp_path,VERSIONS,html_backend='compare',rust_command=worker)
    assert published(tmp_path)==before


def test_compare_adopts_reference_files(worker,tmp_path,monkeypatch):
    entries=[{'river_id':'R1','name':'River'}];setup(tmp_path,entries);replace=native.os.replace;paths=[]
    def adopting(source,target):paths.append(Path(source));return replace(source,target)
    monkeypatch.setattr(native.os,'replace',adopting)
    web.build_seo_files(tmp_path,VERSIONS,html_backend='compare',rust_command=worker)
    assert len(paths)==5 and all('reference' in p.parts for p in paths)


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
    assert not list(tmp_path.rglob('.riverfahrplan-*'))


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
