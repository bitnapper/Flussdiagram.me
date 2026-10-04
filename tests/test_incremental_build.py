import json
from pathlib import Path

import pytest

from riverfahrplan import regional
from riverfahrplan.build_cache import STATE_FILE
from riverfahrplan.osm import OsmNode, OsmWay
from riverfahrplan.pipeline import load_dataset_file
from riverfahrplan.resources import default_web_dir

FIXTURE = Path(__file__).parent / 'fixtures/simple_river.json'


def build(dataset, output, **options):
    return regional.build_regional_site(dataset, output, default_web_dir(),
                                       wikidata_ids=['QTEST'], incremental=True, **options)


def test_unchanged_data_reuses_render_without_calling_pipeline(tmp_path, monkeypatch):
    dataset = load_dataset_file(FIXTURE)
    build(dataset, tmp_path)
    def unexpected(*args, **kwargs):
        pytest.fail('unchanged diagram was rendered again')
    monkeypatch.setattr(regional, '_render_river_case', unexpected)
    result = build(load_dataset_file(FIXTURE), tmp_path)
    assert result['summary']['reused_rivers'] == 1


@pytest.mark.parametrize('change', ['tag', 'coordinate', 'direction', 'member', 'new_neighbor', 'removed_neighbor', 'deleted_node'])
def test_changed_dependencies_force_rebuild(tmp_path, change):
    dataset = load_dataset_file(FIXTURE)
    build(dataset, tmp_path)
    main_id = 100
    main = dataset.ways[main_id]
    if change == 'tag':
        main.tags['tunnel'] = 'yes'
    elif change == 'coordinate':
        dataset.nodes[main.node_ids[0]].lon += .0001
    elif change == 'direction':
        main.node_ids.reverse()
    elif change == 'member':
        next(iter(dataset.relations.values())).members.append({'type':'node','ref':main.node_ids[0],'role':'spring'})
    elif change == 'new_neighbor':
        dataset.nodes[99999] = OsmNode(99999, dataset.nodes[main.node_ids[0]].lon + .001, dataset.nodes[main.node_ids[0]].lat)
        dataset.ways[99999] = OsmWay(99999,[99999,main.node_ids[0]],{'waterway':'stream','name':'New tributary'})
    elif change == 'removed_neighbor':
        neighbor = next(wid for wid,w in dataset.ways.items() if wid != main_id and w.tags.get('waterway') in {'river','stream'})
        del dataset.ways[neighbor]
    else:
        del dataset.nodes[main.node_ids[0]]
    result = build(dataset, tmp_path)
    assert result['summary']['reused_rivers'] == 0


@pytest.mark.parametrize('change', ['svg', 'missing', 'state', 'layout', 'stylesheet', 'generator'])
def test_outputs_and_render_configuration_are_checked(tmp_path, monkeypatch, change):
    dataset = load_dataset_file(FIXTURE)
    css = tmp_path / 'custom.css'
    css.write_text('.main {stroke: blue}')
    options = {'stylesheet_path':css} if change == 'stylesheet' else {}
    build(dataset, tmp_path / 'dist', **options)
    case = tmp_path / 'dist/rivers/QTEST'
    if change == 'svg':
        (case / 'QTEST.svg').write_text('damaged')
    elif change == 'missing':
        (case / 'QTEST.geojson').unlink()
    elif change == 'state':
        (case / STATE_FILE).write_text('{broken')
    elif change == 'layout':
        options['layout_preset'] = 'wide'
    elif change == 'stylesheet':
        css.write_text('.main {stroke: red}')
    else:
        monkeypatch.setattr(regional, 'generator_digest', lambda *a:'new-generator')
    result = build(dataset, tmp_path / 'dist', **options)
    assert result['summary']['reused_rivers'] == 0


def test_failed_rebuild_removes_success_stamp_and_can_retry(tmp_path, monkeypatch):
    dataset = load_dataset_file(FIXTURE)
    build(dataset, tmp_path)
    main = dataset.ways[100]
    main.tags['tunnel'] = 'yes'
    original = regional._render_river_case
    def failure(*args, **kwargs):
        raise RuntimeError('worker failed')
    monkeypatch.setattr(regional, '_render_river_case', failure)
    result = build(dataset, tmp_path)
    assert result['summary']['failed_rivers'] == 1
    assert not (tmp_path / 'rivers/QTEST' / STATE_FILE).exists()
    monkeypatch.setattr(regional, '_render_river_case', original)
    assert build(dataset, tmp_path)['summary']['reused_rivers'] == 0
    assert build(dataset, tmp_path)['summary']['reused_rivers'] == 1


