# Builds the zerodsp command-line tool, and tests it. `make` alone lists the targets.

PREFIX ?= /usr/local
BINDIR ?= $(PREFIX)/bin

export CARGO_TARGET_DIR ?= $(abspath ../target)
BIN := $(CARGO_TARGET_DIR)/release/zerodsp
LICENSES := THIRD_PARTY_LICENSES.txt
ABOUT := cargo about generate -c ../about.toml --locked --fail

.DEFAULT_GOAL := help
.PHONY: help build test lint licenses licenses-check install uninstall clean

help: ## List the targets
	@awk 'BEGIN {FS = ":.*## "} /^[a-z-]+:.*## / {printf "  %-10s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

build: ## Build ../target/release/zerodsp
	cargo build --release --bin zerodsp

test: ## Run the unit tests and the end-to-end tests against a fake unit; check the licenses
	cargo test
	@$(MAKE) --no-print-directory licenses-check

lint: ## Run clippy and check formatting
	cargo clippy --all-targets -- -D warnings
	cargo fmt --check

licenses: ## Regenerate THIRD_PARTY_LICENSES.txt from Cargo.lock (needs cargo-about)
	$(ABOUT) -o $(LICENSES) about.hbs

licenses-check: ## Fail if THIRD_PARTY_LICENSES.txt is stale; skipped without cargo-about
	@if cargo about --version >/dev/null 2>&1; then \
	  $(ABOUT) -o $(LICENSES).tmp about.hbs 2>/dev/null && diff -u $(LICENSES) $(LICENSES).tmp && rm $(LICENSES).tmp && echo "licenses up to date"; \
	else echo "cargo-about not found: licenses not checked"; fi

install: build ## Install zerodsp under DESTDIR/PREFIX
	install -Dm755 $(BIN) $(DESTDIR)$(BINDIR)/zerodsp

uninstall: ## Remove what install put under DESTDIR/PREFIX
	rm -f $(DESTDIR)$(BINDIR)/zerodsp

clean: ## Delete this crate's build output
	cargo clean -p zerodsp-cli
