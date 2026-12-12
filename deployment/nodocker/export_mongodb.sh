#!/bin/bash
set -euo pipefail

# Execute on MacBook: read-only compressed mongodump of goa_electors_db and goa_elections_db.
# Never modifies or overwrites the local database.

SOURCE_URI="${SOURCE_MONGO_URI:-mongodb://127.0.0.1:27017}"
BACKUP_DIR="${1:-$HOME/goa-mongo-backup-$(date +%Y%m%d-%H%M%S)}"

mkdir -p "$BACKUP_DIR"

echo "Exporting goa_electors_db (read-only) to $BACKUP_DIR..."
mongodump --uri="$SOURCE_URI" --db=goa_electors_db --gzip --out="$BACKUP_DIR"

echo "Exporting goa_elections_db (read-only) to $BACKUP_DIR..."
mongodump --uri="$SOURCE_URI" --db=goa_elections_db --gzip --out="$BACKUP_DIR"

echo "Backup complete: $BACKUP_DIR"
du -sh "$BACKUP_DIR" "$BACKUP_DIR/goa_electors_db" "$BACKUP_DIR/goa_elections_db"
