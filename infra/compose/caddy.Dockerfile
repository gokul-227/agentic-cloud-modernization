# Static web export + Caddy reverse proxy for the VM demo (same-origin API, so NEXT_PUBLIC_API_URL is empty).
FROM node:22-alpine AS web
WORKDIR /web
COPY apps/web/package.json apps/web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY apps/web/ ./
ENV NEXT_PUBLIC_API_URL="" NEXT_PUBLIC_AUTH_MODE=demo NEXT_TELEMETRY_DISABLED=1
RUN npm run build

FROM caddy:2-alpine
COPY infra/compose/Caddyfile /etc/caddy/Caddyfile
COPY --from=web /web/out /srv
