"""Full native SVG documents: no Python serializers, parity and safe failures."""
from copy import deepcopy
from pathlib import Path
import pytest
from riverfahrplan import svg_renderer as svg, river_document_rust as native
from riverfahrplan.model import RiverEvent
from test_graph_rust import worker, reference
from test_metro_render_plan_rust import fixture_model
from test_side_tributary_svg_rust import child_model
from test_terminal_svg_rust import model_for
from test_passage_shape_svg_rust import passage_model
from test_source_through_rendering import source_through_model


@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('scale', ['uniform', 'proportional'])
@pytest.mark.parametrize('debug', [False, True])
def test_source_through_waterway_and_area(preset, scale, debug, worker, tmp_path):
    model = source_through_model()
    a, b = tmp_path / 'python.svg', tmp_path / 'rust.svg'
    opts = dict(layout_preset=preset, vertical_scale=scale, debug=debug,
                waterway_link_mode='host', embedded=True)
    svg.render_svg(model, a, **opts)
    svg.render_svg(model, b, backend='compare', rust_command=worker, **opts)
    assert a.read_bytes() == b.read_bytes()


def complete_model():
    model = child_model('many')
    model.passages = passage_model('nested').passages
    model.events = [RiverEvent(99, 3., 'weir', 'Wehr'), RiverEvent(100, 3., 'bridge', 'A & <B>\r\nName')]
    terminals = model_for('formation_many')
    model.source_branches = terminals.source_branches
    model.source_donor = model_for('source_continuation').source_donor
    model.source_waterbody = model_for('waterbody').source_waterbody
    model.mouth_receiver = model_for('receiver_left').mouth_receiver
    for branch in [*model.branches, *model.branches[0].side_tributaries]:
        branch.wikidata_id = 'Q123'
        branch.ref = 'A & B'; branch.name_source = 'relation'; branch.qa_flags = ['flag & <value>']
    return model


@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('mode', ['none', 'direct', 'host', 'standalone'])
@pytest.mark.parametrize('embedded', [False, True])
@pytest.mark.parametrize('external_style', [False, True])
@pytest.mark.parametrize('debug', [False, True])
def test_full_document_modes(preset, mode, embedded, external_style, debug, worker, tmp_path):
    model = complete_model(); a,b = tmp_path/'python.svg', tmp_path/'rust.svg'
    opts = dict(layout_preset=preset, waterway_link_mode=mode, embedded=embedded, debug=debug,
                show_unnamed_tributaries=True, show_fish_passes=True, legend=True,
                stylesheet_reference='styles/a&b.css' if external_style else None)
    svg.render_svg(model,a,**opts)
    svg.render_svg(model,b,backend='compare',rust_command=worker,**opts)
    assert a.read_bytes()==b.read_bytes()


@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('debug', [False, True])
def test_complete_native_document_blocks_python_serializers(preset, debug, worker, monkeypatch, tmp_path):
    model=complete_model(); a,b=tmp_path/'python.svg',tmp_path/'rust.svg'
    opts=dict(layout_preset=preset,debug=debug,legend=True,waterway_link_mode='host',show_unnamed_tributaries=True)
    svg.render_svg(model,a,**opts)
    def forbidden(*a,**kw): raise AssertionError('Python renderer executed')
    for name in ['_build_render_plan_python','_render_mouth_receiver','_render_mouth_co_inflow',
                 '_render_source_waterbody','_render_source_donor','_render_source_formation',
                 '_render_metro_branch','_render_branch_geometry','_render_side_details','_branch_label',
                 '_render_passages','_render_main_stem_layer','_render_event_layer','_render_legend_layer',
                 '_waterway_link','_debug_card','_branch_debug_card','_event_debug_card','_passage_debug_card',
                 '_debug_trigger','_label_leader','_interaction_hitbox','_accessible_title','_accessibility_attributes']:
        monkeypatch.setattr(svg,name,forbidden)
    svg.render_svg(model,b,backend='rust',rust_command=worker,**opts)
    assert a.read_bytes()==b.read_bytes()


@pytest.mark.parametrize('case',reference.CASES)
@pytest.mark.parametrize('preset',['compact','wide','metro'])
@pytest.mark.parametrize('debug',[False,True])
def test_native_document_corpus(case,preset,debug,worker,tmp_path):
    model=fixture_model(case);a,b=tmp_path/'python.svg',tmp_path/'rust.svg'
    opts=dict(layout_preset=preset,debug=debug,legend=True)
    svg.render_svg(model,a,**opts);svg.render_svg(model,b,backend='compare',rust_command=worker,**opts)
    assert a.read_bytes()==b.read_bytes()


@pytest.mark.parametrize('failure',['envelope','schema','boolean','missing','type','xml','declaration','root','title',
                                    'element','attribute','coordinate','geometry','layers','compare'])
@pytest.mark.parametrize('preset',['compact','metro'])
def test_invalid_document_preserves_existing_file(failure,preset,worker,monkeypatch,tmp_path):
    model=complete_model();path=tmp_path/'river.svg';path.write_bytes(b'previous')
    original=native._run
    def corrupted(command,mode,request,timeout,*,decoder):
        def corrupt(value):
            value=deepcopy(value)
            staged = value.get('output_path')
            if staged is not None: value['svg'] = Path(staged).read_text(encoding='utf-8')
            if failure=='envelope': value['extra']=None
            if failure=='schema': value['schema_version']=2
            if failure=='boolean': value['schema_version']=True
            if failure=='missing': value.pop('svg')
            if failure=='type': value['svg']=[]
            if failure=='xml': value['svg']='<svg'
            if failure=='declaration': value['svg']=value['svg'].replace('<svg ','<!DOCTYPE svg><svg ',1)
            if failure=='root': value['svg']=value['svg'].replace('id="riverfahrplan"','id="wrong"',1)
            if failure=='title': value['svg']=value['svg'].replace('<title id="document-title">','<title id="wrong">',1)
            if failure=='element': value['svg']=value['svg'].replace('</svg>','<script/></svg>')
            if failure=='attribute': value['svg']=value['svg'].replace('id="background"','id="background" onclick="bad"',1)
            if failure=='coordinate': value['svg']=value['svg'].replace(' y="',' y="nan',1)
            if failure=='geometry': value['svg']=value['svg'].replace(' d="',' d="NaN ',1)
            if failure=='layers': value['svg']=value['svg'].replace('id="event-layer"','id="wrong"',1)
            if failure=='compare': value['svg']=value['svg'].replace('id="background"','id="background" ',1)
            if staged is not None:
                content = value.pop('svg', None)
                if type(content) is str:
                    data = content.encode('utf-8'); Path(staged).write_bytes(data); value['bytes'] = len(data)
                else:
                    value['bytes'] = False
            return decoder(value)
        return original(command,mode,request,timeout,decoder=corrupt)
    monkeypatch.setattr(native,'_run',corrupted)
    with pytest.raises(ValueError):
        svg.render_svg(model,path,layout_preset=preset,backend='compare' if failure=='compare' else 'rust',rust_command=worker)
    assert path.read_bytes()==b'previous'
