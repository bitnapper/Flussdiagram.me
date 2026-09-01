from html import escape
from pathlib import Path


BRANCH_LABELS = {
    "tributary": "Zufluss",
    "distributary": "Abfluss",
    "side_stream": "Seitenarm",
}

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
    "source": "Quelle / oberes Ende",
    "mouth": "Mündung",
    "named_point": "Benannter Punkt",
}


def _side_sign(side, fallback):
    if side == "left":
        return -1
    if side == "right":
        return 1
    return fallback


def _node_url(node_id):
    return f"https://www.openstreetmap.org/node/{node_id}"


def _way_url(way_id):
    return f"https://www.openstreetmap.org/way/{way_id}"


def _event_symbol(event, x, yy):
    """Return a CSS-classed SVG symbol for a main-stem event."""
    css = f"event-symbol event-{event.kind}"
    title = escape(EVENT_TITLES.get(event.kind, event.kind))
    if event.kind == "ford":
        points = f"{x},{yy - 7:.2f} {x + 7},{yy:.2f} {x},{yy + 7:.2f} {x - 7},{yy:.2f}"
        shape = f'<polygon class="{css}" points="{points}"/>'
    elif event.kind == "weir":
        shape = f'<rect class="{css}" x="{x - 10}" y="{yy - 4:.2f}" width="20" height="8"/>'
    elif event.kind in {"mouth", "source"}:
        radius = 9 if event.kind == "mouth" else 7
        shape = f'<circle class="{css}" cx="{x}" cy="{yy:.2f}" r="{radius}"/>'
    else:
        shape = f'<circle class="{css}" cx="{x}" cy="{yy:.2f}" r="5"/>'
    return f'<title>{title}</title>{shape}'


def _flow_marker(x, yy, sign, kind):
    """Small horizontal triangle: tributary points in, distributary points out."""
    toward_main = -sign if kind == "distributary" else sign
    center = x - sign * 28
    apex_x = center + toward_main * 7
    base_x = center - toward_main * 5
    points = f"{apex_x},{yy:.2f} {base_x},{yy - 5:.2f} {base_x},{yy + 5:.2f}"
    return f'<polygon class="flow-marker flow-{kind}" points="{points}"/>'


