"""Native radial layout, wrapping, byte parity and staged publication."""
from copy import deepcopy
import json
import random
from pathlib import Path
from xml.etree import ElementTree
import pytest
from flussdiagramme import radial_svg_rust as native
from test_graph_rust import worker

def body(count=1):
    return {'name': 'See', 'river_id': 'W1', 'center': [10., 51.], 'area_m2': 100,
            'waterbody_kind': 'lake', 'ports': [
                {'name': f'Gewässer {i}', 'river_id': f'R{i+1}', 'direction': 'unknown',
                 'lon': 10 + i * .003, 'lat': 51 + (i % 3) * .002} for i in range(count)]}

@pytest.mark.parametrize('control', ['\x00', '\x0b', '\x0c', '\x1f'])
def test_invalid_xml_text_cannot_replace_existing_svg(control, worker, tmp_path):
    data = body(1)
    data['name'] = 'See' + control
    path = tmp_path / 'lake.svg'
    path.write_text('previous')
    with pytest.raises(ValueError):
        native.write(data, None, path, allow_unresolved=True, backend='rust', rust_command=worker)
    assert path.read_text() == 'previous'
