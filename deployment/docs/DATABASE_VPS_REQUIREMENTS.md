# VPS 2 (Database Server) — Requirements & Integration Checklist

The application on VPS 1 is completely decoupled from the database host (`DB_ENABLED=false` allows VPS 1 frontend and backend containers to start safely before VPS 2 exists). Once VPS 2 is provisioned, **no application code changes are required**—simply set `DB_ENABLED=true` and `MONGO_URI` (plus optional TLS settings) in `deployment/.env` on VPS 1 and recreate the `backend` service.

---

## 1. Minimum Recommended Specifications for VPS 2

Based on the live database footprint (`1,456,246` total documents, `403.8 MB` on-disk compressed, `184.5 MB` indexes, `851.9 MiB` active WiredTiger cache observed locally):

- **RAM:** Minimum **2 GB RAM** (recommended **4 GB RAM** so WiredTiger cache holds all indexes + hot working set in memory without disk thrashing).
- **Disk:** Minimum **20 GB SSD/NVMe** (allows `~404 MB` current DB + journal + index rebuild headroom + local backup snapshots).
- **Location:** **Europe / Germany** (same region as VPS 1 `135.125.222.22` for `< 2–5 ms` round-trip latency).
- **OS:** Ubuntu 24.04 LTS or Debian 12 with MongoDB `8.0+` / `9.0+`.

---

## 2. Information Needed Once VPS 2 Is Provisioned

Record these details when VPS 2 is created (never commit real values to Git):

| Parameter | Description | Where It Goes |
|---|---|---|
| `VPS2_HOST` / IP | Private network IP (preferred) or public IP of VPS 2 | `MONGO_URI` in `deployment/.env` |
| `MONGO_PORT` | MongoDB listening port (default `27017`) | `MONGO_URI` in `deployment/.env` |
| `DB_USER` | Dedicated read-only app user (e.g. `goa_app_user`) | `MONGO_URI` in `deployment/.env` |
| `DB_PASSWORD` | Strong password (URL-encode special chars) | `MONGO_URI` in `deployment/.env` |
| `AUTH_SOURCE` | Authentication DB (typically `admin`) | `authSource=admin` in `MONGO_URI` |
| `MONGO_TLS` | `true` if TLS is enabled on VPS 2 | `MONGO_TLS` & optional `MONGO_TLS_CA_FILE` |

---

## 3. Networking & Firewall Requirements

MongoDB must **never** be exposed to the public internet (`0.0.0.0/0`).

1. **Preferred — Private Network / WireGuard / VPC Tunnel:**
   - Connect VPS 1 and VPS 2 over a private provider VLAN or WireGuard tunnel.
   - Bind `mongod` on VPS 2 to `127.0.0.1,<VPS2_PRIVATE_IP>` only.
2. **Alternative — Public IP with Strict Firewall Allowlist + TLS:**
   - Bind `mongod` to `127.0.0.1,<VPS2_SERVER_IP>` with `security.authorization: enabled` and TLS (`net.tls.mode: requireTLS`).
   - Enforce UFW on VPS 2:
     ```bash
     # [Execute on Database VPS]
     sudo ufw allow from 135.125.222.22 to any port 27017 proto tcp comment 'Allow Goa App VPS 1 only'
     sudo ufw deny 27017/tcp
     sudo ufw enable
     ```

---

## 4. Connection Resilience Settings Already Built Into Backend

The backend (`deployment/backend/api/db.py` & `config.py`) reads these environment variables for remote connections:

- `MONGO_SERVER_SELECTION_TIMEOUT_MS=5000`
- `MONGO_CONNECT_TIMEOUT_MS=5000`
- `DB_QUERY_TIMEOUT_MS=15000`
- `MONGO_MAX_POOL_SIZE=20`
- `MONGO_MIN_POOL_SIZE=1`
- `MONGO_RETRY_WRITES=true`
- `MONGO_RETRY_READS=true`
- `MONGO_TLS=false` (set `true` when TLS is configured)
- `MONGO_TLS_CA_FILE=` (optional custom CA path)

---

## 5. Commands to Test Connectivity from VPS 1 to VPS 2

**[Execute on Application VPS]**
```bash
# 1. Verify TCP connectivity to port 27017
nc -zv <VPS2_IP> 27017

# 2. Verify MongoDB auth, ping latency, and collections (read-only)
cd /home/avaneesh-goa/goa-deployment
docker compose exec backend python - <<'PY'
import os
from pymongo import MongoClient
c = MongoClient(os.environ["MONGO_URI"], serverSelectionTimeoutMS=5000)
print("Ping:", c.admin.command("ping"))
print("Databases:", c.list_database_names())
PY

# 3. Verify FastAPI readiness endpoint through Nginx
curl -s http://127.0.0.1/health
```

Or run the standalone verification script directly on VPS 1 (if Python + `pymongo`/`python-dotenv` are installed on the host):
```bash
cd /home/avaneesh-goa/goa-deployment
python3 infrastructure/scripts/verify-db-connection.py
```

---

## 6. Backup & Recovery Recommendations for VPS 2

1. **Automated Daily Snapshots:** Schedule a daily cron job on VPS 2 running `mongodump --gzip --archive=/var/backups/mongodb/goa-$(date +%F).archive.gz` with 7–14 days retention.
2. **Off-Server Copy:** Sync backups off VPS 2 (e.g., encrypted object storage or back to MacBook via `rsync`/`scp`).
3. **Quarterly Restore Drill:** Test restoring an archive into a staging DB (`mongorestore --gzip --archive=... --nsFrom="goa_*.*" --nsTo="staging_*.*"`) and verify document counts (`1,091,047` in `voters`, `355,837` in `households`, `1,731` in `booth_stats`, `5,498` across `goa_elections_db`).
4. **Prevent Accidental Writes:** Ensure the application DB user (`goa_app_user`) has **read-only** roles (`read` on `goa_electors_db` and `goa_elections_db`), since the FastAPI API only performs read queries.