def render_svg(model, output, debug=False):
    output = Path(output)
    width = 1500
    top = 130
    bottom = 230
    x = 750
    plot = max(900, 300 + len(model.events) * 34 + len(model.branches) * 16)
    height = top + plot + bottom
    max_km = max(model.main_length_km, 0.001)

    def y(km):
        return top + plot * (1 - km / max_km)

    out = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="white"/>',
        """<style>
text{font-family:sans-serif;fill:#111}
a{text-decoration:none} a:hover text{text-decoration:underline}
.river{stroke:#1769aa;stroke-width:10;fill:none;stroke-linecap:round}
.branch{stroke:#1769aa;stroke-width:5;fill:none;stroke-linecap:round;stroke-linejoin:round}
.branch-label{font-size:13px}
.flow-marker{fill:#1769aa;stroke:none}
.event-symbol{fill:white;stroke:#111;stroke-width:2}
.event-weir{fill:#fff;stroke:#111;stroke-width:2}
.event-ford{fill:#fff;stroke:#111;stroke-width:2}
.event-mouth,.event-source{fill:white;stroke:#1769aa;stroke-width:4}
.event-dam{fill:#ddd;stroke:#111;stroke-width:2}
.event-waterfall{fill:#fff;stroke:#111;stroke-width:3}
.event-rapids{fill:#fff;stroke:#111;stroke-width:2;stroke-dasharray:2 2}
.event-lock_gate,.event-sluice_gate,.event-floodgate{fill:#fff;stroke:#111;stroke-width:2}
.event-fish_pass,.event-spring,.event-named_point{fill:#fff;stroke:#111;stroke-width:2}
.debug{font-size:11px;fill:#777}
.legend-title{font-size:14px;font-weight:bold}
.legend-text{font-size:12px}
</style>""",
        f'<text x="60" y="48" font-size="28" font-weight="bold">{escape(model.name)}</text>',
        '<text x="60" y="74" font-size="13">Flusskilometer entlang des OSM-Gewässergraphen, Mündung = 0 km</text>',
        f'<line class="river" x1="{x}" y1="{y(0):.2f}" x2="{x}" y2="{y(model.main_length_km):.2f}"/>',
    ]

    if debug:
        out.append('<text class="debug" x="60" y="96">Debug-Modus: OSM-Objekte und Roh-Tags werden angezeigt</text>')

    # Draw branches first so event markers remain visible on top.
    fallback_side = -1
    for branch in model.branches:
        sign = _side_sign(branch.side, fallback_side)
        fallback_side *= -1
        branch_x = x + sign * 150
        junction_y = y(branch.junction_km)
        label_anchor = "end" if sign < 0 else "start"
        label_x = branch_x + sign * 12
        way_href = escape(_way_url(branch.way_id), quote=True)

        if branch.kind == "side_stream" and branch.rejoin_km is not None:
            rejoin_y = y(branch.rejoin_km)
            out.append(
                f'<a href="{way_href}" target="_blank"><title>OSM way {branch.way_id}</title>'
                f'<path class="branch branch-side-stream" d="M {x} {junction_y:.2f} '
                f'L {branch_x} {junction_y:.2f} L {branch_x} {rejoin_y:.2f} '
                f'L {x} {rejoin_y:.2f}"/></a>'
            )
            middle_y = (junction_y + rejoin_y) / 2
            visible_label = branch.label
            if visible_label:
                text = f"{visible_label} — {branch.junction_km:.1f}–{branch.rejoin_km:.1f} km"
            elif debug:
                text = f"Seitenarm {branch.junction_km:.1f}–{branch.rejoin_km:.1f} km"
            else:
                text = ""
            if debug:
                tags = []
                if branch.waterway_type:
                    tags.append(f"waterway={branch.waterway_type}")
                if branch.ref:
                    tags.append(f"ref={branch.ref}")
                text += f" [OSM way {branch.way_id}; node {branch.junction_node_id}"
                if branch.rejoin_node_id is not None:
                    text += f"; rejoin node {branch.rejoin_node_id}"
                text += "]"
                if tags:
                    text += " (" + "; ".join(tags) + ")"
            if text:
                out.append(
                    f'<a href="{way_href}" target="_blank"><text class="branch-label" '
                    f'x="{label_x}" y="{middle_y + 5:.2f}" text-anchor="{label_anchor}">'
                    f'{escape(text)}</text></a>'
                )
        else:
            out.append(
                f'<a href="{way_href}" target="_blank"><title>OSM way {branch.way_id}</title>'
                f'<path class="branch branch-{branch.kind}" d="M {branch_x} {junction_y:.2f} L {x} {junction_y:.2f}"/></a>'
            )
            if branch.kind in {"tributary", "distributary"}:
                out.append(_flow_marker(x, junction_y, sign, branch.kind))
            text_parts = []
            if branch.label:
                text_parts.append(branch.label)
            text_parts.append(f"{BRANCH_LABELS.get(branch.kind, branch.kind)} · {branch.junction_km:.1f} km")
            if debug:
                debug_parts = [f"OSM way {branch.way_id}", f"node {branch.junction_node_id}"]
                tags = []
                if branch.waterway_type:
                    tags.append(f"waterway={branch.waterway_type}")
                if branch.ref:
                    tags.append(f"ref={branch.ref}")
                text_parts.append("[" + "; ".join(debug_parts) + "]")
                if tags:
                    text_parts.append("(" + "; ".join(tags) + ")")
            text = " — ".join(text_parts[:2])
            if len(text_parts) > 2:
                text += " " + " ".join(text_parts[2:])
            out.append(
                f'<a href="{way_href}" target="_blank"><text class="branch-label" '
                f'x="{label_x}" y="{junction_y + 5:.2f}" text-anchor="{label_anchor}">'
                f'{escape(text)}</text></a>'
            )

    # Branches are represented separately; main-stem events remain point symbols.
    for index, event in enumerate(model.events):
        yy = y(event.km)
        sign = -1 if index % 2 == 0 else 1
        text_x = x + sign * 24
        anchor = "end" if sign < 0 else "start"
        node_href = escape(_node_url(event.node_id), quote=True)
        label = f"{event.km:.1f} km"
        if event.label:
            label += f" — {event.label}"
        if debug:
            label += f" [OSM node {event.node_id}]"
        out.append(
            f'<a href="{node_href}" target="_blank">{_event_symbol(event, x, yy)}'
            f'<text x="{text_x}" y="{yy + 5:.2f}" font-size="13" text-anchor="{anchor}">'
            f'{escape(label)}</text></a>'
        )

    legend_x = 60
    legend_y = height - 165
    out += [
        f'<text class="legend-title" x="{legend_x}" y="{legend_y}">Legende</text>',
        f'<line class="river" x1="{legend_x}" y1="{legend_y + 28}" x2="{legend_x + 55}" y2="{legend_y + 28}"/>',
        f'<text class="legend-text" x="{legend_x + 70}" y="{legend_y + 32}">Hauptlauf</text>',
        f'<path class="branch" d="M {legend_x} {legend_y + 52} L {legend_x + 55} {legend_y + 52}"/>',
        f'<polygon class="flow-marker" points="{legend_x + 48},{legend_y + 52} {legend_x + 38},{legend_y + 47} {legend_x + 38},{legend_y + 57}"/>',
        f'<text class="legend-text" x="{legend_x + 70}" y="{legend_y + 56}">Zu-/Abfluss: waagerecht; Dreieck zeigt die Fließrichtung</text>',
        f'<path class="branch" d="M {legend_x} {legend_y + 78} L {legend_x + 20} {legend_y + 78} L {legend_x + 20} {legend_y + 105} L {legend_x} {legend_y + 105}"/>',
        f'<text class="legend-text" x="{legend_x + 70}" y="{legend_y + 96}">Seitenarm: Ausleitung, paralleler Lauf, Wiedereinmündung</text>',
        f'<rect class="event-symbol event-weir" x="{legend_x}" y="{legend_y + 120}" width="20" height="8"/>',
        f'<polygon class="event-symbol event-ford" points="{legend_x + 42},{legend_y + 124} {legend_x + 49},{legend_y + 131} {legend_x + 42},{legend_y + 138} {legend_x + 35},{legend_y + 131}"/>',
        f'<circle class="event-symbol event-mouth" cx="{legend_x + 68}" cy="{legend_y + 130}" r="7"/>',
        f'<text class="legend-text" x="{legend_x + 90}" y="{legend_y + 134}">CSS-Symbole für Ereignisse und Endpunkte</text>',
    ]

    out.append("</svg>")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("\n".join(out), encoding="utf-8")
    return output
