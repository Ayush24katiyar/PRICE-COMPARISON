# Price Comparison Backend

FastAPI service that searches several Indian quick-commerce platforms in
parallel through a single Playwright-driven Chrome instance, then returns
normalized offers.

Supported platform adapters (in progress): Blinkit, Zepto, Swiggy Instamart,
BigBasket (BB Now), Flipkart Minutes. The registry is intentionally empty in
this slice; the API works and reports no providers until adapters are added.

## Requirements

- Python 3.13
- [uv](https://docs.astral.sh/uv/)
- Google Chrome installed (the engine launches `channel="chrome"`)

## Run

```powershell
cd backend
uv sync
uv run python dev.py
```

On Windows use `uv run python dev.py`: plain `uv run fastapi dev` runs uvicorn's Selector loop, which cannot spawn Playwright's driver, so the API starts but all platforms report unavailable (`uv run fastapi dev --no-reload` also works, without hot reload).

The API listens on http://127.0.0.1:8000 with docs at `/docs`.

- `GET /api/v1/health` - service status, browser availability, provider list
- `GET /api/v1/search?q=milk&lat=28.6139&lng=77.2090` - normalized offers

## Tests

```powershell
cd backend
uv run pytest
```

Tests stub the browser engine; they never launch Chrome.

## Adding a platform adapter

1. Read `app/providers/_template.py`.
2. Implement `app/providers/<platform>.py` as a `BaseProvider` subclass.
3. Register it in `app/providers/registry.py` under `add adapters here`.

Adapters are the only place platform-specific navigation, selectors or
endpoints belong. The orchestrator enforces per-provider serialization and the
timeout configured in `app/core/config.py`.

## Configuration

Settings come from `app/core/config.py` and can be overridden with environment
variables named after the fields, e.g. `HEADLESS=false`,
`PROVIDER_TIMEOUT=40`. See `.env.example`; deployment notes are in `DEPLOY.md`.
