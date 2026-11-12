"""Validated SVG publication through the Rust renderer."""
from .build_options import DEFAULT_LAYOUT_PRESET, DEFAULT_VERTICAL_SCALE
from .svg_output import prepare_output
from .artifact_writes import staged_artifact


def render_retained_svg(model, output, debug=False, show_unnamed_tributaries=False,
                        show_fish_passes=False, legend=False,
                        layout_preset=DEFAULT_LAYOUT_PRESET,
                        vertical_scale=DEFAULT_VERTICAL_SCALE,
                        stylesheet_path=None, stylesheet_reference=None,
                        embedded=False, waterway_link_mode='direct', *,
                        rust_command, retained_model_key):
    from .worker_session import RustWorkerSession
    if not isinstance(rust_command, RustWorkerSession) or retained_model_key is None:
        raise ValueError('native publication SVG requires its held native model')
    output, layout, css = prepare_output(output, layout_preset, waterway_link_mode,
                                          stylesheet_path, stylesheet_reference)
    from .river_document_rust import render_planned
    options = dict(debug=debug, embedded=embedded, legend=legend,
                   show_unnamed_tributaries=show_unnamed_tributaries,
                   show_fish_passes=show_fish_passes, vertical_scale=vertical_scale)
    with staged_artifact(output) as staged:
        render_planned(model, layout, options, rust_command,
            mode=waterway_link_mode, stylesheet=css, stylesheet_reference=stylesheet_reference,
            output_path=staged, retained_model_key=retained_model_key, native_publication=True)
    return output


def render_saved_svg(model, output, debug=False, show_unnamed_tributaries=False,
                     show_fish_passes=False, legend=False,
                     layout_preset=DEFAULT_LAYOUT_PRESET,
                     vertical_scale=DEFAULT_VERTICAL_SCALE,
                     stylesheet_path=None, stylesheet_reference=None,
                     embedded=False, waterway_link_mode='direct', *,
                     backend='rust', rust_command=None, retained_model_key=None):
    """Render a full decoded model, optionally using its held worker model."""
    from dataclasses import replace
    from .backend_selection import validate_backend
    from .river_document_rust import render_planned
    if backend != 'rust':
        raise ValueError('saved native SVG requires the Rust backend')
    validate_backend(backend, rust_command)
    model = replace(model,
        passages=[p for p in model.passages if p.kind != 'oxbow'],
        mouth_receiver=(None if model.mouth_receiver is not None
                        and model.mouth_receiver.kind == 'oxbow' else model.mouth_receiver),
        source_waterbody=(None if model.source_waterbody is not None
                          and model.source_waterbody.kind == 'oxbow' else model.source_waterbody))
    output, layout, css = prepare_output(output, layout_preset, waterway_link_mode,
                                       stylesheet_path, stylesheet_reference)
    options = dict(debug=debug, embedded=embedded, legend=legend,
                   show_unnamed_tributaries=show_unnamed_tributaries,
                   show_fish_passes=show_fish_passes, vertical_scale=vertical_scale)
    with staged_artifact(output) as staged:
        render_planned(model, layout, options, rust_command,
            mode=waterway_link_mode, stylesheet=css,
            stylesheet_reference=stylesheet_reference, output_path=staged,
            retained_model_key=retained_model_key)
    return output
