"""Topology facts needed by publication; no reconstructed NetworkX graph."""
from dataclasses import dataclass
from .native_transport import _restore_main_way_ids


@dataclass(frozen=True,slots=True)
class PublicationGraph:
    node_count:int
    edge_count:int
    main_way_ids:set[int]
    main_edge_keys:set[tuple[int,int]]


def decode(value):
    fields={'node_count','edge_count','main_way_ids','main_way_parts','main_edge_order'}
    if type(value) is not dict or set(value)!=fields:
        raise ValueError('invalid publication graph schema')
    if any(type(value[key]) is not int or value[key]<0 for key in ('node_count','edge_count')):
        raise ValueError('invalid publication graph counts')
    main_ids=_restore_main_way_ids(value['main_way_ids'],value['main_way_parts'])
    order=value['main_edge_order']
    if type(order) is not list or any(type(pair) is not list or len(pair)!=2 or
            any(type(n) is not int for n in pair) or pair[0]>=pair[1] for pair in order):
        raise ValueError('invalid publication main edges')
    pairs=[tuple(pair) for pair in order]
    if len(set(pairs))!=len(pairs) or len(pairs)>value['edge_count'] or len({n for pair in pairs for n in pair})>value['node_count']:
        raise ValueError('inconsistent publication graph counts or edges')
    return PublicationGraph(value['node_count'],value['edge_count'],main_ids,set(pairs))
