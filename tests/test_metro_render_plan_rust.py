"""Native metro rotated geometry, collisions and byte parity."""
from copy import deepcopy

import pytest

from riverfahrplan import metro_layout as metro
from riverfahrplan import river_render_plan_rust as native
from riverfahrplan import svg_renderer as svg
from riverfahrplan.model import RiverBranch, RiverEvent, MouthReceiver, SourceBranch
from test_graph_rust import worker, reference
from test_river_render_plan_rust import assert_plan, options, crowded_model
from test_label_footprint_regression import make_model
from test_metro_regressions_259 import simple_model
from test_metro_regressions_261 import model_with_side_features


def fixture_model(case):
    from riverfahrplan.graph import build_graph
    from riverfahrplan.hydrology import build_river_model
    name, filename, identity, old = case
    data = reference.load_case(filename, old)
    if name == 'equal_paths':
        del data.ways[13]
    return build_river_model(data, build_graph(data, identity), identity)


@pytest.mark.parametrize('case', reference.CASES)
@pytest.mark.parametrize('scale', ['uniform', 'proportional'])
@pytest.mark.parametrize('embedded', [True, False])
def test_real_metro_plan_and_complete_svg_bytes(case, scale, embedded, worker, tmp_path):
    model = fixture_model(case)
    opts = options()
    opts.update(debug=True, legend=True, show_unnamed_tributaries=True,
                show_fish_passes=True, vertical_scale=scale, embedded=embedded)
    assert_plan(model, svg.SVG_LAYOUT_PRESETS['metro'], worker, opts)
    a, b = tmp_path / 'python.svg', tmp_path / 'rust.svg'
    svg.render_svg(model, a, layout_preset='metro', waterway_link_mode='host', **opts)
    svg.render_svg(model, b, layout_preset='metro', waterway_link_mode='host',
                   backend='compare', rust_command=worker, **opts)
    assert a.read_bytes() == b.read_bytes()


@pytest.mark.parametrize('constructor', [make_model, simple_model, model_with_side_features])
@pytest.mark.parametrize('scale', ['uniform', 'proportional'])
@pytest.mark.parametrize('side', ['left', 'right'])
def test_bridge_side_network_and_overlap_regressions(constructor, scale, side, worker, tmp_path):
    model = constructor()
    for branch in model.branches:
        branch.side = side
    opts = options()
    opts.update(vertical_scale=scale, show_unnamed_tributaries=True)
    assert_plan(model, svg.SVG_LAYOUT_PRESETS['metro'], worker, opts)
    for backend in ('python', 'compare'):
        svg.render_svg(model, tmp_path / f'{backend}.svg', layout_preset='metro',
                       backend=backend, rust_command=worker, **opts)
    assert (tmp_path / 'python.svg').read_bytes() == (tmp_path / 'compare.svg').read_bytes()


@pytest.mark.parametrize('seed', range(6))
@pytest.mark.parametrize('scale', ['uniform', 'proportional'])
def test_crowded_nodes_rotated_labels_and_final_rows(seed, scale, worker):
    model = crowded_model(seed)
    opts = options()
    opts.update(vertical_scale=scale, debug=bool(seed % 2), legend=bool(seed % 3),
                show_unnamed_tributaries=True, show_fish_passes=bool(seed % 2))
    assert_plan(model, svg.SVG_LAYOUT_PRESETS['metro'], worker, opts)


@pytest.mark.parametrize('terminal', ['waterbody', 'continuation', 'donor', 'formation'])
@pytest.mark.parametrize('embedded', [True, False])
def test_terminal_footprints_and_source_shift(terminal, embedded, worker):
    model = make_model()
    model.mouth_receiver = MouthReceiver('way', 900, 'Sehr langer Vorfluter MW 😀', 'river', bank='right', connection_kind='continuation')
    if terminal == 'waterbody':
        model.source_waterbody = MouthReceiver('way', 901, 'Quellsee mit langem Namen', 'lake')
    elif terminal in ('continuation', 'donor'):
        model.source_donor = MouthReceiver('way', 902, 'Quellfluss mit langem Namen', 'stream',
            connection_kind='continuation' if terminal == 'continuation' else 'tributary')
    else:
        model.source_branches = [SourceBranch('Sehr lange große Quelle MW 🦕', 903), SourceBranch('Sehr lange kleine Quelle MW 🐈', 904), SourceBranch('Dritte Quelle', 905)]
    opts = options()
    opts.update(embedded=embedded, legend=True)
    assert_plan(model, svg.SVG_LAYOUT_PRESETS['metro'], worker, opts)


