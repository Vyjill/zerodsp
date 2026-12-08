# Tests the admark-link crate. `make` alone lists the targets.

export CARGO_TARGET_DIR ?= $(abspath ../target)

.DEFAULT_GOAL := help
.PHONY: help test lint clean

help: ## List the targets
	@awk 'BEGIN {FS = ":.*## "} /^[a-z-]+:.*## / {printf "  %-6s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

test: ## Run the tests against a fake unit on 127.0.0.1
	cargo test -p admark-link

lint: ## Run clippy and check formatting
	cargo clippy -p admark-link --all-targets -- -D warnings
	cargo fmt -p admark-link --check

clean: ## Delete this crate's build output
	cargo clean -p admark-link
