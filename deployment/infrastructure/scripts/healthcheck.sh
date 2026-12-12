#!/bin/bash
set -euo pipefail

BASE_URL="${1:-http://127.0.0.1}"
API_KEY="${API_KEY:-}"

echo "Checking Goa Electoral Platform at: $BASE_URL"

check_status() {
  local path="$1"
  local expected="$2"
  local header_arg="${3:-}"
  local code
  if [ -n "$header_arg" ]; then
    code=$(curl -s -o /dev/null -w "%{http_code}" -H "$header_arg" "${BASE_URL}${path}")
  else
    code=$(curl -s -o /dev/null -w "%{http_code}" "${BASE_URL}${path}")
  fi
  if [ "$code" = "$expected" ]; then
    echo "PASS: GET ${path} -> HTTP ${code}"
  else
    echo "FAIL: GET ${path} -> HTTP ${code} (expected ${expected})" >&2
    return 1
  fi
}

check_status "/" "200"
check_status "/home/assets/data.json" "200"
check_status "/explorer" "200"
check_status "/explorer/assets/config.js" "200"
check_status "/health/live" "200"
check_status "/api/databases" "401"

echo "Checking /health (MongoDB readiness)..."
health_code=$(curl -s -o /tmp/goa-health.json -w "%{http_code}" "${BASE_URL}/health" || true)
echo "GET /health -> HTTP ${health_code}: $(cat /tmp/goa-health.json 2>/dev/null || true)"
rm -f /tmp/goa-health.json

if [ -n "$API_KEY" ]; then
  check_status "/api/databases" "200" "X-API-Key: ${API_KEY}"
fi

echo "Healthcheck complete."
