"""Publish catalogue tiles through the Rust worker."""
def write_web_catalogue(catalogue, manifest, output_dir, *, backend='rust', rust_command=None, input_files=False):
    from .backend_selection import validate_backend
    validate_backend(backend, rust_command)
    from .catalogue_tiles_rust import write
    return write(catalogue, manifest, output_dir, backend=backend, rust_command=rust_command, input_files=input_files)
