# Builds, tests and installs every part: protocol, link, cli, gui, simulator. `make` alone lists the targets.

PDF_DEPS := docs/wire-format.md docs/wire-format.yaml $(wildcard docs/figures/*)
VENV := .venv
# Sphinx 9.2 needs Python 3.13+. Ubuntu 24.04's python3 is 3.12, so a newer one on PATH comes first.
SITE_PYTHON ?= $(firstword $(foreach p,python3.14 python3.13,$(shell command -v $(p))) python3)

.DEFAULT_GOAL := help
.PHONY: help build test lint run sim install uninstall docs site check-sensitive hide-sensitive hooks clean

help: ## List the targets
	@awk 'BEGIN {FS = ":.*## "} /^[a-z-]+:.*## / {printf "  %-16s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

build: ## Build libzerodsp, the zerodsp CLI and the GUI, release
	$(MAKE) -C protocol lib
	$(MAKE) -C cli build
	$(MAKE) -C gui release

test: ## Run the tests of protocol, link, cli, gui, simulator and the conformance tool
	$(MAKE) -C protocol test
	$(MAKE) -C link test
	$(MAKE) -C cli test
	$(MAKE) -C gui test
	$(MAKE) -C simulator test
	$(MAKE) -C research/conformance test

lint: ## Run clippy and check formatting; syntax-check the GUI's JavaScript
	$(MAKE) -C protocol lint
	$(MAKE) -C link lint
	$(MAKE) -C cli lint
	$(MAKE) -C gui lint

run: ## Start the GUI, debug build
	$(MAKE) -C gui run

sim: ## Open the simulator window on 127.0.0.1:50675; see simulator/README.md
	$(MAKE) -C simulator run

install: ## Install the library, header, zerodsp.pc and zerodsp under DESTDIR/PREFIX
	$(MAKE) -C protocol install
	$(MAKE) -C cli install

uninstall: ## Remove what install put under DESTDIR/PREFIX
	$(MAKE) -C protocol uninstall
	$(MAKE) -C cli uninstall

docs: docs/wire-format.pdf ## Build docs/wire-format.pdf from docs/wire-format.md (needs pandoc and pdflatex)

docs/wire-format.pdf: $(PDF_DEPS)
	pandoc -f markdown+gfm_auto_identifiers --metadata-file=docs/wire-format.yaml --resource-path=docs $< -o $@

site: $(VENV)/.site-deps ## Build the HTML site into docs/site/_build/html; installs Sphinx into .venv
	$(VENV)/bin/python -m sphinx -W --keep-going -b html docs/site docs/site/_build/html

# Creates the venv if missing; reinstalls when requirements.txt changes.
$(VENV)/.site-deps: docs/site/requirements.txt
	$(SITE_PYTHON) -m venv $(VENV)
	$(VENV)/bin/pip install -r $<
	touch $@

check-sensitive: ## List the values of .env and public IPs left in what git would publish; fail if any
	python3 -I tools/sensitive.py check

hide-sensitive: ## Replace them in place with dummies, then check
	python3 -I tools/sensitive.py hide
	python3 -I tools/sensitive.py check

hooks: ## Make git run check-sensitive before each commit
	git config core.hooksPath .githooks

clean: ## Delete the build output of every part and the Python caches
	cargo clean
	$(MAKE) -C gui clean
	rm -rf docs/site/_build
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
