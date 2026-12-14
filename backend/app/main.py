import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.browser import BrowserEngine
from app.core.config import get_settings
from app.db.sqlite import init_db
from app.providers import registry
from app.routers import health, location, search
from app.services.cache import TTLMemoryCache

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        await init_db()
    except Exception:
        # The search path does not depend on the store, so degrade instead of
        # refusing to boot when the data directory is unwritable.
        logger.exception("locations store unavailable; saved locations are disabled")

    engine = BrowserEngine(get_settings())
    cache = TTLMemoryCache()

    app.state.browser = engine
    app.state.cache = cache
    registry.configure(engine)

    await engine.start()
    try:
        yield
    finally:
        await engine.stop()


def _cors_origins(configured: str) -> list[str]:
    """Split the configured allow-list and refuse a wildcard.

    The middleware runs with credentials, and browsers reject a wildcard in that
    mode, so "*" is dropped rather than forwarded.
    """
    origins = []
    for origin in configured.split(","):
        origin = origin.strip()
        if origin and origin != "*":
            origins.append(origin)
    return origins


def create_app() -> FastAPI:
    app = FastAPI(
        title="Price Comparison API",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_origins(get_settings().frontend_origins),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(health.router, prefix="/api/v1")
    app.include_router(search.router, prefix="/api/v1")
    app.include_router(location.router)
    return app


app = create_app()
