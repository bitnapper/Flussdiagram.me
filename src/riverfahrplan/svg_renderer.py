from .svg_contract import (
    AREA_RECEIVERS, PASSAGE_TITLES, RECEIVER_TITLES, SvgRenderPlan, _event_identity, _event_slug, _mouth_confluence_branch, _terminal_geometry_keys,
    _unnamed_water_area, _source_area_replaces_marker, WATERBODY_EVENT_PATH,
)
import math
import textwrap
from bisect import bisect_left
from dataclasses import dataclass, replace
from html import escape
from pathlib import Path

from .build_options import (
    DEFAULT_LAYOUT_PRESET, DEFAULT_VERTICAL_SCALE, VERTICAL_SCALE_MODES,
    WATERWAY_LINK_MODES,
)
from . import metro_layout as metro
from .svg_layout import DEFAULT_STYLESHEET, SVG_LAYOUT_PRESETS, SvgLayout


EVENT_TITLES = {
    "weir": "Wehr",
    "dam": "Staudamm",
    "ford": "Furt",
    "waterfall": "Wasserfall",
    "rapids": "Stromschnellen",
    "lock_gate": "Schleusentor",
    "sluice_gate": "Schütz",
    "floodgate": "Fluttor",
    "fish_pass": "Fischpass",
    "spring": "Quelle",
    "source": "Quelle",
    "formation": "Entstehung",
    "mouth": "Mündung",
    "named_point": "Benannter Punkt",
    "waterbody": "Durchflossenes Gewässer",
    "bridge": "Brücke",
    "aqueduct": "Aquädukt",
    "air_shaft": "Luftschacht",
    "mine_shaft": "Schacht",
}


FLOW_CHEVRON_ANGLE = 35

BRANCH_TITLES = {
    "tributary": "Zufluss",
    "distributary": "Abfluss",
    "waterway_contact": "Durchlaufendes Gewässer",
    "side_stream": "Seitennetz",
}





DEFAULT_WATERWAY_LINK_MODE = "direct"
UNIFORM_POINT_GAP = 54
def _side_sign(side, fallback):
    if side == "left":
        return -1
    if side == "right":
        return 1
    return fallback


def _osm_url(object_type, osm_id):
    return f"https://www.openstreetmap.org/{object_type}/{osm_id}"


def _debug_object_link(object_type, osm_id, label=None):
    text = label or f"OSM {object_type} {osm_id}"
    href = escape(_osm_url(object_type, osm_id), quote=True)
    return (
        f'<a class="debug-link debug-{object_type}-link" href="{href}" target="_blank">'
        f'<tspan class="debug debug-{object_type}-id">{escape(text)}</tspan></a>'
    )


def _debug_trigger(card_id):
    return (
        f' <a class="debug-trigger" href="#{card_id}">'
        '<tspan class="debug-trigger-text">ⓘ</tspan></a>'
    )


def _accessible_object_name(kind, name, titles):
    """Return a stable accessible name independent of visible label layout."""
    object_type = titles.get(kind or "unknown", kind or "Gewässer")
    return f"{object_type}: {name}" if name else object_type


def _accessibility_attributes(name, role="group", focusable=True):
    attributes = f'role="{role}" aria-label="{escape(name, quote=True)}"'
    if focusable:
        attributes += ' tabindex="0"'
    return attributes


def _accessible_title(name):
    return f"<title>{escape(name)}</title>"


def _waterway_link(content, wikidata_id, link_mode, accessible_name=None):
    """Wrap SVG content for direct navigation or host-side interaction."""
    if not wikidata_id or link_mode == "none":
        return content
    wikidata = escape(wikidata_id, quote=True)
    identity_attribute = "data-river-id" if wikidata.startswith(("R", "W")) else "data-wikidata-id"
    svg_name = f"{wikidata}-standalone.svg" if link_mode == "standalone" else f"{wikidata}.svg"
    attributes = (
        f'class="waterway-link waterway-link-{link_mode}" '
        f'{identity_attribute}="{wikidata}" data-svg-href="{svg_name}"'
    )
    if accessible_name:
        attributes += f' aria-label="{escape(accessible_name, quote=True)}"'
    if link_mode in {"direct", "standalone"}:
        return f'<a {attributes} href="{svg_name}">{content}</a>'
    return f'<g {attributes} role="link" tabindex="0">{content}</g>'


def _interaction_hitbox(object_id, path_d, css_class=""):
    """Return an invisible pointer target joining an object and its label."""
    classes = "interaction-hitbox"
    if css_class:
        classes += f" {css_class}"
    return (
        f'<path id="{object_id}" class="{classes}" '
        f'd="{path_d}" aria-hidden="true"/>'
    )


def _inside_label_parts(label, kilometre, anchor):
    """Order label text so the kilometre stays nearest the main stem."""
    if anchor == "start":
        return kilometre, label
    return label, kilometre


def _joined_label_markup(first, second, x, anchor, width):
    """Render a combined label, wrapping after the em dash only when needed."""
    combined = f"{first} — {second}"
    available_width = (
        width - x - 12 if anchor == "start" else x - 12
    )
    if len(combined) * 7.5 <= max(140, available_width):
        return escape(combined), False
    safe_x = f"{x:.2f}" if isinstance(x, float) else str(x)
    return (
        f'<tspan x="{safe_x}" dy="-0.35em">{escape(first)} — </tspan>'
        f'<tspan x="{safe_x}" dy="1.1em">{escape(second)}</tspan>',
        True,
    )
def _debug_card(card_id, title, rows, width):
    panel_x = 40
    panel_y = 68
    panel_width = width - 80
    row_height = 19
    panel_height = 58 + max(1, len(rows)) * row_height
    out = [
        f'<g id="{card_id}" class="debug-card">',
        '<a class="debug-card-dismiss" href="#">'
        '<rect class="debug-card-backdrop" width="100%" height="100%"/></a>',
        f'<rect class="debug-card-panel" x="{panel_x}" y="{panel_y}" '
        f'width="{panel_width}" height="{panel_height}" rx="10"/>',
        f'<text class="debug-card-title" x="{panel_x + 18}" y="{panel_y + 28}">'
        f'{escape(title)}</text>',
        '<a class="debug-card-close" href="#">'
        f'<text class="debug-card-close-text" x="{panel_x + panel_width - 18}" '
        f'y="{panel_y + 28}" text-anchor="end">×</text></a>',
    ]
    for index, row in enumerate(rows):
        out.append(
            f'<text class="debug-card-text" x="{panel_x + 18}" '
            f'y="{panel_y + 52 + index * row_height}">{row}</text>'
        )
    out.append("</g>")
    return "".join(out)


def _branch_debug_card(branch, width):
    card_id = f"debug-card-branch-way-{branch.way_id}"
    title = BRANCH_TITLES.get(branch.kind, branch.kind)
    if branch.label:
        title += f": {branch.label}"
    rows = ([f"Seitenarm ab Ausleitung: {branch.side_distance_km:.1f} km"]
            if branch.side_distance_km is not None else
            [f"Flusskilometer: {branch.junction_km:.1f} km"])
    for way_id in branch.way_ids or [branch.way_id]:
        rows.append(_debug_object_link("way", way_id))
    if branch.relation_id is not None:
        rows.append(_debug_object_link("relation", branch.relation_id))
    if branch.connections:
        for connection in branch.connections:
            rows.append(
                _debug_object_link(
                    "node",
                    connection["node_id"],
                    f'OSM node {connection["node_id"]} – {connection["role"]}',
                )
            )
    else:
        rows.append(
            _debug_object_link(
                "node",
                branch.junction_node_id,
                f"OSM node {branch.junction_node_id} – Anschluss",
            )
        )
        if branch.rejoin_node_id is not None:
            rows.append(
                _debug_object_link(
                    "node",
                    branch.rejoin_node_id,
                    f"OSM node {branch.rejoin_node_id} – Wiedereinleitung",
                )
            )
    for connection in branch.transfer_connections:
        role = "Zielgewässer" if connection.get("role") == "destination" else "Quellgewässer"
        label = f"{role}: {connection.get('name') or 'unbenannt'}"
        object_type, osm_id = connection.get("object_type"), connection.get("osm_id")
        if object_type in {"way", "relation"} and osm_id is not None:
            rows.append(_debug_object_link(object_type, osm_id, label))
        else:
            rows.append(escape(label))
    tags = []
    if branch.waterway_type:
        tags.append(f"waterway={branch.waterway_type}")
    if branch.ref:
        tags.append(f"ref={branch.ref}")
    if branch.name_source:
        tags.append(f"name_source={branch.name_source}")
    if tags:
        rows.append(escape(" · ".join(tags)))
    if branch.qa_flags:
        rows.append(escape("QA: " + ", ".join(branch.qa_flags)))
    return card_id, _debug_card(card_id, title, rows, width)






def _event_debug_card(event, width, model=None):
    object_type, osm_id = _event_identity(event)
    card_id = f"debug-card-event-{object_type}-{osm_id}"
    title = EVENT_TITLES.get(event.kind, event.kind)
    if event.label:
        title += f": {event.label}"
    rows = ([f"Seitenarm ab Ausleitung: {event.side_distance_km:.1f} km"]
            if event.side_distance_km is not None else
            [f"Flusskilometer: {event.km:.1f} km"])
    rows.append(_debug_object_link(object_type, osm_id))
    if event.kind in {"ford", "weir"} and event.label and (
        event.label.strip().casefold() == EVENT_TITLES[event.kind].casefold()
    ):
        rows.append(escape(f"QA: name={event.label} bezeichnet nur die Objektart; OSM-Benennung prüfen"))
    if event.match_method:
        rows.append(escape(f"Zuordnung: {event.match_method}"))
    if event.boundary_object_type and event.boundary_osm_id is not None:
        rows.append(
            _debug_object_link(
                event.boundary_object_type,
                event.boundary_osm_id,
                "Unterer Rand des durchflossenen Gewässers: "
                f"OSM {event.boundary_object_type} {event.boundary_osm_id}",
            )
        )
    if len(event.matched_km_range) == 2:
        rows.append(
            escape(
                f"Trefferintervall: {event.matched_km_range[0]:.4f}–"
                f"{event.matched_km_range[1]:.4f} km"
            )
        )
    for node_id in event.matched_node_ids:
        rows.append(
            _debug_object_link(
                "node",
                node_id,
                f"OSM node {node_id} – "
                f'{"Seitenarmtreffer" if event.side_distance_km is not None else "Hauptlauftreffer"}',
            )
        )
    if event.kind == "mouth" and model is not None and model.mouth_receiver is not None:
        receiver = model.mouth_receiver
        rows.append(
            _debug_object_link(
                receiver.object_type,
                receiver.osm_id,
                f"Mündungsgewässer: OSM {receiver.object_type} {receiver.osm_id}",
            )
        )
        rows.append(
            escape(
                "Art: "
                + RECEIVER_TITLES.get(receiver.kind or "unknown", receiver.kind or "unknown")
            )
        )
    if event.kind == "source" and model is not None and model.source_waterbody is not None:
        waterbody = model.source_waterbody
        rows.append(
            _debug_object_link(
                waterbody.object_type,
                waterbody.osm_id,
                f"Quellgewässer: OSM {waterbody.object_type} {waterbody.osm_id}",
            )
        )
        rows.append(
            escape(
                "Art: "
                + RECEIVER_TITLES.get(
                    waterbody.kind or "unknown",
                    waterbody.kind or "unknown",
                )
            )
        )
    if event.kind == "formation" and model is not None:
        rows.append(escape(f"Art: Entstehung aus {len(model.source_branches)} Quellflüssen"))
        for branch in model.source_branches:
            if branch.relation_id is not None:
                rows.append(
                    _debug_object_link(
                        "relation",
                        branch.relation_id,
                        f"Quellfluss {branch.name}: OSM relation {branch.relation_id}",
                    )
                )
            else:
                rows.append(
                    _debug_object_link(
                        "way",
                        branch.way_id,
                        f"Quellfluss {branch.name}: OSM way {branch.way_id}",
                    )
                )
            if branch.wikidata_id:
                rows.append(escape(f"Wikidata: {branch.wikidata_id}"))
    return card_id, _debug_card(card_id, title, rows, width)


def _event_symbol(event, x, yy, css_prefix="event"):
    css = f"event-symbol event-{event.kind} {css_prefix}-symbol"
    title = escape(EVENT_TITLES.get(event.kind, event.kind))
    symbol_id = f"{css_prefix}-symbol-{_event_slug(event)}"
    if event.kind == "fish_pass":
        return _fish_pass_symbol(symbol_id, x, yy, "right", css)
    pictograms = {
        "waterbody": f'<path class="symbol-water" d="{WATERBODY_EVENT_PATH}"/>',
        "waterfall": (
            '<path class="symbol-line" d="M -9 -6 H 9 M -6 -3 V 4 M 0 -3 V 7 M 6 -3 V 4"/>'
            '<path class="symbol-water" d="M -9 8 H 9"/>'
        ),
        "weir": (
            '<path class="symbol-line" d="M -9 -5 H 9 V -1 L 5 3 L 1 -1 L -3 3 L -7 -1 L -9 1 Z"/>'
            '<path class="symbol-water" d="M -8 7 H 8"/>'
        ),
        "ford": (
            '<path class="symbol-water" d="M -9 -6 H 9 M -9 6 H 9"/>'
            '<circle class="symbol-stone" cx="-6" cy="1" r="1.6"/>'
            '<circle class="symbol-stone" cx="0" cy="-1" r="1.6"/>'
            '<circle class="symbol-stone" cx="6" cy="1" r="1.6"/>'
        ),
        "bridge": (
            '<path class="symbol-line" d="M -10 -5 H 10 M -9 -5 V 6 '
            'M 9 -5 V 6 M -9 6 Q 0 -4 9 6"/>'
        ),
        "dam": (
            '<path class="symbol-solid" d="M -9 -6 H 9 L 7 6 H -7 Z"/>'
            '<path class="symbol-spill" d="M 0 -4 V 4"/>'
        ),
        "aqueduct": (
            '<path class="symbol-line" d="M -10 -6 V 0 H 10 V -6 '
            'M -9 7 Q 0 -4 9 7 M -9 0 V 7 M 9 0 V 7"/>'
            '<path class="symbol-water" d="M -8 -3 Q -5 -5 -2 -3 '
            'T 4 -3 T 10 -3"/>'
        ),
        "air_shaft": (
            '<path class="symbol-line" d="M -6 7 V -3 H 6 V 7 '
            'M -9 -3 H 9 M -4 -7 V -11 M 0 -7 V -12 M 4 -7 V -11"/>'
        ),
        "mine_shaft": (
            '<path class="symbol-line" d="M -6 7 V -3 H 6 V 7 '
            'M -9 -3 H 9 M -5 -7 H 5"/>'
        ),
    }
    if event.kind in pictograms:
        return (
            f'<g id="{symbol_id}" class="{css}" '
            f'transform="translate({x} {yy:.2f})">'
            f'<title>{title}</title>'
            '<circle class="symbol-backdrop" r="12"/>'
            f'{pictograms[event.kind]}</g>'
        )
    if event.kind == "ford":
        points = f"{x},{yy - 7:.2f} {x + 7},{yy:.2f} {x},{yy + 7:.2f} {x - 7},{yy:.2f}"
        shape = f'<polygon id="{symbol_id}" class="{css}" points="{points}"/>'
    elif event.kind == "weir":
        shape = f'<rect id="{symbol_id}" class="{css}" x="{x - 10}" y="{yy - 4:.2f}" width="20" height="8"/>'
    elif event.kind == "dam":
        shape = f'<rect id="{symbol_id}" class="{css}" x="{x - 13}" y="{yy - 5:.2f}" width="26" height="10" rx="2"/>'
    elif event.kind in {"mouth", "source", "formation"}:
        radius = 9 if event.kind == "mouth" else 7
        shape = f'<circle id="{symbol_id}" class="{css}" cx="{x}" cy="{yy:.2f}" r="{radius}"/>'
    else:
        shape = f'<circle id="{symbol_id}" class="{css}" cx="{x}" cy="{yy:.2f}" r="5"/>'
    return f'<title>{title}</title>{shape}'


def _fish_pass_symbol(symbol_id, x, y, direction, css_class=""):
    """Render a small vector fish; flow chevrons still carry the direction."""
    angle = {"right": 0, "down": 90, "left": 180, "up": -90}.get(direction, 0)
    css = f"fish-pass-symbol {css_class}".strip()
    return (
        f'<g id="{symbol_id}" class="{css}" '
        f'transform="translate({x:.2f} {y:.2f}) rotate({angle})">'
        '<title>Fischpass</title>'
        '<path class="fish-pass-symbol-tail" d="M -7 0 L -13 -6 L -13 6 Z"/>'
        '<ellipse class="fish-pass-symbol-body" cx="1" cy="0" rx="9" ry="5"/>'
        '<circle class="fish-pass-symbol-eye" cx="5" cy="-1.5" r="1"/>'
        '</g>'
    )


