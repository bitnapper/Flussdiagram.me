# Local setup and operational entry points.
CONFIG ?= $(if $(RIVERFAHRPLAN_CONFIG),$(RIVERFAHRPLAN_CONFIG),config/build.local.conf)
ARGS ?=
PYTHON ?= $(if $(wildcard .venv/bin/python),$(CURDIR)/.venv/bin/python,python3)

.PHONY: help setup update-pbf build incremental website catchments upload benchmark
help:
	@printf '%s\n' 'make setup        Prepare .venv and build the local Rust worker'
	@printf '%s\n' 'make website      Refresh website from existing manifest (no rendering)'
	@printf '%s\n' 'Setup: cp config/build.conf.example config/build.local.conf' 'make update-pbf   Update explicitly selected PBF extracts' 'make build        Full build with output cleanup' 'make incremental  Reuse unchanged river outputs' 'make catchments   Import official catchments for existing OUTPUT/site/' 'make upload       Publish existing public output (Rust: OUTPUT/site/)' 'make benchmark    Measure isolated repeated builds' 'Engine: Rust (see REGIONAL.md)' 'Options: CONFIG=other.conf ARGS="..."'

setup:
	@test -x .venv/bin/python || "$(PYTHON)" -m venv .venv
	.venv/bin/python -m pip install --upgrade pip
	.venv/bin/python -m pip install -e .
	sh scripts/build-worker.sh
	@printf '\n%s\n' 'Python-Umgebung in der aktuellen Shell aktivieren:' '  . .venv/bin/activate'

build incremental website catchments benchmark: export PATH := $(CURDIR)/.venv/bin:$(PATH)

update-pbf:
	RIVERFAHRPLAN_CONFIG="$(CONFIG)" sh scripts/update-pbf.sh $(ARGS)

build:
	RIVERFAHRPLAN_CONFIG="$(CONFIG)" PYTHON="$(PYTHON)" RIVERFAHRPLAN_BUILD_LOCAL_WORKER=1 sh scripts/build.sh $(ARGS)

incremental:
	RIVERFAHRPLAN_CONFIG="$(CONFIG)" PYTHON="$(PYTHON)" RIVERFAHRPLAN_BUILD_LOCAL_WORKER=1 sh scripts/build.sh --incremental $(ARGS)

website:
	RIVERFAHRPLAN_CONFIG="$(CONFIG)" PYTHON="$(PYTHON)" sh ./scripts/refresh-website.sh $(ARGS)

catchments:
	RIVERFAHRPLAN_CONFIG="$(CONFIG)" sh -ec 'repo_root=$$PWD; . ./scripts/project-config.sh; exec "$$0" -m riverfahrplan.catchments --all --output "$$BUILD_OUTPUT/site" --cache "$$BUILD_CATCHMENT_CACHE" --jobs "$$BUILD_CATCHMENT_JOBS" "$$@"' "$(PYTHON)" $(ARGS)

upload:
	RIVERFAHRPLAN_CONFIG="$(CONFIG)" sh scripts/upload.sh $(ARGS)

benchmark:
	RIVERFAHRPLAN_CONFIG="$(CONFIG)" PYTHON="$(PYTHON)" sh ./scripts/benchmark-build.sh $(ARGS)
