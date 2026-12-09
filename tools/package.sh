#!/usr/bin/env bash
# Builds the release files of one platform into dist/. release.yml runs it on each OS; it runs the same locally.
#
# Usage: tools/package.sh PLATFORM [gui]
#   PLATFORM  linux-amd64, win-amd64 or macos-arm64. It ends every file name.
#   gui       Also builds the desktop GUI. It needs cargo-about, and on Linux the WebKitGTK libraries: make -C gui deps.
#
# Writes, for the version X.Y.Z that every package shares:
#   ZeroDSP-vX.Y.Z_PLATFORM[.exe]        the GUI, one executable; ZeroDSP-vX.Y.Z_macos-arm64.zip holds ZeroDSP.app
#   ZeroDSP-cli-vX.Y.Z_PLATFORM[.exe]    the zerodsp CLI, one executable
#   ZeroDSP-lib-vX.Y.Z_PLATFORM.tar.gz   libzerodsp, zerodsp.h and, on Linux, zerodsp.pc; .zip on Windows
set -euo pipefail
cd "$(dirname "$0")/.."

platform=${1:?usage: tools/package.sh PLATFORM [gui]}
gui=${2:-}

crate_version() { sed -n 's/^version *= *"\(.*\)"/\1/p' "$1"; }
version=$(crate_version protocol/Cargo.toml)
for manifest in link/Cargo.toml cli/Cargo.toml gui/Cargo.toml protocol/python/pyproject.toml simulator/pyproject.toml; do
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

cargo build --release --locked -p zerodsp-cli -p zerodsp-protocol
cp "$out/zerodsp$exe" "dist/ZeroDSP-cli-${tag}_$platform$exe"

cp protocol/include/zerodsp.h "$stage/$lib/include/"
case $platform in
  # make install adds the soname links and zerodsp.pc.
  linux-*) make -C protocol install DESTDIR="$PWD/$stage/root" PREFIX=/usr/local
           cp -a "$stage/root/usr/local/." "$stage/$lib/" ;;
  win-*)   cp "$out/zerodsp.dll" "$out/zerodsp.dll.lib" "$out/zerodsp.lib" "$stage/$lib/lib/" ;;
  macos-*) cp "$out/libzerodsp.dylib" "$out/libzerodsp.a" "$stage/$lib/lib/" ;;
  *)       echo "unknown platform: $platform" >&2; exit 1 ;;
esac
cp LICENSE README.md "$stage/$lib/"
if [[ $platform == win-* ]]; then
  (cd "$stage" && 7z a -bd "../../dist/$lib.zip" "$lib" > /dev/null)
else
  tar czf "dist/$lib.tar.gz" -C "$stage" "$lib"
fi

# Zips ZeroDSP.app into $1: the GUI binary, its icon and an Info.plist.
# Signed ad hoc, not notarized: unsigned, macOS on Apple silicon reports a downloaded app as damaged.
macos_app() {
  local app=$stage/ZeroDSP.app icons=$stage/ZeroDSP.iconset src=gui/src-tauri/icons/icon.png id
  id=$(sed -n 's/.*"identifier": *"\([^"]*\)".*/\1/p' gui/src-tauri/tauri.conf.json)
  mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources" "$icons"
  cp gui/target/release/zerodsp-gui "$app/Contents/MacOS/ZeroDSP"
  # icon.png is 128 px: no larger size, so nothing is upscaled.
  for size in 16 32 128; do
    sips -z $size $size "$src" --out "$icons/icon_${size}x${size}.png" > /dev/null
  done
  for size in 16 32; do
    sips -z $((size * 2)) $((size * 2)) "$src" --out "$icons/icon_${size}x${size}@2x.png" > /dev/null
  done
  iconutil -c icns "$icons" -o "$app/Contents/Resources/ZeroDSP.icns" || echo "::warning::ZeroDSP.app has no icon: iconutil refused the iconset"
  cat > "$app/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>ZeroDSP</string>
  <key>CFBundleDisplayName</key><string>ZeroDSP</string>
  <key>CFBundleExecutable</key><string>ZeroDSP</string>
  <key>CFBundleIconFile</key><string>ZeroDSP</string>
  <key>CFBundleIdentifier</key><string>$id</string>
  <key>CFBundleInfoDictionaryVersion</key><string>6.0</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>$version</string>
  <key>CFBundleVersion</key><string>$version</string>
  <key>LSMinimumSystemVersion</key><string>11.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSLocalNetworkUsageDescription</key><string>ZeroDSP sends your changes to AD42 and AD442 units on the local network.</string>
</dict>
</plist>
PLIST
  codesign --force --sign - "$app"
  ditto -c -k --keepParent "$app" "$1"
}

if [[ $gui == gui ]]; then
  # The notices of the Licenses tab, as make -C gui licenses writes them. Windows runners have no make.
  (cd gui && cargo about generate -c ../about.toml -m src-tauri/Cargo.toml --locked --fail about.hbs > ui/licenses.html.tmp \
     && mv ui/licenses.html.tmp ui/licenses.html)
  # Without custom-protocol, Tauri stays in dev mode even in a release build.
  (cd gui && cargo build --release --locked -p zerodsp-gui --features tauri/custom-protocol)
  case $platform in
    macos-*) macos_app "dist/ZeroDSP-${tag}_$platform.zip" ;;
    *)       cp "gui/target/release/zerodsp-gui$exe" "dist/ZeroDSP-${tag}_$platform$exe" ;;
  esac
fi

ls -l dist
