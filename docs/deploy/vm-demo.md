# VM demo deployment (shared Oracle VM)

Demo of ACF on the shared Oracle VM (`opc@79.76.118.213`, aarch64), next to RAP and MDP.
Files: `infra/compose/compose.vm.yml`, `infra/compose/caddy.Dockerfile`, `infra/compose/Caddyfile`, `scripts/deploy-vm.sh`.

## Shape
- Containers (all `acf-*`, project `acf`, network `acf-net`, volumes `acf-pgdata`, `acf-data`):
  `acf-postgres` (pgvector pg16), `acf-redis`, `acf-migrate` (one-shot `alembic upgrade head`), `acf-api`,
  `acf-caddy` (static Next.js export + `/api/*`, `/mcp`, `/health/*`, `/webhooks/*`, `/oidc/*` -> api),
  `acf-cloudflared` (quick tunnel -> `http://acf-caddy:80`).
- Caps: running total 1.25 CPU / ~1.7 GB (+0.2 CPU / 256 MB while migrate runs), `cpu_shares=128`,
  `oom_score_adj=900`, so RAP always wins. Only host port: `127.0.0.1:18480` (caddy).
- Mode: `ACF_ENVIRONMENT=staging`, `ACF_AUTH_MODE=demo` (passcode sign-in). Static analysis only.
- Secrets: Infisical project `237deba5-...`, env `prod` -> `/home/opc/acf/secrets.env` (0600).
  Used: `ACF_OWNER_DB_PASSWORD`, `ACF_APP_DB_PASSWORD`, `ACF_DEMO_PASSCODE`, `ACF_DEV_TOKEN_SECRET`,
  `ACF_ENCRYPTION_KEY`, `ACF_STATE_SECRET`, `ACF_CLOUDFLARE_AI_TOKEN`, `GROQ_API_KEY`, `CLOUDFLARE_ACCOUNT_ID`.
  The public URL lives in `/home/opc/acf/public.env` (`ACF_PUBLIC_URL=...`).

## Deploy / redeploy
```bash
./scripts/deploy-vm.sh   # rsync repo, export secrets, build on VM (nice 19), migrate, up, detect URL, restart api if URL changed
```
Needs local `ssh -i ~/.ssh/oci_rap` access and a logged-in `infisical` CLI. Nothing secret is printed.

## Get the URL
```bash
ssh -i ~/.ssh/oci_rap opc@79.76.118.213 "cat ~/acf/public.env; docker logs acf-cloudflared 2>&1 | grep -o 'https://[a-z0-9-]*\.trycloudflare\.com' | tail -1"
```
The quick-tunnel URL changes whenever `acf-cloudflared` restarts; rerun `scripts/deploy-vm.sh` to pick up the new one.
Passcode: `infisical secrets get ACF_DEMO_PASSCODE --projectId 237deba5-a70e-4571-8529-26597d6e4631 --env prod --plain`.

## Operate
```bash
C="docker compose -p acf -f ~/acf/repo/infra/compose/compose.vm.yml --env-file ~/acf/secrets.env --env-file ~/acf/public.env"
$C ps; $C logs -f api; docker stats --no-stream $(docker ps -q --filter name=acf-)
```

## Tear down
```bash
ssh -i ~/.ssh/oci_rap opc@79.76.118.213 '
  C="docker compose -p acf -f ~/acf/repo/infra/compose/compose.vm.yml --env-file ~/acf/secrets.env --env-file ~/acf/public.env"
  $C down            # add -v to also delete acf-pgdata/acf-data
  docker image rm acf-api:local acf-caddy:local
  rm -rf ~/acf'
```
Never touch non-`acf-` containers, networks or volumes.
