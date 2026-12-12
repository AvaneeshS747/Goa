#!/bin/sh
set -eu

API_BASE_URL="${FRONTEND_API_BASE_URL:-}"
HOMEPAGE_DATA_URL="${FRONTEND_HOMEPAGE_DATA_URL:-/home/assets/data.json}"
ENVIRONMENT="${FRONTEND_ENVIRONMENT:-production}"

# Escape backslashes and double quotes for safe JS string literals
esc() {
  printf '%s' "$1" | sed 's/\\/\\\\/g; s/"/\\"/g'
}

cat <<EOF > /tmp/goa-config.js
window.__GOA_CONFIG__ = {
  API_BASE_URL: "$(esc "$API_BASE_URL")",
  HOMEPAGE_DATA_URL: "$(esc "$HOMEPAGE_DATA_URL")",
  ENVIRONMENT: "$(esc "$ENVIRONMENT")"
};
EOF

cp /tmp/goa-config.js /usr/share/nginx/html/home/assets/config.js
cp /tmp/goa-config.js /usr/share/nginx/html/explorer/assets/config.js
rm -f /tmp/goa-config.js
