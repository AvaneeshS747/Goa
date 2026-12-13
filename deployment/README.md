# Goa Electoral Platform — VPS Deployment & Publishing Guide

Production deployment documentation for the **Goa Election Atlas** (public aggregate dashboard) and **Goa Database Explorer** + **FastAPI Data API** running on the live no-Docker single-VPS stack.

---

## 1. Live Server Topology & Ports

- **Server:** `vps-5dsh` (`135.125.222.22`, domain `goa.infobity.com`)
- **SSH Access:** `ssh -i /Users/avaneesh/Goa/Goa -p 20170 avaneesh-goa@135.125.222.22`
- **App Root on VPS:** `/home/avaneesh-goa/goa-deployment`
- **Environment File (used by `goa-api.service`):** `/home/avaneesh-goa/goa-deployment/.env`

| Service | Listen Address / Port | Role |
|---|---|---|
| **SSH (`sshd`)** | `*:22` (external port `20170`) | Remote shell & `rsync` access |
| **Nginx** | `0.0.0.0:80`, `0.0.0.0:443`, `0.0.0.0:40170` | TLS termination (`goa.infobity.com`), static assets (`/home/assets/`, `/explorer/assets/`), reverse proxy to `:8000` |
| **FastAPI (`goa-api.service`)** | `127.0.0.1:8000` | Single-worker Uvicorn (`api.main:app`), serves `/`, `/home`, `/explorer`, `/api/*` |
| **MongoDB (`mongod`)** | `127.0.0.1:27017` | Hosts `goa_electors_db` and `goa_elections_db` |

### How Routing Works
1. **Static frontend & assets (`/`, `/home`, `/explorer`, `/home/assets/*`, `/explorer/assets/*`):** Served directly by Nginx from `/home/avaneesh-goa/goa-deployment/frontend/dist/`.
2. **API & docs (`/api/*`, `/health`, `/docs`, `/redoc`, `/openapi.json`):** Proxied by Nginx to `http://127.0.0.1:8000` (`goa-api.service`).
3. **Important Nginx note:** `location /explorer` and `location /home` must use `try_files $uri /explorer/index.html;` (not `$uri $uri/`), otherwise Nginx returns `403 Forbidden` for the directory.
4. **Important `build.sh` note:** `frontend/build.sh` expects `frontend/homepage/assets/config.js` to exist. Keep `--exclude 'config.js'` on `rsync --delete` (or restore it from `config/frontend/config.production.js`).
5. **MongoDB users:**
   - `goa_app_user` (used in `.env` `MONGO_URI`) is **read-only** (`read` on `goa_electors_db` and `goa_elections_db`).
   - `mongo_admin` (`authSource=admin`, `readWriteAnyDatabase`) is required for `mongorestore`.
6. **External ports note:** Inside the VPS, Nginx listens on `80`, `443` (`noixx` reject block only), and `40170` (`goa.infobity.com`). Any other external port (e.g., `5001`) is configured on the AIC Cloud NAT panel.

---

## 2. Live VPS Directory Layout (`/home/avaneesh-goa/goa-deployment`)

```text
/home/avaneesh-goa/goa-deployment/
├── .env                          # Active runtime config (EnvironmentFile for goa-api.service)
├── .env.example
├── backend/                      # WorkingDirectory for goa-api.service
│   ├── api/                      # FastAPI app (main.py, config.py, db.py, explorer.py, routes/, security.py)
│   ├── homepage/                 # HTML/assets served by FastAPI for / and /home
│   │   ├── index.html
│   │   └── assets/
│   ├── venv/                     # Python virtualenv running uvicorn
│   ├── requirements.txt
│   ├── start.sh
│   └── tests/
├── frontend/
│   ├── build.sh                  # Validates & copies homepage/ + explorer/ -> dist/ (+ config.production.js)
│   ├── homepage/                 # Source copy of public homepage
│   ├── explorer/                 # Source copy of Database Explorer UI
│   └── dist/                     # Built static output served by Nginx
│       ├── home/
│       │   ├── index.html
│       │   └── assets/           # Includes config.js, data.json, app.js, styles.css
│       └── explorer/
├── config/
│   ├── backend/
│   └── frontend/
├── infrastructure/
│   └── scripts/                  # healthcheck.sh, verify-db-connection.py
└── nodocker/                     # Systemd unit, Nginx config, mongod.conf, backup/restore scripts
    ├── goa-api.service           # Installed at /etc/systemd/system/goa-api.service
    ├── nginx-goa.conf
    ├── mongod.conf
    ├── export_mongodb.sh
    └── restore_mongodb.sh
```

