"""Native passage leaders/hitboxes follow final label coordinates and preserve SVGs."""
from copy import deepcopy
import pytest
from riverfahrplan import svg_renderer as svg, river_render_plan_rust as native
from riverfahrplan.model import RiverEvent, RiverBranch
from test_graph_rust import worker
from test_passage_shape_svg_rust import passage_model
from test_river_render_plan_rust import options

VARIANTS = ['plain', 'nested', 'tiny', 'equal_span', 'same_id', 'crowded', 'branch_left', 'branch_right', 'shared']


def interaction_model(variant):
    model = passage_model('nested' if variant == 'crowded' else 'plain' if variant.startswith('branch_') or variant=='shared' else variant)
    if variant == 'crowded':
        model.events = [RiverEvent(800+i, 3.+i*.25, 'weir', 'Sehr langer Ereignisname MW 🦕 & Name '*3) for i in range(12)]
    if variant.startswith('branch_'):
        model.branches = [RiverBranch(700, 'tributary', 'Zufluss', 701, 4., side=variant.removeprefix('branch_'))]
    if variant == 'shared':
        model.passages.extend([model.passages[0], deepcopy(model.passages[0])])
    return model


@pytest.mark.parametrize('variant', VARIANTS)
@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('scale', ['uniform', 'proportional'])
@pytest.mark.parametrize('embedded', [False, True])
def test_complete_interaction_svg(variant, preset, scale, embedded, worker, tmp_path):
    model = interaction_model(variant); a, b = tmp_path/'python.svg', tmp_path/'rust.svg'
    opts = dict(layout_preset=preset, vertical_scale=scale, embedded=embedded, debug=True, legend=True)
    svg.render_svg(model, a, **opts)
    svg.render_svg(model, b, backend='compare', rust_command=worker, **opts)
    assert a.read_bytes() == b.read_bytes()


@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
def test_native_complete_passage_blocks_geometry_helpers(preset, worker, monkeypatch, tmp_path):
    model = passage_model('nested'); a, b = tmp_path/'python.svg', tmp_path/'rust.svg'
    opts = dict(layout_preset=preset, legend=True)
    svg.render_svg(model, a, **opts)
    def forbidden(*a, **kw): raise AssertionError('Python passage interaction helper executed')
    for name in ['_passage_interaction_python', '_passage_interactions_python', '_passage_shape_python',
                 '_label_leader', '_interaction_hitbox']:
        monkeypatch.setattr(svg, name, forbidden)
    svg.render_svg(model, b, backend='rust', rust_command=worker, **opts)
    assert a.read_bytes() == b.read_bytes()


@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
def test_absent_and_present_leaders_keep_pointer_targets(preset, worker):
    opts = options()
    plain = svg._build_render_plan(passage_model(), svg.SVG_LAYOUT_PRESETS[preset], backend='compare', rust_command=worker, **opts)
    assert plain.passage_interactions[0][0] == ''
    assert 'aria-hidden="true"' in plain.passage_interactions[0][1]
    nested = svg._build_render_plan(passage_model('nested'), svg.SVG_LAYOUT_PRESETS[preset], backend='compare', rust_command=worker, **opts)
    assert any(leader for leader, _ in nested.passage_interactions)
    assert all(hitbox for _, hitbox in nested.passage_interactions)


@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('side', ['left', 'right'])
def test_blocked_side_controls_native_pointer_attachment(preset, side, worker):
    model = interaction_model('branch_'+side); opts = options()
    plan = svg._build_render_plan(model, svg.SVG_LAYOUT_PRESETS[preset], backend='compare', rust_command=worker, **opts)
    assert plan.flexible_label_sides[('passage', ('way', 123))] == (1 if side=='left' else -1)


@pytest.mark.parametrize('failure', ['list', 'index', 'boolean', 'missing', 'duplicate', 'pair', 'empty_hitbox',
                                    'xml', 'element', 'identity', 'class', 'attribute', 'aria', 'nan', 'grammar', 'compare'])
