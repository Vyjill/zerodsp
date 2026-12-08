#!/usr/bin/env bash
# Builds the release files of one platform into dist/. release.yml runs it on each OS; it runs the same locally.
#
# Usage: tools/package.sh PLATFORM [gui]
#   PLATFORM  linux-amd64, win-amd64 or macos-arm64. It ends every file name.
#   gui       Also builds the desktop GUI. On Linux it needs the WebKitGTK libraries: make -C gui deps.
#
# Writes, for the version X.Y.Z that protocol, cli and gui share:
#   ZeroDSP-vX.Y.Z_PLATFORM[.exe]        the GUI, one executable
#   ZeroDSP-cli-vX.Y.Z_PLATFORM[.exe]    the admark CLI, one executable
#   ZeroDSP-lib-vX.Y.Z_PLATFORM.tar.gz   libadmark, admark.h and, on Linux, admark.pc; .zip on Windows
set -euo pipefail
cd "$(dirname "$0")/.."

platform=${1:?usage: tools/package.sh PLATFORM [gui]}
gui=${2:-}

crate_version() { sed -n 's/^version *= *"\(.*\)"/\1/p' "$1"; }
version=$(crate_version protocol/Cargo.toml)
for manifest in cli/Cargo.toml gui/Cargo.toml protocol/python/pyproject.toml; do
  [[ $(crate_version "$manifest") == "$version" ]] || { echo "$manifest is not at version $version" >&2; exit 1; }
done
tag=v$version

exe=
[[ $platform == win-* ]] && exe=.exe
out=target/release
stage=target/package
lib=ZeroDSP-lib-${tag}_$platform
rm -rf "$stage"
mkdir -p "$stage/$lib/include" "$stage/$lib/lib" dist

cargo build --release --locked -p admark-cli -p admark-protocol
cp "$out/admark$exe" "dist/ZeroDSP-cli-${tag}_$platform$exe"

cp protocol/include/admark.h "$stage/$lib/include/"
case $platform in
  # make install adds the soname links and admark.pc.
  linux-*) make -C protocol install DESTDIR="$PWD/$stage/root" PREFIX=/usr/local
           cp -a "$stage/root/usr/local/." "$stage/$lib/" ;;
  win-*)   cp "$out/admark.dll" "$out/admark.dll.lib" "$out/admark.lib" "$stage/$lib/lib/" ;;
  macos-*) cp "$out/libadmark.dylib" "$out/libadmark.a" "$stage/$lib/lib/" ;;
  *)       echo "unknown platform: $platform" >&2; exit 1 ;;
esac
cp LICENSE README.md "$stage/$lib/"
if [[ $platform == win-* ]]; then
  (cd "$stage" && 7z a -bd "../../dist/$lib.zip" "$lib" > /dev/null)
else
  tar czf "dist/$lib.tar.gz" -C "$stage" "$lib"
fi

if [[ $gui == gui ]]; then
  # Without custom-protocol, Tauri stays in dev mode even in a release build.
  (cd gui && cargo build --release --locked -p admark-gui --features tauri/custom-protocol)
  cp "gui/target/release/admark-gui$exe" "dist/ZeroDSP-${tag}_$platform$exe"
fi

ls -l dist
