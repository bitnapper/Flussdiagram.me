# Thin entry points; no download/build/upload dependencies.
CONFIG ?= build.local.conf
ARGS ?=
PYTHON ?= python3

.PHONY: help update-pbf build incremental website upload benchmark
help:
	@printf '%s\n' 'make website      Refresh website from existing manifest (no rendering)'
	@printf '%s\n' 'Setup: cp config/build.conf.example build.local.conf' 'make update-pbf   Update explicitly selected PBF extracts' 'make build        Full build with output cleanup' 'make incremental  Reuse unchanged river outputs' 'make upload       Publish existing public output (Rust: OUTPUT/site/)' 'make benchmark    Measure isolated repeated Python builds' 'Engine: BUILD_ENGINE=python|rust in CONFIG (see docs/native-operational-build.md)' 'Options: CONFIG=other.conf ARGS="..."'

update-pbf:
	RIVERFAHRPLAN_CONFIG="$(CONFIG)" sh ./update-pbf.sh $(ARGS)

build:
	RIVERFAHRPLAN_CONFIG="$(CONFIG)" PYTHON="$(PYTHON)" sh ./build.sh $(ARGS)

incremental:
	RIVERFAHRPLAN_CONFIG="$(CONFIG)" PYTHON="$(PYTHON)" sh ./build.sh --incremental $(ARGS)

website:
	RIVERFAHRPLAN_CONFIG="$(CONFIG)" PYTHON="$(PYTHON)" sh ./scripts/refresh-website.sh $(ARGS)

upload:
	RIVERFAHRPLAN_CONFIG="$(CONFIG)" sh ./upload.sh $(ARGS)

benchmark:
	RIVERFAHRPLAN_CONFIG="$(CONFIG)" PYTHON="$(PYTHON)" sh ./scripts/benchmark-build.sh $(ARGS)
