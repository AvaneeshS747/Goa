# Stage 1: Build and validate static frontend bundle
FROM python:3.12-slim AS builder

WORKDIR /build
COPY frontend /build/frontend
RUN chmod +x /build/frontend/build.sh && /build/frontend/build.sh

# Stage 2: Serve static bundle + reverse proxy via Nginx Alpine
FROM nginx:1.27-alpine

RUN rm -f /etc/nginx/conf.d/default.conf
COPY infrastructure/nginx/default.conf /etc/nginx/conf.d/default.conf
COPY --from=builder /build/frontend/dist /usr/share/nginx/html
COPY infrastructure/docker/frontend-entrypoint.sh /docker-entrypoint.d/40-goa-runtime-config.sh
RUN chmod +x /docker-entrypoint.d/40-goa-runtime-config.sh

EXPOSE 80

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD wget -q -O - http://127.0.0.1/nginx-health >/dev/null 2>&1 || exit 1
