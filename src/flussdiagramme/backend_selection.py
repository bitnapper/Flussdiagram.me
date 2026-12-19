"""Validate native adapter calls; there is a single build implementation."""
def validate_backend(backend, rust_command):
    if backend != 'rust':
        raise ValueError('Only the Rust backend is supported')

