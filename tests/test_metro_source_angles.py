"""Source waterways follow the same 30-degree geometry as metro branches."""
from copy import deepcopy
import math
import xml.etree.ElementTree as ET
import pytest
from flussdiagramme.model import MouthReceiver, RiverEvent, RiverModel
from native_test_api import SVG_LAYOUT_PRESETS, _build_render_plan, render_svg

def donor_model(direction="right", name="Radau"):
    return RiverModel("QTEST", "Hanggraben", 1, 2, 1, [1, 2],
        events=[RiverEvent(1, 0, "mouth", ""), RiverEvent(2, 1, "source", "")],
        source_donor=MouthReceiver("relation", 100, name, "river", wikidata_id="Q101",
                                  flow_direction=direction))

@pytest.mark.parametrize("preset", ["compact", "wide"])
def test_non_diagonal_layout_keeps_horizontal_donor(tmp_path, preset):
    output = tmp_path / "source.svg"
    render_svg(donor_model(), output, layout_preset=preset)
    line = ET.parse(output).getroot().find(".//*[@id='source-donor-line']")
    assert line.get("y1") == line.get("y2")

def test_direct_source_continuation_stays_on_main_stem(tmp_path):
    model = donor_model()
    model.source_donor.connection_kind = "continuation"
    output = tmp_path / "source.svg"
    render_svg(model, output, layout_preset="metro")
    line = ET.parse(output).getroot().find(".//*[@id='source-donor-line']").get("d").split()
    assert line[1] == line[4]
