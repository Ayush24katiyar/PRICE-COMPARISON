import asyncio
import logging
import math
import time
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from app.core.config import Settings, get_settings
from app.core.errors import BROWSER_UNAVAILABLE, ProviderError
from app.models.search import Location, Offer, PlatformResult, SearchResponse
from app.providers import registry
from app.providers.base import BaseProvider
from app.services.cache import TTLMemoryCache
from app.services.normalizer import correct, normalize
from app.services.units import compute_unit_price, parse_pack_size

logger = logging.getLogger(__name__)

# One lock per platform so a provider is never queried concurrently. They are
# created lazily inside the running event loop, keyed by the stable name.
_SEMAPHORES: dict[str, asyncio.Semaphore] = {}

# Identical concurrent searches share a single provider call.
_IN_FLIGHT: dict[str, asyncio.Future[PlatformResult]] = {}


@dataclass
class _BreakerState:
    consecutive_failures: int = 0
    disabled_until: datetime | None = None


_BREAKERS: dict[str, _BreakerState] = {}

# Platforms that have returned ok-with-offers at least once since boot.
_EVER_OK: set[str] = set()


def reset_ever_ok_for_tests() -> None:
    _EVER_OK.clear()


def _semaphore(provider: BaseProvider) -> asyncio.Semaphore:
    semaphore = _SEMAPHORES.get(provider.name)
    if semaphore is None:
        semaphore = asyncio.Semaphore(1)
        _SEMAPHORES[provider.name] = semaphore
    return semaphore


def _cache_key(provider: BaseProvider, query: str, location: Location) -> str:
    return f"{provider.name}:{normalize(query)}:{location.lat:.4f},{location.lng:.4f}"


async def _cache_get(
    cache: TTLMemoryCache | None, key: str
) -> PlatformResult | None:
    if cache is None:
        return None
    async with cache.async_lock:
        return cache.get(key)


async def _cache_set(
    cache: TTLMemoryCache | None,
    key: str,
    result: PlatformResult,
    ttl: float,
) -> None:
    if cache is None:
        return
    async with cache.async_lock:
        cache.set(key, result, ttl)


def _fill_unit_prices(result: PlatformResult) -> None:
    for offer in result.offers:
        if offer.unit_price_value is None and offer.pack_size:
            display, value, basis = compute_unit_price(offer.price, offer.pack_size)
            offer.unit_price = display
            offer.unit_price_value = value
            offer.unit_basis = basis


def _offer_sort_key(offer: Offer) -> tuple[int, float]:
    """Sort priced offers by unit rate, unpriced ones last by pack price."""
    if offer.unit_price_value is not None:
        return 0, offer.unit_price_value
    return 1, offer.price


def _pick_cheapest(results: list[PlatformResult]) -> Offer | None:
    ok_offers = [
        offer for result in results if result.status == "ok" for offer in result.offers
    ]
    in_stock = [offer for offer in ok_offers if offer.in_stock is True]
    if not in_stock:
        return None

    priced = [offer for offer in in_stock if offer.unit_price_value is not None]
    if priced:
        # A per-litre value is not comparable to a per-kg or per-piece value, so
        # only compare within the basis used by most of the priced offers.
        bases = Counter(offer.unit_basis for offer in priced)
        majority_basis = bases.most_common(1)[0][0]
        comparable = [offer for offer in priced if offer.unit_basis == majority_basis]
        return min(comparable, key=lambda offer: offer.unit_price_value)

    # No unit rates: compare sticker prices only within the most common parsed
    # pack size. Comparing every pack price would crown a 100 ml sachet over a
    # 1 L pack simply because its sticker price is lower.
    parsed_offers: list[tuple[Offer, tuple[float, str]]] = []
    for offer in in_stock:
        parsed = parse_pack_size(offer.pack_size)
        if parsed is not None:
            parsed_offers.append((offer, parsed))

    if parsed_offers:
        sizes = Counter(parsed for _, parsed in parsed_offers)
        majority_size = sizes.most_common(1)[0][0]
        comparable = [
            offer for offer, parsed in parsed_offers if parsed == majority_size
        ]
        return min(comparable, key=lambda offer: offer.price)

    return min(in_stock, key=lambda offer: offer.price)


def _breaker_state(name: str) -> _BreakerState:
    return _BREAKERS.setdefault(name, _BreakerState())


def _breaker_retry_seconds(name: str) -> int | None:
    state = _BREAKERS.get(name)
    if state is None or state.disabled_until is None:
        return None

    now = datetime.now(timezone.utc)
    if state.disabled_until <= now:
        state.disabled_until = None
        return None
    return max(1, math.ceil((state.disabled_until - now).total_seconds()))


