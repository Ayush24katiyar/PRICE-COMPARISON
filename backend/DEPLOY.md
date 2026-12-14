# Deployment

Backend on Render (Docker web service, free plan), frontend on Vercel
(free). The repo root `render.yaml` is the Render Blueprint for the
backend only; Vercel auto-detects the Next.js app in `frontend/`.

## Backend (Render)

1. In Render, create a new Blueprint (or Web Service) from this repo. It
   reads `render.yaml`: service `price-comparison-api`, runtime `docker`,
   plan `free`, region `singapore` (nearest to India),
   `dockerfilePath: ./backend/Dockerfile`, `dockerContext: ./backend`,
   `autoDeploy: true`.
2. Render injects `PORT` (usually 10000) and routes only to that port. The
   Dockerfile honours it via `--port ${PORT:-8000}` and defaults to 8000
   locally.
3. Env vars come from `render.yaml` (`BROWSER_CHANNEL=chromium`,
   `HEADLESS=true`, `DEFAULT_LAT`/`DEFAULT_LNG`, `PYTHONIOENCODING=utf-8`).
   `FRONTEND_ORIGINS` is `sync: false`: set it in the Render dashboard to
   the Vercel URL (comma-separated for several) once the frontend exists,
   then restart/redeploy the service. The default allows only
   `http://localhost:3000`.

Health checks: Render polls `healthCheckPath: /health`, which is
**liveness** — 200 as soon as the process is up (`/api/v1/health` is the
same). **Readiness** is `/api/v1/ready`: 503 with `Retry-After` until
warm-up completes, then `{"ready": true, "degraded": [...]}`. Measured at
boot, readiness can take up to about 2.5 minutes when one platform's WAF
keeps rejecting the warm-up; searches are still served during that window,
with platforms still warming skipped as `status: "warming"`.

### Honest limits of the free plan

The free plan gives 512 MB RAM and no persistent disk. Chromium plus four
platform sessions will very likely exhaust that, so expect
`browser_available: false` or provider failures (`degraded`) on the free
tier — treat it as a smoke test, not a reliable deployment. Also:

- **No persistent disk**: the Playwright profiles in `/app/.browser`
  (Swiggy's WAF token lives there) are lost on restart/redeploy and must
  re-warm from scratch.
- **Sleep when idle**: free instances spin down, so the next visit pays a
  cold start and a fresh warm-up.
- **Dynamic IP / WAF blocking is likely**: a shared datacenter egress IP
  is exactly what the platforms challenge.

The real requirement is a **2 GB instance with a persistent disk**
(volume at `/app/.browser`), and a **residential proxy** (`PROXY_URL`, see
below) is the real fix for platform blocking — not more retries.

## Frontend (Vercel)

1. Import this repo in Vercel, set the root directory to `frontend`.
   Vercel auto-detects Next.js; no framework setting is needed.
2. Set env `API_URL` to the Render URL (e.g.
   `https://price-comparison-api.onrender.com` — use the actual URL from
   the Render dashboard).
3. Redeploy after setting/changing `API_URL` — Vercel env changes only
   take effect on a new deployment.

Order matters because of the chicken-and-egg CORS/URL pair: deploy the
backend first, deploy the frontend with `API_URL` pointing at it, then
set `FRONTEND_ORIGINS` on Render to the Vercel URL and redeploy the
backend.

## Local Docker (alternative)

```powershell
cd backend
Copy-Item .env.example .env   # then edit values
docker compose up --build
```

The service listens on port 8000. The named volume `browser-profiles` is
mounted at `/app/.browser`; it holds the persistent profiles and must
survive restarts and deployments. Compose's `healthcheck` polls
`/api/v1/ready`, so orchestrators only send traffic once warm-up settles.
One container owns its profile directories: never run replicas sharing
the same `.browser` volume — shard providers across containers instead.

## Local development on Windows

Run `uv run python dev.py` instead of `uv run fastapi dev`: with reload
enabled uvicorn uses a Selector loop that cannot spawn subprocesses, so
Playwright's driver fails and every platform reports unavailable
(`uv run fastapi dev --no-reload` also works, without hot reload).
Production/Linux is unaffected.

## Egress proxy

Set `PROXY_URL=http://user:pass@host:port` to route Chromium through a
specific egress. This is the switch to use when the host's datacenter IP
is challenged by a platform — on the free tier, a residential proxy is
the fix that actually works. Leave it empty to connect directly.

## Warm-up

Hit `/health` or run one search every ~10 minutes to keep WAF profiles
and tokens warm. A cold profile can take one extra attempt (and up to
~30 seconds) before a platform returns data. On the free plan this only
helps while the instance stays awake.

## Unknowns

- Datacenter IPs may still be challenged; a residential proxy egress may
  be required.
- Chromium needs roughly 2 GB of RAM per container under load.
- Cache, single-flight state and circuit breakers are in-memory and
  therefore per process; they reset on restart and are not shared across
  replicas.
- Platform adapters are reverse-engineered and can break when a site
  changes.
