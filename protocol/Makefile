# Builds the ADMARK frame library for C, and tests it. `make` alone lists the targets.

PREFIX ?= /usr/local
LIBDIR ?= $(PREFIX)/lib
INCLUDEDIR ?= $(PREFIX)/include
CC ?= cc
CXX ?= c++
CFLAGS ?= -std=c11 -O2 -Wall -Wextra -Wpedantic -Werror

export CARGO_TARGET_DIR ?= $(abspath ../target)
OUT := $(CARGO_TARGET_DIR)/release
SO := $(OUT)/libadmark.so
A := $(OUT)/libadmark.a
HEADER := include/admark.h
VERSION := $(shell sed -n 's/^version *= *"\(.*\)"/\1/p' Cargo.toml)
# What a static libadmark.a needs, from `cargo rustc -- --print native-static-libs`.
STATIC_LIBS := -lgcc_s -lutil -lrt -lpthread -lm -ldl -lc
# Read from the built .so, where build.rs set it; expanded only when a recipe runs.
SONAME = $(shell objdump -p $(SO) | awk '$$1 == "SONAME" {print $$2}')
CBINDGEN := cbindgen --config cbindgen.toml --crate admark-protocol --quiet

define PC
prefix=$(PREFIX)

Name: admark
Description: Builds and reads ADMARK AD42/AD442 control frames
Version: $(VERSION)
Libs: -L$(LIBDIR) -ladmark
Libs.private: $(STATIC_LIBS)
Cflags: -I$(INCLUDEDIR)
endef
export PC

.DEFAULT_GOAL := help
.PHONY: help lib header test header-check ctest python-test lint fixtures install uninstall clean

help: ## List the targets
	@awk 'BEGIN {FS = ":.*## "} /^[a-z-]+:.*## / {printf "  %-13s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

lib: ## Build libadmark.so and libadmark.a, release
	cargo build --release --lib

header: ## Regenerate include/admark.h from the Rust sources (needs cbindgen)
	$(CBINDGEN) --output $(HEADER)

test: ## Run the Rust tests, check the header, run the C smoke tests and the Python tests
	cargo test
	@$(MAKE) --no-print-directory header-check ctest python-test

header-check: ## Fail if include/admark.h is stale; skipped without cbindgen
	@if command -v cbindgen >/dev/null; then \
	  $(CBINDGEN) --output /dev/stdout | diff -u $(HEADER) - && echo "header up to date"; \
	else echo "cbindgen not found: header not checked"; fi

ctest: lib ## Build tests/c/smoke.c against the .so and the .a, run both; compile the header as C++
	ln -sf libadmark.so $(OUT)/$(SONAME)
	$(CC) $(CFLAGS) -Iinclude tests/c/smoke.c -L$(OUT) -ladmark -Wl,-rpath,$(OUT) -o $(OUT)/smoke-shared
	$(OUT)/smoke-shared
	$(CC) $(CFLAGS) -Iinclude tests/c/smoke.c $(A) $(STATIC_LIBS) -o $(OUT)/smoke-static
	$(OUT)/smoke-static
	@if command -v $(CXX) >/dev/null; then \
	  echo '#include <admark.h>' | $(CXX) -std=c++17 -Wall -Wextra -Werror -Iinclude -fsyntax-only -x c++ - \
	  && echo "header compiles as C++"; fi

python-test: lib ## Run the tests of the Python bindings in python/ against the built libadmark.so
	cd python && ADMARK_LIB=$(SO) python3 -I -m unittest discover -s tests -t .

lint: ## Run clippy and check formatting
	cargo clippy --all-targets -- -D warnings
	cargo fmt --check

fixtures: ## Rebuild tests/data/frames.hex from ../research/captures
	python3 -I tests/extract_frames.py ../research/captures/*.pcap > tests/data/frames.hex

install: lib ## Install the libraries, header and admark.pc under DESTDIR/PREFIX
	install -Dm644 $(HEADER) $(DESTDIR)$(INCLUDEDIR)/admark.h && \
	install -Dm755 $(SO) $(DESTDIR)$(LIBDIR)/libadmark.so.$(VERSION) && \
	ln -sf libadmark.so.$(VERSION) $(DESTDIR)$(LIBDIR)/$(SONAME) && \
	ln -sf $(SONAME) $(DESTDIR)$(LIBDIR)/libadmark.so && \
	install -Dm644 $(A) $(DESTDIR)$(LIBDIR)/libadmark.a && \
	install -d $(DESTDIR)$(LIBDIR)/pkgconfig && \
	printf '%s\n' "$$PC" > $(DESTDIR)$(LIBDIR)/pkgconfig/admark.pc

uninstall: ## Remove what install put under DESTDIR/PREFIX
	rm -f $(DESTDIR)$(INCLUDEDIR)/admark.h $(DESTDIR)$(LIBDIR)/libadmark.* $(DESTDIR)$(LIBDIR)/pkgconfig/admark.pc

clean: ## Delete this crate's build output
	cargo clean -p admark-protocol
