# Local setup and operational entry points.
CONFIG ?= $(if $(FLUSSDIAGRAMME_CONFIG),$(FLUSSDIAGRAMME_CONFIG),config/build.local.conf)
ARGS ?=
PYTHON ?= $(if $(wildcard .venv/bin/python),$(CURDIR)/.venv/bin/python,python3)

.PHONY: help size validate setup check-tools update-pbf build incremental website catchments upload benchmark
help:
	@echo 'make check-tools   Check external tools without installing anything'
	@printf '%s\n' 'make size         Measure local build and site (OUTPUT=path ARGS="--details --json")'
	@printf '%s\n' 'make validate     Check an existing site with Nu (optional, SITE=path/to/site)'
	@printf '%s\n' 'make setup        Prepare .venv and build the local Rust worker'
	@printf '%s\n' 'make website      Refresh website from existing manifest (no rendering)'
	@printf '%s\n' 'Setup: cp config/build.conf.example config/build.local.conf' 'make update-pbf   Update explicitly selected PBF extracts' 'make build        Full build with output cleanup' 'make incremental  Reuse unchanged river outputs' 'make catchments   Import official catchments for existing OUTPUT/site/' 'make upload       Publish existing public output (Rust: OUTPUT/site/)' 'make benchmark    Measure isolated repeated builds' 'Engine: Rust (see REGIONAL.md)' 'Options: CONFIG=other.conf ARGS="..."'

size:
	@set -eu; repo_root="$(CURDIR)"; \
	if [ -z "$${OUTPUT:-}" ]; then \
	    FLUSSDIAGRAMME_CONFIG="$(CONFIG)"; . scripts/project-config.sh; OUTPUT="$$BUILD_OUTPUT"; \
	fi; \
	"$(PYTHON)" scripts/analyze-build-size.py --disk "$$OUTPUT" $(ARGS)

validate:
	@FLUSSDIAGRAMME_CONFIG="$(CONFIG)" sh scripts/validate-site.sh

check-tools:
	@FLUSSDIAGRAMME_CONFIG="$(filter-out config/build.local.conf,$(CONFIG))" sh scripts/check-tools.sh

setup:
	@set -e; python="$(PYTHON)"; \
	if [ -x .venv/bin/python ]; then python=.venv/bin/python; fi; \
	"$$python" -c 'import sys; sys.version_info >= (3, 10) or sys.exit("Fehler: Python >= 3.10 erforderlich. Gefunden: %s (%s). Aktuelles Python mit PYTHON=/pfad/zu/python3 wählen und eine veraltete .venv vorher umbenennen." % (sys.version.split()[0], sys.executable))'; \
	test -x .venv/bin/python || "$$python" -m venv .venv
	.venv/bin/python -m pip install --upgrade pip
	.venv/bin/python -m pip install -e .
	@$(MAKE) --no-print-directory check-tools
	sh scripts/build-worker.sh
	@printf '\n%s\n' 'Python-Umgebung in der aktuellen Shell aktivieren:' '  . .venv/bin/activate'

build incremental website catchments benchmark: export PATH := $(CURDIR)/.venv/bin:$(PATH)

update-pbf:
	@FLUSSDIAGRAMME_PBF_COMPACT=1 FLUSSDIAGRAMME_CONFIG="$(CONFIG)" sh scripts/update-pbf.sh $(ARGS)

build:
	FLUSSDIAGRAMME_CONFIG="$(CONFIG)" PYTHON="$(PYTHON)" FLUSSDIAGRAMME_BUILD_LOCAL_WORKER=1 sh scripts/build.sh $(ARGS)

incremental:
	FLUSSDIAGRAMME_CONFIG="$(CONFIG)" PYTHON="$(PYTHON)" FLUSSDIAGRAMME_BUILD_LOCAL_WORKER=1 sh scripts/build.sh --incremental $(ARGS)

website:
	FLUSSDIAGRAMME_CONFIG="$(CONFIG)" PYTHON="$(PYTHON)" FLUSSDIAGRAMME_BUILD_LOCAL_WORKER=1 sh ./scripts/refresh-website.sh $(ARGS)

catchments:
	FLUSSDIAGRAMME_CONFIG="$(CONFIG)" sh -ec 'repo_root=$$PWD; . ./scripts/project-config.sh; exec "$$0" -m flussdiagramme.catchments --all --output "$$BUILD_OUTPUT/site" --cache "$$BUILD_CATCHMENT_CACHE" --jobs "$$BUILD_CATCHMENT_JOBS" "$$@"' "$(PYTHON)" $(ARGS)

upload:
	FLUSSDIAGRAMME_CONFIG="$(CONFIG)" sh scripts/upload.sh $(ARGS)

benchmark:
	FLUSSDIAGRAMME_CONFIG="$(CONFIG)" PYTHON="$(PYTHON)" sh ./scripts/benchmark-build.sh $(ARGS)
