#!/bin/sh
set -eu

SCRIPT_DIR="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
DIST_DIR="$SCRIPT_DIR/dist"

echo "Building Goa frontend production bundle..."

# Verify required source files
for req in \
  "$SCRIPT_DIR/homepage/index.html" \
  "$SCRIPT_DIR/homepage/assets/app.js" \
  "$SCRIPT_DIR/homepage/assets/styles.css" \
  "$SCRIPT_DIR/homepage/assets/data.json" \
  "$SCRIPT_DIR/explorer/index.html" \
  "$SCRIPT_DIR/explorer/app.js" \
  "$SCRIPT_DIR/explorer/styles.css"
do
  if [ ! -f "$req" ]; then
    echo "ERROR: Missing required frontend file: $req" >&2
    exit 1
  fi
done

# Validate JSON payload
if command -v python3 >/dev/null 2>&1; then
  python3 -m json.tool "$SCRIPT_DIR/homepage/assets/data.json" >/dev/null
elif command -v node >/dev/null 2>&1; then
  node -e "JSON.parse(require('fs').readFileSync(process.argv[1], 'utf8'))" "$SCRIPT_DIR/homepage/assets/data.json"
fi

# Security check: ensure no MongoDB URIs or localhost URLs are hardcoded in JS/HTML
if grep -rnE "mongodb(\+srv)?://|127\.0\.0\.1|localhost" \
  "$SCRIPT_DIR/homepage" "$SCRIPT_DIR/explorer" >/dev/null 2>&1; then
  echo "ERROR: Found prohibited database URI or localhost reference in frontend source!" >&2
  grep -rnE "mongodb(\+srv)?://|127\.0\.0\.1|localhost" "$SCRIPT_DIR/homepage" "$SCRIPT_DIR/explorer" >&2
  exit 1
fi

rm -rf "$DIST_DIR"
mkdir -p "$DIST_DIR/home/assets" "$DIST_DIR/explorer/assets"

cp "$SCRIPT_DIR/homepage/index.html" "$DIST_DIR/home/index.html"
cp "$SCRIPT_DIR/homepage/assets/app.js" "$DIST_DIR/home/assets/app.js"
cp "$SCRIPT_DIR/homepage/assets/styles.css" "$DIST_DIR/home/assets/styles.css"
cp "$SCRIPT_DIR/homepage/assets/data.json" "$DIST_DIR/home/assets/data.json"
cp "$SCRIPT_DIR/homepage/assets/config.js" "$DIST_DIR/home/assets/config.js"

cp "$SCRIPT_DIR/explorer/index.html" "$DIST_DIR/explorer/index.html"
cp "$SCRIPT_DIR/explorer/app.js" "$DIST_DIR/explorer/assets/app.js"
cp "$SCRIPT_DIR/explorer/styles.css" "$DIST_DIR/explorer/assets/styles.css"
cp "$SCRIPT_DIR/explorer/config.js" "$DIST_DIR/explorer/assets/config.js"

# Optional build-time runtime-config override (defaults to config.production.js when present)
CONFIG_SOURCE="${FRONTEND_CONFIG_SOURCE:-}"
if [ -z "$CONFIG_SOURCE" ] && [ -f "$SCRIPT_DIR/../config/frontend/config.production.js" ]; then
  CONFIG_SOURCE="$SCRIPT_DIR/../config/frontend/config.production.js"
fi
if [ -n "$CONFIG_SOURCE" ] && [ -f "$CONFIG_SOURCE" ]; then
  cp "$CONFIG_SOURCE" "$DIST_DIR/home/assets/config.js"
  cp "$CONFIG_SOURCE" "$DIST_DIR/explorer/assets/config.js"
fi

echo "Frontend production bundle created at: $DIST_DIR"
ls -lh "$DIST_DIR/home" "$DIST_DIR/home/assets" "$DIST_DIR/explorer" "$DIST_DIR/explorer/assets"
