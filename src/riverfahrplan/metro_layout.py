"""Geometry for the optional metro layout, independent of SVG serialization."""

import math
from bisect import bisect_left
from dataclasses import dataclass
from html import escape
import textwrap


ANGLE = 30
SLOPE = math.tan(math.radians(ANGLE))


def source_donor_angle(model, branches, half_width):
    """Separate a through donor from an incoming branch on the same source bank."""
    donor = model.source_donor
    if donor is None or donor.connection_kind == "continuation":
        return ANGLE
    upstream_side = 1 if donor.flow_direction == "left" else -1
    fallback = -1
    angle = ANGLE
    for branch in branches:
        sign = {"left": -1, "right": 1}.get(branch.side, fallback)
        fallback *= -1
        if (branch.junction_node_id == model.source_node_id and sign == upstream_side
                and branch.kind in {"tributary", "transfer"} and not is_outgoing(branch)):
            height = len(label_lines(branch, sign)) * 20 + 4
            rise = half_width * SLOPE + height + 24
            angle = max(angle, 2 * ANGLE, math.degrees(math.atan2(rise, half_width)))
    return angle


def is_outgoing(branch):
    return branch.kind == "distributary" or (
        branch.kind == "transfer" and branch.transfer_role == "source"
    )


def source_through_owners(branches, source_node_id):
    """Share one label for a directed, identified waterway at the source.

    Names or rounded kilometres alone never establish a shared connection.
    Keep every branch and its OSM identity; only consolidate its annotation.
    """
    groups = {}
    for branch in branches:
        if branch.junction_node_id != source_node_id or not branch.label:
            continue
        if branch.kind not in {"tributary", "distributary", "transfer"}:
            continue
        if branch.kind == "transfer" and branch.transfer_role not in {"source", "destination"}:
            continue
        identity = (("relation", branch.relation_id) if branch.relation_id is not None
                    else ("river", branch.river_id or branch.wikidata_id))
        if identity[1] is None:
            continue
        groups.setdefault((identity, branch.label), []).append(branch)
    owners = {}
    for group in groups.values():
        incoming = [branch for branch in group if not is_outgoing(branch)]
        outgoing = [branch for branch in group if is_outgoing(branch)]
        if not incoming or not outgoing:
            continue
        incoming_sides = {branch.side for branch in incoming}
        outgoing_sides = {branch.side for branch in outgoing}
        if (len(incoming_sides) != 1 or len(outgoing_sides) != 1
                or incoming_sides | outgoing_sides != {"left", "right"}):
            continue
        owners.update((branch.way_id, incoming[0].way_id) for branch in group)
    return owners


def label_lines(branch, sign):
    if branch.side_distance_km is not None:
        return textwrap.wrap(branch.label or "", width=36, break_long_words=True)
    if branch.kind == "side_stream" and branch.rejoin_km is not None:
        km = f"{branch.junction_km:.1f}–{branch.rejoin_km:.1f} km"
    else:
        km = f"{branch.junction_km:.1f} km"
    name = branch.label or ""
    if len(name) > 36:
        return [*textwrap.wrap(name, width=36, break_long_words=True), km]
    if not name:
        return [km]
    return [f"{km} — {name}" if sign > 0 else f"{name} — {km}"]


def text_width(text):
    # Reserve the 16px label size used by the website and metro exports.
    return sum(15 if char in "MW@%" or ord(char) > 0x2FFF else 10 for char in text)


def text_box(x, y, angle, sign, lines):
    length = max(map(text_width, lines), default=0)
    u0, u1 = (-length, 0) if sign < 0 else (0, length)
    v0, v1 = -(len(lines) - 1) * 20 - 18, 6
    cosine, sine = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    corners = [(x + u * cosine - v * sine, y + u * sine + v * cosine)
               for u in (u0, u1) for v in (v0, v1)]
    return (min(p[0] for p in corners), min(p[1] for p in corners),
            max(p[0] for p in corners), max(p[1] for p in corners))


def overlaps(first, second, gap=8):
    return not (first[2] + gap <= second[0] or second[2] + gap <= first[0]
                or first[3] + gap <= second[1] or second[3] + gap <= first[1])


def line_obstacle(line, box, padding=4, gap=8):
    """Only reserve the part of a connector crossing a label's vertical band."""
    x1, y1, x2, y2 = line
    low, high = box[1] - gap - padding, box[3] + gap + padding
    if y1 == y2:
        if not low <= y1 <= high:
            return None
        start, end = 0, 1
    else:
        start, end = sorted(((low - y1) / (y2 - y1), (high - y1) / (y2 - y1)))
        start, end = max(0, start), min(1, end)
        if start > end:
            return None
    points = [(x1 + (x2 - x1) * t, y1 + (y2 - y1) * t) for t in (start, end)]
    return (min(p[0] for p in points) - padding, min(p[1] for p in points) - padding,
            max(p[0] for p in points) + padding, max(p[1] for p in points) + padding)


def fan_connections(groups):
    """Give coincident connections parallel 30° lanes joined by a short bus."""
    for group in groups:
        if len(group) < 2:
            continue
        height = max((len(label.lines) - 1) * 20 + 24 for label in group)
        step = (height + 8) / math.sin(math.radians(ANGLE))
        for index, label in enumerate(group[1:], 1):
            label.origin_x += label.sign * index * step


