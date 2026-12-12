#!/bin/bash
set -euo pipefail

# Execute on MacBook: read-only compressed backup of both Goa MongoDB databases.
# Never modifies or overwrites the local database.

SOURCE_URI="${SOURCE_MONGO_URI:-mongodb://localhost:27017}"
BACKUP_DIR="${1:-$HOME/goa-mongo-backup-$(date +%Y%m%d-%H%M%S)}"
mkdir -p "$BACKUP_DIR"

echo "Exporting goa_electors_db (read-only)..."
mongodump --uri="$SOURCE_URI" --db=goa_electors_db --gzip --out="$BACKUP_DIR"

echo "Exporting goa_elections_db (read-only)..."
mongodump --uri="$SOURCE_URI" --db=goa_elections_db --gzip --out="$BACKUP_DIR"

echo "Backup complete: $BACKUP_DIR"
du -sh "$BACKUP_DIR"
