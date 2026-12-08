# Tasks for the simulator. `make` alone lists them. See README.md.

PYTHON ?= python3
ARGS ?=
ifeq ($(OS),Windows_NT)
PYTHONPATH_SEP := ;
else
PYTHONPATH_SEP := :
endif
export PYTHONPATH := $(abspath ../protocol/python)$(PYTHONPATH_SEP)$(abspath .)

.DEFAULT_GOAL := help
.PHONY: help lib run headless test

help: ## List the targets
	@awk 'BEGIN {FS = ":.*## "} /^[a-z-]+:.*## / {printf "  %-9s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

lib: ## Build libadmark, which the admark package loads
	@$(MAKE) --no-print-directory -C ../protocol lib

run: lib ## Open the window on 127.0.0.1:50675; options in ARGS, such as ARGS="-m ad442"
	$(PYTHON) -m admark_sim $(ARGS)

headless: lib ## No window: one line per frame; Enter prints the state
	$(PYTHON) -m admark_sim --headless $(ARGS)

test: lib ## Run the tests. The window test needs a display, the CLI test target/debug/admark
	$(PYTHON) -m unittest discover -s tests -t .
