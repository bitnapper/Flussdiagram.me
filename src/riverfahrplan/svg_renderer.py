from html import escape
from pathlib import Path


BRANCH_LABELS = {
    "tributary": "Zufluss",
    "distributary": "Abfluss",
    "side_stream": "Seitenarm",
}


def _side_sign(side, fallback):
    if side == "left":
        return -1
    if side == "right":
        return 1
    return fallback


def render_svg(model, output, debug=False):
    output = Path(output)
    width = 1500
    top = 130
    bottom = 210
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
.river{stroke:#1769aa;stroke-width:10;fill:none;stroke-linecap:round}
.branch{stroke:#1769aa;stroke-width:5;fill:none;stroke-linecap:round;stroke-linejoin:round}
.event-dot{fill:white;stroke:#111;stroke-width:2}
.km{font-size:12px;fill:#555}
.branch-label{font-size:13px}
.debug{font-size:11px;fill:#777}
.legend-title{font-size:14px;font-weight:bold}
.legend-text{font-size:12px}
</style>""",
        f'<text x="60" y="48" font-size="28" font-weight="bold">{escape(model.name)}</text>',
        '<text x="60" y="74" font-size="13">Flusskilometer entlang des OSM-Gewässergraphen, Mündung = 0 km</text>',
        f'<line class="river" x1="{x}" y1="{y(0):.2f}" x2="{x}" y2="{y(model.main_length_km):.2f}"/>',
    ]

    if debug:
        out.append('<text class="debug" x="60" y="96">Debug-Modus: OSM-Node-/Way-IDs werden angezeigt</text>')

    # Draw branches first so event markers remain visible on top.
    fallback_side = -1
    for branch in model.branches:
        sign = _side_sign(branch.side, fallback_side)
        fallback_side *= -1
        branch_x = x + sign * 150
        junction_y = y(branch.junction_km)
        label_anchor = "end" if sign < 0 else "start"
        label_x = branch_x + sign * 12
        branch_debug = (
            f" [OSM way {branch.way_id}; node {branch.junction_node_id}]"
            if debug
            else ""
        )

        if branch.kind == "side_stream" and branch.rejoin_km is not None:
            rejoin_y = y(branch.rejoin_km)
            upper_y = min(junction_y, rejoin_y)
            lower_y = max(junction_y, rejoin_y)
            out.append(
                f'<path class="branch" d="M {x} {junction_y:.2f} '
                f'L {branch_x} {junction_y:.2f} L {branch_x} {rejoin_y:.2f} '
                f'L {x} {rejoin_y:.2f}"/>'
            )
            middle_y = (upper_y + lower_y) / 2
            out.append(
                f'<text class="branch-label" x="{label_x}" y="{middle_y - 6:.2f}" '
                f'text-anchor="{label_anchor}">{escape(branch.label)}</text>'
            )
            details = f"Seitenarm {branch.junction_km:.1f}–{branch.rejoin_km:.1f} km{branch_debug}"
            if debug and branch.rejoin_node_id is not None:
                details += f"; rejoin node {branch.rejoin_node_id}"
            out.append(
                f'<text class="km" x="{label_x}" y="{middle_y + 11:.2f}" '
                f'text-anchor="{label_anchor}">{escape(details)}</text>'
            )
        else:
            out.append(
                f'<path class="branch" d="M {branch_x} {junction_y:.2f} L {x} {junction_y:.2f}"/>'
            )
            out.append(
                f'<text class="branch-label" x="{label_x}" y="{junction_y - 5:.2f}" '
                f'text-anchor="{label_anchor}">{escape(branch.label)}</text>'
            )
            details = (
                f"{BRANCH_LABELS.get(branch.kind, branch.kind)} · "
                f"{branch.junction_km:.1f} km{branch_debug}"
            )
            out.append(
                f'<text class="km" x="{label_x}" y="{junction_y + 11:.2f}" '
                f'text-anchor="{label_anchor}">{escape(details)}</text>'
            )

    # Branch labels are drawn with their lines; do not repeat them as event text.
    branch_event_kinds = {"tributary", "distributary", "side_stream"}
    visible_events = [event for event in model.events if event.kind not in branch_event_kinds]
    for index, event in enumerate(visible_events):
        yy = y(event.km)
        sign = -1 if index % 2 == 0 else 1
        text_x = x + sign * 24
        anchor = "end" if sign < 0 else "start"
        debug_suffix = f" [OSM node {event.node_id}]" if debug else ""
        out += [
            f'<circle class="event-dot" cx="{x}" cy="{yy:.2f}" r="5"/>',
            f'<text x="{text_x}" y="{yy + 5:.2f}" font-size="13" text-anchor="{anchor}">'
            f'{event.km:.1f} km — {escape(event.label + debug_suffix)}</text>',
        ]

    legend_x = 60
    legend_y = height - 145
    out += [
        f'<text class="legend-title" x="{legend_x}" y="{legend_y}">Legende</text>',
        f'<line class="river" x1="{legend_x}" y1="{legend_y + 28}" x2="{legend_x + 55}" y2="{legend_y + 28}"/>',
        f'<text class="legend-text" x="{legend_x + 70}" y="{legend_y + 32}">Hauptlauf</text>',
        f'<path class="branch" d="M {legend_x} {legend_y + 52} L {legend_x + 55} {legend_y + 52}"/>',
        f'<text class="legend-text" x="{legend_x + 70}" y="{legend_y + 56}">Zu-/Abfluss; Seite folgt der OSM-Geometrie</text>',
        f'<path class="branch" d="M {legend_x} {legend_y + 78} L {legend_x + 20} {legend_y + 78} L {legend_x + 20} {legend_y + 105} L {legend_x} {legend_y + 105}"/>',
        f'<text class="legend-text" x="{legend_x + 70}" y="{legend_y + 96}">Seitenarm: Ausleitung, paralleler Lauf, Wiedereinmündung</text>',
        f'<circle class="event-dot" cx="{legend_x + 7}" cy="{legend_y + 126}" r="5"/>',
        f'<text class="legend-text" x="{legend_x + 70}" y="{legend_y + 130}">Punktereignis (z. B. Wehr, Furt, Quelle)</text>',
    ]

    out.append("</svg>")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("\n".join(out), encoding="utf-8")
    return output
