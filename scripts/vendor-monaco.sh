#!/usr/bin/env bash
# Copies the core of a Monaco Editor release into src/clientSide/web/static/vendor/monaco.
#
#   scripts/vendor-monaco.sh [VERSION]     (default 0.52.2)
#
# Releases after 0.52 load every language service at start-up in their AMD build,
# so 0.52.x is used. Only the editor core is copied; language services and
# built-in syntax definitions are left out.
set -euo pipefail

VERSION=${1:-0.52.2}
DEST="$(cd "$(dirname "$0")/.." && pwd)/src/clientSide/web/static/vendor/monaco"
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

curl -fsSL "https://registry.npmjs.org/monaco-editor/-/monaco-editor-$VERSION.tgz" | tar -xz -C "$WORK"
SRC="$WORK/package"

rm -rf "$DEST"
mkdir -p "$DEST/vs/editor" "$DEST/vs/base/worker"
cp "$SRC/min/vs/loader.js" "$DEST/vs/"
cp "$SRC/min/vs/editor/editor.main.js" "$SRC/min/vs/editor/editor.main.css" "$DEST/vs/editor/"
cp "$SRC/min/vs/base/worker/workerMain.js" "$DEST/vs/base/worker/"
cp -r "$SRC/min/vs/base/browser" "$DEST/vs/base/"
cp "$SRC/LICENSE" "$SRC/ThirdPartyNotices.txt" "$DEST/"
cat > "$DEST/README" <<EOF
Monaco Editor $VERSION (min/vs build), from https://www.npmjs.com/package/monaco-editor.
Only the editor core is included: loader.js, editor/, base/worker/ and base/browser/ (codicon font).
Language services and the built-in syntax definitions are not included; the G-code language is defined in static/js/gcode-editor.js.
To update, run scripts/vendor-monaco.sh VERSION.
EOF
echo "Monaco $VERSION copied to $DEST"
