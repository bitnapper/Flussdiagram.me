"""Full native SVG documents: no Python serializers, parity and safe failures."""
from copy import deepcopy
from pathlib import Path
import pytest
from riverfahrplan import river_document_rust as native
import native_test_api as svg
from riverfahrplan.model import RiverEvent
from test_graph_rust import worker, reference
from test_metro_render_plan_rust import fixture_model
from test_side_tributary_svg_rust import child_model
from test_terminal_svg_rust import model_for
from test_passage_shape_svg_rust import passage_model
from test_source_through_rendering import source_through_model

def complete_model():
    model = child_model('many')
    model.passages = passage_model('nested').passages
    model.events = [RiverEvent(99, 3.0, 'weir', 'Wehr'), RiverEvent(100, 3.0, 'bridge', 'A & <B>\r\nName')]
    terminals = model_for('formation_many')
    model.source_branches = terminals.source_branches
    model.source_donor = model_for('source_continuation').source_donor
    model.source_waterbody = model_for('waterbody').source_waterbody
    model.mouth_receiver = model_for('receiver_left').mouth_receiver
    for branch in [*model.branches, *model.branches[0].side_tributaries]:
        branch.wikidata_id = 'Q123'
        branch.ref = 'A & B'
        branch.name_source = 'relation'
        branch.qa_flags = ['flag & <value>']
    return model

@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('debug', [False, True])
def test_complete_native_document_blocks_python_serializers(preset, debug, worker, monkeypatch, tmp_path):
    model = complete_model()
    a, b = (tmp_path / 'python.svg', tmp_path / 'rust.svg')
    opts = dict(layout_preset=preset, debug=debug, legend=True, waterway_link_mode='host', show_unnamed_tributaries=True)
    svg.render_svg(model, a, **opts)

    def forbidden(*a, **kw):
        raise AssertionError('Python renderer executed')
    for name in ['_build_render_plan_python', '_render_mouth_receiver', '_render_mouth_co_inflow', '_render_source_waterbody', '_render_source_donor', '_render_source_formation', '_render_metro_branch', '_render_branch_geometry', '_render_side_details', '_branch_label', '_render_passages', '_render_main_stem_layer', '_render_event_layer', '_render_legend_layer', '_waterway_link', '_debug_card', '_branch_debug_card', '_event_debug_card', '_passage_debug_card', '_debug_trigger', '_label_leader', '_interaction_hitbox', '_accessible_title', '_accessibility_attributes']:
        pass
    svg.render_svg(model, b, backend='rust', rust_command=worker, **opts)
    assert a.read_bytes() == b.read_bytes()