def _record_breaker_outcome(name: str, status: str, settings: Settings) -> None:
    state = _breaker_state(name)
    if status == "ok":
        state.consecutive_failures = 0
        state.disabled_until = None
        return
    if status not in ("error", "timeout"):
        return

    state.consecutive_failures += 1
    if state.consecutive_failures >= settings.breaker_threshold:
        state.disabled_until = datetime.now(timezone.utc) + timedelta(
            seconds=settings.breaker_cooldown
        )
        state.consecutive_failures = 0


def breaker_snapshot(name: str) -> dict[str, object]:
    state = _BREAKERS.get(name)
    if state is None:
        return {"disabled": False, "disabled_until": None, "consecutive_failures": 0}

    now = datetime.now(timezone.utc)
    if state.disabled_until is not None and state.disabled_until <= now:
        state.disabled_until = None

    return {
        "disabled": state.disabled_until is not None,
        "disabled_until": (
            state.disabled_until.isoformat() if state.disabled_until else None
        ),
        "consecutive_failures": state.consecutive_failures,
    }


def _consume_future_exception(future: asyncio.Future[PlatformResult]) -> None:
    if not future.cancelled():
        future.exception()


def _result(
    provider: BaseProvider,
    status: str,
    error: str | None = None,
    latency_ms: int = 0,
) -> PlatformResult:
    return PlatformResult(
        platform=provider.name,
        display_name=provider.display_name,
        status=status,
        offers=[],
        latency_ms=latency_ms,
        error=error,
    )


async def _search_provider(
    provider: BaseProvider,
    query: str,
    location: Location,
    settings: Settings,
    cache: TTLMemoryCache | None,
    *,
    fallback_query: str | None = None,
    cache_query: str | None = None,
    timeout: float | None = None,
) -> PlatformResult:
    started = time.perf_counter()
    provider_timeout = settings.provider_timeout if timeout is None else timeout

    retry_in = _breaker_retry_seconds(provider.name)
    if retry_in is not None:
        return _result(
            provider,
            "unavailable",
            f"temporarily disabled after repeated failures (retry in {retry_in}s)",
        )

    if not provider.browser.available:
        return _result(provider, "unavailable", BROWSER_UNAVAILABLE)

    # Key on the user's original query so corrected and fallback paths share
    # a single cache entry.
    key = _cache_key(provider, cache_query or query, location)
    cached = await _cache_get(cache, key)
    if cached is not None:
        return cached

    # Reserve before the semaphore so simultaneous identical searches share
    # one provider call; distinct queries still serialize per platform.
    in_flight = _IN_FLIGHT.get(key)
    if in_flight is not None:
        return (await asyncio.shield(in_flight)).model_copy(deep=True)

    future: asyncio.Future[PlatformResult] = (
        asyncio.get_running_loop().create_future()
    )
    future.add_done_callback(_consume_future_exception)
    _IN_FLIGHT[key] = future

    try:
        async with _semaphore(provider):
            # Another query may have filled the cache while this one waited.
            cached = await _cache_get(cache, key)
            if cached is not None:
                if not future.done():
                    future.set_result(cached)
                return cached

            try:
                result = await asyncio.wait_for(
                    provider.search(query, location),
                    timeout=provider_timeout,
                )
            except TimeoutError:
                result = _result(
                    provider,
                    "timeout",
                    f"provider timed out after {provider_timeout:g}s",
                )
            except ProviderError as exc:
                result = _result(provider, "error", str(exc))
            except Exception as exc:
                logger.exception("provider %s failed", provider.name)
                result = _result(
                    provider, "error", f"{type(exc).__name__}: {exc}"
                )
            else:
                if not isinstance(result, PlatformResult):
                    result = _result(
                        provider,
                        "error",
                        f"provider returned {type(result).__name__}, "
                        "expected PlatformResult",
                    )
                elif fallback_query and result.status == "ok" and not result.offers:
                    logger.debug(
                        "provider %s returned no offers for corrected query %r; "
                        "retrying raw query %r",
                        provider.name,
                        query,
                        fallback_query,
                    )
                    try:
                        fallback = await asyncio.wait_for(
                            provider.search(fallback_query, location),
                            timeout=provider_timeout,
                        )
                    except Exception:
                        logger.debug(
                            "raw-query fallback failed for %s",
                            provider.name,
                            exc_info=True,
                        )
                    else:
                        if (
                            isinstance(fallback, PlatformResult)
                            and fallback.status == "ok"
                            and len(fallback.offers) > len(result.offers)
                        ):
                            result = fallback

            result.latency_ms = int((time.perf_counter() - started) * 1000)
            _fill_unit_prices(result)
            result.offers.sort(key=_offer_sort_key)
            _record_breaker_outcome(provider.name, result.status, settings)
            if result.status == "ok" and result.offers:
                _EVER_OK.add(provider.name)

            if not future.done():
                future.set_result(result)
            # Failures are never cached so a transient error cannot masquerade
            # as a fresh measurement until the TTL expires.
            if result.status == "ok":
                await _cache_set(cache, key, result, settings.cache_ttl)
            return result
    except BaseException as exc:
        if not future.done():
            future.set_exception(exc)
        raise
    finally:
        _IN_FLIGHT.pop(key, None)


