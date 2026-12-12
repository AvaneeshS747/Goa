# Goa Electoral Platform — Step-by-Step Deployment Guide

Every command below is labeled with where you must run it:
- **[Execute on MacBook]** — Your local macOS machine (`/Users/avaneesh/Goa`).
- **[Execute on Application VPS]** — VPS 1 (`vps-5dsh`, `135.125.222.22`, user `avaneesh-goa`, SSH port `20170`).
- **[Execute on Database VPS]** — VPS 2 (dedicated MongoDB server, once provisioned).

---

## 1. What Has Changed and Why

1. **Separated deployable code into `Goa/deployment/`:** Preserves your original `/Users/avaneesh/Goa` workspace untouched while excluding `venv/`, `__pycache__/`, `.pytest_cache/`, raw PDF/parquet datasets, local `.env`, and SSH keys (`Goa`, `Goa.pub`).
2. **Decoupled Frontend and Backend:**
   - Added runtime configuration (`config.js`) to `frontend/explorer/` and `frontend/homepage/` so API base URLs are configurable without rebuilding source logic.
   - Added `frontend/build.sh` and `frontend/package.json` to validate and assemble a clean `frontend/dist/` production bundle.
   - Added `SERVE_STATIC_FRONTEND` (`false` in production) and `FRONTEND_HOMEPAGE_DIR` / `FRONTEND_EXPLORER_DIR` in `backend/api/config.py` and `main.py` so the backend runs independently behind Nginx.
3. **Environment-Driven Remote MongoDB Support & Safe Database-Disabled Startup:**
   - Added explicit `DB_ENABLED` flag (`false` in initial `.env.example` / production template) so VPS 1 frontend and backend containers start safely without needing a fake MongoDB URI before VPS 2 exists.
   - Removed silent `localhost` fallback when `DB_ENABLED=true` (`APP_ENV=production` requires an explicit remote `MONGO_URI`).
   - Added configurable connection timeouts, pooling (`MONGO_MAX_POOL_SIZE`, `MONGO_MIN_POOL_SIZE`), retries (`MONGO_RETRY_WRITES`, `MONGO_RETRY_READS`), and TLS flags (`MONGO_TLS`, `MONGO_TLS_CA_FILE`).
   - Added `/health/live` (container liveness, used by Docker Compose `depends_on`) alongside `/health` and `/health/ready` (remote DB ping + latency).
4. **Containerized App Stack + Nginx Reverse Proxy:**
   - Added `docker-compose.yml`, `backend.Dockerfile`, `frontend.Dockerfile`, and `infrastructure/nginx/default.conf` with **no local MongoDB container** so VPS 1 stays well inside 1 GB RAM.

---

## 2. Final Application Architecture

`Browser ──► Nginx (VPS 1 :80/:443) ──► Static Frontend (dist/)`  
`                     │`  
`                     └──(/api/*, /health*)──► FastAPI Backend (VPS 1 internal :8000) ──► Remote MongoDB (VPS 2 :27017)`

See [ARCHITECTURE.md](ARCHITECTURE.md) for the full diagram and security boundaries.

---

## 3. Local Directory Structure

```text
Goa/deployment/
├── .env.example
├── .gitignore
├── docker-compose.yml
├── README.md
├── config/
│   ├── backend/  (env.development.example, env.production.example, mongod.remote.conf.example)
│   └── frontend/ (config.development.js, config.production.js, env.frontend.example)
├── docs/
│   ├── ARCHITECTURE.md
│   ├── CHANGES_AND_VALIDATION_REPORT.md
│   ├── DATABASE_VPS_REQUIREMENTS.md
│   └── DEPLOYMENT_GUIDE.md
├── frontend/     (homepage/, explorer/, build.sh, package.json)
├── backend/      (api/, tests/, requirements.txt, requirements-dev.txt, start.sh)
└── infrastructure/
    ├── docker/   (backend.Dockerfile, frontend.Dockerfile, frontend-entrypoint.sh)
    ├── nginx/    (default.conf, goa-host-nginx.conf)
    └── scripts/  (verify-db-connection.py, healthcheck.sh, export-local-mongodb.sh, restore-remote-mongodb.sh, goa-api.service)
```

---

## 4. Required Software on VPS 1 (Application VPS)

Connect to VPS 1 first:

**[Execute on MacBook]**
```bash
ssh -i /Users/avaneesh/Goa/Goa -p 20170 avaneesh-goa@135.125.222.22
```

Update packages, install Docker Engine + Docker Compose plugin, Python 3 (for DB verification scripts), rsync, curl, and UFW:

