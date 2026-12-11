#!/bin/sh
set -eu

exec cargo build --release --locked \
    --manifest-path rust/catalogue-geometry/Cargo.toml \
    --target-dir rust/catalogue-geometry/target
