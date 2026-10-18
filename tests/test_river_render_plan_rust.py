"""Native plan decisions and byte-identical compact/wide SVG publication."""
from copy import deepcopy
import json
import random
import sys

import pytest

from riverfahrplan import svg_renderer as svg
from riverfahrplan import river_render_plan_rust as native
from riverfahrplan.graph import build_graph
from riverfahrplan.hydrology import build_river_model
from riverfahrplan.model import RiverModel, RiverEvent, RiverBranch, RiverPassage, MouthReceiver, SourceBranch
from test_graph_rust import worker, reference


def options(**overrides):
    return dict(debug=False, embedded=False, legend=False,
                show_unnamed_tributaries=False, show_fish_passes=False,
                vertical_scale='uniform', **overrides)


def assert_plan(model, layout, worker, opts):
    expected = svg._build_render_plan_python(model, layout, **opts)
    actual = svg._build_render_plan(model, layout, backend='compare', rust_command=worker, **opts)
    native.equivalent(actual, expected, model)
    for km in [-.01, model.main_length_km / 3, model.main_length_km + .015]:
        assert actual.y(km) == expected.y(km)
    return actual


@pytest.mark.parametrize('name,filename,identity,old', reference.CASES)
@pytest.mark.parametrize('preset', ['compact', 'wide'])
@pytest.mark.parametrize('scale', ['uniform', 'proportional'])
@pytest.mark.parametrize('embedded', [True, False])
def test_real_models_plan_and_svg_bytes(name, filename, identity, old, preset, scale, embedded, worker, tmp_path):
    dataset = reference.load_case(filename, old)
    if name == 'equal_paths':
        del dataset.ways[13]
    model = build_river_model(dataset, build_graph(dataset, identity), identity)
    opts = options()
    opts.update(vertical_scale=scale, embedded=embedded, debug=True, legend=True,
                show_unnamed_tributaries=True, show_fish_passes=True)
    assert_plan(model, svg.SVG_LAYOUT_PRESETS[preset], worker, opts)
    paths = [tmp_path / 'python.svg', tmp_path / 'native.svg']
    for path, backend in zip(paths, ['python', 'compare']):
        svg.render_svg(model, path, layout_preset=preset, backend=backend,
                       rust_command=worker, waterway_link_mode='host', **opts)
    assert paths[0].read_bytes() == paths[1].read_bytes()


def crowded_model(seed):
    rng = random.Random(seed)
    model = RiverModel('QTEST', 'Modell', 1, 2, 4., [2, 1])
    for i in range(20):
        node = rng.randrange(1, 8)
        km = rng.choice([0., 1., 2., 4., rng.random() * 4])
        kind = rng.choice(['tributary', 'distributary', 'waterway_contact', 'side_stream', 'transfer'])
        b = RiverBranch(i + 10, kind, rng.choice(['Bach', '', None]), node, km,
                        side=rng.choice(['left', 'right', None]),
                        waterway_type=rng.choice(['stream', 'fish_pass']),
                        transfer_role=rng.choice(['source', 'destination', None]))
        if kind == 'side_stream':
            b.rejoin_km = rng.random() * 4
            b.connections = [{'km': rng.random() * 4, 'node_id': i + 100}]
            b.side_tributaries = [RiverBranch(i + 100, 'tributary', rng.choice(['Kind', None]), 100, rng.random() * 4)]
            b.side_events = [RiverEvent(i + 200, rng.random() * 4, rng.choice(['weir', 'ford', 'fish_pass']), rng.choice(['Objekt', '']))]
        model.branches.append(b)
        model.events.append(RiverEvent(node, km, rng.choice(['weir', 'source', 'mouth', 'fish_pass']), 'Name',
                                       object_type=rng.choice(['node', 'way']), osm_id=i + 300))
    for i in range(8):
        low = rng.choice([0., 1., 2.])
        high = rng.choice([2., 3., 4.])
        model.passages.append(RiverPassage('way', i + 400, 'lake', 'See', 1, 2, low, high))
    return model


