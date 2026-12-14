# Deployment

Single-container backend plus a persistent volume. The frontend is separate.

## Frontend (Vercel)

Deploy the web app to Vercel and point it at the backend's public URL. Set
`FRONTEND_ORIGINS` to the Vercel origin before going live (comma-separated for
several, e.g. `https://app.example.com,http://localhost:3000`); the default
allows only `http://localhost:3000`.

## Backend (Docker host with a volume)

```powershell
cd backend
Copy-Item .env.example .env   # then edit values
docker compose up --build
```

The service listens on port 8000. `POST/GET` traffic is reverse-proxied by the
host. The named volume `browser-profiles` is mounted at `/app/.browser`; it
holds the Playwright persistent profiles (Swiggy's WAF token lives there), so
it must survive restarts and deployments.

Compose defines a `healthcheck` that polls `/api/v1/health` with `urllib` (the
image has no curl), so orchestrators can gate traffic until the API answers.
That endpoint also reports each provider's circuit-breaker state.

Hosting options:

- Fly.io / Railway / Render: deploy the image and mount a persistent volume at
  `/app/.browser`.
- Home box: run the same compose file and expose it through Cloudflare Tunnel
  instead of opening a port.

## Egress proxy

Set `PROXY_URL=http://user:pass@host:port` to route Chromium through a specific
egress. This is the switch to use when the host's datacenter IP is challenged
by a platform. Leave it empty to connect directly.

## Warm-up

Hit `/api/v1/health` or run one search every ~10 minutes. This keeps the WAF
profiles and tokens warm; a cold profile can take one extra attempt (and up to
~30 seconds) before a platform returns data.

## Scaling rule

One container owns its profile directories. Never run multiple replicas that
share the same `.browser` volume. To scale, shard providers across containers,
each with its own volume; do not clone a container against a shared volume.

## Unknowns

- Datacenter IPs may still be challenged by some platforms; a residential or
  proxy egress may be required.
- Chromium needs roughly 2 GB of RAM per container under load.
- Cache, single-flight state and circuit breakers are in-memory and therefore
  per process; they reset on restart and are not shared across replicas.
- Platform adapters are reverse-engineered and can break when a site changes.
