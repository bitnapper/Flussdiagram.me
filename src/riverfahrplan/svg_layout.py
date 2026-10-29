"""Shared SVG layout values, independent of render algorithms."""
from dataclasses import dataclass
from pathlib import Path

DEFAULT_STYLESHEET = Path(__file__).with_name("styles") / "default.css"


@dataclass(frozen=True)
class SvgLayout:
    width: int
    main_x: int
    branch_length: int
    short_side_stream_length: int
    mouth_receiver_half_width: int
    top: int = 100
    diagonal: bool = False


SVG_LAYOUT_PRESETS = {
    "metro": SvgLayout(
        width=800, main_x=400, branch_length=42,
        short_side_stream_length=24, mouth_receiver_half_width=60, diagonal=True,
    ),
    "compact": SvgLayout(
        width=800,
        main_x=400,
        branch_length=75,
        short_side_stream_length=35,
        mouth_receiver_half_width=90,
    ),
    "wide": SvgLayout(
        width=1500,
        main_x=750,
        branch_length=150,
        short_side_stream_length=70,
        mouth_receiver_half_width=120,
    ),
}


