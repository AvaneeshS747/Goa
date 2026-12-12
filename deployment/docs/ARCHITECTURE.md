# Goa Electoral Platform — Target Architecture

## 1. Two-Server Topology

```text
  User Browser
       │
       │  HTTP (:80) / HTTPS (:443)
       ▼
┌──────────────────────────────────────────────────────────────────────┐
│  VPS 1 — Application Server (135.125.222.22 · vps-5dsh · 1 GB RAM)   │
│                                                                      │
│  ┌────────────────────────────────────────────────────────────────┐  │
│  │  Nginx Container (goa-frontend) — ~10–25 MB RAM               │  │
│  │   • / , /home , /home/assets/*     ──► Static Homepage Bundle  │  │
│  │   • /explorer , /explorer/assets/* ──► Static Explorer Bundle  │  │
│  │   • /api/* , /health* , /docs      ──► Reverse Proxy           │  │
│  └────────────────────────────────┬───────────────────────────────┘  │
│                                   │  Docker bridge (goa-internal)    │
│                                   ▼                                  │
│  ┌────────────────────────────────────────────────────────────────┐  │
│  │  FastAPI / Uvicorn Container (goa-backend) — ~90–150 MB RAM    │  │
│  │   • Port 8000 exposed internally ONLY (not public)             │  │
│  │   • Enforces X-API-Key, CORS, rate limits, & PII redaction     │  │
│  │   • In-memory TTL cache (SUMMARY_CACHE_TTL=120s)               │  │
│  └────────────────────────────────┬───────────────────────────────┘  │
└───────────────────────────────────┼──────────────────────────────────┘
                                    │
                                    │  Private Network / WireGuard /
                                    │  IP-Restricted TCP :27017 (+ TLS)
                                    ▼
┌──────────────────────────────────────────────────────────────────────┐
│  VPS 2 — Dedicated Database Server (To Be Provisioned)               │
│                                                                      │
│  MongoDB (mongod :27017)                                             │
│   • Databases: goa_electors_db (~1.45M docs) & goa_elections_db      │
│   • Authentication enabled (SCRAM-SHA-256)                           │
│   • Firewall restricts port 27017 strictly to VPS 1 IP               │
└──────────────────────────────────────────────────────────────────────┘
```

## 2. Why Two Separate Servers?

- **VPS 1 (`135.125.222.22`) has 1 GB RAM:**
  - `goa_electors_db` and `goa_elections_db` total **~1.45M documents**, **~403.8 MB on-disk** (`~184.5 MB` indexes + `~219.2 MB` compressed data), and used **~851.9 MiB** in WiredTiger cache locally.
  - Running `mongod` alongside Nginx and FastAPI on 1 GB RAM causes WiredTiger cache eviction, heavy swap thrashing, and Linux OOM-killer crashes.
- **Separation of concerns:**
  - VPS 1 runs lightweight Nginx + 1-worker FastAPI (`~120–180 MB` total container RAM, leaving generous OS headroom inside 1 GB).
  - VPS 2 provides dedicated RAM/IOPS for MongoDB indexes and 1.09M-row aggregations without competing with HTTP traffic.

## 3. Security & Decoupling Boundaries

1. **Browser → Frontend → Backend → Remote MongoDB:**
   - The browser **never** communicates directly with MongoDB or sees `MONGO_URI` / database credentials.
   - The public **Goa Election Atlas** (`/`) reads only pre-aggregated, de-identified `data.json` (`102 KB`).
   - The **Goa Database Explorer** (`/explorer`) communicates exclusively with `/api/*` via Nginx (or configurable `API_BASE_URL` in `config.js`) and requires the user to enter `X-API-Key` at runtime.
2. **No Public Port 8000 or 27017:**
   - In `docker-compose.yml`, `backend` uses `expose: ["8000"]` on the private `goa-internal` bridge network—only Nginx accepts public traffic on port 80 (or 443 with TLS).
   - VPS 2 must **never** expose MongoDB (`27017`) to `0.0.0.0/0`; access must be restricted via private networking/VPN or firewall allowlisting only `135.125.222.22`.
3. **PII Protection:**
   - `EXPLORER_SHOW_PII` defaults to `false`, redacting `epic_number`, `voter_name`, `relative_name`, `house_number`, and `member_epics` in Explorer previews and blocking raw `voters`/`households` dumps on legacy `/api/db/*` routes.
4. **Decoupled Backend & Frontend:**
   - `SERVE_STATIC_FRONTEND=false` in production so FastAPI serves API/health routes only; Nginx serves the `frontend/dist` bundle.
   - `APP_ENV=production` rejects placeholder keys, placeholder `MONGO_URI`, and accidental `localhost` MongoDB URIs when `DB_ENABLED=true`.
   - `DB_ENABLED=false` provides an explicit database-disabled boot mode for staging/rollout before VPS 2 is provisioned without requiring fake connection strings.
   - Two health probes support phased rollout:
     - `/health/live` returns `200` as soon as FastAPI is running (used as Docker Compose's container liveness check so `frontend` starts cleanly even when `DB_ENABLED=false` or VPS 2 is offline).
     - `/health` and `/health/ready` check database enablement/connectivity and return `200` with latency or `503` if disabled/unreachable.