**[Execute on Application VPS]**
```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y ca-certificates curl gnupg rsync ufw python3 python3-pip netcat-openbsd

# Install official Docker Engine + Compose plugin (Ubuntu/Debian)
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker avaneesh-goa

# Log out and back in (or run `newgrp docker`) so group membership applies
newgrp docker

# Verify Docker & Compose
docker --version
docker compose version
```

**REQUIRED Before Building on 1 GB RAM VPS 1 (Swap & Provider Checks):**

Running `docker compose build` on 1 GB RAM without swap can trigger the Linux OOM-killer during `pip install` or container layer extraction. Check virtualization support and active swap first, then create a **1 GB swap file**:

**[Execute on Application VPS]**
```bash
# 1. Check current RAM/swap and virtualization type
#    Note: On OpenVZ/LXC containers, providers often block swapon ("Operation not permitted").
#    KVM/QEMU/VMware VMs normally support swap files.
free -h
swapon --show
systemd-detect-virt || true
df -h /

# 2. Create 1 GB swap file (if swapon --show is empty)
sudo fallocate -l 1G /swapfile || sudo dd if=/dev/zero of=/swapfile bs=1M count=1024 status=progress
sudo chmod 600 /swapfile
sudo mkswap /swapfile
sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
free -h
```

> **If your VPS provider restricts swap (`swapon: Operation not permitted`):**
> Do **not** run `docker compose build` directly on a 1 GB RAM VPS without swap. Instead, either:
> 1. Use the lightweight native deployment in **Section 7** (Nginx + `systemd` + `pip install`, skipping Docker daemon/build memory overhead), **or**
> 2. Upgrade VPS 1 to 2 GB+ RAM, **or** build `linux/amd64` images on your MacBook and push/load them.

Create the target deployment directory on VPS 1:

**[Execute on Application VPS]**
```bash
mkdir -p /home/avaneesh-goa/goa-deployment
```

---

## 5. Transfer the Deployment Directory from MacBook to VPS 1

Use `rsync` to copy only `Goa/deployment/` (excluding any local `.env`, `dist/`, `venv/`, `__pycache__/`, or keys):

**[Execute on MacBook]**
```bash
rsync -avz --progress \
  -e "ssh -i /Users/avaneesh/Goa/Goa -p 20170" \
  --exclude '.env' \
  --exclude '.env.*' \
  --exclude 'frontend/dist/' \
  --exclude '__pycache__/' \
  --exclude '.pytest_cache/' \
  --exclude 'venv/' \
  --exclude '.DS_Store' \
  /Users/avaneesh/Goa/deployment/ \
  avaneesh-goa@135.125.222.22:/home/avaneesh-goa/goa-deployment/
```

---

## 6. Configure Environment & Deploy Frontend + Backend on VPS 1

Create `.env` from `.env.example` on VPS 1 and restrict permissions:

**[Execute on Application VPS]**
```bash
cd /home/avaneesh-goa/goa-deployment
cp .env.example .env
chmod 600 .env

# Generate a strong random API_KEY
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
```

Edit `/home/avaneesh-goa/goa-deployment/.env` and set:
- `API_KEY=<the-generated-secret>`
- `ALLOWED_ORIGINS=http://135.125.222.22` (plus `https://your-domain.com` if you have a domain)
- **If VPS 2 is NOT provisioned yet:** Keep `DB_ENABLED=false` and `MONGO_URI=` empty (the default in `.env.example`). Both `goa-backend` (`/health/live` → `200`) and `goa-frontend` (public homepage `/` and `/explorer` shell) will start cleanly without any fake connection string, while DB-backed readiness/API routes return HTTP `503` until VPS 2 is enabled.
- **If VPS 2 IS already ready:** Set `DB_ENABLED=true` and `MONGO_URI=mongodb://...`.

**[Execute on Application VPS]**
```bash
nano /home/avaneesh-goa/goa-deployment/.env
```

Build and start both containers (`frontend` and `backend`):

**[Execute on Application VPS]**
```bash
cd /home/avaneesh-goa/goa-deployment
docker compose build
docker compose up -d
docker compose ps
```

Check logs and liveness:

**[Execute on Application VPS]**
```bash
docker compose logs -f --tail=50
curl -s http://127.0.0.1/nginx-health
curl -s http://127.0.0.1/health/live
```

---

## 7. Deploying Frontend & Backend Independently (Alternative Without Docker)

If you prefer running Nginx + `systemd` directly on VPS 1 without Docker:

