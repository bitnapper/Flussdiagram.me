"""Native main-course event group boundaries and identity validation."""
from copy import deepcopy
from xml.etree import ElementTree
import pytest
from riverfahrplan import svg_renderer as svg, river_render_plan_rust as native
from test_graph_rust import worker
from test_event_symbol_svg_rust import event_model, KINDS
from test_event_annotation_svg_rust import variant_model, assert_svg
from test_river_render_plan_rust import options


@pytest.mark.parametrize('kind', KINDS)
@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
def test_event_container_types(kind, preset, worker, tmp_path):
    assert_svg(event_model(kind), preset, 'uniform', True, worker, tmp_path)


@pytest.mark.parametrize('identity', ['node', 'way', 'relation', 'none'])
@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
def test_event_container_identity(identity, preset, worker, tmp_path):
    model = event_model('weir', identity)
    assert_svg(model, preset, 'uniform', False, worker, tmp_path)
    plan = svg._build_render_plan(model, svg.SVG_LAYOUT_PRESETS[preset], backend='rust', rust_command=worker, **options())
    opening, closing = plan.event_containers[0]
    root = ElementTree.fromstring(opening + closing)
    object_type, osm_id = svg._event_identity(model.events[0])
    assert root.get('id') == f'event-{object_type}-{osm_id}'
    assert root.get(f'data-osm-{object_type}-id') == str(osm_id)


@pytest.mark.parametrize('variant', ['shared', 'same_id', 'same_object', 'crowded', 'empty', 'source', 'mouth'])
@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('embedded', [False, True])
def test_final_order_and_repeated_objects(variant, preset, embedded, worker, tmp_path):
    model = variant_model(variant); a,b = tmp_path/'python.svg',tmp_path/'rust.svg'
    opts=dict(layout_preset=preset,vertical_scale='proportional',debug=True,embedded=embedded)
    svg.render_svg(model,a,**opts)
    svg.render_svg(model,b,backend='compare',rust_command=worker,**opts)
    assert a.read_bytes()==b.read_bytes()


@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('debug', [False, True])
def test_native_events_block_python_container_and_annotation_helpers(preset, debug, worker, monkeypatch, tmp_path):
    model = variant_model('crowded'); a,b = tmp_path/'python.svg',tmp_path/'rust.svg'
    opts=dict(layout_preset=preset,debug=debug)
    svg.render_svg(model,a,**opts)
    def forbidden(*a,**kw): raise AssertionError('Python event serializer executed')
    for name in ['_event_container_python', '_event_annotation_python', '_event_symbol',
                 '_label_leader', '_interaction_hitbox', '_inside_label_parts', '_joined_label_markup', '_debug_trigger']:
        monkeypatch.setattr(svg,name,forbidden)
    svg.render_svg(model,b,backend='rust',rust_command=worker,**opts)
    assert a.read_bytes()==b.read_bytes()


@pytest.mark.parametrize('failure', ['list','index','boolean','missing','duplicate','parts','type','xml','declaration',
                                    'element','identity','class','data','attribute','closing','nested','compare'])
@pytest.mark.parametrize('preset', ['compact','metro'])
def test_invalid_container_preserves_file(failure,preset,worker,monkeypatch,tmp_path):
    model=event_model('weir'); path=tmp_path/'river.svg'; path.write_bytes(b'previous')
    original=native._run
    def corrupted(command,mode,request,timeout,*,decoder):
        def corrupt(envelope):
            value = deepcopy(envelope.get('plan', envelope)); entries=value['event_containers']; parts=entries[0][1]
            if failure=='list': value['event_containers']=None
            if failure=='index': entries[0][0]=999
            if failure=='boolean': entries[0][0]=False
            if failure=='missing': entries.clear()
            if failure=='duplicate': entries.append(deepcopy(entries[0]))
            if failure=='parts': parts.pop()
            if failure=='type': parts[0]=False
            if failure=='xml': parts[0]='<g '
            if failure=='declaration': parts[0]='<!--bad-->'+parts[0]
            if failure=='element': parts[0]=parts[0].replace('<g ','<a ')
            if failure=='identity': parts[0]=parts[0].replace('id="event-node-123"','id="wrong"')
            if failure=='class': parts[0]=parts[0].replace('event-object-weir','wrong')
            if failure=='data': parts[0]=parts[0].replace('data-osm-node-id="123"','data-osm-node-id="456"')
            if failure=='attribute': parts[0]=parts[0].replace('<g ','<g onclick="bad" ')
            if failure=='closing': parts[1]='</g><g/>'
            if failure=='nested': parts[0]+='<g/>'
            if failure=='compare': parts[0]=parts[0].replace(' class=','  class=')
            return decoder({**envelope, 'plan': value} if 'plan' in envelope else value)
        return original(command,mode,request,timeout,decoder=corrupt)
    monkeypatch.setattr(native,'_run',corrupted)
    from riverfahrplan import river_document_rust
    monkeypatch.setattr(river_document_rust, '_run', corrupted)
    with pytest.raises(ValueError):
        svg.render_svg(model,path,layout_preset=preset,backend='compare' if failure=='compare' else 'rust',rust_command=worker)
    assert path.read_bytes()==b'previous'
