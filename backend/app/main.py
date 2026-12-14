import asyncio
import logging
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.browser import BrowserEngine
from app.core.config import get_settings
from app.core.ratelimit import SlidingWindowLimiter
from app.db.sqlite import init_db
from app.providers import registry
from app.routers import health, location, search
from app.services.cache import TTLMemoryCache
from app.services.readiness import Readiness

logger = logging.getLogger(__name__)

# One warm-up pass at a time; periodic ticks that find it held are skipped.
_WARMUP_LOCK = asyncio.Lock()
_WARMUP_RETRY_DELAY = 30.0


async def _warm_up_with_retry(provider, readiness=None) -> None:
    for attempt in range(1, 4):
        try:
            result = await provider.warm_up()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("warm-up failed for %s", provider.name)
            result = False

        if result is None or result is True:
            if readiness is not None:
                readiness.mark(provider.name, "ready")
            logger.info(
                "warm-up succeeded for %s on attempt %d; state=ready",
                provider.name,
                attempt,
            )
            return
        if attempt < 3:
            await asyncio.sleep(_WARMUP_RETRY_DELAY)

    if readiness is not None:
        readiness.mark(provider.name, "failed")
    logger.warning(
        "warm-up did not succeed for %s after 3 attempts; state=failed",
        provider.name,
    )


async def _initial_warm_up(providers, readiness=None) -> None:
    if _WARMUP_LOCK.locked():
        logger.debug("initial warm-up skipped; another warm-up is running")
        return

    async with _WARMUP_LOCK:
        tasks = [
            asyncio.create_task(_warm_up_with_retry(provider, readiness))
            for provider in providers
        ]
        if tasks:
            await asyncio.gather(*tasks)


async def _warm_up_once(providers, readiness=None) -> bool:
    """Run one warm-up pass, or return False if one is already in progress."""
    if _WARMUP_LOCK.locked():
        logger.debug("warm-up tick skipped; previous warm-up is still running")
        return False

    async with _WARMUP_LOCK:
        for provider in providers:
            try:
                result = await provider.warm_up()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("warm-up failed for %s", provider.name)
                result = False
            if readiness is not None:
                readiness.mark(
                    provider.name,
                    "ready" if result is None or result is True else "failed",
                )
    return True


async def _periodic_warm_up(providers, readiness, interval: float) -> None:
    while True:
        await asyncio.sleep(interval)
        await _warm_up_once(providers, readiness)


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        await init_db()
    except Exception:
        # The search path does not depend on the store, so degrade instead of
        # refusing to boot when the data directory is unwritable.
        logger.exception("locations store unavailable; saved locations are disabled")

    settings = get_settings()
    engine = BrowserEngine(settings)
    cache = TTLMemoryCache()

    app.state.browser = engine
    app.state.cache = cache
    app.state.warmup_task = None
    app.state.warmup_loop_task = None
    registry.configure(engine)

    providers = list(registry.PROVIDERS)
    readiness = Readiness([provider.name for provider in providers])
    app.state.readiness = readiness

    await engine.start()

    if not engine.available:
        for name in readiness.snapshot():
            readiness.mark(name, "failed")
        logger.warning(
            "browser engine unavailable; marking providers failed and skipping warm-up"
        )
    else:
        app.state.warmup_task = asyncio.create_task(
            _initial_warm_up(providers, readiness), name="provider-warmup"
        )
        if settings.warmup_interval > 0:
            app.state.warmup_loop_task = asyncio.create_task(
                _periodic_warm_up(providers, readiness, settings.warmup_interval),
                name="provider-warmup-loop",
            )

    try:
        yield
    finally:
        tasks = [
            task
            for task in (app.state.warmup_task, app.state.warmup_loop_task)
            if task is not None
        ]
        for task in tasks:
            task.cancel()
        for task in tasks:
            with suppress(asyncio.CancelledError):
                await task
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
    settings = get_settings()
    app.state.limiter = SlidingWindowLimiter(
        settings.search_rate_limit, settings.search_rate_window
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_origins(settings.frontend_origins),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(health.router, prefix="/api/v1")
    app.include_router(health.root_router)
    app.include_router(search.router, prefix="/api/v1")
    app.include_router(location.router)
    return app


app = create_app()
