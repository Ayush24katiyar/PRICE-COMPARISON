from fastapi import APIRouter, Request

from app.providers import registry
from app.services.orchestrator import breaker_snapshot

router = APIRouter(tags=["health"])


@router.get("/health")
async def health(request: Request) -> dict:
    browser = getattr(request.app.state, "browser", None)
    return {
        "status": "ok",
        "browser_available": bool(browser is not None and browser.available),
        "providers": [
            {
                "name": provider.name,
                "display_name": provider.display_name,
                "breaker": breaker_snapshot(provider.name),
            }
            for provider in registry.PROVIDERS
        ],
    }
