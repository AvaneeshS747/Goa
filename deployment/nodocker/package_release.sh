#!/bin/bash
set -euo pipefail

# Build a clean, secret-free release tarball for the no-Docker VPS deployment.
# Usage: ./package_release.sh [output_tarball_path]

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEPLOY_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
OUT_TAR="${1:-/tmp/goa-nodocker-release.tar.gz}"

echo "Building frontend production bundle..."
FRONTEND_CONFIG_SOURCE="$DEPLOY_DIR/config/frontend/config.production.js" \
  sh "$DEPLOY_DIR/frontend/build.sh"

STAGING_DIR="$(mktemp -d)"
trap 'rm -rf "$STAGING_DIR"' EXIT

PKG_ROOT="$STAGING_DIR/goa-deployment"
mkdir -p "$PKG_ROOT"

rsync -a \
  --include '.env.example' \
  --exclude '.env' \
  --exclude '.env.*' \
  --exclude '*.pem' \
  --exclude '*.key' \
  --exclude 'Goa' \
  --exclude 'Goa.pub' \
  --exclude 'node_modules/' \
  --exclude 'venv/' \
  --exclude '.git/' \
  --exclude '__pycache__/' \
  --exclude '.pytest_cache/' \
  --exclude '.DS_Store' \
  --exclude '--load' \
  --exclude '*.tar.gz' \
  --exclude '*.bson.gz' \
  "$DEPLOY_DIR/frontend" \
  "$DEPLOY_DIR/backend" \
  "$DEPLOY_DIR/config" \
  "$DEPLOY_DIR/nodocker" \
  "$PKG_ROOT/"

mkdir -p "$PKG_ROOT/infrastructure/scripts"
cp "$DEPLOY_DIR/infrastructure/scripts/healthcheck.sh" "$PKG_ROOT/infrastructure/scripts/"
cp "$DEPLOY_DIR/infrastructure/scripts/verify-db-connection.py" "$PKG_ROOT/infrastructure/scripts/"
cp "$DEPLOY_DIR/.env.example" "$PKG_ROOT/.env.example"

# Ensure no accidental secrets exist in the staged tree
if find "$PKG_ROOT" -type f \( -name ".env" -o -name "*.pem" -o -name "*.key" -o -name "Goa" -o -name "Goa.pub" \) | grep -q .; then
  echo "ERROR: Sensitive files detected in staging directory!" >&2
  find "$PKG_ROOT" -type f \( -name ".env" -o -name "*.pem" -o -name "*.key" -o -name "Goa" -o -name "Goa.pub" \) >&2
  exit 1
fi

COPYFILE_DISABLE=1 tar -czf "$OUT_TAR" -C "$STAGING_DIR" "goa-deployment"

echo "Release tarball created: $OUT_TAR"
ls -lh "$OUT_TAR"