def _branch_label(
    branch,
    x,
    yy,
    anchor,
    debug,
    link_mode,
    width,
    hitbox="",
):
    if branch.kind == "side_stream":
        if branch.label:
            kilometre = (
                f"{branch.junction_km:.1f}–{branch.rejoin_km:.1f} km"
            )
            first, second = _inside_label_parts(
                branch.label, kilometre, anchor
            )
            markup, wrapped = _joined_label_markup(
                first, second, x, anchor, width
            )
        elif not debug:
            return ""
        else:
            markup = escape(
                f"{branch.junction_km:.1f}–{branch.rejoin_km:.1f} km"
            )
            wrapped = False
    else:
        kilometre = f"{branch.junction_km:.1f} km"
        if branch.side_distance_km is not None:
            markup, wrapped = escape(branch.label or ""), False
        elif branch.label:
            first, second = _inside_label_parts(
                branch.label, kilometre, anchor
            )
            markup, wrapped = _joined_label_markup(
                first, second, x, anchor, width
            )
        else:
            markup = escape(kilometre)
            wrapped = False

    parts = [markup]
    if debug:
        parts.append(_debug_trigger(f"debug-card-branch-way-{branch.way_id}"))

    text = (
        f'<text id="branch-label-way-{branch.way_id}" '
        f'class="branch-label branch-label-{branch.kind}'
        f'{" label-wrapped" if wrapped else ""}" x="{x}" y="{yy:.2f}" '
        f'text-anchor="{anchor}">{"".join(parts)}</text>'
    )
    accessible_name = _accessible_object_name(
        branch.kind,
        branch.label,
        BRANCH_TITLES,
    )
    return _waterway_link(
        hitbox + text,
        branch.river_id or branch.wikidata_id,
        link_mode,
        accessible_name,
    )


def _side_route_offset(index, start_y, end_y):
    """Return a compact lane offset for an inner side-network route."""
    visible_span = abs(end_y - start_y)
    base_offset = min(32, max(16, visible_span * 0.35))
    return base_offset + index * 12


def _metro_ports(branch, inner_x, outer_x, y):
    ports = branch.connections or [
        {"km": branch.junction_km, "role": "outlet"},
        {"km": branch.rejoin_km, "role": "inlet"},
    ]
    ys = [y(port["km"]) for port in ports]
    low, high = min(ys), max(ys)
    delta = min(abs(outer_x - inner_x) * metro.SLOPE, (high - low) / 2)
    start_shift = end_shift = delta
    # Keep the spine continuous through the connections of parallel routes.
    for route_start, route_end in _side_route_positions(branch, y):
        for attachment in (route_start, route_end):
            if low <= attachment <= high:
                start_shift = min(start_shift, attachment - low)
                end_shift = min(end_shift, high - attachment)
    start, end = low + start_shift, high - end_shift
    pieces = [f"M {outer_x:.2f} {start:.2f} L {outer_x:.2f} {end:.2f}"]
    geometry = []
    for port in ports:
        yy = y(port["km"])
        role = port.get("role")
        shift = start_shift if role == "outlet" else -end_shift
        outer_y = max(start, min(end, yy + shift))
        pieces.append(f"M {inner_x:.2f} {yy:.2f} L {outer_x:.2f} {outer_y:.2f}")
        geometry.append((port, yy, outer_y))
    # A simple two-port arm has actual joins, rather than three subpaths
    # whose independently capped ends overlap at the diagonal transitions.
    if len(geometry) == 2 and not branch.side_paths and not branch.side_tributaries:
        first, last = sorted(geometry, key=lambda item: item[2])
        if abs(first[2] - start) < 1e-9 and abs(last[2] - end) < 1e-9:
            pieces = [
                f"M {inner_x:.2f} {first[1]:.2f} "
                f"L {outer_x:.2f} {first[2]:.2f} "
                f"L {outer_x:.2f} {last[2]:.2f} "
                f"L {inner_x:.2f} {last[1]:.2f}"
            ]
    return " ".join(pieces), start, end, geometry


def _metro_underground_path(inner_x, outer_x, first_y, last_y, ports, low, high):
    """Clip the actual spine and diagonal connections to a tunnel's y interval."""
    low, high = sorted((low, high))
    segments = [(outer_x, first_y, outer_x, last_y)]
    segments.extend((inner_x, port_y, outer_x, outer_y)
                    for _port, port_y, outer_y in ports)
    if len(ports) == 2:
        first, last = sorted(ports, key=lambda item: item[2])
        if abs(first[2] - first_y) < 1e-9 and abs(last[2] - last_y) < 1e-9:
            segments = [(inner_x, first[1], outer_x, first[2]),
                        (outer_x, first_y, outer_x, last_y),
                        (outer_x, last[2], inner_x, last[1])]
    pieces = []
    previous_end = None
    for x1, y1, x2, y2 in segments:
        if y1 == y2:
            continue
        t1, t2 = sorted(((low - y1) / (y2 - y1), (high - y1) / (y2 - y1)))
        t1, t2 = max(0, t1), min(1, t2)
        if t1 >= t2:
            continue
        start = (x1 + (x2 - x1) * t1, y1 + (y2 - y1) * t1)
        end = (x1 + (x2 - x1) * t2, y1 + (y2 - y1) * t2)
        connected = previous_end is not None and all(
            abs(a - b) < 1e-9 for a, b in zip(previous_end, start))
        if not connected:
            pieces.append(f"M {start[0]:.2f} {start[1]:.2f}")
        pieces.append(f"L {end[0]:.2f} {end[1]:.2f}")
        previous_end = end
    return " ".join(pieces)


def _render_metro_branch_geometry_python(branch, plan):
    sign = plan.branch_signs[branch.way_id]
    spec = plan.metro_labels[("branch", branch.way_id)]
    x, y = plan.x, plan.y
    yy = y(branch.junction_km)
    out = []
    side_stream = branch.kind == "side_stream" and branch.rejoin_km is not None
    if side_stream:
        branch_x = x + sign * plan.layout.branch_length
        path, first_y, last_y, ports = _metro_ports(branch, x, branch_x, y)
    else:
        branch_x = spec.outer_x
        bend_x = x + spec.origin_x
        bend = f" L {bend_x:.2f} {yy:.2f}" if spec.origin_x else ""
        path = f"M {x:.2f} {yy:.2f}{bend} L {branch_x:.2f} {spec.outer_y:.2f}"
        if branch.kind == "waterway_contact":
            opposite_x = 2 * x - branch_x
            opposite_y = 2 * yy - spec.outer_y
            path = (f"M {branch_x:.2f} {spec.outer_y:.2f} "
                    f"L {opposite_x:.2f} {opposite_y:.2f}")
    if branch.underground:
        out.append(f'<path id="underground-branch-way-{branch.way_id}" '
                   f'class="underground-outline underground-branch" d="{path}"/>')
    elif side_stream:
        for index, (start_km, end_km) in enumerate(branch.underground_sections):
            out.append(f'<path id="underground-branch-way-{branch.way_id}-{index}" '
                       f'class="underground-outline underground-branch" '
                       f'd="{_metro_underground_path(x, branch_x, first_y, last_y, ports, y(start_km), y(end_km))}"/>')
    out.append(f'<path id="branch-path-way-{branch.way_id}" '
               f'class="branch branch-{branch.kind} '
               f'{"branch-side-network" if side_stream else ""} '
               f'{"branch-fish-pass" if branch.waterway_type == "fish_pass" else ""}" d="{path}"/>')
    if side_stream:
        for index, (port, port_y, outer_y) in enumerate(ports):
            if port.get("role") not in {"inlet", "outlet"}:
                continue
            points = (x, port_y, branch_x, outer_y) if port["role"] == "outlet" else (
                branch_x, outer_y, x, port_y)
            out.append(_diagonal_flow_indicator(
                *points, 5, f"flow-side-stream-way-{branch.way_id}-port-{index}",
                "flow-indicator-branch flow-indicator-side-stream"))
        direction = _side_stream_spine_direction(branch, {
            port["node_id"]: y(port["km"]) for port in branch.connections
        })
        out.append(_vertical_flow_indicator(
            branch_x, first_y, last_y, direction, 5,
            f"flow-side-stream-way-{branch.way_id}-spine", "flow-indicator-branch"))
    else:
        points = (bend_x, yy, branch_x, spec.outer_y) if metro.is_outgoing(branch) else (
            branch_x, spec.outer_y, bend_x, yy)
        fan_span = max((abs(other.origin_x) for other in plan.metro_labels.values()
                        if other.key[0] == "branch" and other.km == spec.km
                        and other.sign == spec.sign and other.outgoing == spec.outgoing), default=0)
        diagonal_length = math.hypot(branch_x - bend_x, spec.outer_y - yy)
        phase = ((abs(spec.origin_x) if metro.is_outgoing(branch) else
                  -diagonal_length - abs(spec.origin_x)) % 20) if fan_span else 0
        out.append(_diagonal_flow_indicator(
            *points, 5, f"flow-branch-way-{branch.way_id}", "flow-indicator-branch", phase))
        # The final, outermost lane redraws the whole shared bus. Paint its
        # chevrons once, after all shorter bus strokes, so none get covered.
        if spec.origin_x and not any(
                other.key[0] == "branch" and other.km == spec.km
                and other.sign == spec.sign and other.outgoing == spec.outgoing
                and abs(other.origin_x) > abs(spec.origin_x)
                for other in plan.metro_labels.values()):
            start, end = (x, bend_x) if metro.is_outgoing(branch) else (bend_x, x)
            out.append(_diagonal_flow_indicator(
                start, yy, end, yy, 5, f"flow-branch-bus-way-{branch.way_id}",
                "flow-indicator-branch", 0 if metro.is_outgoing(branch) else (-abs(spec.origin_x)) % 20))
        if branch.kind == "waterway_contact":
            out.append(_diagonal_flow_indicator(
                x, yy, opposite_x, opposite_y, 5,
                f"flow-through-way-{branch.way_id}", "flow-indicator-branch"))
    if branch.waterway_type == "fish_pass":
        out.append(_fish_pass_symbol(
            f"fish-pass-symbol-way-{branch.way_id}", branch_x,
            (first_y + last_y) / 2 if side_stream else spec.outer_y,
            "down" if side_stream else _branch_flow_direction(branch.kind, sign)))
    return out


def _render_metro_branch(branch, model, plan, debug, link_mode,
                         show_unnamed_tributaries, show_fish_passes):
    sign = plan.branch_signs[branch.way_id]
    spec = plan.metro_labels[("branch", branch.way_id)]
    x, y, width = plan.x, plan.y, plan.width
    yy = y(branch.junction_km)
    name = _accessible_object_name(branch.kind, branch.label, BRANCH_TITLES)
    out = [f'<g id="branch-way-{branch.way_id}" '
           f'class="branch-object branch-object-{branch.kind} transfer-{branch.transfer_role or "unknown"} metro-branch '
           f'render-side-{"left" if sign < 0 else "right"}" '
           f'data-osm-way-id="{branch.way_id}" '
           + (f'data-osm-relation-id="{branch.relation_id}" ' if branch.relation_id else "")
           + _accessibility_attributes(name) + ">", _accessible_title(name)]
    cards = []
    side_stream = branch.kind == "side_stream" and branch.rejoin_km is not None
    if side_stream:
        branch_x = x + sign * plan.layout.branch_length
        path, first_y, last_y, ports = _metro_ports(branch, x, branch_x, y)
    else:
        branch_x = spec.outer_x
        bend_x = x + spec.origin_x
        bend = f" L {bend_x:.2f} {yy:.2f}" if spec.origin_x else ""
        path = f"M {x:.2f} {yy:.2f}{bend} L {branch_x:.2f} {spec.outer_y:.2f}"
        if branch.kind == "waterway_contact":
            opposite_x = 2 * x - branch_x
            opposite_y = 2 * yy - spec.outer_y
            path = (f"M {branch_x:.2f} {spec.outer_y:.2f} "
                    f"L {opposite_x:.2f} {opposite_y:.2f}")
    out.extend(_render_branch_geometry(branch, plan))
    if branch.label or branch.kind != "side_stream" or debug:
        label_path = f"M {branch_x:.2f} {spec.outer_y:.2f} L {spec.x:.2f} {spec.y:.2f}"
        out.append(_waterway_link(
            _interaction_hitbox(f"branch-hitbox-way-{branch.way_id}", path + " " + label_path, "branch-hitbox")
            + spec.markup(f"branch-label-way-{branch.way_id}", f"branch-label branch-label-{branch.kind}"),
            branch.river_id or branch.wikidata_id, link_mode, name))
    if side_stream:
        details, detail_cards = _render_side_details(
            branch, branch_x, sign, y, width, debug, link_mode,
            show_unnamed_tributaries, show_fish_passes, plan.label_positions,
            metro_labels=plan.metro_labels, label_x_positions=plan.label_x_positions,
            side_event_symbols=plan.side_event_symbols, side_route_geometry=plan.side_route_geometry,
            side_tributary_geometry=plan.side_tributary_geometry,
        )
        out.extend(details)
        cards.extend(detail_cards)
    if debug:
        _, card = _branch_debug_card(branch, width)
        cards.append(card)
        out.append(_debug_trigger(f"debug-card-branch-way-{branch.way_id}"))
    out.append("</g>")
    return out, cards


def _side_route_positions(branch, y):
    if not (branch.side_paths and branch.connections and branch.path_length_km):
        return
    ports = {item["role"]: item["km"] for item in branch.connections
             if item["node_id"] in (branch.path_node_ids[0], branch.path_node_ids[-1])}
    if "outlet" not in ports or "inlet" not in ports:
        return
    outlet, inlet = ports["outlet"], ports["inlet"]
    for route in branch.side_paths:
        yield tuple(y(outlet + (inlet - outlet) * route[key] / branch.path_length_km)
                    for key in ("start_distance_km", "end_distance_km"))


def _render_side_route_geometry_python(branch, branch_x, sign, y, metro_labels=None):
    """Reference inner-route paths, chevrons and lane offsets."""
    output = []
    route_offsets = {}
    for index, (start_y, end_y) in enumerate(_side_route_positions(branch, y)):
        route = branch.side_paths[index]
        route_offset = (metro.side_offset(index, abs(end_y - start_y)) if metro_labels is not None
                        else _side_route_offset(index, start_y, end_y))
        route_offsets[index] = route_offset
        outer_x = branch_x + sign * route_offset
        route_id = f'{branch.way_id}-{index}'
        way_ids = ",".join(str(way_id) for way_id in route["way_ids"])
        if metro_labels is not None:
            route_path, first_y, last_y = metro.side_port_path(
                branch_x, outer_x, start_y, end_y)
            output.append(f'<path id="side-route-{route_id}" '
                          f'class="branch branch-side-stream side-route" '
                          f'data-osm-way-id="{route["way_ids"][0]}" '
                          f'data-osm-way-ids="{way_ids}" d="{route_path}"/>')
            output.append(_diagonal_flow_indicator(
                branch_x, start_y, outer_x, first_y, 5,
                f"flow-side-route-{route_id}-outlet", "flow-indicator-branch"))
            output.append(_diagonal_flow_indicator(
                outer_x, last_y, branch_x, end_y, 5,
                f"flow-side-route-{route_id}-inlet", "flow-indicator-branch"))
        else:
            first_y, last_y = start_y, end_y
            output.append(
                f'<path id="side-route-{route_id}" '
                f'class="branch branch-side-stream side-route" '
                f'data-osm-way-id="{route["way_ids"][0]}" '
                f'data-osm-way-ids="{way_ids}" '
                f'd="M {branch_x:.2f} {start_y:.2f} '
                f'L {outer_x:.2f} {start_y:.2f} '
                f'L {outer_x:.2f} {end_y:.2f} '
                f'L {branch_x:.2f} {end_y:.2f}"/>'
            )
        indicator = _vertical_flow_indicator(
            outer_x, first_y, last_y,
            "down" if end_y > start_y else "up", 5,
            f"flow-side-route-{route_id}",
            "flow-indicator-branch flow-indicator-side-stream",
        )
        if indicator:
            output.append(indicator)
    return output, route_offsets


def _render_side_tributary_geometry_python(child, attachment_x, sign, yy, spec=None):
    """Reference child-branch path and flow arrow, without labels/hitboxes."""
    out = []
    if spec is not None:
        outer_x = spec.outer_x
        path = f"M {attachment_x:.2f} {yy:.2f} L {outer_x:.2f} {spec.outer_y:.2f}"
        out.append(f'<path id="branch-path-way-{child.way_id}" '
                   f'class="branch branch-{child.kind} branch-side-tributary" d="{path}"/>')
        points = (attachment_x, yy, outer_x, spec.outer_y) if metro.is_outgoing(child) else (
            outer_x, spec.outer_y, attachment_x, yy)
        out.append(_diagonal_flow_indicator(*points, 5, f"flow-branch-way-{child.way_id}", "flow-indicator-branch"))
    else:
        outer_x = attachment_x + sign * (58 if child.side_route_index is None else 32)
        out.append(f'<path id="branch-path-way-{child.way_id}" '
                   f'class="branch branch-tributary branch-side-tributary" '
                   f'd="M {outer_x:.2f} {yy:.2f} L {attachment_x:.2f} {yy:.2f}"/>')
        indicator = _horizontal_flow_indicator(outer_x, attachment_x, yy,
            _branch_flow_direction("tributary", sign), 5, f"flow-branch-way-{child.way_id}",
            "flow-indicator-branch flow-indicator-tributary")
        if indicator: out.append(indicator)
    return out


