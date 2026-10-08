# Thin entry points; no download/build/upload dependencies.
CONFIG ?= build.local.conf
ARGS ?=

.PHONY: help update-pbf build incremental upload
help:
	@printf '%s\n' 'Setup: cp config/build.conf.example build.local.conf' 'make update-pbf   Update explicitly selected PBF extracts' 'make build        Full build with output cleanup' 'make incremental  Reuse unchanged river outputs' 'make upload       Publish existing output' 'Options: CONFIG=other.conf ARGS="..."'

update-pbf:
	RIVERFAHRPLAN_CONFIG="$(CONFIG)" sh ./update-pbf.sh $(ARGS)

build:
	RIVERFAHRPLAN_CONFIG="$(CONFIG)" sh ./build.sh $(ARGS)

incremental:
	RIVERFAHRPLAN_CONFIG="$(CONFIG)" sh ./build.sh --incremental $(ARGS)

upload:
	RIVERFAHRPLAN_CONFIG="$(CONFIG)" sh ./upload.sh $(ARGS)
