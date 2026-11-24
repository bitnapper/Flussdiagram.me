"""Shared SVG plan records and identity rules for native validation and rendering."""
from dataclasses import dataclass
from .svg_layout import SvgLayout
from .shared_data import PAINT


RECEIVER_TITLES = PAINT['receivers']


WATERBODY_EVENT_PATH = PAINT['waterbody_path']


AREA_RECEIVERS = {"lake", "pond", "reservoir", "basin", "sea", "water"}


def _unnamed_water_area(kind, name):
    return kind in AREA_RECEIVERS and not (name or "").strip()


def _source_area_replaces_marker(model, event):
    waterbody = getattr(model, "source_waterbody", None)
    return bool(waterbody and event.kind == "source"
                and event.node_id == model.source_node_id
                and _unnamed_water_area(waterbody.kind, waterbody.name))


PASSAGE_TITLES = {**RECEIVER_TITLES, **PAINT['passage_extras']}


@dataclass(frozen=True)
class SvgRenderPlan:
    """Precomputed layout decisions consumed by the SVG serializers."""

    layout: SvgLayout
    width: int
    top: int
    x: int
    bottom: int
    plot: float
    height: float
    y: object
    proportional_reference_plot: float
    max_km: float
    visible_branches: tuple
    visible_events: tuple
    legend_kinds: tuple
    branch_kinds: tuple
    passage_kinds: tuple
    branch_signs: dict
    passage_placements: tuple
    flexible_label_sides: dict
    event_label_sides: dict
    label_positions: dict
    metro_labels: dict
    event_label_offsets: dict
    event_label_lines: dict
    shared_event_km: frozenset
    label_x_positions: dict
    main_stem_layer: tuple | None = None
    branch_geometry: dict | None = None
    terminal_geometry: dict | None = None
    event_symbols: dict | None = None
    event_annotations: tuple | None = None
    event_containers: tuple | None = None
    legend_layer: tuple | None = None
    side_event_symbols: dict | None = None
    side_route_geometry: dict | None = None
    side_tributary_geometry: dict | None = None
    passage_shapes: tuple | None = None
    passage_interactions: tuple | None = None
    passage_labels: tuple | None = None
    passage_containers: tuple | None = None
    debug: bool = False


def _event_identity(event):
    object_type = getattr(event, "object_type", None) or "node"
    event_osm_id = getattr(event, "osm_id", None)
    osm_id = event_osm_id if event_osm_id is not None else event.node_id
    return object_type, osm_id


def _event_slug(event):
    object_type, osm_id = _event_identity(event)
    return f"{object_type}-{osm_id}"


def _mouth_confluence_branch(model):
    """Return a single directed co-inflow at a receiver's mapped start."""
    receiver = model.mouth_receiver
    if receiver is None or receiver.kind in AREA_RECEIVERS or receiver.object_type != "way":
        return None
    outgoing = [
        branch for branch in model.branches
        if branch.kind == "transfer" and branch.transfer_role == "source"
        and branch.junction_node_id == model.mouth_node_id
        and receiver.osm_id in (branch.way_ids or [branch.way_id])
        and branch.path_node_ids and branch.path_node_ids[0] == model.mouth_node_id
    ]
    incoming = [
        branch for branch in model.branches
        if branch.kind == "transfer" and branch.transfer_role == "destination"
        and branch.junction_node_id == model.mouth_node_id
        and branch.path_node_ids and branch.path_node_ids[-1] == model.mouth_node_id
        and branch.label
    ]
    return incoming[0] if len(outgoing) == 1 and len(incoming) == 1 else None


def _terminal_geometry_keys(model):
    keys = {'mouth-receiver-line', 'mouth-receiver-shape', 'flow-mouth-receiver',
            'mouth-co-inflow-path', 'flow-mouth-co-inflow', 'source-waterbody-shape',
            'source-donor-line', 'flow-source-donor'}
    if len(model.source_branches) >= 2:
        for i in range(len(model.source_branches)):
            keys.update({f'source-branch-path-{i}', f'flow-source-branch-{i}'})
    return keys


@dataclass
class MetroLabel:
    key: tuple
    km: float
    sign: int
    origin_x: float
    length: float
    outgoing: bool
    lines: list
    horizontal: bool = False
    line_width: float = 5
    # Relative to the main stem's x and the attachment's y until finalization.
    outer_x: float = 0
    outer_y: float = 0
    x: float = 0
    y: float = 0
    angle: float = 0
    box: tuple = ()

