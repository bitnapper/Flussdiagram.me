"""Native main-course event pictograms and their identity/markup boundary."""
from copy import deepcopy
from xml.etree import ElementTree
import pytest
from flussdiagramme import river_render_plan_rust as native
import native_test_api as svg
from flussdiagramme.model import RiverEvent, RiverModel
from flussdiagramme.worker_session import RustWorkerSession
from test_graph_rust import worker, reference
from test_metro_render_plan_rust import fixture_model
from test_retained_model_geojson import retained
from test_river_render_plan_rust import options

def event_model(kind, identity='node'):
    event = RiverEvent(123, 4., kind, 'Name MW 🦕 & <Objekt>')
    if identity == 'way': event.object_type = 'way'; event.osm_id = 2**80
    if identity == 'relation': event.object_type = 'relation'; event.osm_id = 2**80+1
    if identity == 'none': event.object_type = None; event.node_id = None
    return RiverModel('Q1', 'Test', 1, 2, 10., [], events=[event])


@pytest.mark.parametrize('native_publication', [False, True])
def test_redesigned_events_use_distinct_pictograms(worker, tmp_path, native_publication):
    kinds = ('weir', 'waterfall', 'dam', 'lock_gate', 'bridge', 'fish_pass')
    model = event_model(kinds[0])
    model.events = [
        RiverEvent(index + 10, float(index + 1), kind, kind)
        for index, kind in enumerate(kinds)
    ]
    output = tmp_path / 'events.svg'
    if native_publication:
        with RustWorkerSession(worker) as session:
            session.put('held', retained(model))
            svg.render_svg(model, output, rust_command=session, native_publication=True,
                           retained_model_key='held', show_fish_passes=True)
    else:
        svg.render_svg(model, output, rust_command=worker, show_fish_passes=True)
    root = ElementTree.parse(output).getroot()
    ns = {'svg': 'http://www.w3.org/2000/svg'}
    definitions = {element.get('id'): element for element in root.findall('.//svg:symbol', ns)}
    paths = set()
    for index, kind in enumerate(kinds):
        event = root.find(f'.//*[@id="event-symbol-node-{index + 10}"]')
        assert kind in event.get('class')
        symbol = definitions[event.find('svg:use', ns).get('href')[1:]]
        assert symbol.get('viewBox') == '-14 -14 28 28'
        assert symbol.find('svg:circle[@class="symbol-backdrop"]', ns) is not None
        paths.add(symbol.find('svg:path', ns).get('d'))
    assert len(paths) == len(kinds)