def test_parallel_reuses_unchanged_and_rebuilds_changed_river(tmp_path):
    dataset = load_dataset_file(FIXTURE)
    second = json.loads(FIXTURE.read_text())
    for element in second['elements']:
        element['id'] += 10000
        if element['type'] == 'node':
            element['lon'] += 2
        elif element['type'] == 'way':
            element['nodes'] = [n + 10000 for n in element['nodes']]
        else:
            for member in element['members']:
                member['ref'] += 10000
        if element.get('tags',{}).get('wikidata') == 'QTEST':
            element['tags']['wikidata'] = 'QSECOND'
    dataset.merge_json(second)
    options = dict(wikidata_ids=['QTEST','QSECOND'], incremental=True, jobs=2)
    regional.build_regional_site(dataset,tmp_path,default_web_dir(),**options)
    changed = dataset.ways[100]
    changed.tags['tunnel'] = 'yes'
    report = regional.build_regional_site(dataset,tmp_path,default_web_dir(),**options)
    assert report['summary']['reused_rivers'] == 1
    reused = [r['wikidata_id'] for r in report['rivers'] if r.get('reused')]
    assert reused == ['QSECOND']


def test_resume_and_incremental_are_mutually_exclusive(tmp_path):
    with pytest.raises(ValueError, match='schließen'):
        build(load_dataset_file(FIXTURE), tmp_path, resume=True)


def test_connected_waterway_change_invalidates_both_diagrams(tmp_path):
    from riverfahrplan.osm import OsmRelation
    dataset = load_dataset_file(FIXTURE)
    dataset.relations[901] = OsmRelation(901, {'type':'waterway','waterway':'stream','wikidata':'QSECOND','name':'Testbach'},
                                        [{'type':'way','ref':200,'role':'main_stream'}])
    options = dict(wikidata_ids=['QTEST','QSECOND'],incremental=True)
    first = regional.build_regional_site(dataset,tmp_path,default_web_dir(),**options)
    assert first['summary']['rendered_rivers'] == 2
    assert regional.build_regional_site(dataset,tmp_path,default_web_dir(),**options)['summary']['reused_rivers'] == 2
    dataset.ways[200].tags['name'] = 'Changed tributary'
    report = regional.build_regional_site(dataset,tmp_path,default_web_dir(),**options)
    assert report['summary']['reused_rivers'] == 0


def test_missing_stamp_and_removed_boundary_mode_rebuild(tmp_path):
    from riverfahrplan.osm import OsmDataset
    dataset = load_dataset_file(FIXTURE)
    build(dataset,tmp_path,boundary_dataset=OsmDataset())
    assert build(dataset,tmp_path)['summary']['reused_rivers'] == 0
    assert build(dataset,tmp_path)['summary']['reused_rivers'] == 1
    (tmp_path / 'rivers/QTEST' / STATE_FILE).unlink()
    assert build(dataset,tmp_path)['summary']['reused_rivers'] == 0


def test_unrelated_osm_change_and_source_rename_do_not_invalidate(tmp_path):
    dataset = load_dataset_file(FIXTURE)
    build(dataset,tmp_path,source_names=['old.pbf'])
    dataset.nodes[99999] = OsmNode(99999, 30, 60, {'name':'unrelated'})
    result = build(dataset,tmp_path,source_names=['new.pbf'])
    assert result['summary']['reused_rivers'] == 1


def test_changed_standalone_mode_rebuilds_then_reuses(tmp_path):
    dataset = load_dataset_file(FIXTURE)
    build(dataset,tmp_path)
    assert build(dataset,tmp_path,standalone_svg=True)['summary']['reused_rivers'] == 0
    assert (tmp_path / 'rivers/QTEST/QTEST-standalone.svg').is_file()
    assert build(dataset,tmp_path,standalone_svg=True)['summary']['reused_rivers'] == 1


def test_summary_counts_and_phase_match_report_and_metrics(tmp_path):
    dataset=load_dataset_file(FIXTURE)
    first=build(dataset,tmp_path,pbf_load_seconds=1000)
    second=build(dataset,tmp_path,pbf_load_seconds=1000)
    assert first['summary']['newly_rendered_rivers']==1
    assert first['summary']['reused_rivers']==0
    assert second['summary']['newly_rendered_rivers']==0
    assert second['summary']['reused_rivers']==1
    assert second['summary']['rendered_rivers']==1
    metrics=json.loads((tmp_path/'build-metrics.json').read_text())
    assert metrics['newly_rendered_rivers']==0 and metrics['reused_rivers']==1
    assert second['slowest_phase']==metrics['slowest_phase']=={'key':'pbf_load_seconds','name':'PBF laden','seconds':1000}


def test_slowest_phase_excludes_totals_and_unknown_measurements():
    assert regional._slowest_phase({'total_run_seconds':900,'rivers_seconds':5,'catchments_seconds':7},None)['key']=='catchments_seconds'
    assert regional._slowest_phase({},None) is None
