from riverfahrplan.model import MouthReceiver, RiverBranch, RiverEvent, RiverModel
from riverfahrplan.svg_renderer import render_svg


def mouth_model(incoming_role="destination"):
    return RiverModel(
        wikidata_id="Q130369020", name="Ellhofner Tobelbach",
        mouth_node_id=1, source_node_id=2, main_length_km=1,
        main_path=[1, 2], events=[
            RiverEvent(node_id=1, kind="mouth", km=0, label=None),
            RiverEvent(node_id=2, kind="source", km=1, label=None),
        ],
        mouth_receiver=MouthReceiver(
            object_type="way", osm_id=10, name="Röthenbach",
            kind="stream", bank="left", wikidata_id="Q124261171",
        ),
        branches=[
            RiverBranch(way_id=10, way_ids=[10], kind="transfer",
                label="Röthenbach", junction_node_id=1, junction_km=0,
                transfer_role="source", path_node_ids=[1, 3]),
            RiverBranch(way_id=20, kind="transfer", label="Schwarzenbach",
                junction_node_id=1, junction_km=0, transfer_role=incoming_role,
                path_node_ids=[4, 1], wikidata_id="Q130369014"),
        ],
    )


def test_shared_mouth_has_separate_directed_arms(tmp_path):
    output = tmp_path / "mouth.svg"
    render_svg(mouth_model(), output)
    svg = output.read_text()
    assert 'id="mouth-co-inflow-path-way-20"' in svg
    assert 'id="flow-mouth-co-inflow-way-20"' in svg
    assert 'id="flow-mouth-receiver"' in svg
    assert 'id="branch-path-way-20"' not in svg
    assert 'id="branch-path-way-10"' not in svg
    assert "Schwarzenbach" in svg and "Röthenbach" in svg


def test_outgoing_transfer_is_not_a_co_inflow(tmp_path):
    output = tmp_path / "normal.svg"
    render_svg(mouth_model("source"), output)
    svg = output.read_text()
    assert 'id="mouth-co-inflow-path-way-20"' not in svg
    assert '<line id="mouth-receiver-line"' in svg