---

## 3. Publishing Changes from MacBook to VPS

### Step 0: Rebuild Homepage Data *(when DB or model changes)* `[MacBook]`
```bash
/Users/avaneesh/Goa/venv/bin/python /Users/avaneesh/Goa/export_frontend_data.py
/Users/avaneesh/Goa/venv/bin/python /Users/avaneesh/Goa/build_public_homepage.py
```

### Step 1: Sync Frontend (`homepage/`) & Backend (`api/`) `[MacBook]`
Sync `homepage/` to **both** `backend/homepage/` (backup/reference copy) and `frontend/homepage/` (built by `build.sh` for Nginx):

```bash
rsync -avz --delete \
  --exclude 'config.js' \
  -e "ssh -i /Users/avaneesh/Goa/Goa -p 20170" \
  /Users/avaneesh/Goa/homepage/ \
  avaneesh-goa@135.125.222.22:/home/avaneesh-goa/goa-deployment/frontend/homepage/

rsync -avz --delete \
  --exclude 'config.js' \
  -e "ssh -i /Users/avaneesh/Goa/Goa -p 20170" \
  /Users/avaneesh/Goa/homepage/ \
  avaneesh-goa@135.125.222.22:/home/avaneesh-goa/goa-deployment/backend/homepage/

rsync -avz --delete \
  --exclude '__pycache__' --exclude '.env' --exclude '.pytest_cache' \
  -e "ssh -i /Users/avaneesh/Goa/Goa -p 20170" \
  /Users/avaneesh/Goa/api/ \
  avaneesh-goa@135.125.222.22:/home/avaneesh-goa/goa-deployment/backend/api/
```

### Step 2: Rebuild `frontend/dist/` & Restart `goa-api` `[VPS]`
SSH into the VPS and run `build.sh` + restart `goa-api`:

```bash
ssh -i /Users/avaneesh/Goa/Goa -p 20170 avaneesh-goa@135.125.222.22
```

On the VPS:
```bash
/home/avaneesh-goa/goa-deployment/frontend/build.sh
sudo systemctl restart goa-api
curl -s http://127.0.0.1:8000/health
```

### Step 3: Sync Updated MongoDB (`goa_elections_db`) *(when DB records change)*
Dump on **MacBook**, copy to **VPS**, and restore into the VPS local MongoDB using **`mongo_admin`** (NOT `goa_app_user` from `.env`, which is read-only):

```bash
# MacBook
mongodump --uri="mongodb://localhost:27017" --db=goa_elections_db --gzip --out=/tmp/goa-elections-dump
rsync -avz -e "ssh -i /Users/avaneesh/Goa/Goa -p 20170" /tmp/goa-elections-dump/ avaneesh-goa@135.125.222.22:/tmp/goa-elections-dump/
```

```bash
# VPS (use your mongo_admin password, NOT the read-only .env MONGO_URI)
mongorestore \
  --uri="mongodb://mongo_admin:<ADMIN_PASSWORD>@127.0.0.1:27017/?authSource=admin" \
  --db=goa_elections_db --drop --gzip \
  /tmp/goa-elections-dump/goa_elections_db

sudo systemctl restart goa-api
```

### Step 4: Verify Live DB & API `[VPS]`
```bash
mongosh "$(grep '^MONGO_URI=' /home/avaneesh-goa/goa-deployment/.env | cut -d= -f2-)" --quiet --eval "db.getSiblingDB('goa_elections_db').assembly_results.countDocuments()"
curl -s http://127.0.0.1:8000/health
curl -s -H "X-API-Key: $(grep '^API_KEY=' /home/avaneesh-goa/goa-deployment/.env | cut -d= -f2-)" http://127.0.0.1:8000/api/databases | grep -o '"name":"assembly_results"[^}]*'
```

---

## 4. Reference Docs (Archive / Initial Setup)
- [Architecture Overview](docs/ARCHITECTURE.md)
- [Step-by-Step Deployment Guide](docs/DEPLOYMENT_GUIDE.md)
- [Database VPS Requirements](docs/DATABASE_VPS_REQUIREMENTS.md)
- [Changes & Validation Report](docs/CHANGES_AND_VALIDATION_REPORT.md)
- [No-Docker Single-VPS Configs](nodocker/README.md)