**[Execute on Application VPS]**
```bash
# 1. Build frontend dist/
cd /home/avaneesh-goa/goa-deployment/frontend
chmod +x build.sh
./build.sh

# 2. Setup backend Python venv
cd /home/avaneesh-goa/goa-deployment/backend
python3 -m venv venv
./venv/bin/pip install --upgrade pip
./venv/bin/pip install -r requirements.txt

# 3. Install systemd unit for backend
sudo cp /home/avaneesh-goa/goa-deployment/infrastructure/scripts/goa-api.service /etc/systemd/system/goa-api.service
sudo systemctl daemon-reload
sudo systemctl enable --now goa-api
sudo systemctl status goa-api
```

---

## 8. Configure Nginx & Public Access (Firewall + Optional HTTPS)

If using Docker Compose (Section 6), Nginx is already listening on port `80` inside the `frontend` container (`infrastructure/nginx/default.conf`).

If using host Nginx (Section 7):

**[Execute on Application VPS]**
```bash
sudo apt install -y nginx
sudo cp /home/avaneesh-goa/goa-deployment/infrastructure/nginx/goa-host-nginx.conf /etc/nginx/sites-available/goa-platform
sudo ln -sf /etc/nginx/sites-available/goa-platform /etc/nginx/sites-enabled/goa-platform
sudo rm -f /etc/nginx/sites-enabled/default
sudo nginx -t
sudo systemctl reload nginx
```

Configure the UFW firewall on VPS 1 (**always allow SSH port `20170` first**):

**[Execute on Application VPS]**
```bash
sudo ufw allow 20170/tcp comment 'SSH'
sudo ufw allow 80/tcp comment 'HTTP'
sudo ufw allow 443/tcp comment 'HTTPS'
sudo ufw enable
sudo ufw status verbose
```

*(Optional HTTPS with a domain)*: Point your domain's DNS `A` record to `135.125.222.22`, then terminate TLS on the host with Certbot (or put a reverse proxy/Cloudflare/host Nginx in front of port `8080` if keeping Nginx in Docker).

---

## 9. Configure Database VPS (VPS 2) — MongoDB Credentials & Networking

When VPS 2 is provisioned, install MongoDB `8.0` or `9.0` (matching your local `9.0` dataset), enable authentication, and lock down port `27017` to VPS 1 (`135.125.222.22`).

**[Execute on Database VPS]**
```bash
# 1. Install MongoDB (Ubuntu 24.04 example - adjust codename if needed)
sudo apt update && sudo apt install -y gnupg curl ufw
curl -fsSL https://www.mongodb.org/static/pgp/server-8.0.asc | \
  sudo gpg -o /usr/share/keyrings/mongodb-server-8.0.gpg --dearmor
echo "deb [ arch=amd64,arm64 signed-by=/usr/share/keyrings/mongodb-server-8.0.gpg ] https://repo.mongodb.org/apt/ubuntu noble/mongodb-org/8.0 multiverse" | \
  sudo tee /etc/apt/sources.list.d/mongodb-org-8.0.list
sudo apt update && sudo apt install -y mongodb-org
sudo systemctl enable --now mongod
```

Create the MongoDB admin user and least-privilege application user (`goa_app_user`):

**[Execute on Database VPS]**
```bash
mongosh <<'EOF'
use admin
db.createUser({
  user: "mongo_admin",
  pwd: "REPLACE_STRONG_ADMIN_PASSWORD",
  roles: [{ role: "userAdminAnyDatabase", db: "admin" }, "readWriteAnyDatabase"]
})

db.createUser({
  user: "goa_app_user",
  pwd: "REPLACE_STRONG_APP_PASSWORD",
  roles: [
    { role: "read", db: "goa_electors_db" },
    { role: "read", db: "goa_elections_db" }
  ]
})
EOF
```

*(Note: The API is strictly read-only, so `read` on `goa_electors_db` and `goa_elections_db` is sufficient for runtime!)*

Enable authentication and bind MongoDB to localhost + VPS 2's private/server IP in `/etc/mongod.conf` (see `config/backend/mongod.remote.conf.example`), then restart:

**[Execute on Database VPS]**
```bash
sudo systemctl restart mongod
```

Restrict firewall on VPS 2 so **only** VPS 1 (`135.125.222.22`) can reach port `27017`:

**[Execute on Database VPS]**
```bash
sudo ufw allow OpenSSH   # or your custom SSH port on VPS 2
sudo ufw allow from 135.125.222.22 to any port 27017 proto tcp comment 'Goa App VPS 1'
sudo ufw deny 27017/tcp
sudo ufw enable
sudo ufw status verbose
```

