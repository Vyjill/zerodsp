# Tasks for ZeroDSP, the desktop GUI. `make` alone lists them.

PORT ?= 8000
MOCK := ui/mock/session.json
# The Licenses tab of the Info view. Tauri embeds ui/ at compile time, so it is generated before each build.
LICENSES := ui/licenses.html
TAURI_LIBS := webkit2gtk-4.1 javascriptcoregtk-4.1 libsoup-3.0

ifeq ($(OS),Windows_NT)
RUN_COMMAND := cargo run -p zerodsp-gui
GUI_BINARY := target/release/zerodsp-gui.exe
deps: ## Check that the system libraries Tauri needs are installed
	@echo Skipping the WebKitGTK check on Windows; Tauri uses WebView2.
else ifeq ($(shell uname -s),Darwin)
RUN_COMMAND := RUST_BACKTRACE=1 cargo run -p zerodsp-gui
GUI_BINARY := target/release/zerodsp-gui
deps: ## Check that the system libraries Tauri needs are installed
	@echo Skipping the WebKitGTK check on macOS: Tauri uses the system WKWebView.
else
RUN_COMMAND := RUST_BACKTRACE=1 cargo run -p zerodsp-gui
GUI_BINARY := target/release/zerodsp-gui
deps: ## Check that the system libraries Tauri needs are installed
	@pkg-config --exists $(TAURI_LIBS) || { \
	  echo "WebKitGTK dev libraries missing. Install them with:"; \
	  echo "  sudo apt install libwebkit2gtk-4.1-dev build-essential curl wget file libxdo-dev \\"; \
	  echo "    libssl-dev libayatana-appindicator3-dev librsvg2-dev"; \
	  exit 1; }
endif

.DEFAULT_GOAL := help
.PHONY: help run release deps licenses preview mock test lint lint-shell clean

help: ## List the targets
	@awk 'BEGIN {FS = ":.*## "} /^[a-z-]+:.*## / {printf "  %-9s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

run: deps $(LICENSES) ## Run the app, debug build: backtraces on, inspector on Ctrl+Shift+I
	$(RUN_COMMAND)

# Without custom-protocol, Tauri stays in dev mode even in a release build: devCsp, dev asset lookup.
release: deps $(LICENSES) ## Build the optimised production binary
	cargo build --release -p zerodsp-gui --features tauri/custom-protocol
	@echo Built $(GUI_BINARY)

licenses: $(LICENSES) ## Generate ui/licenses.html from Cargo.lock (needs cargo-about)

$(LICENSES): Cargo.lock about.hbs ../about.toml
	cargo about generate -c ../about.toml -m src-tauri/Cargo.toml --locked --fail about.hbs > $@.tmp && mv $@.tmp $@

preview: $(MOCK) ## Serve the GUI to a browser on localhost:PORT (8000), no Tauri needed
	python3 -m http.server -b 127.0.0.1 -d ui $(PORT)

mock: $(MOCK) ## Regenerate the browser preview data from Session::mock

$(MOCK): $(wildcard core/src/*.rs) core/examples/dump_mock.rs
	cargo run -q -p zerodsp-core --example dump_mock > $@.tmp && mv $@.tmp $@

test: ## Run the Rust model tests and the JavaScript tests
	cargo test -p zerodsp-core
	node --test ui-tests/*.test.js

lint: ## Run clippy on the model and syntax-check every JavaScript module
	cargo clippy -p zerodsp-core --all-targets -- -D warnings
	@for f in ui/js/*.js ui/js/pages/*.js ui-tests/*.js; do node --check $$f || exit 1; done

lint-shell: deps ## Run clippy on the Tauri shell, which needs the WebKitGTK libraries
	cargo clippy -p zerodsp-gui --all-targets --locked -- -D warnings

clean: ## Delete Cargo build output (target/)
	cargo clean
