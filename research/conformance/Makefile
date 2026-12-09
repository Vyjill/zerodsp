# Tasks for the conformance tool. `make` alone lists them. See README.md.

PYTHON ?= python3
ARGS ?=
PCAP ?=
ifeq ($(OS),Windows_NT)
PYTHONPATH_SEP := ;
else
PYTHONPATH_SEP := :
endif
export PYTHONPATH := $(abspath ../../protocol/python)$(PYTHONPATH_SEP)$(abspath ../../simulator)$(PYTHONPATH_SEP)$(abspath .)

.DEFAULT_GOAL := help
.PHONY: help lib run replay plan test

help: ## List the targets
	@awk 'BEGIN {FS = ":.*## "} /^[a-z-]+:.*## / {printf "  %-7s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

lib: ## Build libzerodsp, which the zerodsp package loads
	@$(MAKE) --no-print-directory -C ../../protocol lib

run: lib ## Open the window; uv installs Scapy and Pillow. Options in ARGS, such as ARGS="--iface eth0"
	uv run zerodsp-conformance $(ARGS)

replay: lib ## Play a capture into the window, no unit needed: make replay PCAP=../captures/<file>.pcap
	uv run zerodsp-conformance --replay $(PCAP) $(ARGS)

plan: ## Write the default plan to plan.json, to edit it, then run it with ARGS="--plan plan.json"
	$(PYTHON) -m zerodsp_conformance --write-plan plan.json

test: lib ## Run the tests. Window tests need a display, capture tests Scapy (`uv sync`)
	$(PYTHON) -m unittest discover -s tests -t .
