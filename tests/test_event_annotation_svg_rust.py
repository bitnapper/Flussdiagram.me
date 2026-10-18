"""Final main-course event text, wrapping, shared kilometres and pointers."""
from copy import deepcopy
import pytest
from riverfahrplan import svg_renderer as svg, river_render_plan_rust as native
from riverfahrplan.model import RiverEvent, RiverModel, MouthReceiver
from test_graph_rust import worker
from test_event_symbol_svg_rust import event_model, KINDS
from test_passage_label_svg_rust import LABELS


def assert_svg(model, preset, scale, debug, worker, tmp_path):
    a, b = tmp_path/'python.svg', tmp_path/'rust.svg'
    opts = dict(layout_preset=preset, vertical_scale=scale, debug=debug, legend=True, show_fish_passes=True)
    svg.render_svg(model, a, **opts)
    svg.render_svg(model, b, backend='compare', rust_command=worker, **opts)
    assert a.read_bytes() == b.read_bytes()


@pytest.mark.parametrize('kind', KINDS)
@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('debug', [False, True])
def test_event_annotations_all_kinds(kind, preset, debug, worker, tmp_path):
    assert_svg(event_model(kind), preset, 'uniform', debug, worker, tmp_path)


@pytest.mark.parametrize('label', LABELS)
@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('debug', [False, True])
def test_event_text_escaping_and_wrapping(label, preset, debug, worker, tmp_path):
    model = event_model('bridge'); model.events[0].label = LABELS[label]
    assert_svg(model, preset, 'proportional', debug, worker, tmp_path)


def variant_model(variant):
    model = event_model('weir'); event = model.events[0]
    if variant == 'shared':
        model.events.append(RiverEvent(456, event.km, 'bridge', None))
    if variant == 'same_id':
        other = deepcopy(event); other.km = 6.; model.events.append(other)
    if variant == 'same_object': model.events.append(event)
    if variant == 'crowded':
        model.events = [RiverEvent(i+100, 4.+i*.000001, 'bridge', 'Very long 名字 & Wasser ' * 12) for i in range(10)]
    if variant == 'empty': model.events.clear()
    if variant == 'source':
        event.kind = 'source'; event.node_id = model.source_node_id
        model.source_donor = MouthReceiver('way', 789, 'Quellfluss', 'stream', None, 'Q789', 'right', connection_kind='continuation')
    if variant == 'mouth': event.kind = 'mouth'; event.node_id = model.mouth_node_id
    return model


@pytest.mark.parametrize('variant', ['shared', 'same_id', 'same_object', 'crowded', 'empty', 'source', 'mouth'])
@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('debug', [False, True])
def test_final_label_planning_and_identity(variant, preset, debug, worker, tmp_path):
    assert_svg(variant_model(variant), preset, 'uniform', debug, worker, tmp_path)


@pytest.mark.parametrize('km', [-0., .05, .15, 2.45, 2.55, 4.25, 4.35, -1.25])
@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
def test_kilometre_rounding(km, preset, worker, tmp_path):
    model = event_model('weir'); model.events[0].km = km
    assert_svg(model, preset, 'proportional', True, worker, tmp_path)


@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('debug', [False, True])
def test_native_event_annotations_block_python_helpers(preset, debug, worker, monkeypatch, tmp_path):
    model = variant_model('crowded'); a,b = tmp_path/'python.svg',tmp_path/'rust.svg'
    opts = dict(layout_preset=preset,debug=debug)
    svg.render_svg(model,a,**opts)
    def forbidden(*a,**kw): raise AssertionError('Python event annotation serializer executed')
    for name in ['_event_annotation_python', '_label_leader', '_interaction_hitbox', '_inside_label_parts', '_joined_label_markup', '_debug_trigger']:
        monkeypatch.setattr(svg,name,forbidden)
    svg.render_svg(model,b,backend='rust',rust_command=worker,**opts)
    assert a.read_bytes()==b.read_bytes()


@pytest.mark.parametrize('failure', ['list','index','boolean','missing','duplicate','parts','type','xml','declaration',
                                    'element','path_id','path_class','path_aria','path_geometry','path_nan','text_id',
                                    'text_class','text_anchor','text_nan','text','link','glyph','attribute','order','compare'])
@pytest.mark.parametrize('preset', ['compact','metro'])
def test_invalid_annotations_preserve_file(failure,preset,worker,monkeypatch,tmp_path):
    model=event_model('weir'); path=tmp_path/'river.svg'; path.write_bytes(b'previous')
    original=native._run
    def corrupted(command,mode,request,timeout,*,decoder):
        def corrupt(envelope):
            value = deepcopy(envelope.get('plan', envelope)); entries=value['event_annotations']; parts=entries[0][1]
            hit=next(i for i,p in enumerate(parts) if 'class="interaction-hitbox' in p)
            text=len(parts)-1
            if failure=='list': value['event_annotations']=None
            if failure=='index': entries[0][0]=999
            if failure=='boolean': entries[0][0]=False
            if failure=='missing': entries.clear()
            if failure=='duplicate': entries.append(deepcopy(entries[0]))
            if failure=='parts': parts.clear()
            if failure=='type': parts[0]=False
            if failure=='xml': parts[0]='<path '
            if failure=='declaration': parts[0]='<!--bad-->'+parts[0]
            if failure=='element': parts[hit]=parts[hit].replace('<path ','<script ')
            if failure=='path_id': parts[hit]=parts[hit].replace('event-hitbox-node-123','wrong')
            if failure=='path_class': parts[hit]=parts[hit].replace('interaction-hitbox event-hitbox','wrong')
            if failure=='path_aria': parts[hit]=parts[hit].replace('aria-hidden="true"','aria-hidden="false"')
            if failure=='path_geometry': parts[hit]=parts[hit].replace(' L ',' Q ')
            if failure=='path_nan': parts[hit]=parts[hit].replace('d="M ','d="M nan ')
            if failure=='text_id': parts[text]=parts[text].replace('event-label-node-123','wrong')
            if failure=='text_class': parts[text]=parts[text].replace('event-label event-label-weir','wrong')
            if failure=='text_anchor': parts[text]=parts[text].replace('text-anchor="end"','text-anchor="middle"').replace('text-anchor="start"','text-anchor="middle"')
            if failure=='text_nan': parts[text]=parts[text].replace(' x="',' x="nan')
            if failure=='text': parts[text]=parts[text].replace('Name','Wrong')
            if failure=='link': parts[text]=parts[text].replace('href="#debug-card-event-','href="https://external.invalid/')
            if failure=='glyph': parts[text]=parts[text].replace('ⓘ','X')
            if failure=='attribute': parts[text]=parts[text].replace('<text ','<text onclick="bad" ')
            if failure=='order': parts.reverse()
            if failure=='compare': parts[text]=parts[text].replace(' y="',' y="-',1)
            return decoder({**envelope, 'plan': value} if 'plan' in envelope else value)
        return original(command,mode,request,timeout,decoder=corrupt)
    monkeypatch.setattr(native,'_run',corrupted)
    from riverfahrplan import river_document_rust
    monkeypatch.setattr(river_document_rust, '_run', corrupted)
    with pytest.raises(ValueError):
        svg.render_svg(model,path,layout_preset=preset,debug=True,backend='compare' if failure=='compare' else 'rust',rust_command=worker)
    assert path.read_bytes()==b'previous'