@pytest.mark.parametrize('seed', range(15))
@pytest.mark.parametrize('scale', ['uniform', 'proportional'])
def test_crowded_ties_nested_passages_and_visibility(seed, scale, worker):
    opts = options()
    opts.update(vertical_scale=scale, debug=bool(seed % 2), legend=bool(seed % 3),
                embedded=bool(seed % 5), show_unnamed_tributaries=bool(seed % 7),
                show_fish_passes=bool(seed % 4))
    assert_plan(crowded_model(seed), svg.SVG_LAYOUT_PRESETS['compact'], worker, opts)


@pytest.mark.parametrize('length', [0., .0001, 4.])
@pytest.mark.parametrize('scale', ['uniform', 'proportional'])
def test_empty_zero_length_and_extrapolation(length, scale, worker):
    model = RiverModel('Q1', 'Leer', 1, 2, length, [])
    opts = options()
    opts['vertical_scale'] = scale
    assert_plan(model, svg.SVG_LAYOUT_PRESETS['wide'], worker, opts)


def test_native_planning_does_not_call_python_algorithms(worker, monkeypatch, tmp_path):
    model = crowded_model(3)
    expected = svg._build_render_plan_python(model, svg.SVG_LAYOUT_PRESETS['compact'], **options())
    def forbidden(*a, **kw):
        raise AssertionError('Python planner executed')
    for name in ['_build_render_plan_python', '_vertical_geometry', '_main_stem_anchor_kms',
                 '_spread_label_positions', '_choose_label_side', '_passage_placements',
                 '_passage_blocked_sides', '_shared_event_kilometres', '_branch_is_visible']:
        monkeypatch.setattr(svg, name, forbidden)
    actual = svg._build_render_plan(model, svg.SVG_LAYOUT_PRESETS['compact'],
                                   backend='rust', rust_command=worker, **options())
    native.equivalent(actual, expected, model)


@pytest.mark.parametrize('failure', ['schema', 'boolean', 'dimensions', 'indices', 'y', 'passage', 'side', 'compare'])
def test_invalid_plan_preserves_existing_svg(failure, worker, monkeypatch, tmp_path):
    model = crowded_model(5)
    path = tmp_path / 'river.svg'
    path.write_bytes(b'previous')
    original = native._run
    def corrupted(command, mode, request, timeout, *, decoder):
        def corrupt(envelope):
            value = deepcopy(envelope.get('plan', envelope))
            if failure == 'schema': value['extra'] = 1
            if failure == 'boolean': value['schema_version'] = True
            if failure == 'dimensions': value['width'] = -1
            if failure == 'indices': value['visible_events'] = [9999]
            if failure == 'y': value['y_values'][0][1] = float('nan')
            if failure == 'passage': value['passage_placements'][0]['passage_index'] = 9999
            if failure == 'side': value['event_label_sides'][0][1] = 0
            if failure == 'compare': value['label_positions'][0][1] += 1
            return decoder({**envelope, 'plan': value} if 'plan' in envelope else value)
        return original(command, mode, request, timeout, decoder=corrupt)
    monkeypatch.setattr(native, '_run', corrupted)
    from riverfahrplan import river_document_rust
    monkeypatch.setattr(river_document_rust, '_run', corrupted)
    with pytest.raises(ValueError):
        svg.render_svg(model, path, backend='compare' if failure == 'compare' else 'rust', rust_command=worker)
    assert path.read_bytes() == b'previous'


def test_saved_model_cli_accepts_native_planning(worker, monkeypatch, tmp_path):
    from riverfahrplan import cli
    model = crowded_model(2)
    source = tmp_path / 'river.json'
    source.write_text(json.dumps(model.as_dict()))
    path = tmp_path / 'river.svg'
    monkeypatch.setattr(sys, 'argv', ['riverfahrplan', '--river-json-input', str(source),
                        '--svg-output', str(path), '--model-backend', 'compare', '--rust-command', worker])
    cli.main()
    expected = tmp_path / 'reference.svg'
    svg.render_svg(model, expected)
    assert path.read_bytes() == expected.read_bytes()