def _render_side_details(branch, branch_x, sign, y, width, debug, link_mode,
                         show_unnamed_tributaries, show_fish_passes,
                         label_positions, metro_labels=None, label_x_positions=None,
                         side_event_symbols=None, side_route_geometry=None, side_tributary_geometry=None):
    """Draw features attached to the side spine, not to the main stem."""
    output = []
    cards = []
    label_x_positions = label_x_positions or {}
    if side_route_geometry is None:
        route_lines, route_offsets = _render_side_route_geometry_python(branch, branch_x, sign, y, metro_labels)
    else:
        route_lines, route_offsets = side_route_geometry[id(branch)]
    output.extend(route_lines)
    for child_index, child in enumerate(branch.side_tributaries):
        if not _branch_is_visible(child, show_unnamed_tributaries, show_fish_passes):
            continue
        yy = y(child.junction_km)
        if child.side_route_index is None:
            attachment_x = branch_x
            tributary_length = 58
        else:
            route_offset = route_offsets.get(
                child.side_route_index,
                32 + child.side_route_index * 18,
            )
            attachment_x = branch_x + sign * route_offset
            tributary_length = 32
        outer_x = attachment_x + sign * tributary_length
        label_x = outer_x + sign * 10
        anchor = "end" if sign < 0 else "start"
        accessible_name = _accessible_object_name(
            child.kind,
            child.label,
            BRANCH_TITLES,
        )
        output.append(
            f'<g id="branch-way-{child.way_id}" '
            f'class="branch-object branch-object-tributary side-tributary" '
            f'data-osm-way-id="{child.way_id}"'
            + (f' data-osm-relation-id="{child.relation_id}"'
               if child.relation_id is not None else "")
            + (f' data-river-id="{escape(child.river_id, quote=True)}"'
               if child.river_id and child.river_id.startswith("R") else
               f' data-wikidata-id="{escape(child.wikidata_id, quote=True)}"'
               if child.wikidata_id else "")
            + " "
            + _accessibility_attributes(
                accessible_name,
                focusable=not (child.river_id or child.wikidata_id) or link_mode == "none",
            )
            + ">"
        )
        output.append(_accessible_title(accessible_name))
        if metro_labels is not None:
            spec = metro_labels[("side_tributary", branch.way_id, child.way_id)]
            outer_x = spec.outer_x
            path = f"M {attachment_x:.2f} {yy:.2f} L {outer_x:.2f} {spec.outer_y:.2f}"
            output.extend(_render_side_tributary_geometry_python(child, attachment_x, sign, yy, spec)
                          if side_tributary_geometry is None else side_tributary_geometry[(id(branch), child_index)])
            output.append(_waterway_link(
                _interaction_hitbox(f"branch-hitbox-way-{child.way_id}", path, "branch-hitbox")
                + spec.markup(f"branch-label-way-{child.way_id}", "branch-label branch-side-tributary"),
                child.river_id or child.wikidata_id, link_mode, accessible_name))
            if debug:
                _, card = _branch_debug_card(child, width)
                cards.append(card)
                output.append(_debug_trigger(f"debug-card-branch-way-{child.way_id}"))
            output.append("</g>")
            continue
        output.extend(_render_side_tributary_geometry_python(child, attachment_x, sign, yy)
                      if side_tributary_geometry is None else side_tributary_geometry[(id(branch), child_index)])
        label_y = label_positions.get(("side_tributary", branch.way_id, child.way_id), yy + 5)
        leader = _label_leader(
            f"branch-label-leader-way-{child.way_id}", outer_x, yy,
            label_x - sign * 4, label_y - 5, "branch-label-leader",
        )
        if leader:
            output.append(leader)
        hitbox = _interaction_hitbox(
            f"branch-hitbox-way-{child.way_id}",
            f"M {attachment_x:.2f} {yy:.2f} "
            f"L {outer_x:.2f} {yy:.2f} "
            f"L {label_x:.2f} {label_y - 5:.2f}",
            "branch-hitbox",
        )
        output.append(_branch_label(
            child,
            label_x,
            label_y,
            anchor,
            debug,
            link_mode,
            width,
            hitbox,
        ))
        output.append("</g>")
        if debug:
            _card_id, card = _branch_debug_card(child, width)
            cards.append(card)

    for event_index, event in enumerate(branch.side_events):
        if event.kind == "fish_pass" and not show_fish_passes:
            continue
        yy = y(event.km)
        if event.side_route_index is None:
            attachment_x = branch_x
        else:
            route_offset = route_offsets.get(
                event.side_route_index,
                32 + event.side_route_index * 18,
            )
            attachment_x = branch_x + sign * route_offset
        object_type, osm_id = _event_identity(event)
        slug = _event_slug(event)
        output.append(
            f'<g id="event-{slug}" '
            f'class="event event-object event-object-{event.kind} side-event" '
            f'data-osm-{object_type}-id="{osm_id}">'
        )
        output.append(_accessible_title(EVENT_TITLES.get(event.kind, event.kind)))
        output.append(_event_symbol(event, attachment_x, yy) if side_event_symbols is None
                      else side_event_symbols[(id(branch), event_index)])
        label = (event.label or "").strip()
        label_parts = [escape(label)] if label else []
        if debug:
            card_id, card = _event_debug_card(event, width)
            label_parts.append(_debug_trigger(card_id))
            cards.append(card)
        if not label_parts:
            output.append("</g>")
            continue
        label_x = label_x_positions.get(("side_event", branch.way_id, object_type, osm_id),
                                        attachment_x + sign * 18)
        label_y = label_positions.get(
            ("side_event", branch.way_id, object_type, osm_id), yy + 5,
        )
        leader = _label_leader(
            f"event-label-leader-{slug}", attachment_x + sign * 10, yy,
            label_x - sign * 4, label_y - 5, "event-label-leader",
        )
        if leader:
            output.append(leader)
        output.append(
            _interaction_hitbox(
                f"event-hitbox-{slug}",
                f"M {attachment_x:.2f} {yy:.2f} "
                f"L {label_x:.2f} {label_y - 5:.2f}",
                "event-hitbox",
            )
        )
        output.append(
            f'<text id="event-label-{slug}" class="event-label side-event-label" '
            f'x="{label_x:.2f}" y="{label_y:.2f}" '
            f'text-anchor="{("end" if sign < 0 else "start")}">'
            f'{"".join(label_parts)}</text>'
        )
        output.append("</g>")
    return output, cards


def _spread_label_positions(items, minimum_gap, low, high):
    """Spread label baselines on one side while keeping anchors unchanged."""
    if not items:
        return {}
    ordered = sorted(items, key=lambda item: (item[1], str(item[0])))
    if len(ordered) > 1:
        minimum_gap = min(minimum_gap, (high - low) / (len(ordered) - 1))

    positions = []
    for _key, desired in ordered:
        position = max(low, min(high, desired))
        if positions:
            position = max(position, positions[-1] + minimum_gap)
        positions.append(position)

    if positions[-1] > high:
        overflow = positions[-1] - high
        positions = [position - overflow for position in positions]
    for index in range(len(positions) - 2, -1, -1):
        positions[index] = min(
            positions[index],
            positions[index + 1] - minimum_gap,
        )
    if positions[0] < low:
        shift = low - positions[0]
        positions = [position + shift for position in positions]

    return {
        key: position
        for (key, _desired), position in zip(ordered, positions)
    }


def _choose_label_side(label_candidates, desired_y, preferred_side,
                       allowed_sides=(-1, 1)):
    """Choose the less crowded side near a point label's desired position."""
    scores = {}
    for side in allowed_sides:
        nearby_pressure = sum(
            max(0, 54 - abs(desired_y - candidate_y))
            for _key, candidate_y in label_candidates[side]
        )
        scores[side] = (nearby_pressure, len(label_candidates[side]))
    if len(scores) == 1:
        return next(iter(scores))
    if scores[-1] == scores[1]:
        return preferred_side
    return min(scores, key=scores.get)


def _label_leader(object_id, x1, y1, x2, y2, css_class):
    if abs(y2 - y1) < 0.5:
        return ""
    return (
        f'<path id="{object_id}" class="label-leader {css_class}" '
        f'd="M {x1:.2f} {y1:.2f} L {x2:.2f} {y2:.2f}"/>'
    )


def _branch_is_visible(
    branch,
    show_unnamed_tributaries=False,
    show_fish_passes=False,
):
    """Keep optional minor waterways in the model, but hide them by default."""
    if getattr(branch, "waterway_type", None) == "fish_pass":
        return show_fish_passes
    if branch.kind == "tributary" and not branch.label:
        return show_unnamed_tributaries
    return True


def _passage_display_range(passage):
    if _unnamed_water_area(passage.kind, passage.label):
        midpoint = (passage.downstream_km + passage.upstream_km) / 2
        return midpoint, midpoint
    return passage.downstream_km, passage.upstream_km


def _main_stem_anchor_kms(model, visible_branches, visible_events,
                          show_unnamed_tributaries, show_fish_passes):
    """Return every distinct position that is visibly anchored to the stem."""
    anchors = {0.0, model.main_length_km}
    anchors.update(event.km for event in visible_events)
    for passage in model.passages:
        anchors.update(_passage_display_range(passage))
    for branch in visible_branches:
        anchors.add(branch.junction_km)
        anchors.update(child.junction_km for child in branch.side_tributaries
                       if _branch_is_visible(child, show_unnamed_tributaries,
                                             show_fish_passes))
        anchors.update(event.km for event in branch.side_events
                       if show_fish_passes or event.kind != "fish_pass")
        if branch.rejoin_km is not None:
            anchors.add(branch.rejoin_km)
        anchors.update(
            connection["km"]
            for connection in branch.connections
            if connection.get("km") is not None
        )
    return sorted(anchors)


def _passage_debug_card(passage, width):
    card_id = f"debug-card-passage-{passage.object_type}-{passage.osm_id}"
    title = PASSAGE_TITLES.get(passage.kind, passage.kind)
    if passage.label:
        title += f": {passage.label}"
    rows = [
        f"Flusskilometer: {passage.downstream_km:.1f}–{passage.upstream_km:.1f} km",
        _debug_object_link(passage.object_type, passage.osm_id),
        escape(f"Zuordnung: {passage.match_method}"),
    ]
    for node_id in passage.matched_node_ids:
        rows.append(
            _debug_object_link(
                "node",
                node_id,
                f"OSM node {node_id} – Hauptlauftreffer",
            )
        )
    return card_id, _debug_card(card_id, title, rows, width)


def _passage_depth(passage, passages):
    return sum(
        1
        for other in passages
        if other is not passage
        and other.downstream_km <= passage.downstream_km
        and other.upstream_km >= passage.upstream_km
        and (
            other.downstream_km < passage.downstream_km
            or other.upstream_km > passage.upstream_km
        )
    )


def _passage_width(depth):
    return max(34, 74 - depth * 14)


def _passage_placements(model, y):
    """Prepare passage geometry before the global label layout pass."""
    placements = []
    for passage in sorted(
        model.passages,
        key=lambda item: (
            -(item.upstream_km - item.downstream_km),
            item.object_type,
            item.osm_id,
        ),
    ):
        depth = _passage_depth(passage, model.passages)
        downstream, upstream = _passage_display_range(passage)
        top_y = y(upstream)
        bottom_y = y(downstream)
        placements.append(
            {
                "passage": passage,
                "depth": depth,
                "width": _passage_width(depth),
                "top_y": top_y,
                "bottom_y": bottom_y,
                "desired_label_y": (top_y + bottom_y) / 2 + 4,
                "key": (passage.object_type, passage.osm_id),
            }
        )
    return placements


def _passage_blocked_sides(placement, branches, branch_signs):
    """Return sides occupied by branch geometry across a passage."""
    passage = placement["passage"]
    blocked = set()
    for branch in branches:
        branch_kms = [branch.junction_km]
        if branch.rejoin_km is not None:
            branch_kms.append(branch.rejoin_km)
        branch_kms.extend(
            connection["km"]
            for connection in branch.connections
            if connection.get("km") is not None
        )
        branch_low, branch_high = min(branch_kms), max(branch_kms)
        if (
            branch_low <= passage.upstream_km
            and branch_high >= passage.downstream_km
        ):
            blocked.add(branch_signs[branch.way_id])
    return blocked


def _water_area_event(x, y, *, shape_id=None):
    identity = f' id="{shape_id}"' if shape_id else ""
    return (f'<g{identity} class="event-symbol event-waterbody" transform="translate({x:.2f} {y:.2f})">'
            '<circle class="symbol-backdrop" r="12"/>'
            f'<path class="symbol-water" d="{WATERBODY_EVENT_PATH}"/></g>')


def _passage_shape_python(placement, x):
    """Reference SVG surface for one already planned passage."""
    passage = placement["passage"]
    top, bottom = placement["top_y"], placement["bottom_y"]
    if _unnamed_water_area(passage.kind, passage.label):
        symbol = _water_area_event(x, (top + bottom) / 2)
        return f'<g class="passage-event">{symbol}</g>'
    height = max(1, bottom - top)
    width = placement["width"]
    return (f'<rect class="passage-shape passage-shape-{passage.kind}" '
            f'x="{x - width / 2:.2f}" y="{placement["top_y"]:.2f}" '
            f'width="{width:.2f}" height="{height:.2f}" '
            f'rx="{min(18, height / 2):.2f}"/>')


def _passage_interaction_python(placement, x, sign, label_x, label_y):
    """Reference leader and pointer target for a final passage label."""
    passage = placement["passage"]
    if _unnamed_water_area(passage.kind, passage.label):
        return "", ""
    start_x = x + sign * placement["width"] / 2
    middle_y = (placement["top_y"] + placement["bottom_y"]) / 2
    leader = _label_leader(
        f"passage-label-leader-{passage.object_type}-{passage.osm_id}",
        start_x, middle_y, label_x - sign * 4, label_y - 4, "passage-label-leader")
    hitbox = _interaction_hitbox(
        f"passage-hitbox-{passage.object_type}-{passage.osm_id}",
        f"M {start_x:.2f} {middle_y:.2f} L {label_x:.2f} {label_y - 4:.2f}", "passage-hitbox")
    return leader, hitbox


def _passage_interactions_python(plan):
    result = []
    for p in plan.passage_placements:
        key = ("passage", p["key"])
        sign = plan.flexible_label_sides[key]
        offset = p.get("label_offset", p["width"] / 2 + 12)
        lx = plan.label_x_positions.get(key, plan.x + sign * offset)
        ly = plan.label_positions.get(key, p["desired_label_y"])
        result.append(_passage_interaction_python(p, plan.x, sign, lx, ly))
    return tuple(result)


def _passage_label_python(passage, label_x, label_y, sign, debug):
    """Reference visible passage text, including its optional debug trigger."""
    unnamed = _unnamed_water_area(passage.kind, passage.label)
    if unnamed and not debug:
        return ""
    label = "" if unnamed else (passage.label or PASSAGE_TITLES.get(passage.kind, passage.kind))
    parts = [escape(label)]
    if debug:
        parts.append(_debug_trigger(f"debug-card-passage-{passage.object_type}-{passage.osm_id}"))
    anchor = "start" if sign > 0 else "end"
    return (f'<text id="passage-label-{passage.object_type}-{passage.osm_id}" '
            f'class="passage-label passage-label-{passage.kind}" '
            f'x="{label_x:.2f}" y="{label_y:.2f}" text-anchor="{anchor}">'
            f'{"".join(parts)}</text>')


def _passage_labels_python(plan, debug):
    labels = []
    for p in plan.passage_placements:
        key = ("passage", p["key"])
        sign = plan.flexible_label_sides[key]
        offset = p.get("label_offset", p["width"] / 2 + 12)
        lx = plan.label_x_positions.get(key, plan.x + sign * offset)
        ly = plan.label_positions.get(key, p["desired_label_y"])
        labels.append(_passage_label_python(p["passage"], lx, ly, sign, debug))
    return tuple(labels)


def _passage_container_python(placement, sign):
    """Reference container and accessible title for one final placement."""
    passage = placement["passage"]
    name = _accessible_object_name(passage.kind, passage.label, PASSAGE_TITLES)
    side = "right" if sign > 0 else "left"
    opening = (f'<g id="passage-{passage.object_type}-{passage.osm_id}" '
               f'class="passage passage-{passage.kind} passage-depth-{placement["depth"]} '
               f'render-side-{side}" '
               f'data-osm-{passage.object_type}-id="{passage.osm_id}" '
               f'{_accessibility_attributes(name)}>')
    return opening, _accessible_title(name), "</g>"


def _passage_containers_python(plan):
    return tuple(_passage_container_python(p, plan.flexible_label_sides[("passage", p["key"])])
                 for p in plan.passage_placements)


def _render_passages(placements, label_sides, label_positions, x, debug, width,
                     label_x_positions=None, passage_shapes=None, passage_interactions=None, passage_labels=None, passage_containers=None):
    areas = []
    events = []
    cards = []
    label_x_positions = label_x_positions or {}
    for placement_index, placement in enumerate(placements):
        passage = placement["passage"]
        passage_width = placement["width"]
        key = placement["key"]
        sign = label_sides[("passage", key)]
        if debug:
            _card_id, card = _passage_debug_card(passage, width)
            cards.append(card)
        label_offset = placement.get("label_offset", passage_width / 2 + 12)
        label_x = label_x_positions.get(("passage", key), x + sign * label_offset)
        label_y = label_positions.get(
            ("passage", key),
            placement["desired_label_y"],
        )
        opening, title, closing = (_passage_container_python(placement, sign)
                                   if passage_containers is None else passage_containers[placement_index])
        leader, hitbox = (_passage_interaction_python(placement, x, sign, label_x, label_y)
                          if passage_interactions is None else passage_interactions[placement_index])
        layer = events if _unnamed_water_area(passage.kind, passage.label) else areas
        layer.extend(
            [
                opening,
                title,
                _passage_shape_python(placement, x) if passage_shapes is None else passage_shapes[placement_index],
                leader,
                hitbox,
                _passage_label_python(passage, label_x, label_y, sign, debug)
                if passage_labels is None else passage_labels[placement_index],
                closing,
            ]
        )
    return areas, events, cards


def _proportional_plot(model, visible_branches, visible_events):
    event_count = len(visible_events) + sum(
        _unnamed_water_area(passage.kind, passage.label) for passage in model.passages
    )
    return max(900, 300 + event_count * 34 + len(visible_branches) * 16)


