# QuickCompare

QuickCompare compares the live price of one grocery item across Indian
quick-commerce platforms and links to the store's product page. It does not
place orders or manage carts; checkout stays on the platform.

## Architecture

`backend/` is a FastAPI service (Python 3.13, uv). Requests are async and one
shared Playwright Chrome instance serves every provider. Each platform sits
behind `BaseProvider` in `app/providers/`; adapters call the platform's JSON
APIs from inside a warmed page context instead of scraping the DOM. Offers are
normalised and enriched with pack size and unit price, then cached for a short
TTL. The orchestrator adds single-flight deduplication, a per-provider
semaphore and a circuit breaker. That state is in memory; the only sqlite store
is the optional saved-location list.

On a cold start the first page paint is immediate and shows a "starting up"
state while platform sessions warm. Warm-up proves itself by running one real
search per platform. The first real search took ~6s in measurements. If one
platform's WAF rejects warm-up, readiness can take up to ~2.5 minutes to
settle; during that window platforms are skipped as `status: "warming"` and
the page self-refreshes once they are ready. These are measured figures, not
guarantees.

`frontend/` is a Next.js App Router app. Search pages render on the server for
SEO, the location picker supports PIN, area search and browser geolocation, and
results are grouped by product with the cheapest price and cross-store spread.

## Platform status

| Platform | Status |
| --- | --- |
| Blinkit | ✅ live - `POST /v1/layout/search` with lat/lon headers |
| Zepto | ✅ live - `search-federator-service`, 27 session headers harvested |
| Swiggy Instamart | ✅ live - persistent Chrome profile; currently WAF-blocked from some datacenter IPs, surfaces as `degraded`/`timeout`, and needs a clean egress IP |
| BigBasket / BB Now | ✅ live - `listing-svc` after a homepage warm |

Probed, not integrated:

| Platform | Reason |
| --- | --- |
| Flipkart Minutes | Works, but serviceable-pincode only (560001 yes, 110001 no); backend rate-limits |
| JioMart | Works with the `x-location-detail` header and `journey=quickcommerce`, but no stores for Noida 201303 |
| DMart Ready | Clean API, but Noida is not serviceable at all |

## Quickstart

```powershell
cd backend
uv sync
$env:PYTHONIOENCODING="utf-8"
uv run python dev.py
```

On Windows, plain `uv run fastapi dev` enables reload, so uvicorn uses a Selector loop
that cannot spawn subprocesses: the API starts but every platform reports unavailable
(`browser_available: false`). `uv run fastapi dev --no-reload` also works but without hot reload; production/Linux is unaffected.

```powershell
cd frontend
npm install
$env:API_URL="http://localhost:8000"
npm run dev
```

The frontend needs `API_URL` pointing at the backend (default
`http://localhost:8000`).

## Configuration

`/api/v1/search` is rate-limited per client; no other route is. Settings come
from the environment:

| Env | Default | Meaning |
| --- | --- | --- |
| `SEARCH_RATE_LIMIT` | `10` | Searches per window per client; `<= 0` disables |
| `SEARCH_RATE_WINDOW` | `60.0` | Window in seconds |
| `TRUST_FORWARDED_FOR` | `false` | Trust `X-Forwarded-For` for the client key; spoofable, so only enable behind a trusted proxy that sets it |

On rejection the search route returns 429 with a `Retry-After` header.

## API

- `GET /api/v1/search?q=&lat=&lng=&pincode=` - offers per platform, plus
  `groups` (the same product across platforms, with cheapest/costliest/spread).
- `GET /api/v1/health` - status, browser availability, providers and breakers.
- `GET /api/v1/ready` - 503 with `Retry-After` until warm, then `{"ready":true,"degraded":[...]}`.
- `GET /api/v1/location/resolve?pincode=` - PIN to coords, area, city, state.
- `GET /api/v1/location/search?q=` - free-text place search (area, city, PIN).
- `POST /api/v1/location/save` - remember an anonymous device's used location.
- `GET /api/v1/location/recent?device_id=` - recently used saved locations.

Saved locations keep coordinates, a label and a PIN against an anonymous device id; there are no accounts and no identity data.

## Location

Any area, city or PIN works through OpenStreetMap Nominatim, which needs no API key; Noida 201303 is only the example default used in docs and tests.

## Tests

```powershell
cd backend
uv run pytest -q
```

The suite is offline: HTTP and the browser are stubbed, and fixtures are real
payloads captured from each platform.

## Deploy

Backend to Render (Docker, free plan, via the root `render.yaml` Blueprint)
and frontend to Vercel (root directory `frontend`, env `API_URL`): see
[`backend/DEPLOY.md`](backend/DEPLOY.md). Placeholders:
backend `https://price-comparison-api.onrender.com`, frontend
`https://<your-app>.vercel.app`. Note the free Render plan (512 MB RAM, no
persistent disk) will very likely be too small for Chromium — see
DEPLOY.md for the honest limits before relying on it.

## Known limits

- Adapters are reverse-engineered and break when a platform changes.
- Datacenter IPs may be challenged; set `PROXY_URL` to change the egress.
- A cold search can take longer than a warm one; the first real search measured ~6s, and readiness can take up to ~2.5 minutes to settle if a platform's WAF rejects warm-up. Warm cache responses are much faster.
- Cache, single-flight state and circuit breakers are per process, not shared.
- No order, cart or payment code exists, by design.
