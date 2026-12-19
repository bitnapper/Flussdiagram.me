"""Metro side arms need joined diagonals and spine, not capped subpaths."""
import pytest
from flussdiagramme.model import RiverBranch

def arm(ports):
    return RiverBranch(way_id=10, kind='side_stream', label='Seitenarm',
                       junction_node_id=1, junction_km=0, rejoin_node_id=2,
                       rejoin_km=10, connections=ports)