def _vertical_geometry(model, visible_branches, visible_events, top, vertical_scale,
                       show_unnamed_tributaries, show_fish_passes):
    if vertical_scale not in VERTICAL_SCALE_MODES:
        choices = ", ".join(VERTICAL_SCALE_MODES)
        raise ValueError(
            f"Unbekannte vertikale Skalierung {vertical_scale!r}; verfügbar: {choices}"
        )

    anchors = _main_stem_anchor_kms(
        model, visible_branches, visible_events,
        show_unnamed_tributaries, show_fish_passes,
    )
    if vertical_scale == "proportional":
        plot = _proportional_plot(model, visible_branches, visible_events)
        max_km = max(model.main_length_km, 0.001)

        def y(km):
            return top + plot * (1 - km / max_km)

        return plot, y

    plot = max(300, (len(anchors) - 1) * UNIFORM_POINT_GAP)
    if len(anchors) == 1:

        def y(_km):
            return top + plot / 2

        return plot, y

    rank_by_km = {km: index for index, km in enumerate(anchors)}
    last_rank = len(anchors) - 1

    def y(km):
        if km in rank_by_km:
            rank = rank_by_km[km]
        else:
            upper = min(max(bisect_left(anchors, km), 1), last_rank)
            lower = upper - 1
            rank = lower + (km - anchors[lower]) / (anchors[upper] - anchors[lower])
        return top + plot * (1 - rank / last_rank)

    return plot, y


def _horizontal_flow_indicator(
    x1,
    x2,
    yy,
    direction,
    line_width,
    object_id,
    css_classes,
):
    if direction not in {"left", "right"}:
        return ""

    low, high = sorted((x1, x2))
    start, end = (low, high) if direction == "right" else (high, low)
    return _diagonal_flow_indicator(
        start, yy, end, yy, line_width, object_id,
        f"flow-indicator-horizontal flow-{direction} {css_classes}",
    )


def _vertical_flow_indicator(
    xx,
    y1,
    y2,
    direction,
    line_width,
    object_id,
    css_classes,
):
    if direction not in {"up", "down"}:
        return ""

    low, high = sorted((y1, y2))
    start, end = (low, high) if direction == "down" else (high, low)
    return _diagonal_flow_indicator(
        xx, start, xx, end, line_width, object_id,
        f"flow-indicator-vertical flow-{direction} {css_classes}",
    )


def _diagonal_flow_indicator(
    x1, y1, x2, y2, line_width, object_id, css_classes, phase=0,
):
    """Paint contained Chevron bands, avoiding independently sheared halves."""
    length = math.hypot(x2 - x1, y2 - y1)
    if length <= 0:
        return ""
    angle = math.degrees(math.atan2(y2 - y1, x2 - x1))
    half = line_width / 2
    tip = half * math.tan(math.radians(FLOW_CHEVRON_ANGLE))
    clip_id = f"{object_id}-clip"
    bands = []
    for index in range(-1, math.ceil(length / 20) + 1):
        position = index * 20 + 8 - phase
        points = ((position, -half), (position + tip, 0), (position, half),
                  (position + 4, half), (position + tip + 4, 0), (position + 4, -half))
        coordinates = " ".join(f"{px:.2f},{py:.2f}" for px, py in points)
        bands.append(f'<polygon class="flow-chevron" points="{coordinates}"/>')
    return (
        f'<g class="flow-indicator-transform" '
        f'transform="translate({x1:.2f} {y1:.2f}) rotate({angle:.4f})">'
        f'<g id="{object_id}" class="flow-indicator {css_classes} flow-indicator-diagonal">'
        f'<clipPath id="{clip_id}"><rect x="0" y="{-half:.2f}" '
        f'width="{length:.2f}" height="{line_width:.2f}"/></clipPath>'
        f'<g clip-path="url(#{clip_id})">{"".join(bands)}</g></g></g>'
    )


def _branch_flow_direction(kind, rendered_sign):
    """Return direction on the schematic horizontal branch.

    Classification comes from OSM Way direction. Once a branch is placed on a
    schematic side, a tributary always flows toward the main stem and a
    distributary always flows away from it. This also works for branches whose
    geographic side could not be determined and which therefore use the
    renderer's fallback side.
    """
    if kind in {"tributary", "waterway_contact"}:
        return "right" if rendered_sign < 0 else "left"
    if kind == "distributary":
        return "left" if rendered_sign < 0 else "right"
    return None


def _side_stream_connection_direction(role, rendered_sign):
    """Return the schematic flow direction for a side-network port."""
    if role == "outlet":
        return "left" if rendered_sign < 0 else "right"
    if role == "inlet":
        return "right" if rendered_sign < 0 else "left"
    return None


def _side_stream_spine_direction(branch, connection_ys_by_node):
    """Follow the representative directed OSM path on the vertical spine."""
    if len(branch.path_node_ids) < 2:
        return None
    start_y = connection_ys_by_node.get(branch.path_node_ids[0])
    end_y = connection_ys_by_node.get(branch.path_node_ids[-1])
    if start_y is None or end_y is None or start_y == end_y:
        return None
    return "down" if end_y > start_y else "up"


def _receiver_flow_direction(receiver):
    # _receiver_bank() derives the bank from the receiving Way's OSM direction:
    # left bank means the receiving water flows left-to-right in our schematic,
    # right bank means right-to-left.
    if receiver.bank == "left":
        return "right"
    if receiver.bank == "right":
        return "left"
    return None


def _is_mouth_receiver_branch(model, branch):
    receiver = model.mouth_receiver
    return bool(
        receiver and receiver.object_type == "way"
        and branch.kind == "transfer" and branch.transfer_role == "source"
        and branch.junction_node_id == model.mouth_node_id
        and branch.path_node_ids and branch.path_node_ids[0] == model.mouth_node_id
        and receiver.osm_id in (branch.way_ids or [branch.way_id])
    )


def _is_source_continuation_branch(model, branch):
    donor = model.source_donor
    return bool(donor and donor.connection_kind == "continuation"
                and donor.object_type == "way"
                and branch.junction_node_id == model.source_node_id
                and donor.osm_id in (branch.way_ids or [branch.way_id]))


def _mouth_receiver_link_id(model):
    """Keep the identity of the receiver branch suppressed from the diagram."""
    receiver = model.mouth_receiver
    if receiver is None:
        return None
    if receiver.wikidata_id or receiver.river_id:
        return receiver.wikidata_id or receiver.river_id
    identities = {
        branch.river_id or branch.wikidata_id
        for branch in model.branches
        if _is_mouth_receiver_branch(model, branch)
        and (branch.river_id or branch.wikidata_id)
    }
    # Never infer a target from a name or invent an ID for a partial Way.
    return next(iter(identities)) if len(identities) == 1 else None




class _TerminalGeometryCapture(dict):
    pass


def _terminal_piece(geometry, key, factory):
    if geometry is None:
        return factory()
    if isinstance(geometry, _TerminalGeometryCapture):
        geometry[key] = factory()
    return geometry[key]


def _terminal_geometry_python(model, plan):
    geometry = _TerminalGeometryCapture({key: "" for key in _terminal_geometry_keys(model)})
    args = dict(terminal_geometry=geometry)
    x, y, half = plan.x, plan.y, plan.layout.mouth_receiver_half_width
    _render_mouth_receiver(model, x, y(0), False, half, 'none', diagonal=plan.layout.diagonal, **args)
    _render_source_waterbody(model, x, y(model.main_length_km), half, 'none', **args)
    _render_source_donor(model, x, y(model.main_length_km), half, 'none', diagonal=plan.layout.diagonal,
                         angle=metro.source_donor_angle(model, plan.visible_branches, half), **args)
    _render_source_formation(model, x, y(model.main_length_km), plan.layout.branch_length + 35,
                             'none', diagonal=plan.layout.diagonal, **args)
    return dict(geometry)




def _render_mouth_co_inflow(branch, x, mouth_y, half_width, sign, link_mode, diagonal=False, terminal_geometry=None):
    start_x, start_y = x - sign * half_width, mouth_y - (half_width * metro.SLOPE if diagonal else 36)
    name = "Zufluss: " + branch.label
    content = (
        f'<g id="mouth-co-inflow-way-{branch.way_id}" class="mouth-co-inflow" '
        f'data-osm-way-id="{branch.way_id}">'
        + _accessible_title(name)
        + _terminal_piece(terminal_geometry, "mouth-co-inflow-path", lambda: f'<path id="mouth-co-inflow-path-way-{branch.way_id}" class="branch source-branch" '
        f'd="M {start_x:.2f} {start_y:.2f} L {x:.2f} {mouth_y:.2f}"/>')
        + _terminal_piece(terminal_geometry, "flow-mouth-co-inflow", lambda: _diagonal_flow_indicator(start_x, start_y, x, mouth_y, 5,
            f"flow-mouth-co-inflow-way-{branch.way_id}", "flow-indicator-branch"))
        + f'<text class="source-branch-label" x="{start_x:.2f}" y="{start_y - 11:.2f}" '
        f'text-anchor="middle">{escape(branch.label)}</text></g>'
    )
    if diagonal:
        spec = metro.MetroLabel(("mouth_inflow",), 0, -sign, 0, half_width, False, [branch.label])
        spec.position()
        metro.finalize([spec], x, lambda km: mouth_y)
        old_label = (f'<text class="source-branch-label" x="{start_x:.2f}" y="{start_y - 11:.2f}" '
                     f'text-anchor="middle">{escape(branch.label)}</text>')
        content = content.replace(old_label, spec.markup("mouth-co-inflow-label", "branch-label"))
    return _waterway_link(content, branch.river_id or branch.wikidata_id, link_mode, name)


def _render_mouth_receiver(
    model,
    x,
    mouth_y,
    debug,
    half_width,
    waterway_link_mode,
    diagonal=False,
    terminal_geometry=None,
    continuation_label_position=None,
):
    receiver = model.mouth_receiver
    if receiver is None:
        return []

    # A terminal lake passage already draws this exact receiving water area.
    # Keep the model's receiver metadata, but avoid a second shape and label.
    if receiver.kind in AREA_RECEIVERS and any(
        passage.object_type == receiver.object_type
        and passage.osm_id == receiver.osm_id
        and passage.downstream_node_id == model.mouth_node_id
        and passage.downstream_km == 0
        for passage in model.passages
    ):
        return []

    link_id = _mouth_receiver_link_id(model)
    if receiver.connection_kind == "continuation":
        name = "Fortsetzung: " + (receiver.name or "Gewässer")
        end_y = mouth_y + 36
        label_x, label_y = continuation_label_position or (x + 20, end_y + 2)
        label_sign = -1 if label_x < x else 1
        label_anchor = "end" if label_sign < 0 else "start"
        leader = (_label_leader("mouth-receiver-label-leader", x, end_y,
                  label_x - label_sign * 4, label_y - 5, "receiver-label-leader")
                  if abs(label_y - (end_y + 2)) > .5 else "")
        content = (
            f'<g id="mouth-receiver-{receiver.object_type}-{receiver.osm_id}" '
            f'class="mouth-receiver receiver-continuation" '
            f'data-osm-{receiver.object_type}-id="{receiver.osm_id}" '
            f'{_accessibility_attributes(name, focusable=not link_id or waterway_link_mode == "none")}>'
            + _accessible_title(name)
            + _terminal_piece(terminal_geometry, 'mouth-receiver-line', lambda: f'<path id="mouth-receiver-line" class="mouth-receiver-line" '
              f'd="M {x:.2f} {mouth_y:.2f} L {x:.2f} {end_y:.2f}"/>')
            + _terminal_piece(terminal_geometry, "flow-mouth-receiver", lambda: _diagonal_flow_indicator(x, mouth_y, x, end_y, 8,
                                      "flow-mouth-receiver", "flow-indicator-mouth-receiver"))
            + _interaction_hitbox("mouth-receiver-hitbox",
                                  f"M {x:.2f} {mouth_y:.2f} L {x:.2f} {end_y:.2f} "
                                  f"L {label_x:.2f} {label_y:.2f}", "receiver-hitbox")
            + leader
            + (f'<text id="mouth-receiver-label" class="mouth-receiver-label" '
               f'x="{label_x:.2f}" y="{label_y:.2f}" '
               f'text-anchor="{label_anchor}">{escape(receiver.name)}</text>' if receiver.name else "")
            + '</g>'
        )
        return [_waterway_link(content, link_id, waterway_link_mode, name)]
    co_inflow = _mouth_confluence_branch(model)
    sign = -1 if _receiver_flow_direction(receiver) == "left" else 1
    object_id = f"mouth-receiver-{receiver.object_type}-{receiver.osm_id}"
    kind = receiver.kind or "unknown"
    accessible_name = _accessible_object_name(kind, receiver.name, RECEIVER_TITLES)
    classes = f"mouth-receiver receiver-{kind}"
    if receiver.bank:
        classes += f" receiver-bank-{receiver.bank}"
    out = [
        f'<g id="{object_id}" class="{classes}" '
        f'data-osm-{receiver.object_type}-id="{receiver.osm_id}" '
        f'{_accessibility_attributes(accessible_name, focusable=not link_id or waterway_link_mode == "none")}>',
        _accessible_title(accessible_name),
    ]

    if kind in AREA_RECEIVERS:
        out.append(
            _terminal_piece(terminal_geometry, 'mouth-receiver-shape',
                            lambda: _terminal_waterbody_shape(receiver, x, mouth_y, half_width, source=False))
        )
    else:
        if diagonal:
            end_x, end_y = x + sign * half_width, mouth_y + half_width * metro.SLOPE
            start_x, start_y = (x, mouth_y) if co_inflow else (
                x - sign * half_width, mouth_y - half_width * metro.SLOPE)
            out.append(_terminal_piece(terminal_geometry, 'mouth-receiver-line', lambda: f'<path id="mouth-receiver-line" class="mouth-receiver-line" '
                       f'd="M {start_x:.2f} {start_y:.2f} L {end_x:.2f} {end_y:.2f}"/>'))
            if _receiver_flow_direction(receiver) is not None or co_inflow:
                out.append(_terminal_piece(terminal_geometry, "flow-mouth-receiver", lambda: _diagonal_flow_indicator(
                    start_x, start_y, end_x, end_y, 8, "flow-mouth-receiver",
                    "flow-indicator-mouth-receiver")))
        elif co_inflow:
            end_x, end_y = x + sign * half_width, mouth_y + 32
            out.append(
                _terminal_piece(terminal_geometry, 'mouth-receiver-line', lambda: f'<path id="mouth-receiver-line" class="mouth-receiver-line" '
                f'd="M {x:.2f} {mouth_y:.2f} L {end_x:.2f} {end_y:.2f}"/>')
            )
            out.append(_terminal_piece(terminal_geometry, "flow-mouth-receiver", lambda: _diagonal_flow_indicator(
                x, mouth_y, end_x, end_y, 8, "flow-mouth-receiver",
                "flow-indicator-mouth-receiver",
            )))
        else:
            x1, x2 = x - half_width, x + half_width
            out.append(
                _terminal_piece(terminal_geometry, 'mouth-receiver-line', lambda: f'<line id="mouth-receiver-line" class="mouth-receiver-line" '
                f'x1="{x1}" y1="{mouth_y:.2f}" x2="{x2}" y2="{mouth_y:.2f}"/>')
            )
            direction = _receiver_flow_direction(receiver)
            indicator = _terminal_piece(terminal_geometry, "flow-mouth-receiver", lambda: _horizontal_flow_indicator(
                x1,
                x2,
                mouth_y,
                direction,
                8,
                "flow-mouth-receiver",
                "flow-indicator-mouth-receiver",
            ))
            if indicator:
                out.append(indicator)
    
    if receiver.name:
        out.append(
            _interaction_hitbox(
                "mouth-receiver-hitbox",
                f"M {x - half_width:.2f} {mouth_y:.2f} "
                f"L {x + half_width:.2f} {mouth_y:.2f} "
                f"M {x:.2f} {mouth_y:.2f} L {x:.2f} {mouth_y + 43:.2f}",
                "receiver-hitbox",
            )
        )
        out.append(
            f'<text id="mouth-receiver-label" class="mouth-receiver-label" '
            f'x="{x + sign * half_width / 2 if co_inflow else x}" '
            f'y="{mouth_y + 58 if co_inflow else mouth_y + 48:.2f}" '
            f'text-anchor="middle">{escape(receiver.name)}</text>'
        )
    if diagonal and receiver.name and kind not in AREA_RECEIVERS:
        spec = metro.MetroLabel(("receiver",), 0, sign, 0, half_width, True, [receiver.name], line_width=8)
        spec.position()
        metro.finalize([spec], x, lambda km: mouth_y)
        out[-1] = spec.markup("mouth-receiver-label", "mouth-receiver-label")
        out[-2] = _interaction_hitbox(
            "mouth-receiver-hitbox",
            f"M {start_x:.2f} {start_y:.2f} L {end_x:.2f} {end_y:.2f} "
            f"L {spec.x:.2f} {spec.y:.2f}", "receiver-hitbox",
        )
    out.append("</g>")
    return ([
        _render_mouth_co_inflow(co_inflow, x, mouth_y, half_width, sign, waterway_link_mode, diagonal, terminal_geometry=terminal_geometry)
    ] if co_inflow else []) + [
        _waterway_link(
            "".join(out),
            link_id,
            waterway_link_mode,
            accessible_name,
        )
    ]


def _terminal_waterbody_arc(x, terminal_y, half_width, *, source):
    """Mirror the same waterbody rim at either end of the main stem."""
    rim_y = terminal_y - 16 if source else terminal_y + 16
    sweep = 0 if source else 1
    return (f"M {x - half_width} {rim_y:.2f} "
            f"A {half_width} 16 0 0 {sweep} {x + half_width} {rim_y:.2f}")


