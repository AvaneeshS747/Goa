# Goa Electoral Platform — No-Docker Single-VPS Plan (`deployment/nodocker/`)

Target VPS: Ubuntu 24.04 LTS (Python 3.12), 1 vCPU, 1 GB RAM + 2 GB swap, 10 GB SSD.
Public endpoints: `https://noixx.aiccloud.online` and `http://135.125.222.22:40170`.
SSH port: `20170` (allow `20170/tcp` in UFW **before** enabling!).

## Included Files
- `preflight_server.sh` — Read-only VPS hardware/OS/AVX/port/repo check.
- `nginx-goa.conf` — Host Nginx site serving `frontend/dist/` on `:80` (`noixx.aiccloud.online`) and `:40170` (`135.125.222.22`), proxying `/api/` and `/health*` to `127.0.0.1:8000` with SPA fallback and gzip.
- `goa-api.service` — `systemd` unit running single-worker Uvicorn with `MemoryHigh=180M` / `MemoryMax=250M`.
- `mongod.conf` — Native MongoDB config with `wiredTiger.engineConfig.cacheSizeGB: 0.25`, `bindIp: 127.0.0.1`, and `authorization: enabled`.
- `.env.example` — Complete production env template (`ALLOW_LOCALHOST_MONGO=true`, CORS origins, timeouts, rate limits).
- `create_indexes.js` — Idempotent `mongosh` script adding missing supporting indexes after `mongorestore`.
- `export_mongodb.sh` / `restore_mongodb.sh` — Read-only local dump (`--gzip`) and memory-safe single-worker restore + index build.
- `package_release.sh` — Builds production `frontend/dist/` and creates a secret-free release tarball.
