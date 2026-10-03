"""Receiving water is represented once, independently of SVG layout."""
import pytest

from test_mouth_confluence_svg import mouth_model
from riverfahrplan.svg_renderer import render_svg, SVG_LAYOUT_PRESETS


@pytest.mark.parametrize('preset', list(SVG_LAYOUT_PRESETS))
def test_receiver_without_co_inflow_is_not_a_separate_branch(tmp_path, preset):
    river = mouth_model()
    river.branches = river.branches[:1]
    target = tmp_path / 'river.svg'
    render_svg(river, target, layout_preset=preset)
    svg = target.read_text()
    assert 'id="mouth-receiver-line"' in svg
    assert 'id="branch-path-way-10"' not in svg
    assert 'id="branch-label-way-10"' not in svg
    assert river.branches[0].label == 'Röthenbach'  # model data retained


@pytest.mark.parametrize('preset', list(SVG_LAYOUT_PRESETS))
def test_distinct_outgoing_waterway_at_same_node_remains(tmp_path, preset):
    river = mouth_model('source')
    river.branches[1].label = 'Röthenbach'  # equal names do not imply identity
    target = tmp_path / 'river.svg'
    render_svg(river, target, layout_preset=preset)
    svg = target.read_text()
    assert 'id="branch-path-way-10"' not in svg
    assert 'id="branch-path-way-20"' in svg


@pytest.mark.parametrize('preset', list(SVG_LAYOUT_PRESETS))
def test_co_inflow_keeps_its_dedicated_arm(tmp_path, preset):
    target = tmp_path / 'river.svg'
    render_svg(mouth_model(), target, layout_preset=preset)
    svg = target.read_text()
    assert 'id="mouth-co-inflow-path-way-20"' in svg
    assert 'id="branch-path-way-20"' not in svg
    assert 'id="branch-path-way-10"' not in svg
