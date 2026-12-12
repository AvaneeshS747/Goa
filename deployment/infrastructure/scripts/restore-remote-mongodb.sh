#!/bin/bash
set -euo pipefail

# Execute on Database VPS (or MacBook with network access to VPS 2):
# Restores compressed backup created by export-local-mongodb.sh.
# Usage:
#   MONGO_URI="mongodb://<user>:<password>@<vps2-host>:27017/?authSource=admin" ./restore-remote-mongodb.sh ~/goa-mongo-backup-YYYYMMDD-HHMMSS

BACKUP_DIR="${1:?Pass the backup directory created by export-local-mongodb.sh}"
TARGET_URI="${MONGO_URI:?Set MONGO_URI environment variable before running}"

echo "Restoring goa_electors_db..."
mongorestore --uri="$TARGET_URI" --db=goa_electors_db --gzip "$BACKUP_DIR/goa_electors_db"

echo "Restoring goa_elections_db..."
mongorestore --uri="$TARGET_URI" --db=goa_elections_db --gzip "$BACKUP_DIR/goa_elections_db"

echo "Restore complete."
