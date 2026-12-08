# Builds, tests and installs every part: protocol, cli, gui. `make` alone lists the targets.

PDF_DEPS := docs/wire-format.md docs/wire-format.yaml $(wildcard docs/figures/*)

.DEFAULT_GOAL := help
.PHONY: help build test lint run install uninstall docs site check-sensitive hide-sensitive hooks clean

help: ## List the targets
	@awk 'BEGIN {FS = ":.*## "} /^[a-z-]+:.*## / {printf "  %-16s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

build: ## Build libadmark, the admark CLI and the GUI, release
	$(MAKE) -C protocol lib
	$(MAKE) -C cli build
	$(MAKE) -C gui release

test: ## Run the tests of protocol, cli and gui
	$(MAKE) -C protocol test
	$(MAKE) -C cli test
	$(MAKE) -C gui test

lint: ## Run clippy and check formatting; syntax-check the GUI's JavaScript
	$(MAKE) -C protocol lint
	$(MAKE) -C cli lint
	$(MAKE) -C gui lint

run: ## Start the GUI, debug build
	$(MAKE) -C gui run

install: ## Install the library, header, admark.pc and admark under DESTDIR/PREFIX
	$(MAKE) -C protocol install
	$(MAKE) -C cli install

uninstall: ## Remove what install put under DESTDIR/PREFIX
	$(MAKE) -C protocol uninstall
	$(MAKE) -C cli uninstall

docs: docs/wire-format.pdf ## Build docs/wire-format.pdf from docs/wire-format.md (needs pandoc and pdflatex)

docs/wire-format.pdf: $(PDF_DEPS)
	pandoc -f markdown+gfm_auto_identifiers --metadata-file=docs/wire-format.yaml --resource-path=docs $< -o $@

site: ## Build the HTML site into docs/site/_build/html (pip install -r docs/site/requirements.txt)
	python3 -m sphinx -W --keep-going -b html docs/site docs/site/_build/html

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