def _terminal_waterbody_shape(waterbody, x, terminal_y, half_width, *, source):
    shape_id = "source-waterbody-shape" if source else "mouth-receiver-shape"
    if _unnamed_water_area(waterbody.kind, waterbody.name):
        return _water_area_event(x, terminal_y + (0 if source else 17), shape_id=shape_id)
    path = _terminal_waterbody_arc(x, terminal_y, half_width, source=source)
    return f'<path id="{shape_id}" class="{shape_id} receiver-area" d="{path}"/>'


def _render_source_waterbody(model, x, source_y, half_width, waterway_link_mode, terminal_geometry=None):
    waterbody = model.source_waterbody
    if waterbody is None:
        return []

    object_id = f"source-waterbody-{waterbody.object_type}-{waterbody.osm_id}"
    kind = waterbody.kind or "unknown"
    accessible_name = _accessible_object_name(kind, waterbody.name, RECEIVER_TITLES)
    rim_y = source_y - 16
    out = [
        f'<g id="{object_id}" class="source-waterbody receiver-{kind}" '
        f'data-osm-{waterbody.object_type}-id="{waterbody.osm_id}" '
        f'{_accessibility_attributes(accessible_name, focusable=not waterbody.wikidata_id or waterway_link_mode == "none")}>',
        _accessible_title(accessible_name),
        _terminal_piece(terminal_geometry, 'source-waterbody-shape',
                        lambda: _terminal_waterbody_shape(waterbody, x, source_y, half_width, source=True)),
    ]
    if waterbody.name:
        out.append(
            _interaction_hitbox(
                "source-waterbody-hitbox",
                f"M {x - half_width:.2f} {rim_y:.2f} "
                f"L {x + half_width:.2f} {rim_y:.2f} "
                f"M {x:.2f} {rim_y:.2f} L {x:.2f} {source_y - 32:.2f}",
                "receiver-hitbox",
            )
        )
        out.append(
            f'<text id="source-waterbody-label" class="source-waterbody-label" '
            f'x="{x}" y="{source_y - 27:.2f}" text-anchor="middle">'
            f'{escape(waterbody.name)}</text>'
        )
    out.append("</g>")
    return [
        _waterway_link(
            "".join(out),
            waterbody.wikidata_id,
            waterway_link_mode,
            accessible_name,
        )
    ]


def _source_donor_metro_label(donor, half_width, angle=metro.ANGLE):
    sign = 1 if donor.flow_direction == "left" else -1
    spec = metro.MetroLabel(("donor",), 0, sign, 0, half_width, False,
                           [donor.name or "Quellfluss"], line_width=8, angle=-sign * angle)
    spec.position()
    return spec


def _render_source_donor(model, x, source_y, half_width, link_mode, terminal_geometry=None, diagonal=False, angle=metro.ANGLE):
    donor = model.source_donor
    if donor is None:
        return []
    if donor.connection_kind == "continuation":
        label = f"{donor.name or 'Quellgewässer'} — {model.main_length_km:.1f} km"
        link_id = donor.wikidata_id or donor.river_id
        start_y = source_y - 36
        name = "Fortsetzung aus: " + (donor.name or "Quellgewässer")
        content = (
            f'<g id="source-donor-{donor.object_type}-{donor.osm_id}" '
            f'class="source-donor source-continuation" '
            f'data-osm-{donor.object_type}-id="{donor.osm_id}" '
            f'{_accessibility_attributes(name, focusable=not link_id or link_mode == "none")}>'
            + _accessible_title(name)
            + _terminal_piece(terminal_geometry, 'source-donor-line', lambda: f'<path id="source-donor-line" class="mouth-receiver-line source-donor-line" '
              f'd="M {x:.2f} {start_y:.2f} L {x:.2f} {source_y:.2f}"/>')
            + _terminal_piece(terminal_geometry, "flow-source-donor", lambda: _diagonal_flow_indicator(x, start_y, x, source_y, 8,
                                      "flow-source-donor", "flow-indicator-source-donor"))
            + _interaction_hitbox("source-donor-hitbox",
                                  f"M {x:.2f} {start_y:.2f} L {x:.2f} {source_y:.2f} "
                                  f"L {x + 20:.2f} {source_y - 12:.2f}", "receiver-hitbox")
            + f'<text id="source-donor-label" class="mouth-receiver-label source-donor-label" '
              f'x="{x + 20:.2f}" y="{source_y - 12:.2f}" '
              f'text-anchor="start">{escape(label)}</text></g>'
        )
        return [_waterway_link(content, link_id, link_mode, name)]
    accessible_name = f"Quellfluss: {donor.name}" if donor.name else "Quellfluss"
    if diagonal:
        sign = -1 if donor.flow_direction == "left" else 1
        rise = half_width * math.tan(math.radians(angle))
        start_x, start_y = x - sign * half_width, source_y - rise
        end_x, end_y = x + sign * half_width, source_y + rise
        spec = _source_donor_metro_label(donor, half_width, angle)
        metro.finalize([spec], x, lambda km: source_y)
        content = (
            f'<g id="source-donor-{donor.object_type}-{donor.osm_id}" '
            f'class="source-donor receiver-{escape(donor.kind or "river", quote=True)}" '
            f'data-osm-{donor.object_type}-id="{donor.osm_id}" '
            f'{_accessibility_attributes(accessible_name, focusable=not donor.wikidata_id or link_mode == "none")}>'
            + _accessible_title(accessible_name)
            + _terminal_piece(terminal_geometry, "source-donor-line", lambda:
                f'<path id="source-donor-line" class="mouth-receiver-line source-donor-line" '
                f'd="M {start_x:.2f} {start_y:.2f} L {end_x:.2f} {end_y:.2f}"/>')
            + _terminal_piece(terminal_geometry, "flow-source-donor", lambda:
                _diagonal_flow_indicator(start_x, start_y, end_x, end_y, 8,
                    "flow-source-donor", "flow-indicator-source-donor") if donor.flow_direction in {"left", "right"} else "")
            + _interaction_hitbox("source-donor-hitbox",
                f"M {start_x:.2f} {start_y:.2f} L {end_x:.2f} {end_y:.2f} "
                f"M {start_x:.2f} {start_y:.2f} L {spec.x:.2f} {spec.y:.2f}", "receiver-hitbox")
            + spec.markup("source-donor-label", "mouth-receiver-label source-donor-label") + "</g>"
        )
        return [_waterway_link(content, donor.wikidata_id, link_mode, accessible_name)]
    out = [
        f'<g id="source-donor-{donor.object_type}-{donor.osm_id}" '
        f'class="source-donor receiver-{escape(donor.kind or "river", quote=True)}" '
        f'data-osm-{donor.object_type}-id="{donor.osm_id}" '
        f'{_accessibility_attributes(accessible_name, focusable=not donor.wikidata_id or link_mode == "none")}>',
        _accessible_title(accessible_name),
        _terminal_piece(terminal_geometry, 'source-donor-line', lambda: f'<line id="source-donor-line" class="mouth-receiver-line source-donor-line" '
        f'x1="{x - half_width}" y1="{source_y:.2f}" '
        f'x2="{x + half_width}" y2="{source_y:.2f}"/>'),
        _terminal_piece(terminal_geometry, "flow-source-donor", lambda: _horizontal_flow_indicator(
            x - half_width, x + half_width, source_y,
            donor.flow_direction, 8, "flow-source-donor",
            "flow-indicator-source-donor",
        )),
        _interaction_hitbox(
            "source-donor-hitbox",
            f"M {x - half_width:.2f} {source_y:.2f} "
            f"L {x + half_width:.2f} {source_y:.2f} "
            f"M {x:.2f} {source_y:.2f} L {x:.2f} {source_y - 35:.2f}",
            "receiver-hitbox",
        ),
        f'<text id="source-donor-label" class="mouth-receiver-label source-donor-label" '
        f'x="{x}" y="{source_y - 39:.2f}" text-anchor="middle">'
        f'{escape(donor.name or "Quellfluss")}</text>',
        "</g>",
    ]
    return [_waterway_link("".join(out), donor.wikidata_id, link_mode,
                           accessible_name)]


def _render_source_formation(model, x, source_y, arm_span, link_mode, diagonal=False, terminal_geometry=None):
    branches = model.source_branches
    if len(branches) < 2:
        return []

    if diagonal:
        arm_span = max(arm_span, (max(metro.text_width(b.name) for b in branches) + 16) * (len(branches) - 1) / 2)
    rise = arm_span * metro.SLOPE if diagonal else 58
    if len(branches) == 2:
        offsets = (-arm_span, arm_span)
    else:
        step = arm_span * 2 / (len(branches) - 1)
        offsets = tuple(-arm_span + index * step for index in range(len(branches)))

    out = ['<g id="source-formation" class="source-formation">']
    for index, (branch, offset) in enumerate(zip(branches, offsets)):
        start_x = x + offset
        start_y = source_y - rise
        accessible_name = f"Quellfluss: {branch.name}"
        out.append(
            f'<g id="source-branch-way-{branch.way_id}" '
            f'class="source-branch-object source-branch-{index}" '
            f'data-osm-way-id="{branch.way_id}"'
            + (
                f' data-osm-relation-id="{branch.relation_id}"'
                if branch.relation_id is not None
                else ""
            )
            + " "
            + _accessibility_attributes(
                accessible_name,
                focusable=not branch.wikidata_id or link_mode == "none",
            )
            + ">"
        )
        out.append(_accessible_title(accessible_name))
        out.append(
            _terminal_piece(terminal_geometry, f"source-branch-path-{index}", lambda: f'<path id="source-branch-path-way-{branch.way_id}" '
            f'class="branch source-branch" '
            f'd="M {start_x:.2f} {start_y:.2f} L {x:.2f} {source_y:.2f}"/>')
        )
        out.append(
            _terminal_piece(terminal_geometry, f"flow-source-branch-{index}", lambda: _diagonal_flow_indicator(
                start_x,
                start_y,
                x,
                source_y,
                5,
                f"flow-source-branch-way-{branch.way_id}",
                "flow-indicator-branch flow-indicator-source-branch",
            ))
        )
        label = (
            f'<text id="source-branch-label-way-{branch.way_id}" '
            f'class="source-branch-label" x="{start_x:.2f}" '
            f'y="{start_y - 11:.2f}" text-anchor="middle">'
            f'{escape(branch.name)}</text>'
        )
        hitbox = _interaction_hitbox(
            f"source-branch-hitbox-way-{branch.way_id}",
            f"M {x:.2f} {source_y:.2f} "
            f"L {start_x:.2f} {start_y:.2f} "
            f"L {start_x:.2f} {start_y - 11:.2f}",
            "branch-hitbox",
        )
        out.append(
            _waterway_link(
                hitbox + label,
                branch.wikidata_id,
                link_mode,
                accessible_name,
            )
        )
        out.append("</g>")
    out.append("</g>")
    return out


def _legend_symbol(kind, x, y):
    dummy = type("LegendEvent", (), {"kind": kind, "node_id": 0})()
    return _event_symbol(dummy, x, y, css_prefix=f"legend-{kind}")


