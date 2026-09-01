from html import escape
from pathlib import Path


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
    "mouth": "Mündung",
    "named_point": "Benannter Punkt",
}

RECEIVER_TITLES = {
    "river": "Fluss",
    "stream": "Bach",
    "canal": "Kanal",
    "drain": "Graben",
    "ditch": "Graben",
    "lake": "See",
    "pond": "Teich",
    "reservoir": "Stausee",
    "basin": "Becken",
    "sea": "Meer",
    "water": "Gewässerfläche",
}

AREA_RECEIVERS = {"lake", "pond", "reservoir", "basin", "sea", "water"}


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


def _event_symbol(event, x, yy, css_prefix="event"):
    css = f"event-symbol event-{event.kind} {css_prefix}-symbol"
    title = escape(EVENT_TITLES.get(event.kind, event.kind))
    symbol_id = f"{css_prefix}-symbol-node-{event.node_id}"
    if event.kind == "ford":
        points = f"{x},{yy - 7:.2f} {x + 7},{yy:.2f} {x},{yy + 7:.2f} {x - 7},{yy:.2f}"
        shape = f'<polygon id="{symbol_id}" class="{css}" points="{points}"/>'
    elif event.kind == "weir":
        shape = f'<rect id="{symbol_id}" class="{css}" x="{x - 10}" y="{yy - 4:.2f}" width="20" height="8"/>'
    elif event.kind in {"mouth", "source"}:
        radius = 9 if event.kind == "mouth" else 7
        shape = f'<circle id="{symbol_id}" class="{css}" cx="{x}" cy="{yy:.2f}" r="{radius}"/>'
    else:
        shape = f'<circle id="{symbol_id}" class="{css}" cx="{x}" cy="{yy:.2f}" r="5"/>'
    return f'<title>{title}</title>{shape}'


def _branch_label(branch, x, yy, anchor, debug):
    if branch.kind == "side_stream":
        if branch.label:
            base = f"{branch.label} — {branch.junction_km:.1f}–{branch.rejoin_km:.1f} km"
        elif not debug:
            return ""
        else:
            base = f"{branch.junction_km:.1f}–{branch.rejoin_km:.1f} km"
    else:
        base = f"{branch.junction_km:.1f} km"
        if branch.label:
            base = f"{branch.label} — {base}"

    parts = [escape(base)]
    if debug:
        parts.append(' <tspan class="debug">[</tspan>')
        parts.append(_debug_object_link("way", branch.way_id))
        parts.append('<tspan class="debug">; </tspan>')
        parts.append(_debug_object_link("node", branch.junction_node_id))
        if branch.rejoin_node_id is not None:
            parts.append('<tspan class="debug">; </tspan>')
            parts.append(_debug_object_link("node", branch.rejoin_node_id, f"OSM node {branch.rejoin_node_id} rejoin"))
        parts.append('<tspan class="debug">]</tspan>')
        tags = []
        if branch.waterway_type:
            tags.append(f"waterway={branch.waterway_type}")
        if branch.ref:
            tags.append(f"ref={branch.ref}")
        if tags:
            parts.append(f' <tspan class="debug">({escape("; ".join(tags))})</tspan>')

    return (
        f'<text id="branch-label-way-{branch.way_id}" '
        f'class="branch-label branch-label-{branch.kind}" x="{x}" y="{yy:.2f}" '
        f'text-anchor="{anchor}">{"".join(parts)}</text>'
    )


def _render_mouth_receiver(model, x, mouth_y, debug):
    receiver = model.mouth_receiver
    if receiver is None:
        return []

    object_id = f"mouth-receiver-{receiver.object_type}-{receiver.osm_id}"
    kind = receiver.kind or "unknown"
    classes = f"mouth-receiver receiver-{kind}"
    if receiver.bank:
        classes += f" receiver-bank-{receiver.bank}"
    out = [f'<g id="{object_id}" class="{classes}">']

    if kind in AREA_RECEIVERS:
        out.append(
            f'<rect id="mouth-receiver-shape" class="mouth-receiver-shape receiver-area" '
            f'x="{x - 120}" y="{mouth_y - 16:.2f}" width="240" height="32" rx="16"/>'
        )
    else:
        out.append(
            f'<line id="mouth-receiver-line" class="mouth-receiver-line" '
            f'x1="{x - 120}" y1="{mouth_y:.2f}" x2="{x + 120}" y2="{mouth_y:.2f}"/>'
        )

    if receiver.name:
        out.append(
            f'<text id="mouth-receiver-label" class="mouth-receiver-label" '
            f'x="{x}" y="{mouth_y + 48:.2f}" text-anchor="middle">{escape(receiver.name)}</text>'
        )
    out.append("</g>")
    return out