@pytest.mark.parametrize('preset', ['compact', 'metro'])
def test_invalid_interaction_preserves_file(failure, preset, worker, monkeypatch, tmp_path):
    model = passage_model(); path = tmp_path/'river.svg'; path.write_bytes(b'previous')
    original = native._run
    def corrupted(command, mode, request, timeout, *, decoder):
        def corrupt(envelope):
            value = deepcopy(envelope.get('plan', envelope)); entries = value['passage_interactions']; lines = entries[0][1]
            if failure == 'list': value['passage_interactions'] = None
            if failure == 'index': entries[0][0] = 999
            if failure == 'boolean': entries[0][0] = False
            if failure == 'missing': entries.clear()
            if failure == 'duplicate': entries.append(entries[0])
            if failure == 'pair': lines.pop()
            if failure == 'empty_hitbox': lines[1] = ''
            if failure == 'xml': lines[1] = '<path '
            if failure == 'element': lines[1] = lines[1].replace('path ', 'script ', 1)
            if failure == 'identity': lines[1] = lines[1].replace('passage-hitbox-way-123', 'wrong')
            if failure == 'class': lines[1] = lines[1].replace('interaction-hitbox passage-hitbox', 'wrong')
            if failure == 'attribute': lines[1] = lines[1].replace('/>', ' onclick="bad"/>')
            if failure == 'aria': lines[1] = lines[1].replace('aria-hidden="true"', 'aria-hidden="false"')
            if failure == 'nan': lines[1] = lines[1].replace('M ', 'M nan ')
            if failure == 'grammar': lines[1] = lines[1].replace(' L ', ' Q ')
            if failure == 'compare': lines[1] = lines[1].replace('d="M ', 'd="M -', 1)
            return decoder({**envelope, 'plan': value} if 'plan' in envelope else value)
        return original(command, mode, request, timeout, decoder=corrupt)
    monkeypatch.setattr(native, '_run', corrupted)
    from riverfahrplan import river_document_rust
    monkeypatch.setattr(river_document_rust, '_run', corrupted)
    with pytest.raises(ValueError):
        svg.render_svg(model, path, layout_preset=preset, backend='compare' if failure=='compare' else 'rust', rust_command=worker)
    assert path.read_bytes() == b'previous'


@pytest.mark.parametrize('failure', ['xml', 'identity', 'grammar', 'compare'])
@pytest.mark.parametrize('preset', ['compact', 'metro'])
def test_invalid_visible_leader_preserves_file(failure, preset, worker, monkeypatch, tmp_path):
    model = passage_model('nested'); path = tmp_path/'river.svg'; path.write_bytes(b'previous')
    original = native._run
    def corrupted(command, mode, request, timeout, *, decoder):
        def corrupt(envelope):
            value = deepcopy(envelope.get('plan', envelope))
            lines = next(entry[1] for entry in value['passage_interactions'] if entry[1][0])
            if failure == 'xml': lines[0] = '<path '
            if failure == 'identity': lines[0] = lines[0].replace('passage-label-leader-', 'wrong-')
            if failure == 'grammar': lines[0] = lines[0].replace(' L ', ' Q ')
            if failure == 'compare': lines[0] = lines[0].replace('d="M ', 'd="M -', 1)
            return decoder({**envelope, 'plan': value} if 'plan' in envelope else value)
        return original(command, mode, request, timeout, decoder=corrupt)
    monkeypatch.setattr(native, '_run', corrupted)
    from riverfahrplan import river_document_rust
    monkeypatch.setattr(river_document_rust, '_run', corrupted)
    with pytest.raises(ValueError):
        svg.render_svg(model, path, layout_preset=preset, backend='compare' if failure=='compare' else 'rust', rust_command=worker)
    assert path.read_bytes() == b'previous'