def _build_render_plan_python(
    model,
    layout,
    *,
    debug,
    embedded,
    legend,
    show_unnamed_tributaries,
    show_fish_passes,
    vertical_scale,
):
    """Resolve visibility, geometry and global label placement once."""
    width = layout.width
    top = (52 if embedded else layout.top) + (
        80 if model.source_branches else 55 if model.source_donor else 25 if model.source_waterbody else 0
    )
    x = layout.main_x
    co_inflow = _mouth_confluence_branch(model)
    visible_branches = tuple(
        branch
        for branch in model.branches
        if _branch_is_visible(
            branch,
            show_unnamed_tributaries,
            show_fish_passes,
        )
        and not _is_mouth_receiver_branch(model, branch)
        and not _is_source_continuation_branch(model, branch)
        and branch is not co_inflow
    )
    visible_events = tuple(
        event
        for event in model.events
        if show_fish_passes or event.kind != "fish_pass"
    )

    legend_kinds = tuple(dict.fromkeys(event.kind for event in visible_events))
    branch_kinds = tuple(
        dict.fromkeys(
            "fish_pass" if branch.waterway_type == "fish_pass" else branch.kind
            for branch in visible_branches
        )
    )
    passage_kinds = tuple(dict.fromkeys(passage.kind for passage in model.passages))

    if legend:
        legend_rows = 1 + len(branch_kinds) + len(legend_kinds) + len(passage_kinds)
        if model.mouth_receiver:
            legend_rows += 1
        if model.source_waterbody:
            legend_rows += 1
        if model.source_donor:
            legend_rows += 1
        bottom = max(150, 70 + legend_rows * 24)
    else:
        bottom = 110

    metro_labels = []
    if layout.diagonal:
        fallback = -1
        coincident_connections = {}
        co_inflow = _mouth_confluence_branch(model)
        through_owners = metro.source_through_owners(visible_branches, model.source_node_id)
        water_spans = [
            (passage.downstream_km, passage.upstream_km,
             _passage_width(_passage_depth(passage, model.passages)) / 2)
            for passage in model.passages
            if passage.kind in AREA_RECEIVERS and not _unnamed_water_area(passage.kind, passage.label)
        ]
        for branch in visible_branches:
            sign = _side_sign(branch.side, fallback)
            fallback *= -1
            if branch is co_inflow or _is_mouth_receiver_branch(model, branch):
                continue
            side_stream = branch.kind == "side_stream" and branch.rejoin_km is not None
            km = max([branch.junction_km, branch.rejoin_km, *[c["km"] for c in branch.connections]]) if side_stream else branch.junction_km
            through = branch.way_id in through_owners
            source_connection = branch.junction_node_id == model.source_node_id and not side_stream and not metro.is_outgoing(branch) and not through
            length = min(28, layout.branch_length) if source_connection else layout.branch_length
            if not source_connection and not side_stream:
                water_half_width = max(
                    (half for low, high, half in water_spans if low <= km <= high), default=0)
                if water_half_width:
                    # Leave a visible connector outside the water surface.
                    length = max(length * 1.5, water_half_width + length / 2)
            show_label = branch.label or branch.kind != "side_stream" or debug
            metro_labels.append(metro.MetroLabel(
                ("branch", branch.way_id), km, sign, 0, length,
                side_stream or metro.is_outgoing(branch),
                [] if not show_label or (through and through_owners[branch.way_id] != branch.way_id)
                else metro.label_lines(branch, sign),
            ))
            if (not side_stream and not through and branch.kind != "waterway_contact"
                    and metro_labels[-1].lines):
                group = (branch.junction_node_id, km, sign, metro.is_outgoing(branch))
                coincident_connections.setdefault(group, []).append(metro_labels[-1])
            for child in branch.side_tributaries:
                if not _branch_is_visible(child, show_unnamed_tributaries, show_fish_passes):
                    continue
                offset = 0 if child.side_route_index is None else 22 + child.side_route_index * 8
                metro_labels.append(metro.MetroLabel(
                    ("side_tributary", branch.way_id, child.way_id), child.junction_km,
                    sign, sign * (layout.branch_length + offset),
                    30 if child.side_route_index is None else 20,
                    metro.is_outgoing(child), metro.label_lines(child, sign),
                ))
        metro.fan_connections(coincident_connections.values())
        for label in metro_labels:
            label.position()
        source_extents = [-label.box[1] for label in metro_labels if label.lines and label.km >= model.main_length_km]
        top += max([0, *source_extents])

    plot, y = _vertical_geometry(
        model,
        visible_branches,
        visible_events,
        top,
        vertical_scale,
        show_unnamed_tributaries,
        show_fish_passes,
    )
    if layout.diagonal:
        plot, y, top = metro.prepare(
            metro_labels,
            _main_stem_anchor_kms(model, visible_branches, visible_events,
                                  show_unnamed_tributaries, show_fish_passes),
            y, plot, top,
        )
        terminal_boxes = []
        receiver = model.mouth_receiver
        if receiver and receiver.name and (receiver.kind not in AREA_RECEIVERS
                                           or receiver.connection_kind == "continuation"):
            sign = -1 if _receiver_flow_direction(receiver) == "left" else 1
            terminal = metro.MetroLabel(("receiver",), 0, sign, 0, layout.mouth_receiver_half_width, True, [receiver.name], line_width=8)
            terminal.position()
            terminal_boxes.append(((0, 0, 20 + metro.text_width(receiver.name), 50)
                                   if receiver.connection_kind == "continuation" else terminal.box, 0))
            co_inflow = _mouth_confluence_branch(model)
            if co_inflow:
                terminal = metro.MetroLabel(("co_inflow",), 0, -sign, 0, layout.mouth_receiver_half_width, False, [co_inflow.label])
                terminal.position()
                terminal_boxes.append((terminal.box, 0))
        if model.source_branches:
            span = max(layout.branch_length + 35,
                       (max(metro.text_width(b.name) for b in model.source_branches) + 16) * (len(model.source_branches) - 1) / 2)
            radius = span + max(metro.text_width(b.name) for b in model.source_branches) / 2
            terminal_boxes.append(((-radius, -span * metro.SLOPE - 30, radius, 0), model.main_length_km))
            top += max(0, span * metro.SLOPE + 25 - 80)
            # The interpolation closure uses its own top; shift all anchors equally.
            old_y = y
            shift = max(0, span * metro.SLOPE + 25 - 80)
            y = lambda km: old_y(km) + shift
        if model.source_waterbody:
            waterbody = model.source_waterbody
            label_radius = metro.text_width(waterbody.name or "") / 2
            radius = max(layout.mouth_receiver_half_width + 6, label_radius)
            terminal_boxes.append(((-radius, -48, radius, 12), model.main_length_km))
        if model.source_donor:
            donor = model.source_donor
            if donor.connection_kind == "continuation":
                label = f"{donor.name or 'Quellgewässer'} — {model.main_length_km:.1f} km"
                box = (0, -40, 20 + metro.text_width(label), 0)
            else:
                box = _source_donor_metro_label(donor, layout.mouth_receiver_half_width,
                    metro.source_donor_angle(model, visible_branches, layout.mouth_receiver_half_width)).box
            terminal_boxes.append((box, model.main_length_km))
            if donor.connection_kind != "continuation":
                extra = max(0, -box[1] + 24 - top)
                top += extra
                y = lambda km, previous=y, amount=extra: previous(km) + amount
        all_boxes = [label.box for label in metro_labels if label.lines] + [box for box, _ in terminal_boxes]
        left = max([layout.main_x, *[-box[0] + 24 for box in all_boxes]])
        right = max([layout.width - layout.main_x, *[box[2] + 24 for box in all_boxes]])
        x, width = math.ceil(left), math.ceil(left + right)
        bottom = max(bottom, max([0, *[label.box[3] + 24 for label in metro_labels if label.lines and label.km <= 0],
                                     *[box[3] + 24 for box, km in terminal_boxes if km == 0]]))
        metro_labels = metro.finalize(metro_labels, x, y)
    else:
        metro_labels = {}
    proportional_reference_plot = _proportional_plot(model, visible_branches, visible_events)
    max_km = max(model.main_length_km, 0.001)
    height = top + plot + bottom

    # Collect every movable one-line label before serializing any SVG layer.
    # Branch labels keep their chosen side; passage and point-event labels may
    # use either side. All labels on a side are then spread together.
    label_candidates = {-1: [], 1: []}
    branch_signs = {}
    fallback_side = -1
    for branch in visible_branches:
        sign = _side_sign(branch.side, fallback_side)
        fallback_side *= -1
        branch_signs[branch.way_id] = sign
        has_label = branch.kind != "side_stream" or branch.label or debug
        if not has_label:
            continue
        anchor_y = y(branch.junction_km)
        if branch.kind == "side_stream" and branch.rejoin_km is not None:
            anchor_y = (anchor_y + y(branch.rejoin_km)) / 2
        label_candidates[sign].append((("branch", branch.way_id), anchor_y + 5))

    for branch in visible_branches:
        if branch.kind != "side_stream":
            continue
        sign = branch_signs[branch.way_id]
        for child in branch.side_tributaries:
            if _branch_is_visible(child, show_unnamed_tributaries, show_fish_passes):
                label_candidates[sign].append((
                    ("side_tributary", branch.way_id, child.way_id),
                    y(child.junction_km) + 5,
                ))
        for event in branch.side_events:
            if (event.kind != "fish_pass" or show_fish_passes) and (
                (event.label or "").strip() or debug
            ):
                object_type, osm_id = _event_identity(event)
                label_candidates[sign].append((
                    ("side_event", branch.way_id, object_type, osm_id),
                    y(event.km) + 5,
                ))

    passage_placements = tuple(_passage_placements(model, y))
    passage_placements_by_key = {
        placement["key"]: placement
        for placement in passage_placements
    }
    flexible_labels = []
    flexible_label_sides = {}
    for placement in passage_placements:
        preferred_side = 1 if placement["depth"] % 2 == 0 else -1
        blocked_sides = _passage_blocked_sides(
            placement,
            visible_branches,
            branch_signs,
        )
        placement["blocked_sides"] = blocked_sides
        allowed_sides = tuple(
            side for side in (-1, 1) if side not in blocked_sides
        ) or (-1, 1)
        passage = placement["passage"]
        if not debug and _unnamed_water_area(passage.kind, passage.label):
            flexible_label_sides[("passage", placement["key"])] = preferred_side
            continue
        flexible_labels.append(
            (
                placement["desired_label_y"],
                "passage",
                placement["key"],
                preferred_side,
                allowed_sides,
            )
        )

    event_label_sides = {}
    preferred_event_side = -1
    for event in visible_events:
        desired_y = y(event.km) + 5
        event_key = _event_identity(event)
        flexible_labels.append((
            desired_y,
            "event",
            event_key,
            -1 if event.kind == "mouth" else preferred_event_side,
            (-1,) if event.kind == "mouth" else (-1, 1),
        ))
        if event.kind != "mouth":
            preferred_event_side *= -1

    for desired_y, label_kind, object_key, preferred_side, allowed_sides in sorted(
        flexible_labels,
        key=lambda item: (item[0], item[1], str(item[2])),
    ):
        sign = _choose_label_side(
            label_candidates,
            desired_y,
            preferred_side,
            allowed_sides,
        )
        flexible_label_sides[(label_kind, object_key)] = sign
        label_candidates[sign].append(((label_kind, object_key), desired_y))
        if label_kind == "passage":
            placement = passage_placements_by_key[object_key]
            if sign in placement["blocked_sides"]:
                placement["label_offset"] = max(
                    placement["width"] / 2 + 12,
                    layout.branch_length + 12,
                )
        if label_kind == "event":
            event_label_sides[object_key] = sign

    shared_event_km = _shared_event_kilometres(model, visible_events, visible_branches, event_label_sides)
    label_positions = {}
    for sign in (-1, 1):
        label_positions.update(
            _spread_label_positions(
                label_candidates[sign],
                minimum_gap=18,
                low=top + 5,
                high=top + plot - 22,
            )
        )

    event_label_offsets = {}
    water_placements = [
        p for p in passage_placements
        if p["passage"].kind in AREA_RECEIVERS
        and not _unnamed_water_area(p["passage"].kind, p["passage"].label)
    ]
    if water_placements:
        for event in visible_events:
            event_y = y(event.km)
            half_width = max(
                (p["width"] // 2 for p in water_placements
                 if p["top_y"] <= event_y <= p["bottom_y"]),
                default=0,
            )
            if half_width:
                offset = half_width + 24
                if ((model.source_donor or model.source_waterbody) and event.kind == "source"
                        and event.node_id == model.source_node_id):
                    offset = max(offset, layout.mouth_receiver_half_width + 16)
                event_label_offsets[_event_identity(event)] = offset
    event_label_lines = {}
    label_x_positions = {}
    if layout.diagonal:
        occupied = [label.box for label in metro_labels.values() if label.lines]
        occupied.extend((x - p["width"] / 2, p["top_y"],
                         x + p["width"] / 2, p["bottom_y"]) for p in water_placements)
        continuation = model.mouth_receiver
        movable_receiver = bool(continuation and continuation.name
                                and continuation.connection_kind == "continuation")
        for terminal_index, (box, terminal_km) in enumerate(terminal_boxes):
            if terminal_index == 0 and movable_receiver:
                continue  # The receiver text is placed with the other flat labels below.
            terminal_y = y(terminal_km)
            occupied.append((box[0] + x, box[1] + terminal_y, box[2] + x, box[3] + terminal_y))
        for branch in visible_branches:
            if branch.kind == "side_stream" and branch.rejoin_km is not None:
                bx = x + branch_signs[branch.way_id] * layout.branch_length
                low, high = sorted((y(branch.junction_km), y(branch.rejoin_km)))
                occupied.append((bx - 6, low, bx + 6, high))
                for index, route in enumerate(branch.side_paths):
                    rx = bx + branch_signs[branch.way_id] * (22 + index * 8)
                    occupied.append((rx - 6, low, rx + 6, high))
        line_obstacles = []
        for label in metro_labels.values():
            origin_x = x + label.origin_x
            origin_y = y(label.km)
            if label.key[0] == "branch" and origin_x != x:
                line_obstacles.append((x, origin_y, origin_x, origin_y))
            line_obstacles.append((origin_x, origin_y, label.outer_x, label.outer_y))

        def label_conflicts(box):
            obstacles = [other for other in occupied if metro.overlaps(box, other)]
            for line in line_obstacles:
                other = metro.line_obstacle(line, box)
                if other is not None and metro.overlaps(box, other):
                    obstacles.append(other)
            return obstacles
        flat = []
        flat_alternatives = {}
        for event in visible_events:
            key = ("event", _event_identity(event))
            sign = event_label_sides[_event_identity(event)]
            offset = layout.mouth_receiver_half_width + 16 if (model.source_donor or model.source_waterbody) and event.kind == "source" else 24
            offset = max(offset, event_label_offsets.get(_event_identity(event), 0))
            alternate_offset = offset
            for branch in visible_branches:
                if branch.kind != "side_stream" or branch.rejoin_km is None:
                    continue
                low, high = sorted((branch.junction_km, branch.rejoin_km))
                if low <= event.km <= high:
                    branch_offset = layout.branch_length + 18 + (
                        22 + (len(branch.side_paths) - 1) * 8 if branch.side_paths else 0)
                    if branch_signs[branch.way_id] == sign:
                        offset = max(offset, branch_offset)
                    else:
                        alternate_offset = max(alternate_offset, branch_offset)
            event_label_offsets[_event_identity(event)] = offset
            if event.label:
                first, second = _inside_label_parts(
                    event.label, f"{event.km:.1f} km", "end" if sign < 0 else "start")
                text = f"{first} — {second}"
            else:
                text = f"{event.km:.1f} km"
            if _event_identity(event) in shared_event_km:
                text = event.label or ""
                if not text:
                    continue
            label_positions[key] = y(event.km) + 5
            flat.append((key, x + sign * offset, sign, [text]))
            if event.kind != "mouth" and _event_identity(event) not in shared_event_km:
                alternate_text = text
                if event.label:
                    first, second = _inside_label_parts(
                        event.label, f"{event.km:.1f} km", "start" if sign < 0 else "end")
                    alternate_text = f"{first} — {second}"
                flat_alternatives[key] = (x - sign * alternate_offset, -sign, [alternate_text])
        if movable_receiver:
            key = ("receiver",)
            label_positions[key] = y(0) + 38
            flat.append((key, x + 20, 1, [continuation.name]))
            flat_alternatives[key] = (x - 20, -1, [continuation.name])
        for placement in passage_placements:
            passage = placement["passage"]
            key = ("passage", placement["key"])
            sign = flexible_label_sides[key]
            offset = placement.get("label_offset", placement["width"] / 2 + 12)
            if _unnamed_water_area(passage.kind, passage.label):
                continue
            lines = [passage.label or PASSAGE_TITLES.get(passage.kind, passage.kind)]
            if passage.kind in AREA_RECEIVERS:
                desired = placement["desired_label_y"]
                label_positions[key] = desired
                preferred_box = metro.text_box(x + sign * offset, desired, 0, sign, lines)
                alternate_offset = placement["width"] / 2 + 12
                alternate_box = metro.text_box(x - sign * alternate_offset, desired, 0, -sign, lines)
                if (
                    label_conflicts(preferred_box)
                    and 16 <= alternate_box[0] and alternate_box[2] <= width - 16
                    and not label_conflicts(alternate_box)
                ):
                    sign, offset = -sign, alternate_offset
                    flexible_label_sides[key] = sign
            if passage.kind in AREA_RECEIVERS:
                flat_alternatives[key] = (x - sign * (placement["width"] / 2 + 12), -sign, lines)
            flat.append((key, x + sign * offset, sign, lines))
        for branch in visible_branches:
            sign = branch_signs[branch.way_id]
            for event in branch.side_events:
                key = ("side_event", branch.way_id, *_event_identity(event))
                if key not in label_positions:
                    continue
                offset = 0 if event.side_route_index is None else 22 + event.side_route_index * 8
                text = (event.label or "").strip()
                label_positions[key] = y(event.km) + 5
                flat.append((key, x + sign * (layout.branch_length + offset + 18), sign, [text]))
        for key, label_x, sign, lines in sorted(flat, key=lambda item: (label_positions.get(item[0], top), str(item[0]))):
            desired = label_positions[key]
            # Prefer the free side near the object over a long horizontal detour.
            # Side-network and water-area clearance applies on either side.
            if key in flat_alternatives:
                alternate_x, alternate_sign, alternate_lines = flat_alternatives[key]
                preferred_box = metro.text_box(label_x, desired, 0, sign, lines)
                alternate_box = metro.text_box(alternate_x, desired, 0, alternate_sign, alternate_lines)
                if (label_conflicts(preferred_box)
                        and 16 <= alternate_box[0] and alternate_box[2] <= width - 16
                        and not label_conflicts(alternate_box)):
                    label_x, sign, lines = alternate_x, alternate_sign, alternate_lines
                    if key[0] == "event":
                        event_label_sides[key[1]] = sign
                    elif key[0] == "passage":
                        flexible_label_sides[key] = sign
            distance = 0
            while True:
                candidates = [desired] if not distance else [desired + distance, desired - distance]
                found = False
                for baseline in candidates:
                    if baseline < top - 16 or baseline > top + plot + bottom - 24:
                        continue
                    candidate_x = label_x
                    # Move past a nearby obstacle horizontally before detaching
                    # the label from its event by many rows.
                    for _ in range(len(occupied) + len(line_obstacles) + 1):
                        actual_lines = lines
                        if key[0] == "event":
                            available = candidate_x - 16 if sign < 0 else width - candidate_x - 16
                            characters = max(8, int(available / 10))
                            while True:
                                actual_lines = []
                                for line in lines:
                                    if metro.text_width(line) > available and " — " in line:
                                        first, second = line.split(" — ", 1)
                                        actual_lines.extend(textwrap.wrap(first + " —", width=characters))
                                        actual_lines.extend(textwrap.wrap(second, width=characters))
                                    else:
                                        actual_lines.extend(textwrap.wrap(line, width=characters))
                                if characters == 8 or all(metro.text_width(line) <= available for line in actual_lines):
                                    break
                                characters -= 1
                        box = metro.text_box(candidate_x, baseline, 0, sign, actual_lines)
                        conflicts = label_conflicts(box)
                        if not conflicts:
                            break
                        candidate_x = (max(other[2] for other in conflicts) + 9 if sign > 0
                                       else min(other[0] for other in conflicts) - 9)
                    if box[0] >= 16 and box[2] <= width - 16 and not conflicts:
                        label_positions[key] = baseline
                        label_x_positions[key] = candidate_x
                        if key[0] == "event":
                            event_label_offsets[key[1]] = abs(candidate_x - x)
                            event_label_lines[key[1]] = actual_lines
                        occupied.append(box)
                        found = True
                        break
                if found:
                    break
                distance += 18
                if distance > plot + bottom + 100:
                    # Extremely crowded shared nodes get a dedicated final row.
                    baseline = max([top + plot, *[box[3] for box in occupied]]) + 26
                    label_positions[key] = baseline
                    occupied.append(metro.text_box(label_x, baseline, 0, sign, lines))
                    bottom = max(bottom, baseline - top - plot + 40)
                    height = top + plot + bottom
                    break

    return SvgRenderPlan(
        debug=debug,
        layout=layout,
        width=width,
        top=top,
        x=x,
        bottom=bottom,
        plot=plot,
        height=height,
        y=y,
        proportional_reference_plot=proportional_reference_plot,
        max_km=max_km,
        visible_branches=visible_branches,
        visible_events=visible_events,
        legend_kinds=legend_kinds,
        branch_kinds=branch_kinds,
        passage_kinds=passage_kinds,
        branch_signs=branch_signs,
        passage_placements=passage_placements,
        flexible_label_sides=flexible_label_sides,
        event_label_sides=event_label_sides,
        label_positions=label_positions,
        metro_labels=metro_labels,
        event_label_offsets=event_label_offsets,
        event_label_lines=event_label_lines,
        shared_event_km=frozenset(shared_event_km),
        label_x_positions=label_x_positions,
    )


def _build_render_plan(model, layout, *, backend="python", rust_command=None, **options):
    from .backend_selection import validate_backend
    validate_backend(backend, rust_command)
    if backend == "python":
        return _build_render_plan_python(model, layout, **options)
    from .river_render_plan_rust import build, equivalent
    plan = build(model, layout, options, rust_command)
    if backend == "compare":
        equivalent(plan, _build_render_plan_python(model, layout, **options), model)
    return plan


