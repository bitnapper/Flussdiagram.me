import xml.etree.ElementTree as ET
import pytest
from flussdiagramme.model import RiverBranch, RiverEvent, RiverModel
from native_test_api import SVG_LAYOUT_PRESETS, _build_render_plan, render_svg

def model_with_side_features():
    child = RiverBranch(11, "tributary", "Zufluss", 3, .5, side_distance_km=.2)
    arm = RiverBranch(10, "side_stream", "Seitenarm", 2, .8, side="right",
                      rejoin_node_id=1, rejoin_km=.2,
                      side_tributaries=[child], side_events=[
                          RiverEvent(4, .6, "bridge", "Steg", side_distance_km=.1),
                          RiverEvent(5, .4, "named_point", "Messpunkt", side_distance_km=.3),
                      ], underground_sections=[[.2, .3]])
    return RiverModel("QTEST", "Test", 1, 2, 1, [1, 2], branches=[arm], events=[
        RiverEvent(1, 0, "mouth", None), RiverEvent(2, 1, "source", None),
    ])

@pytest.mark.parametrize("preset", ["compact", "metro"])
def test_side_labels_use_names_and_keep_type_in_infobox(tmp_path, preset):
    output = tmp_path / "river.svg"
    render_svg(model_with_side_features(), output, layout_preset=preset, debug=True)
    root = ET.parse(output).getroot()
    for identifier, name in [("branch-label-way-11", "Zufluss"),
                             ("event-label-node-4", "Steg"),
                             ("event-label-node-5", "Messpunkt")]:
        label = root.find(f".//*[@id='{identifier}']")
        assert label is not None
        text = "".join(label.itertext())
        assert name in text
        assert "am Seitenarm" not in text
        assert "Brücke:" not in text
        assert "Benannter Punkt:" not in text
    card = root.find(".//*[@id='debug-card-event-node-4']")
    assert "Brücke: Steg" in "".join(card.itertext())
