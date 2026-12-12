# Goa Electoral Platform — Production Deployment Package

Deployment-ready, decoupled distribution of the **Goa Election Atlas** (public aggregate dashboard) and **Goa Database Explorer** + **FastAPI Data API**, prepared for a two-server architecture:

- **VPS 1 (`vps-5dsh`, `135.125.222.22`, 1 GB RAM):** Nginx reverse proxy + static frontend + FastAPI backend (`docker-compose.yml`).
- **VPS 2 (Remote Database Server — To Be Provisioned):** Dedicated MongoDB instance hosting `goa_electors_db` and `goa_elections_db`.

> **Important:** The original `/Users/avaneesh/Goa/` workspace remains untouched as your local backup. All deployment refactoring and configuration live inside `/Users/avaneesh/Goa/deployment/`.

## Directory Layout

```text
deployment/
├── frontend/                   # Static web apps (homepage + explorer) & build.sh -> dist/
├── backend/                    # Decoupled FastAPI service (api/), requirements, start.sh, tests/
├── infrastructure/
│   ├── docker/                 # backend.Dockerfile, frontend.Dockerfile, runtime config entrypoint
│   ├── nginx/                  # Reverse-proxy & static serving configs (Docker + host Nginx)
│   └── scripts/                # DB connectivity test, healthcheck, backup/restore, systemd unit
├── config/
│   ├── frontend/               # Dev/prod runtime config templates (config.js & env)
│   └── backend/                # Dev/prod backend env templates & remote mongod.conf template
├── docs/
│   ├── ARCHITECTURE.md
│   ├── DEPLOYMENT_GUIDE.md
│   ├── DATABASE_VPS_REQUIREMENTS.md
│   └── CHANGES_AND_VALIDATION_REPORT.md
├── .env.example                # Master environment template for Docker Compose
├── .gitignore
├── docker-compose.yml          # Frontend (Nginx) + Backend (FastAPI); NO local MongoDB
└── README.md
```

## Documentation Index

1. [Architecture Overview](docs/ARCHITECTURE.md) — Two-server topology, security boundaries, and decoupling design.
2. [Step-by-Step Deployment Guide](docs/DEPLOYMENT_GUIDE.md) — Complete beginner-friendly instructions labeled by machine (`MacBook`, `Application VPS`, `Database VPS`).
3. [Database VPS (VPS 2) Requirements](docs/DATABASE_VPS_REQUIREMENTS.md) — Exact specs, credentials, firewall rules, TLS, backups, and connectivity checks needed for VPS 2.
4. [Changes & Validation Report](docs/CHANGES_AND_VALIDATION_REPORT.md) — Summary of refactoring, excluded files, and verified local tests.