def _render_branch_geometry_python(branch, plan):
    x, y, layout = plan.x, plan.y, plan.layout
    proportional_reference_plot, max_km = plan.proportional_reference_plot, plan.max_km
    sign = plan.branch_signs[branch.way_id]
    out = []
    is_fish_pass = branch.waterway_type == "fish_pass"
    junction_y = y(branch.junction_km)
    side_connections = branch.connections or []
    connection_ys = [y(connection["km"]) for connection in side_connections]
    short_side_stream = False
    if branch.kind == "side_stream" and branch.rejoin_km is not None:
        if connection_ys:
            connection_kms = [connection["km"] for connection in side_connections]
            side_stream_span_km = max(connection_kms) - min(connection_kms)
        else:
            side_stream_span_km = abs(branch.rejoin_km - branch.junction_km)
        # Keep the compact horizontal treatment of physically short side
        # streams independent of the selected vertical presentation mode.
        short_side_stream = (
            proportional_reference_plot * side_stream_span_km / max_km < 48
        )
    branch_offset = (
        layout.short_side_stream_length
        if short_side_stream
        else layout.branch_length
    )
    branch_x = x + sign * branch_offset
    if branch.kind == "side_stream" and branch.rejoin_km is not None:
        rejoin_y = y(branch.rejoin_km)
        all_connection_ys = sorted(set(connection_ys or [junction_y, rejoin_y]))
        short_class = (
            "branch-side-stream-short"
            if short_side_stream and len(all_connection_ys) == 2
            else "branch-side-stream-long"
        )
        # The two outer ports and the parallel spine are one continuous
        # polyline. Additional ports end with a rounded cap on that spine.
        path_parts = [
            f"M {x} {all_connection_ys[0]:.2f} "
            f"L {branch_x} {all_connection_ys[0]:.2f} "
            f"L {branch_x} {all_connection_ys[-1]:.2f} "
            f"L {x} {all_connection_ys[-1]:.2f}"
        ]
        path_parts.extend(
            f"M {x} {connection_y:.2f} L {branch_x} {connection_y:.2f}"
            for connection_y in all_connection_ys[1:-1]
        )
        if branch.underground:
            out.append(
                f'<path id="underground-branch-way-{branch.way_id}" class="underground-outline underground-branch" '
                f'd="{" ".join(path_parts)}"/>'
            )
        else:
            for index, (start_km, end_km) in enumerate(branch.underground_sections):
                out.append(
                    f'<path id="underground-branch-way-{branch.way_id}-{index}" '
                    f'class="underground-outline underground-branch" '
                    f'd="M {branch_x:.2f} {y(start_km):.2f} '
                    f'L {branch_x:.2f} {y(end_km):.2f}"/>'
                )
        out.append(
            f'<path id="branch-path-way-{branch.way_id}" '
            f'class="branch branch-side-stream {short_class} '
            f'branch-side-network{" branch-fish-pass" if is_fish_pass else ""}" '
            f'd="{" ".join(path_parts)}"/>'
        )

        connection_ys_by_node = {
            connection["node_id"]: y(connection["km"])
            for connection in side_connections
        }
        for connection_index, connection in enumerate(side_connections):
            connection_y = connection_ys_by_node[connection["node_id"]]
            direction = _side_stream_connection_direction(
                connection.get("role"),
                sign,
            )
            indicator = _horizontal_flow_indicator(
                x,
                branch_x,
                connection_y,
                direction,
                5,
                f"flow-side-stream-way-{branch.way_id}-port-{connection_index}",
                "flow-indicator-branch flow-indicator-side-stream "
                f'flow-indicator-side-stream-{connection.get("role", "unknown")}',
            )
            if indicator:
                out.append(indicator)

        spine_direction = _side_stream_spine_direction(
            branch,
            connection_ys_by_node,
        )
        spine_indicator = _vertical_flow_indicator(
            branch_x,
            all_connection_ys[0],
            all_connection_ys[-1],
            spine_direction,
            5,
            f"flow-side-stream-way-{branch.way_id}-spine",
            "flow-indicator-branch flow-indicator-side-stream "
            "flow-indicator-side-stream-spine",
        )
        if spine_indicator:
            out.append(spine_indicator)
    else:
        end_x = 2 * x - branch_x if branch.kind == "waterway_contact" else x
        if branch.underground:
            out.append(
                f'<path id="underground-branch-way-{branch.way_id}" class="underground-outline underground-branch" '
                f'd="M {branch_x} {junction_y:.2f} L {end_x} {junction_y:.2f}"/>'
            )
        out.append(
            f'<path id="branch-path-way-{branch.way_id}" '
            f'class="branch branch-{branch.kind}'
            f'{" branch-fish-pass" if is_fish_pass else ""}" '
            f'd="M {branch_x} {junction_y:.2f} L {end_x} {junction_y:.2f}"/>'
        )
        direction = _branch_flow_direction(branch.kind, sign)
        indicator = _horizontal_flow_indicator(
            branch_x,
            end_x,
            junction_y,
            direction,
            5,
            f"flow-branch-way-{branch.way_id}",
            f"flow-indicator-branch flow-indicator-{branch.kind}",
        )
        if indicator:
            out.append(indicator)
    if is_fish_pass:
        side_stream = branch.kind == "side_stream" and branch.rejoin_km is not None
        out.append(_fish_pass_symbol(
            f"fish-pass-symbol-way-{branch.way_id}",
            branch_x if side_stream else (branch_x + x) / 2,
            (all_connection_ys[0] + all_connection_ys[-1]) / 2 if side_stream else junction_y,
            spine_direction if side_stream else direction))
    return out


def _render_branch_geometry(branch, plan):
    if plan.branch_geometry is not None:
        return list(plan.branch_geometry[id(branch)])
    if plan.layout.diagonal:
        return _render_metro_branch_geometry_python(branch, plan)
    return _render_branch_geometry_python(branch, plan)


def _render_main_stem_layer_python(model, plan):
    x = plan.x
    y = plan.y
    out = ['<g id="main-stem-layer" class="svg-layer main-stem-layer">']
    for index, (lower_km, upper_km) in enumerate(model.metadata.get("underground_main_sections", [])):
        out.append(
            f'<line id="underground-main-{index}" class="underground-outline underground-main" '
            f'x1="{x}" y1="{y(upper_km):.2f}" x2="{x}" y2="{y(lower_km):.2f}"/>'
        )
    out.append(
        f'<line id="main-stem" class="river main-stem" '
        f'x1="{x}" y1="{y(model.main_length_km):.2f}" '
        f'x2="{x}" y2="{y(0):.2f}"/>'
    )
    main_flow = _vertical_flow_indicator(
        x,
        y(model.main_length_km),
        y(0),
        "down",
        10,
        "flow-main-stem",
        "flow-indicator-main-stem",
    )
    if main_flow:
        out.append(main_flow)
    out.append("</g>")
    return out


def _render_main_stem_layer(model, plan):
    if plan.main_stem_layer is not None:
        return list(plan.main_stem_layer)
    return _render_main_stem_layer_python(model, plan)


def _event_km_is_shared(event, model, visible_branches):
    """A shared junction needs one kilometre annotation, independent of layout."""
    if event.kind == "source" and event.node_id == model.source_node_id:
        if model.source_donor and model.source_donor.connection_kind == "continuation":
            return True
        return any(branch.label and branch.junction_node_id == event.node_id
                   and (branch.kind == "tributary" or
                        (branch.kind == "transfer" and branch.transfer_role == "destination"))
                   for branch in visible_branches)
    return event.kind == "weir" and any(
        branch.kind == "waterway_contact"
        and branch.junction_node_id == event.node_id
        for branch in visible_branches
    )


def _shared_event_kilometres(model, events, branches, sides):
    """One km label per main-path position, not per rounded display value."""
    shared = {_event_identity(event) for event in events
              if _event_km_is_shared(event, model, branches)}
    groups = {}
    for event in events:
        groups.setdefault(round(event.km, 9), []).append(event)
    for group in groups.values():
        if any(_event_identity(event) in shared for event in group):
            shared.update(_event_identity(event) for event in group)
            continue
        candidates = group
        # Keep the existing left-hand placement where possible. Named objects
        # retain their names even when another object owns the kilometre text.
        owner = min(candidates, key=lambda event: (
            sides.get(_event_identity(event), -1) != -1, _event_slug(event)))
        shared.update(_event_identity(event) for event in candidates if event is not owner)
    return shared


def _side_route_geometry_python(branch, plan):
    sign, layout, y = plan.branch_signs[branch.way_id], plan.layout, plan.y
    offset = layout.branch_length
    if not layout.diagonal and branch.rejoin_km is not None:
        kms = [c["km"] for c in branch.connections]
        span = max(kms) - min(kms) if kms else abs(branch.rejoin_km - branch.junction_km)
        if plan.proportional_reference_plot * span / plan.max_km < 48:
            offset = layout.short_side_stream_length
    branch_x = plan.x + sign * offset
    return _render_side_route_geometry_python(branch, branch_x, sign, y,
                                               {} if layout.diagonal else None)


def _side_tributary_geometry_python(branch, child, plan):
    sign, layout, y = plan.branch_signs[branch.way_id], plan.layout, plan.y
    offset = layout.branch_length
    if not layout.diagonal and branch.rejoin_km is not None:
        kms = [c["km"] for c in branch.connections]
        span = max(kms) - min(kms) if kms else abs(branch.rejoin_km - branch.junction_km)
        if plan.proportional_reference_plot * span / plan.max_km < 48:
            offset = layout.short_side_stream_length
    branch_x = plan.x + sign * offset
    _, route_offsets = _side_route_geometry_python(branch, plan)
    attachment_x = branch_x
    if child.side_route_index is not None:
        attachment_x += sign * route_offsets.get(child.side_route_index, 32 + child.side_route_index * 18)
    spec = plan.metro_labels[("side_tributary", branch.way_id, child.way_id)] if layout.diagonal else None
    return _render_side_tributary_geometry_python(child, attachment_x, sign, y(child.junction_km), spec)


def _side_event_symbol_python(branch, event, plan):
    """Reference coordinates and glyph for one visible side-network event."""
    sign, layout, y = plan.branch_signs[branch.way_id], plan.layout, plan.y
    offset = layout.branch_length
    if not layout.diagonal and branch.rejoin_km is not None:
        kms = [c["km"] for c in branch.connections]
        span = max(kms) - min(kms) if kms else abs(branch.rejoin_km - branch.junction_km)
        if plan.proportional_reference_plot * span / plan.max_km < 48:
            offset = layout.short_side_stream_length
    branch_x = plan.x + sign * offset
    route_offsets = {}
    if branch.side_paths and branch.connections:
        ports = {c["role"]: c["km"] for c in branch.connections
                 if c["node_id"] in (branch.path_node_ids[0], branch.path_node_ids[-1])}
        if "outlet" in ports and "inlet" in ports and branch.path_length_km:
            for index, route in enumerate(branch.side_paths):
                start = ports["outlet"] + (ports["inlet"] - ports["outlet"]) * route["start_distance_km"] / branch.path_length_km
                end = ports["outlet"] + (ports["inlet"] - ports["outlet"]) * route["end_distance_km"] / branch.path_length_km
                route_offsets[index] = (metro.side_offset(index, abs(y(end) - y(start))) if layout.diagonal
                                        else _side_route_offset(index, y(start), y(end)))
    attachment_x = branch_x
    if event.side_route_index is not None:
        attachment_x += sign * route_offsets.get(event.side_route_index, 32 + event.side_route_index * 18)
    return _event_symbol(event, attachment_x, y(event.km))


def _render_planned_event_symbol(event, plan, model):
    if _source_area_replaces_marker(model, event):
        return ""
    if plan.event_symbols is not None:
        return plan.event_symbols[id(event)]
    return _event_symbol(event, plan.x, plan.y(event.km))


def _event_annotation_python(event, model, plan, debug):
    """Reference main-course event pointers and label in their original slots."""
    x, y, out = plan.x, plan.y, []
    yy = y(event.km)
    event_key = _event_identity(event)
    event_slug = _event_slug(event)
    is_mouth = event.kind == "mouth"
    sign = plan.event_label_sides[event_key]
    source_donor_label = ((model.source_donor is not None or model.source_waterbody is not None)
                          and event.kind == "source"
                          and event.node_id == model.source_node_id)
    offset = plan.event_label_offsets.get(event_key, plan.layout.mouth_receiver_half_width + 16 if source_donor_label else 24)
    text_x = x + sign * offset
    text_y = plan.label_positions.get(("event", event_key), yy + 5)
    anchor = "end" if sign < 0 else "start"

    shared_km = event_key in plan.shared_event_km
    if not is_mouth and (not shared_km or event.label):
        leader = _label_leader(
            f"event-label-leader-{event_slug}",
            x + sign * 10,
            yy,
            text_x - sign * 4,
            text_y - 5,
            "event-label-leader",
        )
        if leader:
            out.append(leader)

    out.append(
        _interaction_hitbox(
            f"event-hitbox-{event_slug}",
            f"M {x:.2f} {yy:.2f} L {text_x:.2f} {text_y - 5:.2f}",
            "event-hitbox",
        )
    )

    kilometre = f"{event.km:.1f} km"
    planned_lines = plan.event_label_lines.get(event_key)
    if planned_lines and len(planned_lines) > 1:
        # Render the exact footprint used for collision detection, with
        # its last line on the planned baseline.
        label_markup = "".join(
            f'<tspan x="{text_x:.2f}" dy="{-(len(planned_lines) - 1) * 20 if index == 0 else 20}">{escape(line)}</tspan>'
            for index, line in enumerate(planned_lines)
        )
        wrapped = True
    elif shared_km:
        label_markup = escape(event.label or "")
        wrapped = False
    elif event.label:
        first, second = _inside_label_parts(
            event.label, kilometre, anchor
        )
        label_markup, wrapped = _joined_label_markup(
            first, second, text_x, anchor, plan.width
        )
    else:
        label_markup = escape(kilometre)
        wrapped = False
    text_parts = [label_markup]
    if debug:
        text_parts.append(_debug_trigger(f"debug-card-event-{event_slug}"))
    if label_markup or debug:
        out.append(
            f'<text id="event-label-{event_slug}" class="event-label event-label-{event.kind}'
            f'{" label-wrapped" if wrapped else ""}" '
            f'x="{text_x}" y="{text_y:.2f}" text-anchor="{anchor}">{"".join(text_parts)}</text>'
        )
    return tuple(out)


def _event_container_python(event):
    """Reference group boundaries for one main-course event."""
    object_type, osm_id = _event_identity(event)
    opening = (f'<g id="event-{object_type}-{osm_id}" '
               f'class="event event-object event-object-{event.kind}" '
               f'data-osm-{object_type}-id="{osm_id}">')
    return opening, "</g>"


def _render_event_layer(model, plan, debug, passage_events=()):
    out = ['<g id="event-layer" class="svg-layer event-layer">', *passage_events]
    debug_cards = []

    for event_index, event in enumerate(plan.visible_events):
        opening, closing = (_event_container_python(event) if plan.event_containers is None
                            else plan.event_containers[event_index])
        out.append(opening)
        out.append(_accessible_title(EVENT_TITLES.get(event.kind, event.kind)))
        out.append(_render_planned_event_symbol(event, plan, model))

        out.extend(_event_annotation_python(event, model, plan, debug)
                   if plan.event_annotations is None else plan.event_annotations[event_index])
        if debug:
            _card_id, card = _event_debug_card(event, plan.width, model=model)
            debug_cards.append(card)
        out.append(closing)

    out.append("</g>")
    return out, debug_cards


def _render_legend_layer_python(model, plan):
    top, plot = plan.top, plan.plot
    branch_kinds, passage_kinds, legend_kinds = plan.branch_kinds, plan.passage_kinds, plan.legend_kinds
    out = []
    legend_x = 60
    legend_y = top + plot + 40
    row = 0
    out.append(
        f'<g id="legend" class="legend"><text class="legend-title" '
        f'x="{legend_x}" y="{legend_y}">Legende</text>'
    )

    row += 1
    yy = legend_y + row * 24
    out.append(
        f'<line class="river main-stem" x1="{legend_x}" y1="{yy - 12}" '
        f'x2="{legend_x}" y2="{yy + 12}"/>'
    )
    legend_main_flow = _vertical_flow_indicator(
        legend_x,
        yy - 12,
        yy + 12,
        "down",
        10,
        "legend-flow-main-stem",
        "flow-indicator-main-stem legend-flow-indicator",
    )
    if legend_main_flow:
        out.append(legend_main_flow)
    out.append(
        f'<text class="legend-text" x="{legend_x + 70}" y="{yy + 4}">Hauptlauf</text>'
    )

    branch_names = {
        "tributary": "Zufluss",
        "distributary": "Abfluss",
        "waterway_contact": "Durchlaufendes Gewässer",
        "side_stream": "Seitenarm",
        "fish_pass": "Fischpass",
    }
    for kind in branch_kinds:
        row += 1
        yy = legend_y + row * 24
        if kind == "fish_pass":
            out.append(
                f'<line class="branch branch-fish-pass" '
                f'x1="{legend_x}" y1="{yy}" x2="{legend_x + 55}" y2="{yy}"/>'
            )
            out.append(
                _fish_pass_symbol(
                    "legend-fish-pass-symbol",
                    legend_x + 28,
                    yy,
                    "right",
                )
            )
        elif kind == "side_stream":
            out.append(
                f'<path class="branch branch-side-stream" d="M {legend_x} {yy} '
                f'L {legend_x + 18} {yy} L {legend_x + 18} {yy + 12} '
                f'L {legend_x} {yy + 12}"/>'
            )
        else:
            out.append(
                f'<line class="branch branch-{kind}" x1="{legend_x}" y1="{yy}" '
                f'x2="{legend_x + 55}" y2="{yy}"/>'
            )
            direction = "right" if kind in {"tributary", "waterway_contact"} else "left"
            legend_branch_flow = _horizontal_flow_indicator(
                legend_x,
                legend_x + 55,
                yy,
                direction,
                5,
                f"legend-flow-{kind}",
                f"flow-indicator-{kind} legend-flow-indicator",
            )
            if legend_branch_flow:
                out.append(legend_branch_flow)
        out.append(
            f'<text class="legend-text" x="{legend_x + 70}" y="{yy + 4}">'
            f'{branch_names.get(kind, kind)}</text>'
        )

    for kind in passage_kinds:
        row += 1
        yy = legend_y + row * 24
        unnamed = [_unnamed_water_area(p.kind, p.label) for p in model.passages if p.kind == kind]
        if not all(unnamed):
            length = 38 if any(unnamed) else 55
            out.append(
                f'<rect class="passage-shape passage-shape-{kind}" '
                f'x="{legend_x}" y="{yy - 8}" width="{length}" height="16" rx="8"/>'
            )
        if any(unnamed):
            event_x = legend_x + (50 if not all(unnamed) else 10)
            out.append(_water_area_event(event_x, yy))
        out.append(
            f'<text class="legend-text" x="{legend_x + 70}" y="{yy + 4}">'
            f'Durchflossen: {escape(PASSAGE_TITLES.get(kind, kind))}</text>'
        )

    for kind in legend_kinds:
        row += 1
        yy = legend_y + row * 24
        out.append(_legend_symbol(kind, legend_x + 10, yy))
        out.append(
            f'<text class="legend-text" x="{legend_x + 70}" y="{yy + 4}">'
            f'{escape(EVENT_TITLES.get(kind, kind))}</text>'
        )

    if model.mouth_receiver:
        row += 1
        yy = legend_y + row * 24
        receiver = model.mouth_receiver
        kind = receiver.kind or "unknown"
        if _unnamed_water_area(kind, receiver.name):
            out.append(_water_area_event(legend_x + 10, yy))
        elif kind in AREA_RECEIVERS:
            out.append(
                f'<rect class="mouth-receiver-shape receiver-area" x="{legend_x}" '
                f'y="{yy - 7}" width="55" height="14" rx="7"/>'
            )
        else:
            out.append(
                f'<line class="mouth-receiver-line" x1="{legend_x}" y1="{yy}" '
                f'x2="{legend_x + 55}" y2="{yy}"/>'
            )
            direction = _receiver_flow_direction(receiver)
            legend_receiver_flow = _horizontal_flow_indicator(
                legend_x,
                legend_x + 55,
                yy,
                direction,
                8,
                "legend-flow-mouth-receiver",
                "flow-indicator-mouth-receiver legend-flow-indicator",
            )
            if legend_receiver_flow:
                out.append(legend_receiver_flow)
        out.append(
            f'<text class="legend-text" x="{legend_x + 70}" y="{yy + 4}">'
            f'Mündungsgewässer ({escape(RECEIVER_TITLES.get(kind, kind))})</text>'
        )
    if model.source_waterbody:
        row += 1
        yy = legend_y + row * 24
        waterbody = model.source_waterbody
        kind = waterbody.kind or "unknown"
        if _unnamed_water_area(kind, waterbody.name):
            out.append(_water_area_event(legend_x + 10, yy))
        else:
            path = f"M {legend_x} {yy - 7} A 27.5 7 0 0 0 {legend_x + 55} {yy - 7}"
            out.append(f'<path class="source-waterbody-shape receiver-area" d="{path}"/>')
        out.append(
            f'<text class="legend-text" x="{legend_x + 70}" y="{yy + 4}">'
            f'Quellgewässer ({escape(RECEIVER_TITLES.get(kind, kind))})</text>'
        )
    if model.source_donor:
        row += 1
        yy = legend_y + row * 24
        out.append(
            f'<line class="mouth-receiver-line source-donor-line" '
            f'x1="{legend_x}" y1="{yy}" x2="{legend_x + 55}" y2="{yy}"/>'
        )
        out.append(
            f'<text class="legend-text" x="{legend_x + 70}" y="{yy + 4}">'
            'Quellfluss (Ausleitung)</text>'
        )
    out.append("</g>")

    return out