def _mouth_debug(model, x, mouth_y):
    parts = ['<tspan class="debug">[</tspan>']
    parts.append(_debug_object_link("node", model.mouth_node_id))
    if model.mouth_receiver is not None:
        receiver = model.mouth_receiver
        parts.append('<tspan class="debug">; </tspan>')
        parts.append(_debug_object_link(receiver.object_type, receiver.osm_id))
        kind = receiver.kind or "unknown"
        parts.append(f'<tspan class="debug">; {escape(RECEIVER_TITLES.get(kind, kind))}</tspan>')
    parts.append('<tspan class="debug">]</tspan>')
    return (
        f'<text id="mouth-debug" class="debug mouth-debug" x="{x}" '
        f'y="{mouth_y + 68:.2f}" text-anchor="middle">{"".join(parts)}</text>'
    )


def _legend_symbol(kind, x, y):
    dummy = type("LegendEvent", (), {"kind": kind, "node_id": 0})()
    return _event_symbol(dummy, x, y, css_prefix=f"legend-{kind}")


def render_svg(model, output, debug=False):
    output = Path(output)
    width = 1500
    top = 100
    bottom = 310
    x = 750
    plot = max(900, 300 + len(model.events) * 34 + len(model.branches) * 16)
    height = top + plot + bottom
    max_km = max(model.main_length_km, 0.001)

    def y(km):
        return top + plot * (1 - km / max_km)

    out = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg id="riverfahrplan" class="riverfahrplan" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}">',
        """<defs>
<!-- Flow texture: mostly blue water line with narrow white chevron cuts.
     There are deliberately no separate arrowheads at line ends. -->
<pattern id="flow-right" class="flow-pattern flow-pattern-right" patternUnits="userSpaceOnUse" width="34" height="10">
  <rect class="flow-water" x="0" y="0" width="34" height="10"/>
  <path class="flow-gap" d="M25 1 L31 5 L25 9"/>
</pattern>
<pattern id="flow-left" class="flow-pattern flow-pattern-left" patternUnits="userSpaceOnUse" width="34" height="10">
  <rect class="flow-water" x="0" y="0" width="34" height="10"/>
  <path class="flow-gap" d="M9 1 L3 5 L9 9"/>
</pattern>
<pattern id="flow-down" class="flow-pattern flow-pattern-down" patternUnits="userSpaceOnUse" width="10" height="34">
  <rect class="flow-water" x="0" y="0" width="10" height="34"/>
  <path class="flow-gap" d="M1 25 L5 31 L9 25"/>
</pattern>
</defs>
<style>
text{font-family:sans-serif;fill:#111;font-weight:normal;stroke:none}
.background{fill:white}
.title{font-size:28px;font-weight:bold}
.river{stroke:#1769aa;stroke-width:10;fill:none;stroke-linecap:round}
.main-stem{stroke:url(#flow-down);stroke-width:10;stroke-linecap:butt}
.branch{stroke:#1769aa;stroke-width:5;fill:none;stroke-linecap:round;stroke-linejoin:round}
.branch-side-stream{}
/* Tributaries point toward the main stem, distributaries away from it. */
.branch-object-tributary.side-left .branch-tributary,
.branch-object-distributary.side-right .branch-distributary{stroke:url(#flow-right);stroke-width:5;stroke-linecap:butt}
.branch-object-tributary.side-right .branch-tributary,
.branch-object-distributary.side-left .branch-distributary{stroke:url(#flow-left);stroke-width:5;stroke-linecap:butt}
/* Unknown-side branches stay solid rather than inventing a direction. */
.branch-object-tributary.side-unknown .branch-tributary,
.branch-object-distributary.side-unknown .branch-distributary{stroke:#1769aa;stroke-width:5}
.flow-water{fill:#1769aa;stroke:none}
.flow-gap{fill:none;stroke:white;stroke-width:2;stroke-linecap:butt;stroke-linejoin:miter}
.branch-label{font-size:13px;font-weight:normal;stroke:none}
.event-symbol{fill:white;stroke:#111;stroke-width:2}
.event-weir{fill:#fff;stroke:#111;stroke-width:2}
.event-ford{fill:#fff;stroke:#111;stroke-width:2}
.event-mouth,.event-source{fill:white;stroke:#1769aa;stroke-width:4}
.event-dam{fill:#ddd;stroke:#111;stroke-width:2}
.event-waterfall{fill:#fff;stroke:#111;stroke-width:3}
.event-rapids{fill:#fff;stroke:#111;stroke-width:2;stroke-dasharray:2 2}
.event-lock_gate,.event-sluice_gate,.event-floodgate{fill:#fff;stroke:#111;stroke-width:2}
.event-fish_pass,.event-spring,.event-named_point{fill:#fff;stroke:#111;stroke-width:2}
.event-label{font-size:13px;font-weight:normal;stroke:none}
.event-label-mouth{text-anchor:middle}
.mouth-receiver-line{stroke:#1769aa;stroke-width:8;fill:none;stroke-linecap:round}
.mouth-receiver.receiver-bank-left .mouth-receiver-line{stroke:url(#flow-right);stroke-width:8;stroke-linecap:butt}
.mouth-receiver.receiver-bank-right .mouth-receiver-line{stroke:url(#flow-left);stroke-width:8;stroke-linecap:butt}
.receiver-area{fill:#e7f3fb;stroke:#1769aa;stroke-width:3}
.mouth-receiver-label{font-size:13px;font-weight:normal;stroke:none}
.debug{font-size:11px;fill:#777;font-weight:normal;stroke:none}
.debug-link{text-decoration:none}.debug-link:hover tspan{text-decoration:underline}
.legend-title{font-size:14px;font-weight:bold}
.legend-text{font-size:12px;font-weight:normal;stroke:none}
</style>""",
        '<rect id="background" class="background" width="100%" height="100%"/>',
        f'<text id="river-title" class="title" x="60" y="48">{escape(model.name)}</text>',
        f'<line id="main-stem" class="river main-stem" x1="{x}" y1="{y(model.main_length_km):.2f}" x2="{x}" y2="{y(0):.2f}"/>',
    ]

    fallback_side = -1
    for branch in model.branches:
        sign = _side_sign(branch.side, fallback_side)
        fallback_side *= -1
        branch_x = x + sign * 150
        junction_y = y(branch.junction_km)
        label_anchor = "end" if sign < 0 else "start"
        label_x = branch_x + sign * 12
        out.append(
            f'<g id="branch-way-{branch.way_id}" '
            f'class="branch-object branch-object-{branch.kind} side-{branch.side or "unknown"}">'
        )

        if branch.kind == "side_stream" and branch.rejoin_km is not None:
            rejoin_y = y(branch.rejoin_km)
            out.append(
                f'<path id="branch-path-way-{branch.way_id}" class="branch branch-side-stream" '
                f'd="M {x} {junction_y:.2f} L {branch_x} {junction_y:.2f} '
                f'L {branch_x} {rejoin_y:.2f} L {x} {rejoin_y:.2f}"/>'
            )
            middle_y = (junction_y + rejoin_y) / 2
            label = _branch_label(branch, label_x, middle_y + 5, label_anchor, debug)
        else:
            out.append(
                f'<path id="branch-path-way-{branch.way_id}" '
                f'class="branch branch-{branch.kind}" '
                f'd="M {branch_x} {junction_y:.2f} L {x} {junction_y:.2f}"/>'
            )
            label = _branch_label(branch, label_x, junction_y + 5, label_anchor, debug)
        if label:
            out.append(label)
        out.append("</g>")

    out.extend(_render_mouth_receiver(model, x, y(0), debug))

    for index, event in enumerate(model.events):
        yy = y(event.km)
        is_mouth = event.kind == "mouth"
        if is_mouth:
            text_x = x
            text_y = yy + 26
            anchor = "middle"
        else:
            sign = -1 if index % 2 == 0 else 1
            text_x = x + sign * 24
            text_y = yy + 5
            anchor = "end" if sign < 0 else "start"

        out.append(
            f'<g id="event-node-{event.node_id}" '
            f'class="event event-object event-object-{event.kind}">'
        )
        out.append(_event_symbol(event, x, yy))

        label = f"{event.km:.1f} km"
        if event.label:
            label += f" — {event.label}"
        text_parts = [escape(label)]
        if debug and not is_mouth:
            text_parts.append(' <tspan class="debug">[</tspan>')
            text_parts.append(_debug_object_link("node", event.node_id))
            text_parts.append('<tspan class="debug">]</tspan>')
        out.append(
            f'<text id="event-label-node-{event.node_id}" class="event-label event-label-{event.kind}" '
            f'x="{text_x}" y="{text_y:.2f}" text-anchor="{anchor}">{"".join(text_parts)}</text>'
        )
        out.append("</g>")

    if debug:
        out.append(_mouth_debug(model, x, y(0)))

    legend_kinds = []
    for event in model.events:
        if event.kind not in legend_kinds:
            legend_kinds.append(event.kind)
    branch_kinds = []
    for branch in model.branches:
        if branch.kind not in branch_kinds:
            branch_kinds.append(branch.kind)

    legend_x = 60
    legend_y = height - 250
    row = 0
    out.append(f'<g id="legend" class="legend"><text class="legend-title" x="{legend_x}" y="{legend_y}">Legende</text>')
    row += 1
    yy = legend_y + row * 24
    out.append(f'<line class="river main-stem" x1="{legend_x}" y1="{yy - 12}" x2="{legend_x}" y2="{yy + 12}"/>')
    out.append(f'<text class="legend-text" x="{legend_x + 70}" y="{yy + 4}">Hauptlauf</text>')

    branch_names = {"tributary": "Zufluss", "distributary": "Abfluss", "side_stream": "Seitenarm"}
    for kind in branch_kinds:
        row += 1
        yy = legend_y + row * 24
        if kind == "side_stream":
            out.append(
                f'<path class="branch branch-side-stream" d="M {legend_x} {yy} L {legend_x + 18} {yy} '
                f'L {legend_x + 18} {yy + 12} L {legend_x} {yy + 12}"/>'
            )
        else:
            out.append(f'<line class="branch" x1="{legend_x}" y1="{yy}" x2="{legend_x + 55}" y2="{yy}"/>')
        out.append(f'<text class="legend-text" x="{legend_x + 70}" y="{yy + 4}">{branch_names.get(kind, kind)}</text>')

    for kind in legend_kinds:
        row += 1
        yy = legend_y + row * 24
        out.append(_legend_symbol(kind, legend_x + 10, yy))
        out.append(f'<text class="legend-text" x="{legend_x + 70}" y="{yy + 4}">{escape(EVENT_TITLES.get(kind, kind))}</text>')

    if model.mouth_receiver:
        row += 1
        yy = legend_y + row * 24
        receiver = model.mouth_receiver
        kind = receiver.kind or "unknown"
        if kind in AREA_RECEIVERS:
            out.append(f'<rect class="mouth-receiver-shape receiver-area" x="{legend_x}" y="{yy - 7}" width="55" height="14" rx="7"/>')
        else:
            out.append(f'<line class="mouth-receiver-line" x1="{legend_x}" y1="{yy}" x2="{legend_x + 55}" y2="{yy}"/>')
        out.append(f'<text class="legend-text" x="{legend_x + 70}" y="{yy + 4}">Mündungsgewässer ({escape(RECEIVER_TITLES.get(kind, kind))})</text>')
    out.append("</g>")

    out.append("</svg>")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("\n".join(out), encoding="utf-8")
    return output