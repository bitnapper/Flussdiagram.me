# Thin entry points; no download/build/upload dependencies.
CONFIG ?= $(if $(RIVERFAHRPLAN_CONFIG),$(RIVERFAHRPLAN_CONFIG),$(firstword $(wildcard config/build.local.conf build.local.conf) config/build.local.conf))
ARGS ?=
PYTHON ?= python3

.PHONY: help update-pbf build incremental website catchments upload benchmark
help:
	@printf '%s\n' 'make website      Refresh website from existing manifest (no rendering)'
	@printf '%s\n' 'Setup: cp config/build.conf.example config/build.local.conf' 'make update-pbf   Update explicitly selected PBF extracts' 'make build        Full build with output cleanup' 'make incremental  Reuse unchanged river outputs' 'make catchments   Import official catchments for existing OUTPUT/site/' 'make upload       Publish existing public output (Rust: OUTPUT/site/)' 'make benchmark    Measure isolated repeated Python builds' 'Engine: BUILD_ENGINE=python|rust in CONFIG (see docs/native-operational-build.md)' 'Options: CONFIG=other.conf ARGS="..."'

update-pbf:
	RIVERFAHRPLAN_CONFIG="$(CONFIG)" sh scripts/update-pbf.sh $(ARGS)

build:
	RIVERFAHRPLAN_CONFIG="$(CONFIG)" PYTHON="$(PYTHON)" sh scripts/build.sh $(ARGS)

incremental:
	RIVERFAHRPLAN_CONFIG="$(CONFIG)" PYTHON="$(PYTHON)" sh scripts/build.sh --incremental $(ARGS)

website:
	RIVERFAHRPLAN_CONFIG="$(CONFIG)" PYTHON="$(PYTHON)" sh ./scripts/refresh-website.sh $(ARGS)

catchments:
	RIVERFAHRPLAN_CONFIG="$(CONFIG)" sh -ec 'repo_root=$$PWD; . ./scripts/project-config.sh; exec "$$0" -m riverfahrplan.catchments --all --output "$$BUILD_OUTPUT/site" --cache "$$BUILD_CATCHMENT_CACHE" --jobs "$$BUILD_CATCHMENT_JOBS" "$$@"' "$(PYTHON)" $(ARGS)

upload:
	RIVERFAHRPLAN_CONFIG="$(CONFIG)" sh scripts/upload.sh $(ARGS)

benchmark:
	RIVERFAHRPLAN_CONFIG="$(CONFIG)" PYTHON="$(PYTHON)" sh ./scripts/benchmark-build.sh $(ARGS)