def labels_overlap(first, second, gap=8):
    # Parallel fan lanes have overlapping axis-aligned boxes even when their
    # rotated text footprints are separate. Test their common local axes.
    if not (first.key[0] == second.key[0] == "branch"
            and first.km == second.km and first.sign == second.sign
            and first.outgoing == second.outgoing
            and first.origin_x != second.origin_x and first.angle == second.angle):
        return overlaps(first.box, second.box, gap)
    cosine, sine = math.cos(math.radians(first.angle)), math.sin(math.radians(first.angle))
    dx, dy = second.x - first.x, second.y - first.y
    du, dv = dx * cosine + dy * sine, -dx * sine + dy * cosine
    def bounds(label, u, v):
        width = max(map(text_width, label.lines), default=0)
        return (u - width if label.sign < 0 else u,
                v - (len(label.lines) - 1) * 20 - 18,
                u if label.sign < 0 else u + width, v + 6)
    return overlaps(bounds(first, 0, 0), bounds(second, du, dv), gap)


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

    def position(self):
        direction = 1 if self.outgoing else -1
        # Retain an explicit angle while the collision search extends a ray.
        self.angle = 0 if self.horizontal else self.angle or self.sign * direction * ANGLE
        slope = math.tan(math.radians(abs(self.angle)))
        self.outer_x = self.origin_x + self.sign * self.length
        self.outer_y = direction * self.length * slope
        self.x = self.outer_x + self.sign * 8
        self.y = self.outer_y + direction * 8 * slope
        # Align the baseline with the lower longitudinal edge of the stroke.
        self.x -= math.sin(math.radians(self.angle)) * self.line_width / 2
        self.y += math.cos(math.radians(self.angle)) * self.line_width / 2
        self.box = text_box(self.x, self.y, self.angle, self.sign, self.lines)

    def markup(self, object_id, css_class):
        if not self.lines:
            return ""
        anchor = "end" if self.sign < 0 else "start"
        lines = "".join(
            f'<tspan x="{self.x:.2f}" dy="{-(len(self.lines) - 1) * 20 if index == 0 else 20}">{escape(line)}</tspan>'
            for index, line in enumerate(self.lines)
        )
        return (f'<text id="{object_id}" class="{css_class} metro-label" '
                f'x="{self.x:.2f}" y="{self.y:.2f}" text-anchor="{anchor}" '
                f'transform="rotate({self.angle:.2f} {self.x:.2f} {self.y:.2f})">'
                f'{lines}</text>')


def side_offset(index, span):
    return min(22, max(8, span / (2 * SLOPE))) + index * 8


def side_port_path(inner_x, outer_x, start_y, end_y):
    """Clamp both diagonal elbows so even tiny spans cannot reverse."""
    delta = min(abs(outer_x - inner_x) * SLOPE, abs(end_y - start_y) / 2)
    direction = 1 if end_y >= start_y else -1
    first_y, last_y = start_y + direction * delta, end_y - direction * delta
    return (f"M {inner_x:.2f} {start_y:.2f} L {outer_x:.2f} {first_y:.2f} "
            f"L {outer_x:.2f} {last_y:.2f} L {inner_x:.2f} {end_y:.2f}",
            first_y, last_y)


def prepare(labels, anchors, original_y, original_plot, top):
    """Reserve complete rotated footprints before distributing main anchors."""
    rows = {}
    for label in labels:
        label.position()
        if not label.lines:
            continue
        others = rows.setdefault(label.km, [])
        # Several connections at the same node fan out along their own ray.
        # Do not move their text away from the associated outer endpoint.
        while any(labels_overlap(label, other) for other in others):
            label.length += 12
            label.position()
        others.append(label)
    extents = {km: (max(18, -min(item.box[1] for item in items)),
                    max(18, max(item.box[3] for item in items)))
               for km, items in rows.items()}
    ordered = sorted(set(anchors) | set(rows), reverse=True)
    top = max(top, extents.get(ordered[0], (18, 18))[0] + 24)
    positions = [top]
    for upper, lower in zip(ordered, ordered[1:]):
        gap = max(original_y(lower) - original_y(upper), 54,
                  extents.get(upper, (18, 18))[1]
                  + extents.get(lower, (18, 18))[0] + 24)
        positions.append(positions[-1] + gap)
    plot = max(original_plot, positions[-1] - top)
    if len(positions) > 1 and positions[-1] - top < plot:
        factor = plot / (positions[-1] - top)
        positions = [top + (p - top) * factor for p in positions]
    ascending = list(reversed(ordered))
    def y(km):
        if len(ordered) == 1:
            return top + plot / 2
        upper = min(max(bisect_left(ascending, km), 1), len(ascending) - 1)
        low, high = ascending[upper - 1:upper + 1]
        index = len(ordered) - 1 - upper
        fraction = (km - low) / (high - low)
        return positions[index + 1] + fraction * (positions[index] - positions[index + 1])
    return plot, y, top


def finalize(labels, x, y):
    for label in labels:
        label.outer_x += x
        label.outer_y += y(label.km)
        label.x += x
        label.y += y(label.km)
        label.box = text_box(label.x, label.y, label.angle, label.sign, label.lines)
    return {label.key: label for label in labels}
