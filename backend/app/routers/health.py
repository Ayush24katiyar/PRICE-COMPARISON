from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.providers import registry
from app.services.orchestrator import breaker_snapshot

router = APIRouter(tags=["health"])
# Mounted without a prefix in main.py so a plain `GET /health` probe works too.
root_router = APIRouter(tags=["health"])


@router.get("/health")
@root_router.get("/health", include_in_schema=False)
async def health(request: Request) -> dict:
    browser = getattr(request.app.state, "browser", None)
    readiness = getattr(request.app.state, "readiness", None)

    if readiness is None:
        warming: list[str] = []
        degraded: list[str] = []
        ready = True
        uptime_s = 0.0
    else:
        warming = readiness.pending
        degraded = readiness.failed
        ready = readiness.ready
        uptime_s = readiness.elapsed_s

    if warming:
        status = "starting"
    elif degraded:
        status = "degraded"
    else:
        status = "ready"

    browser_error = getattr(browser, "error", None) if browser is not None else None

    return {
        "status": status,
        "ready": ready,
        "warming": warming,
        "degraded": degraded,
        "uptime_s": uptime_s,
        "browser_available": bool(browser is not None and browser.available),
        "browser_error": str(browser_error) if browser_error else None,
        "providers": [
            {
                "name": provider.name,
                "display_name": provider.display_name,
                "breaker": breaker_snapshot(provider.name),
                "warm": (
                    readiness.state(provider.name) if readiness is not None else "ready"
                ),
            }
            for provider in registry.PROVIDERS
        ],
    }


@router.get("/ready")
async def ready(request: Request):
    readiness = getattr(request.app.state, "readiness", None)
    if readiness is None:
        return {"ready": True, "degraded": []}

    warming = readiness.pending
    if warming:
        return JSONResponse(
            status_code=503,
            content={"ready": False, "warming": warming},
            headers={"Retry-After": "5"},
        )
    return {"ready": True, "degraded": readiness.failed}