def _render_legend_layer(model, plan):
    if plan.legend_layer is not None:
        return list(plan.legend_layer)
    return _render_legend_layer_python(model, plan)


def render_svg(
    model,
    output,
    debug=False,
    show_unnamed_tributaries=False,
    show_fish_passes=False,
    legend=False,
    layout_preset=DEFAULT_LAYOUT_PRESET,
    vertical_scale=DEFAULT_VERTICAL_SCALE,
    stylesheet_path=None,
    stylesheet_reference=None,
    embedded=False,
    waterway_link_mode=DEFAULT_WATERWAY_LINK_MODE,
    *, backend="python", rust_command=None, retained_model_key=None, native_publication=False,
):
    # Altwasser areas remain in River-JSON/GeoJSON for identity and highlighting.
    # Hide them before planning so they add neither labels nor layout space.
    # Independently classified side_stream branches are deliberately retained.
    if native_publication and (backend != 'rust' or retained_model_key is None):
        raise ValueError('native publication SVG requires its held native model')
    if native_publication:
        from .native_svg import render_retained_svg
        return render_retained_svg(model, output, debug=debug,
            show_unnamed_tributaries=show_unnamed_tributaries, show_fish_passes=show_fish_passes,
            legend=legend, layout_preset=layout_preset, vertical_scale=vertical_scale,
            stylesheet_path=stylesheet_path, stylesheet_reference=stylesheet_reference,
            embedded=embedded, waterway_link_mode=waterway_link_mode,
            rust_command=rust_command, retained_model_key=retained_model_key)
    if not native_publication:
        model = replace(
            model,
            passages=[passage for passage in model.passages if passage.kind != "oxbow"],
            mouth_receiver=(None if model.mouth_receiver is not None
                            and model.mouth_receiver.kind == "oxbow" else model.mouth_receiver),
            source_waterbody=(None if model.source_waterbody is not None
                              and model.source_waterbody.kind == "oxbow" else model.source_waterbody),
        )
    from .svg_output import prepare_output
    output, layout, css = prepare_output(output, layout_preset, waterway_link_mode,
                                          stylesheet_path, stylesheet_reference)

    from .backend_selection import validate_backend
    validate_backend(backend, rust_command)
    if backend != "python":
        from .river_document_rust import render_planned as native_document
        options = dict(debug=debug, embedded=embedded, legend=legend,
                       show_unnamed_tributaries=show_unnamed_tributaries,
                       show_fish_passes=show_fish_passes, vertical_scale=vertical_scale)
        from .artifact_writes import staged_artifact
        with staged_artifact(output) as staged:
            content = native_document(model, layout, options, rust_command,
                                      mode=waterway_link_mode, stylesheet=css,
                                      stylesheet_reference=stylesheet_reference, compare=backend == "compare", output_path=staged,
                                      retained_model_key=retained_model_key, native_publication=native_publication)
            if backend == "compare":
                from tempfile import TemporaryDirectory
                with TemporaryDirectory() as directory:
                    reference = render_svg(model, Path(directory) / "reference.svg", **options,
                                           layout_preset=layout_preset, stylesheet_path=stylesheet_path,
                                           stylesheet_reference=stylesheet_reference,
                                           waterway_link_mode=waterway_link_mode)
                    expected = reference.read_bytes().decode("utf-8")
                    if content != expected:
                        raise ValueError("Rust/Python complete SVG document mismatch")
                    content = expected
        return output
    plan = _build_render_plan(
        model,
        layout,
        debug=debug,
        embedded=embedded,
        legend=legend,
        show_unnamed_tributaries=show_unnamed_tributaries,
        show_fish_passes=show_fish_passes,
        vertical_scale=vertical_scale,
        backend=backend, rust_command=rust_command,
    )
    width = plan.width
    top = plan.top
    x = plan.x
    plot = plan.plot
    height = plan.height
    y = plan.y
    proportional_reference_plot = plan.proportional_reference_plot
    max_km = plan.max_km
    visible_branches = plan.visible_branches
    visible_events = plan.visible_events
    legend_kinds = plan.legend_kinds
    branch_kinds = plan.branch_kinds
    passage_kinds = plan.passage_kinds
    branch_signs = plan.branch_signs
    passage_placements = plan.passage_placements
    flexible_label_sides = plan.flexible_label_sides
    event_label_sides = plan.event_label_sides
    label_positions = plan.label_positions

    debug_cards = []

    out = ['<?xml version="1.0" encoding="UTF-8"?>']
    if stylesheet_reference is not None:
        out.append(
            '<?xml-stylesheet type="text/css" '
            f'href="{escape(str(stylesheet_reference), quote=True)}"?>'
        )
    out.extend([
        f'<svg id="riverfahrplan" class="riverfahrplan" '
        f'{"data-river-id" if model.wikidata_id.startswith(("R", "W")) else "data-wikidata-id"}="{escape(model.wikidata_id, quote=True)}" '
        f'data-embedded="{str(bool(embedded)).lower()}" '
        f'data-waterway-link-mode="{waterway_link_mode}" '
        f'data-vertical-scale="{vertical_scale}" xmlns="http://www.w3.org/2000/svg" '
        f'viewBox="0 0 {width} {height}">',
        f'<title id="document-title">{escape(model.name)}</title>',
        '<rect id="background" class="background" width="100%" height="100%"/>',
    ])
    if not embedded:
        out.append(
            f'<text id="river-title" class="title" x="{x}" y="48" '
            f'text-anchor="middle">{escape(model.name)}</text>'
        )
    out.append('<g id="branch-layer" class="svg-layer branch-layer">')
    if css is not None:
        out.insert(2, f"<style>\n{css}\n</style>")

    out.extend(
        _render_mouth_receiver(
            model,
            x,
            y(0),
            debug,
            layout.mouth_receiver_half_width,
            waterway_link_mode,
            diagonal=layout.diagonal, terminal_geometry=plan.terminal_geometry,
            continuation_label_position=(
                plan.label_x_positions.get(("receiver",), x + 20),
                plan.label_positions[("receiver",)]) if ("receiver",) in plan.label_positions else None,
        )
    )
    source_waterbody = _render_source_waterbody(
        model,
        x,
        y(model.main_length_km),
        layout.mouth_receiver_half_width,
        waterway_link_mode, terminal_geometry=plan.terminal_geometry,
    )
    source_waterbody_is_event = bool(
        model.source_waterbody and _unnamed_water_area(
            model.source_waterbody.kind, model.source_waterbody.name,
        )
    )
    if not source_waterbody_is_event:
        out.extend(source_waterbody)
    out.extend(
        _render_source_donor(
            model, x, y(model.main_length_km),
            layout.mouth_receiver_half_width, waterway_link_mode, terminal_geometry=plan.terminal_geometry, diagonal=layout.diagonal,
            angle=metro.source_donor_angle(model, visible_branches, layout.mouth_receiver_half_width),
        )
    )
    out.extend(
        _render_source_formation(
            model,
            x,
            y(model.main_length_km),
            layout.branch_length + 35,
            waterway_link_mode,
            diagonal=layout.diagonal, terminal_geometry=plan.terminal_geometry,
        )
    )

    for branch in visible_branches:
        sign = branch_signs[branch.way_id]
        if layout.diagonal:
            branch_output, branch_cards = _render_metro_branch(
                branch, model, plan, debug, waterway_link_mode,
                show_unnamed_tributaries, show_fish_passes,
            )
            out.extend(branch_output)
            debug_cards.extend(branch_cards)
            continue
        is_fish_pass = branch.waterway_type == "fish_pass"
        fish_pass_class = " branch-object-fish-pass" if is_fish_pass else ""
        underground_class = (
            " branch-object-underground"
            if branch.underground or branch.underground_sections else ""
        )
        rendered_side = "left" if sign < 0 else "right"
        junction_y = y(branch.junction_km)
        side_connections = branch.connections or []
        connection_ys = [y(connection["km"]) for connection in side_connections]
        side_stream_span = None
        short_side_stream = False
        if branch.kind == "side_stream" and branch.rejoin_km is not None:
            if connection_ys:
                side_stream_span = max(connection_ys) - min(connection_ys)
                connection_kms = [connection["km"] for connection in side_connections]
                side_stream_span_km = max(connection_kms) - min(connection_kms)
            else:
                side_stream_span = abs(y(branch.rejoin_km) - junction_y)
                side_stream_span_km = abs(branch.rejoin_km - branch.junction_km)
            # Keep the compact horizontal treatment of physically short side
            # streams independent of the selected vertical presentation mode.
            short_side_stream = (
                proportional_reference_plot * side_stream_span_km / max_km < 48
            )
        branch_offset = (
            layout.short_side_stream_length
            if short_side_stream
            else layout.branch_length
        )
        branch_x = x + sign * branch_offset
        label_anchor = "end" if sign < 0 else "start"
        label_x = branch_x + sign * 12
        accessible_name = _accessible_object_name(
            branch.kind,
            branch.label,
            BRANCH_TITLES,
        )
        out.append(
            f'<g id="branch-way-{branch.way_id}" '
            f'class="branch-object branch-object-{branch.kind} transfer-{branch.transfer_role or "unknown"} '
            f'side-{branch.side or "unknown"} render-side-{rendered_side}'
            f'{fish_pass_class}{underground_class}" data-osm-way-id="{branch.way_id}"'
            + (
                f' data-osm-relation-id="{branch.relation_id}"'
                if branch.relation_id is not None
                else ""
            )
            + (
                f' data-river-id="{escape(branch.river_id, quote=True)}"'
                if branch.river_id and branch.river_id.startswith(("R", "W")) else
                f' data-wikidata-id="{escape(branch.wikidata_id, quote=True)}"'
                if branch.wikidata_id else ""
            )
            + " "
            + _accessibility_attributes(
                accessible_name,
                focusable=not (branch.river_id or branch.wikidata_id) or waterway_link_mode == "none",
            )
            + ">"
        )
        out.append(_accessible_title(accessible_name))

        if branch.kind == "side_stream" and branch.rejoin_km is not None:
            rejoin_y = y(branch.rejoin_km)
            all_connection_ys = sorted(set(connection_ys or [junction_y, rejoin_y]))
            middle_y = (min(all_connection_ys) + max(all_connection_ys)) / 2
            short_class = (
                "branch-side-stream-short"
                if short_side_stream and len(all_connection_ys) == 2
                else "branch-side-stream-long"
            )
            # The two outer ports and the parallel spine are one continuous
            # polyline. Additional ports end with a rounded cap on that spine.
            path_parts = [
                f"M {x} {all_connection_ys[0]:.2f} "
                f"L {branch_x} {all_connection_ys[0]:.2f} "
                f"L {branch_x} {all_connection_ys[-1]:.2f} "
                f"L {x} {all_connection_ys[-1]:.2f}"
            ]
            path_parts.extend(
                f"M {x} {connection_y:.2f} L {branch_x} {connection_y:.2f}"
                for connection_y in all_connection_ys[1:-1]
            )
            out.extend(_render_branch_geometry(branch, plan))
            base_label_y = middle_y + 5
            rendered_label_y = label_positions.get(
                ("branch", branch.way_id),
                base_label_y,
            )
            leader = _label_leader(
                f"branch-label-leader-way-{branch.way_id}",
                branch_x,
                middle_y,
                label_x - sign * 4,
                rendered_label_y - 5,
                "branch-label-leader",
            )
            if leader:
                out.append(leader)
            label = _branch_label(
                branch,
                label_x,
                rendered_label_y,
                label_anchor,
                debug,
                waterway_link_mode,
                width,
                _interaction_hitbox(
                    f"branch-hitbox-way-{branch.way_id}",
                    " ".join(path_parts)
                    + f" M {branch_x:.2f} {middle_y:.2f} "
                    f"L {label_x:.2f} {rendered_label_y - 5:.2f}",
                    "branch-hitbox",
                ),
            )
        else:
            end_x = 2 * x - branch_x if branch.kind == "waterway_contact" else x
            out.extend(_render_branch_geometry(branch, plan))
            base_label_y = junction_y + 5
            rendered_label_y = label_positions.get(
                ("branch", branch.way_id),
                base_label_y,
            )
            leader = _label_leader(
                f"branch-label-leader-way-{branch.way_id}",
                branch_x,
                junction_y,
                label_x - sign * 4,
                rendered_label_y - 5,
                "branch-label-leader",
            )
            if leader:
                out.append(leader)
            label = _branch_label(
                branch,
                label_x,
                rendered_label_y,
                label_anchor,
                debug,
                waterway_link_mode,
                width,
                _interaction_hitbox(
                    f"branch-hitbox-way-{branch.way_id}",
                    f"M {end_x:.2f} {junction_y:.2f} "
                    f"L {branch_x:.2f} {junction_y:.2f} "
                    f"L {label_x:.2f} {rendered_label_y - 5:.2f}",
                    "branch-hitbox",
                ),
            )
        if label:
            out.append(label)
        if branch.kind == "side_stream":
            detail_output, detail_cards = _render_side_details(
                branch, branch_x, sign, y, width, debug, waterway_link_mode,
                show_unnamed_tributaries, show_fish_passes, label_positions,
                side_event_symbols=plan.side_event_symbols, side_route_geometry=plan.side_route_geometry,
                side_tributary_geometry=plan.side_tributary_geometry,
            )
            out.extend(detail_output)
            debug_cards.extend(detail_cards)
        if debug:
            _card_id, card = _branch_debug_card(branch, width)
            debug_cards.append(card)
        out.append("</g>")

    out.extend([
        "</g>",
        '<g id="passage-layer" class="svg-layer passage-layer">',
    ])
    passage_output, passage_events, passage_cards = _render_passages(
        passage_placements,
        flexible_label_sides,
        label_positions,
        x,
        debug,
        width,
        label_x_positions=plan.label_x_positions, passage_shapes=plan.passage_shapes,
        passage_interactions=plan.passage_interactions, passage_labels=plan.passage_labels,
        passage_containers=plan.passage_containers,
    )
    out.extend(passage_output)
    debug_cards.extend(passage_cards)
    out.append("</g>")
    out.extend(_render_main_stem_layer(model, plan))
    if source_waterbody_is_event:
        passage_events = [*source_waterbody, *passage_events]
    event_output, event_cards = _render_event_layer(model, plan, debug, passage_events)
    out.extend(event_output)
    debug_cards.extend(event_cards)

    if legend:
        out.extend(_render_legend_layer(model, plan))

    if debug_cards:
        out.append('<g id="debug-card-layer" class="debug-card-layer">')
        out.extend(debug_cards)
        out.append("</g>")

    out.append("</svg>")
    output.parent.mkdir(parents=True, exist_ok=True)
    from .svg_reuse import compact_svg
    output.write_text(compact_svg("\n".join(out)), encoding="utf-8")
    return output