def test_terminal_suppression_and_shared_km_owner(worker):
    model = crowded_model(8)
    model.mouth_receiver = MouthReceiver('way', 1000, 'Vorfluter', 'river')
    model.source_donor = MouthReceiver('way', 1001, 'Quelle', 'stream', connection_kind='continuation')
    model.branches += [RiverBranch(1000, 'transfer', 'Vorfluter', 1, 0., transfer_role='source', path_node_ids=[1, 3]),
                       RiverBranch(1002, 'transfer', 'Mit-Zufluss', 1, 0., transfer_role='destination', path_node_ids=[3, 1]),
                       RiverBranch(1001, 'tributary', 'Quelle', 2, 4.)]
    model.events += [RiverEvent(2, 4., 'source', ''), RiverEvent(1, 0., 'mouth', '')]
    plan = assert_plan(model, svg.SVG_LAYOUT_PRESETS['compact'], worker, options())
    assert all(b.way_id not in (1000, 1001, 1002) for b in plan.visible_branches)


@pytest.mark.parametrize('terminal', ['waterbody', 'donor', 'formation'])
@pytest.mark.parametrize('embedded', [True, False])
@pytest.mark.parametrize('preset', ['compact', 'wide'])
def test_source_terminal_space_and_legend(terminal, embedded, preset, worker):
    model = crowded_model(10)
    if terminal == 'waterbody':
        model.source_waterbody = MouthReceiver('way', 1000, 'Quellsee', 'lake')
    elif terminal == 'donor':
        model.source_donor = MouthReceiver('way', 1000, 'Quellfluss', 'stream')
    else:
        model.source_branches = [SourceBranch('Große Quelle', 1000), SourceBranch('Kleine Quelle', 1001)]
    opts = options()
    opts.update(embedded=embedded, legend=True)
    assert_plan(model, svg.SVG_LAYOUT_PRESETS[preset], worker, opts)


def test_large_ids_and_repeated_object_identity(worker):
    model = crowded_model(6)
    model.branches[0].way_id = 2 ** 90 + 1
    model.events[0].osm_id = 2 ** 90 + 5
    passage = RiverPassage('way', 2 ** 95, 'lake', 'Großer See', 1, 2, 1., 3.)
    model.passages.extend([passage, passage])
    model.events.extend([model.events[0], model.events[0]])
    assert_plan(model, svg.SVG_LAYOUT_PRESETS['compact'], worker, options())


@pytest.mark.parametrize('base', [0., .5, 1., 1.0000000005, 2.0000000005])
def test_shared_km_rounding_keeps_binary64_ties(base, worker):
    model = RiverModel('Q1', 'Rundung', 1, 2, 4., [])
    model.events = [RiverEvent(i + 1, base + i * 1e-10, 'weir', 'Objekt') for i in range(8)]
    assert_plan(model, svg.SVG_LAYOUT_PRESETS['compact'], worker, options())


def test_regional_primary_and_standalone_use_native_planning(worker, monkeypatch, tmp_path):
    from riverfahrplan.regional import build_regional_site
    from riverfahrplan.resources import default_web_dir
    dataset = reference.load_case('simple_river.json')
    expected = tmp_path / 'python'
    build_regional_site(dataset, expected, default_web_dir(), wikidata_ids=['QTEST'], standalone_svg=True)
    def forbidden(*a, **kw):
        raise AssertionError('regional SVG used Python planner')
    monkeypatch.setattr(svg, '_build_render_plan_python', forbidden)
    actual = tmp_path / 'rust'
    result = build_regional_site(dataset, actual, default_web_dir(), wikidata_ids=['QTEST'],
                                standalone_svg=True, model_backend='rust', rust_command=worker)
    assert result['summary']['failed_rivers'] == 0
    for name in ['QTEST.svg', 'QTEST-standalone.svg']:
        assert (actual / 'rivers/QTEST' / name).read_bytes() == (expected / 'rivers/QTEST' / name).read_bytes()
