#!/bin/bash
set -euo pipefail

# Execute on VPS: restore compressed backup and build missing supporting indexes.
# Usage:
#   MONGO_URI="mongodb://mongo_admin:PASSWORD@127.0.0.1:27017/?authSource=admin" \
#     ./restore_mongodb.sh ~/goa-mongo-backup-YYYYMMDD-HHMMSS

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKUP_DIR="${1:?Usage: $0 <backup_dir>}"
TARGET_URI="${MONGO_URI:-mongodb://127.0.0.1:27017}"
ELECTORS_DB="${MONGO_DB_ELECTORS:-goa_electors_db}"
ELECTIONS_DB="${MONGO_DB_ELECTIONS:-goa_elections_db}"
DROP_FLAG="${DROP_EXISTING:-false}"

if [ ! -d "$BACKUP_DIR/goa_electors_db" ] || [ ! -d "$BACKUP_DIR/goa_elections_db" ]; then
  echo "ERROR: Expected goa_electors_db/ and goa_elections_db/ inside $BACKUP_DIR" >&2
  exit 1
fi

DROP_ARG=()
if [ "$DROP_FLAG" = "true" ]; then
  DROP_ARG+=(--drop)
fi

echo "Restoring $ELECTORS_DB (1 worker for 1 GB RAM safety)..."
mongorestore --uri="$TARGET_URI" --db="$ELECTORS_DB" --gzip --numInsertionWorkersPerCollection=1 ${DROP_ARG[@]+"${DROP_ARG[@]}"} "$BACKUP_DIR/goa_electors_db"

echo "Restoring $ELECTIONS_DB..."
mongorestore --uri="$TARGET_URI" --db="$ELECTIONS_DB" --gzip --numInsertionWorkersPerCollection=1 ${DROP_ARG[@]+"${DROP_ARG[@]}"} "$BACKUP_DIR/goa_elections_db"

if command -v mongosh >/dev/null 2>&1 && [ -f "$SCRIPT_DIR/create_indexes.js" ]; then
  echo "Building missing supporting indexes via create_indexes.js..."
  ELECTORS_DB="$ELECTORS_DB" ELECTIONS_DB="$ELECTIONS_DB" \
    mongosh "$TARGET_URI" --quiet --file "$SCRIPT_DIR/create_indexes.js"
else
  echo "WARN: mongosh not found or create_indexes.js missing; run create_indexes.js manually." >&2
fi

echo "Restore and index setup complete."
