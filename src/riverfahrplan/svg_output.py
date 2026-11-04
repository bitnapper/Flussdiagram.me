"""Shared SVG output, layout and stylesheet validation."""
from pathlib import Path
from .build_options import WATERWAY_LINK_MODES
from .svg_layout import SVG_LAYOUT_PRESETS, DEFAULT_STYLESHEET


def prepare_output(output, layout_preset, waterway_link_mode, stylesheet_path, stylesheet_reference):
    output = Path(output)
    try:
        layout = SVG_LAYOUT_PRESETS[layout_preset]
    except KeyError as exc:
        choices = ", ".join(sorted(SVG_LAYOUT_PRESETS))
        raise ValueError(
            f"Unbekanntes SVG-Layout-Preset {layout_preset!r}; verfügbar: {choices}"
        ) from exc
    if waterway_link_mode not in WATERWAY_LINK_MODES:
        choices = ", ".join(WATERWAY_LINK_MODES)
        raise ValueError(
            f"Unbekannter Gewässer-Linkmodus {waterway_link_mode!r}; "
            f"verfügbar: {choices}"
        )
    if stylesheet_path is not None and stylesheet_reference is not None:
        raise ValueError(
            "stylesheet_path und stylesheet_reference schließen sich gegenseitig aus"
        )
    if stylesheet_reference is None:
        stylesheet = Path(stylesheet_path) if stylesheet_path else DEFAULT_STYLESHEET
        css = stylesheet.read_text(encoding="utf-8")
    else:
        css = None

    return output, layout, css