def _deadline_results(
    providers: list[BaseProvider],
    tasks: list[asyncio.Task[PlatformResult]],
) -> list[PlatformResult]:
    for task in tasks:
        if not task.done():
            task.cancel()

    results: list[PlatformResult] = []
    for provider, task in zip(providers, tasks):
        if task.done() and not task.cancelled() and task.exception() is None:
            results.append(task.result())
        elif task.done() and not task.cancelled():
            exc = task.exception()
            results.append(
                _result(provider, "error", f"{type(exc).__name__}: {exc}")
            )
        else:
            results.append(
                _result(provider, "timeout", "search deadline exceeded")
            )
    return results


async def search(
    query: str,
    location: Location,
    *,
    providers: list[BaseProvider] | None = None,
    cache: TTLMemoryCache | None = None,
    settings: Settings | None = None,
    skip_providers: set[str] | None = None,
    cold_providers: set[str] | None = None,
) -> SearchResponse:
    """Query every registered provider in parallel and normalize the response."""
    settings = settings or get_settings()
    active_providers = registry.PROVIDERS if providers is None else providers
    skipped = skip_providers or set()

    normalized = normalize(query)
    corrected, changed = correct(normalized)

    # Adapters get the user's own text untouched unless we corrected a typo:
    # "millk" is searched as "milk", but "Amul Butter" keeps its original form.
    effective_query = corrected if changed else query.strip()

    # Do not even dispatch a platform whose session has never warmed.
    dispatched = [
        provider for provider in active_providers if provider.name not in skipped
    ]
    warming = [
        provider.name for provider in active_providers if provider.name in skipped
    ]

    cold = cold_providers or set()
    tasks = [
        asyncio.create_task(
            _search_provider(
                provider,
                effective_query,
                location,
                settings,
                cache,
                fallback_query=query.strip() if changed else None,
                cache_query=normalized,
                timeout=(
                    settings.cold_provider_timeout
                    if provider.name in cold and provider.name not in _EVER_OK
                    else settings.provider_timeout
                ),
            )
        )
        for provider in dispatched
    ]

    if not tasks:
        dispatched_results: list[PlatformResult] = []
    else:
        try:
            gathered = await asyncio.wait_for(
                asyncio.gather(*tasks, return_exceptions=True),
                timeout=settings.search_deadline,
            )
        except TimeoutError:
            logger.warning(
                "search deadline %.1fs exceeded; returning partial results",
                settings.search_deadline,
            )
            # Cancel first so reaping cannot wait for the stragglers' real work.
            # Their shielded finally blocks still run their page/context cleanup.
            for task in tasks:
                task.cancel()
            dispatched_results = _deadline_results(dispatched, tasks)
            await asyncio.gather(*tasks, return_exceptions=True)
        else:
            dispatched_results = []
            for provider, item in zip(dispatched, gathered):
                if isinstance(item, BaseException):
                    dispatched_results.append(
                        _result(
                            provider,
                            "error",
                            f"{type(item).__name__}: {item}",
                        )
                    )
                else:
                    dispatched_results.append(item)

    by_name = {
        provider.name: result
        for provider, result in zip(dispatched, dispatched_results)
    }
    results: list[PlatformResult] = []
    for provider in active_providers:
        if provider.name in skipped:
            results.append(
                _result(
                    provider,
                    "warming",
                    "platform session is still starting",
                )
            )
        else:
            results.append(by_name[provider.name])

    return SearchResponse(
        query=normalized,
        corrected_query=corrected,
        location=location,
        results=results,
        cheapest=_pick_cheapest(results),
        warming=warming,
        fetched_at=datetime.now(timezone.utc),
    )
