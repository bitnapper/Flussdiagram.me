"""Public CLI choices and parsers, independent of rendering/build implementations."""
import argparse

DEFAULT_LAYOUT_PRESET = "compact"
DEFAULT_VERTICAL_SCALE = "uniform"
VERTICAL_SCALE_MODES = ("proportional", "uniform")
WATERWAY_LINK_MODES = ("direct", "host", "none", "standalone")
LAYOUT_PRESET_NAMES = ("compact", "metro", "wide")
DEFAULT_SITE_URL = "https://flussdiagram.me/"
DEFAULT_RUST_COMMAND = "rust/catalogue-geometry/target/release/flussdiagramme-catalogue-geometry"


def parse_jobs(value):
    if value == "auto":
        return value
    try:
        jobs = int(value)
    except (TypeError, ValueError) as exc:
        raise argparse.ArgumentTypeError(
            "jobs muss 'auto' oder mindestens 1 sein"
        ) from exc
    if jobs < 1:
        raise argparse.ArgumentTypeError(
            "jobs muss 'auto' oder mindestens 1 sein"
        )
    return jobs


def parse_region_bbox(value):
    try:
        bbox = tuple(float(part.strip()) for part in value.split(","))
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            "Bounding Box muss vier kommagetrennte Zahlen enthalten"
        ) from exc
    if len(bbox) != 4:
        raise argparse.ArgumentTypeError(
            "Bounding Box muss MIN_LON,MIN_LAT,MAX_LON,MAX_LAT enthalten"
        )
    if bbox[0] >= bbox[2] or bbox[1] >= bbox[3]:
        raise argparse.ArgumentTypeError(
            "Bounding Box benötigt MIN_LON < MAX_LON und MIN_LAT < MAX_LAT"
        )
    return bbox