@pytest.mark.parametrize('name', ['', 'x' * 90, '漢字日本語水源' * 10, 'MW@% 🦕 🐈 ' * 8, 'A & B -- lange-Namen\tmit\nZeilen'])
def test_fanout_wrapping_horizontal_sources_and_large_ids(name, worker):
    model = make_model()
    model.branches = [RiverBranch(2 ** 90 + i, 'tributary', name, 2, 32., side='left') for i in range(4)]
    model.branches[1].side_distance_km = 0.
    model.branches[2].side_tributaries = [RiverBranch(2 ** 92, 'tributary', name, 5, 31.9, side_route_index=2)]
    assert_plan(model, svg.SVG_LAYOUT_PRESETS['metro'], worker, options())


def test_native_metro_never_calls_python_planning(worker, monkeypatch):
    model = make_model()
    expected = svg._build_render_plan_python(model, svg.SVG_LAYOUT_PRESETS['metro'], **options())
    def forbidden(*a, **kw):
        raise AssertionError('Python metro planner executed')
    for name in ('_build_render_plan_python', '_vertical_geometry', '_main_stem_anchor_kms',
                 '_spread_label_positions', '_choose_label_side', '_passage_placements'):
        monkeypatch.setattr(svg, name, forbidden)
    for name in ('prepare', 'finalize', 'text_width', 'text_box', 'overlaps', 'label_lines'):
        monkeypatch.setattr(metro, name, forbidden)
    monkeypatch.setattr(metro.MetroLabel, 'position', forbidden)
    actual = svg._build_render_plan(model, svg.SVG_LAYOUT_PRESETS['metro'],
                                   backend='rust', rust_command=worker, **options())
    native.equivalent(actual, expected, model)


@pytest.mark.parametrize('failure', ['box', 'identity', 'angle', 'direction', 'lines', 'offset', 'compare'])
def test_invalid_metro_plan_preserves_svg(failure, worker, monkeypatch, tmp_path):
    model = make_model()
    path = tmp_path / 'river.svg'
    path.write_bytes(b'previous')
    original = native._run
    def corrupted(command, mode, request, timeout, *, decoder):
        def corrupt(envelope):
            value = deepcopy(envelope.get('plan', envelope))
            if failure == 'box': value['metro_labels'][0]['box'] = [0, 0, -1, -1]
            if failure == 'identity': value['metro_labels'][0]['key'] = ['branch', '99999']
            if failure == 'angle': value['metro_labels'][0]['angle'] = float('nan')
            if failure == 'direction': value['metro_labels'][0]['outgoing'] = 1
            if failure == 'lines': value['event_label_lines'][0][1] = [True]
            if failure == 'offset': value['event_label_offsets'][0][1] = -1
            if failure == 'compare': value['metro_labels'][0]['angle'] += 1
            return decoder({**envelope, 'plan': value} if 'plan' in envelope else value)
        return original(command, mode, request, timeout, decoder=corrupt)
    monkeypatch.setattr(native, '_run', corrupted)
    from riverfahrplan import river_document_rust
    monkeypatch.setattr(river_document_rust, '_run', corrupted)
    with pytest.raises(ValueError):
        svg.render_svg(model, path, layout_preset='metro',
                       backend='compare' if failure == 'compare' else 'rust', rust_command=worker)
    assert path.read_bytes() == b'previous'


@pytest.mark.parametrize('length', [0., .0001, 4.])
@pytest.mark.parametrize('scale', ['uniform', 'proportional'])
def test_empty_metro_and_zero_length(length, scale, worker):
    from riverfahrplan.model import RiverModel
    model = RiverModel('Q1', 'Leer', 1, 2, length, [])
    opts = options()
    opts['vertical_scale'] = scale
    assert_plan(model, svg.SVG_LAYOUT_PRESETS['metro'], worker, opts)


@pytest.mark.parametrize('kind', ['river', 'lake', 'canal', 'rapids', 'weir', 'unknown'])
def test_side_event_titles_match_event_table(kind, worker):
    model = make_model()
    model.branches[0].side_events = [RiverEvent(100, 12., kind, '')]
    assert_plan(model, svg.SVG_LAYOUT_PRESETS['metro'], worker, options())


def test_regional_metro_both_svg_modes_use_native_plan(worker, monkeypatch, tmp_path):
    from riverfahrplan.regional import build_regional_site
    from riverfahrplan.resources import default_web_dir
    data = reference.load_case('simple_river.json')
    expected = tmp_path / 'python'
    build_regional_site(data, expected, default_web_dir(), wikidata_ids=['QTEST'],
                        layout_preset='metro', standalone_svg=True)
    def forbidden(*a, **kw):
        raise AssertionError('regional metro used Python planning')
    monkeypatch.setattr(svg, '_build_render_plan_python', forbidden)
    actual = tmp_path / 'rust'
    result = build_regional_site(data, actual, default_web_dir(), wikidata_ids=['QTEST'],
                                layout_preset='metro', standalone_svg=True,
                                model_backend='rust', rust_command=worker)
    assert result['summary']['failed_rivers'] == 0
    for name in ['QTEST.svg', 'QTEST-standalone.svg']:
        assert (expected / 'rivers/QTEST' / name).read_bytes() == (actual / 'rivers/QTEST' / name).read_bytes()
