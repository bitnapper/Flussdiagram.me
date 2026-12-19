#!/bin/sh
# Install an already built binary; rules, Unicode, layouts and CSS are embedded.
set -eu
if [ "$#" -ne 2 ]; then
    echo 'Usage: install-native-runtime.sh ABSOLUTE_PREFIX RELEASE_BINARY' >&2
    exit 2
fi
runtime_prefix=$1
runtime_binary=$2
case "$runtime_prefix" in /*) ;; *) echo 'Installation prefix must be absolute.' >&2; exit 2 ;; esac
if [ ! -f "$runtime_binary" ] || [ ! -x "$runtime_binary" ]; then
    echo 'Release binary must be an executable file.' >&2
    exit 2
fi
mkdir -p "$runtime_prefix/bin"
install -m 755 "$runtime_binary" "$runtime_prefix/bin/flussdiagramme-catalogue-geometry"