---

## 10. Migrate Data & Connect VPS 1 to VPS 2

Export your local databases (read-only) from MacBook:

**[Execute on MacBook]**
```bash
cd /Users/avaneesh/Goa/deployment/infrastructure/scripts
./export-local-mongodb.sh
```

Transfer the backup folder to VPS 2 (or restore directly if your MacBook IP is temporarily allowlisted on VPS 2):

**[Execute on MacBook]**
```bash
scp -r ~/goa-mongo-backup-* <vps2_user>@<VPS2_IP>:~/
```

Restore on VPS 2:

**[Execute on Database VPS]**
```bash
cd ~
MONGO_URI="mongodb://mongo_admin:REPLACE_STRONG_ADMIN_PASSWORD@127.0.0.1:27017/?authSource=admin" \
  bash -c '
    mongorestore --uri="$MONGO_URI" --db=goa_electors_db --gzip ~/goa-mongo-backup-*/goa_electors_db
    mongorestore --uri="$MONGO_URI" --db=goa_elections_db --gzip ~/goa-mongo-backup-*/goa_elections_db
  '
```

Now connect VPS 1 to VPS 2 by setting `DB_ENABLED=true` and `MONGO_URI` in `/home/avaneesh-goa/goa-deployment/.env` (URL-encode special characters in the password if any):

**[Execute on Application VPS]**
```bash
nano /home/avaneesh-goa/goa-deployment/.env
# Set:
# DB_ENABLED=true
# MONGO_URI=mongodb://goa_app_user:REPLACE_STRONG_APP_PASSWORD@<VPS2_IP>:27017/?authSource=admin&retryWrites=true&w=majority

cd /home/avaneesh-goa/goa-deployment
docker compose up -d --force-recreate backend
```

Verify connectivity from VPS 1 to VPS 2:

**[Execute on Application VPS]**
```bash
# Test TCP port reachability
nc -zv <VPS2_IP> 27017

# Run Python DB verification script inside the backend container
docker compose exec backend python - <<'PY'
from api.db import check_db_connection, client
ok, ms, err = check_db_connection()
print("Connected:", ok, "Latency(ms):", ms, "Error:", err)
print("DBs:", sorted(client.list_database_names()))
PY
```

---

## 11. Test the Complete Application

Run the automated healthcheck script on VPS 1:

**[Execute on Application VPS]**
```bash
cd /home/avaneesh-goa/goa-deployment
API_KEY="<YOUR_API_KEY>" ./infrastructure/scripts/healthcheck.sh http://127.0.0.1
```

Test publicly from your MacBook:

**[Execute on MacBook]**
```bash
# 1. Public Homepage
curl -I http://135.125.222.22/

# 2. Explorer UI shell
curl -I http://135.125.222.22/explorer

# 3. Health & DB readiness
curl -s http://135.125.222.22/health

# 4. Authenticated API endpoint
curl -s -H "X-API-Key: <YOUR_API_KEY>" http://135.125.222.22/api/administrative/state

# 5. Verify MongoDB port 27017 on VPS 2 is NOT reachable from MacBook (should time out / refuse)
nc -zv -G 5 <VPS2_IP> 27017
```

Open in your browser:
- Public Dashboard: `http://135.125.222.22/`
- Database Explorer: `http://135.125.222.22/explorer` (enter your `API_KEY` in the `X-API-Key` box and click **Connect & Load**)

---

## 12. Update Deployment When Local Code Changes

Whenever you update code inside `/Users/avaneesh/Goa/deployment/`:

1. Sync changes to VPS 1:

**[Execute on MacBook]**
```bash
rsync -avz --progress \
  -e "ssh -i /Users/avaneesh/Goa/Goa -p 20170" \
  --exclude '.env' \
  --exclude '.env.*' \
  --exclude 'frontend/dist/' \
  --exclude '__pycache__/' \
  --exclude '.pytest_cache/' \
  --exclude 'venv/' \
  --exclude '.DS_Store' \
  /Users/avaneesh/Goa/deployment/ \
  avaneesh-goa@135.125.222.22:/home/avaneesh-goa/goa-deployment/
```

2. Rebuild and restart containers cleanly on VPS 1:

**[Execute on Application VPS]**
```bash
cd /home/avaneesh-goa/goa-deployment
docker compose up -d --build
docker image prune -f
./infrastructure/scripts/healthcheck.sh http://127.0.0.1
```
