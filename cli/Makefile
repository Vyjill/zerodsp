# Builds the zerodsp command-line tool, and tests it. `make` alone lists the targets.

PREFIX ?= /usr/local
BINDIR ?= $(PREFIX)/bin

export CARGO_TARGET_DIR ?= $(abspath ../target)
BIN := $(CARGO_TARGET_DIR)/release/zerodsp

.DEFAULT_GOAL := help
.PHONY: help build test lint install uninstall clean

help: ## List the targets
	@awk 'BEGIN {FS = ":.*## "} /^[a-z-]+:.*## / {printf "  %-10s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

build: ## Build ../target/release/zerodsp
	cargo build --release --bin zerodsp

test: ## Run the unit tests and the end-to-end tests against a fake unit
	cargo test

lint: ## Run clippy and check formatting
	cargo clippy --all-targets -- -D warnings
	cargo fmt --check

install: build ## Install zerodsp under DESTDIR/PREFIX
	install -Dm755 $(BIN) $(DESTDIR)$(BINDIR)/zerodsp

uninstall: ## Remove what install put under DESTDIR/PREFIX
	rm -f $(DESTDIR)$(BINDIR)/zerodsp

clean: ## Delete this crate's build output
	cargo clean -p zerodsp-cli
