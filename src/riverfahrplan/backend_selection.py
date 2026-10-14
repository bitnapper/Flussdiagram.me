"""Explicit selection of the already verified native model boundaries."""
MODEL_BOUNDARIES = (
    "path", "stem", "events", "projection", "crossings", "structure", "dam",
    "passages", "polygons", "waterbodies", "sources", "connections", "donor",
    "context", "side_paths", "topology", "groups", "side_metadata", "side_routes",
    "underground", "underground_flags", "transfers", "direct_branches",
    "side_features", "canal", "finalize",
)


def validate_backend(backend, rust_command=None):
    if backend not in {"python", "rust", "compare"}:
        raise ValueError(f"unknown model backend: {backend}")
    if backend != "python" and not rust_command:
        raise ValueError("Rust model backend requires --rust-command")
    return backend


def model_options(backend, rust_command):
    validate_backend(backend, rust_command)
    if backend == "python":
        return {}
    return {**{name + "_backend": backend for name in MODEL_BOUNDARIES},
            "rust_command": rust_command}
