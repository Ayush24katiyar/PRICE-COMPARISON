"""Resolve a location: PIN code, browser coordinates, or a free-text place.

OpenStreetMap Nominatim is the primary source: the zippopotam.us postal dataset
places major Indian PIN codes far from reality (560001 landed in Mysore), which
would silently shop the wrong dark store. Zippopotam stays as a fallback for PIN
codes. Places can also be found by name, so a user is not limited to their own
PIN code.

No database: a 24h in-process cache keeps repeat lookups off the network. A
module-wide throttle spaces live lookups because Nominatim allows at most one
request per second. Every network failure is translated into a domain error, so
the API layer never sees a raw httpx exception.
"""

import asyncio
import re
import time

import httpx

from app.models.location import ResolvedLocation
from app.services.cache import TTLMemoryCache

PINCODE_RE = re.compile(r"\d{6}")
PINCODE_TTL = 24 * 60 * 60  # 24 hours

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
# Nominatim's usage policy requires an identifying user agent.
NOMINATIM_HEADERS = {
    "user-agent": "QuickCompare/0.1 (price comparison dev; +https://localhost)"
}
ZIPPOPOTAM_URL = "https://api.zippopotam.us/IN/{pincode}"

REQUEST_TIMEOUT = 6.0
MIN_LOOKUP_INTERVAL = 1.1  # seconds; policy is one request per second

# India bounding box: a hit outside it is a bad dataset answer, not a location.
INDIA_LAT = (6.0, 37.5)
INDIA_LNG = (68.0, 97.5)

UNAVAILABLE = "location service unavailable, try using browser location"

_cache = TTLMemoryCache()
# One lock per PIN so concurrent requests share a single live lookup.
_pin_locks: dict[str, asyncio.Lock] = {}

# Time and sleep are aliased so tests can drive the throttle clock without
# pausing the suite.
_monotonic = time.monotonic
_sleep = asyncio.sleep

_throttle_lock = asyncio.Lock()
_last_lookup_at = 0.0


class LocationError(RuntimeError):
    """Base class for location resolution failures."""


class LocationNotFound(LocationError):
    """The PIN code does not exist."""


class LocationLookupError(LocationError):
    """The lookup service could not be reached or returned junk."""


def _validate(pin: str) -> str:
    if not isinstance(pin, str) or PINCODE_RE.fullmatch(pin) is None:
        raise ValueError("pincode must be exactly 6 digits")
    return pin


async def _cache_get(key: str) -> object | None:
    async with _cache.async_lock:
        return _cache.get(key)


async def _cache_set(key: str, value: object) -> None:
    async with _cache.async_lock:
        _cache.set(key, value, PINCODE_TTL)


async def _throttle() -> None:
    """Space consecutive live lookups; cached answers never reach this."""
    global _last_lookup_at
    async with _throttle_lock:
        # Reserve the next free slot while holding the lock, then wait for it
        # outside: concurrent lookups queue in time instead of serializing
        # one full interval per waiter.
        now = _monotonic()
        delay = max(0.0, _last_lookup_at + MIN_LOOKUP_INTERVAL - now)
        _last_lookup_at = now + delay
    if delay > 0:
        await _sleep(delay)


def _clean(value: object) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _first(*values: object) -> str | None:
    for value in values:
        cleaned = _clean(value)
        if cleaned is not None:
            return cleaned
    return None


def _in_india(lat: float, lng: float) -> bool:
    return INDIA_LAT[0] <= lat <= INDIA_LAT[1] and INDIA_LNG[0] <= lng <= INDIA_LNG[1]


def _area(address: dict, display: str | None = None) -> str | None:
    area = _first(
        address.get("suburb"),
        address.get("neighbourhood"),
        address.get("city_district"),
        address.get("town"),
        display,
    )
    # A bare postcode hit has the PIN as its display name; showing "110001"
    # as the delivery area is worse than showing none.
    if area is not None and area.isdigit():
        return None
    return area


def _city(address: dict) -> str | None:
    return _first(
        address.get("city"),
        address.get("town"),
        address.get("state_district"),
    )


def _state(address: dict) -> str | None:
    return _first(address.get("state"))


def _parse_nominatim(pin: str, payload: object) -> ResolvedLocation:
    hits = payload if isinstance(payload, list) else []
    hit = hits[0] if hits and isinstance(hits[0], dict) else None
    if hit is None:
        raise LocationNotFound("pincode not found")

    try:
        lat = float(hit["lat"])
        lng = float(hit["lon"])
    except (KeyError, TypeError, ValueError) as exc:
        raise LocationLookupError(UNAVAILABLE) from exc

    address = hit.get("address")
    address = address if isinstance(address, dict) else {}

    country = address.get("country_code")
    if country is not None and str(country).lower() != "in":
        raise LocationNotFound("pincode not found")
    if not _in_india(lat, lng):
        raise LocationNotFound("pincode not found")

    display = _clean(hit.get("display_name"))
    display_area = display.split(",")[0] if display else None

    return ResolvedLocation(
        pincode=pin,
        lat=lat,
        lng=lng,
        area=_area(address, display_area),
        city=_city(address),
        state=_state(address),
        source="pincode",
    )


def _parse_place(hit: object) -> ResolvedLocation | None:
    """Map one Nominatim hit to a place, or None when it is unusable."""
    if not isinstance(hit, dict):
        return None

    try:
        lat = float(hit["lat"])
        lng = float(hit["lon"])
    except (KeyError, TypeError, ValueError):
        return None

    address = hit.get("address")
    address = address if isinstance(address, dict) else {}

    country = address.get("country_code")
    if country is not None and str(country).lower() != "in":
        return None
    if not _in_india(lat, lng):
        return None

    postcode = _clean(address.get("postcode"))
    if postcode is not None and PINCODE_RE.fullmatch(postcode) is None:
        postcode = None

    return ResolvedLocation(
        pincode=postcode,
        lat=lat,
        lng=lng,
        # No display-name fallback here: a search hit's display name is the
        # query text, not a locality.
        area=_area(address),
        city=_city(address),
        state=_state(address),
        source="search",
    )


async def _lookup_nominatim(pin: str) -> ResolvedLocation:
    params = {
        "postalcode": pin,
        "countrycodes": "in",
        "format": "jsonv2",
        "limit": 1,
        "addressdetails": 1,
    }
    try:
        async with httpx.AsyncClient(
            timeout=REQUEST_TIMEOUT, headers=NOMINATIM_HEADERS
        ) as client:
            response = await client.get(NOMINATIM_URL, params=params)
    except httpx.HTTPError as exc:
        # Covers timeouts, DNS and connection failures alike.
        raise LocationLookupError(UNAVAILABLE) from exc

    if response.status_code == 404:
        raise LocationNotFound("pincode not found")
    if response.status_code != 200:
        raise LocationLookupError(UNAVAILABLE)

    try:
        payload = response.json()
    except ValueError as exc:
        raise LocationLookupError(UNAVAILABLE) from exc

    return _parse_nominatim(pin, payload)


def _parse_zippopotam(pin: str, payload: object) -> ResolvedLocation:
    places = payload.get("places") if isinstance(payload, dict) else None
    if not places:
        raise LocationNotFound("pincode not found")

    place = places[0]
    try:
        lat = float(place["latitude"])
        lng = float(place["longitude"])
    except (KeyError, TypeError, ValueError) as exc:
        raise LocationLookupError(UNAVAILABLE) from exc

    # Same sanity guard as Nominatim: a foreign point would shop a foreign store.
    if not _in_india(lat, lng):
        raise LocationNotFound("pincode not found")

    return ResolvedLocation(
        pincode=pin,
        lat=lat,
        lng=lng,
        area=place.get("place name"),
        city=place.get("city"),
        state=place.get("state"),
        source="pincode",
    )


async def _lookup_zippopotam(pin: str) -> ResolvedLocation:
    try:
        async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
            response = await client.get(ZIPPOPOTAM_URL.format(pincode=pin))
    except httpx.HTTPError as exc:
        raise LocationLookupError(UNAVAILABLE) from exc

    if response.status_code == 404:
        raise LocationNotFound("pincode not found")
    if response.status_code != 200:
        raise LocationLookupError(UNAVAILABLE)

    try:
        payload = response.json()
    except ValueError as exc:
        raise LocationLookupError(UNAVAILABLE) from exc

    return _parse_zippopotam(pin, payload)


async def _lookup(pin: str) -> ResolvedLocation:
    """Query Nominatim, falling back to the postal dataset when it has nothing."""
    await _throttle()
    try:
        return await _lookup_nominatim(pin)
    except LocationError:
        # Either the PIN is unknown there or the service failed; the fallback
        # decides which error the caller sees.
        pass
    return await _lookup_zippopotam(pin)


async def resolve_pincode(pin: str) -> ResolvedLocation:
    """Look up ``pin``, serving it from cache when it was seen in the last 24h."""
    pin = _validate(pin)

    cached = await _cache_get(pin)
    if isinstance(cached, ResolvedLocation):
        return cached

    lock = _pin_locks.setdefault(pin, asyncio.Lock())
    async with lock:
        # Another request for the same PIN may have filled the cache while
        # we waited on the lock.
        cached = await _cache_get(pin)
        if isinstance(cached, ResolvedLocation):
            return cached

        location = await _lookup(pin)
        await _cache_set(pin, location)
        return location


SEARCH_LIMIT_MAX = 10


async def _lookup_places(query: str, limit: int) -> list[ResolvedLocation]:
    await _throttle()
    params = {
        "q": query,
        "countrycodes": "in",
        "format": "jsonv2",
        "limit": limit,
        "addressdetails": 1,
    }
    try:
        async with httpx.AsyncClient(
            timeout=REQUEST_TIMEOUT, headers=NOMINATIM_HEADERS
        ) as client:
            response = await client.get(NOMINATIM_URL, params=params)
    except httpx.HTTPError as exc:
        raise LocationLookupError(UNAVAILABLE) from exc

    if response.status_code != 200:
        raise LocationLookupError(UNAVAILABLE)

    try:
        payload = response.json()
    except ValueError as exc:
        raise LocationLookupError(UNAVAILABLE) from exc

    hits = payload if isinstance(payload, list) else []
    return [place for hit in hits if (place := _parse_place(hit)) is not None]


async def search_places(query: str, limit: int = 5) -> list[ResolvedLocation]:
    """Find Indian places by free text, so any area can be shopped."""
    text = " ".join(query.split())
    if len(text) < 2:
        raise ValueError("query must be at least 2 characters")
    limit = max(1, min(limit, SEARCH_LIMIT_MAX))

    key = f"search:{text.lower()}:{limit}"
    cached = await _cache_get(key)
    if isinstance(cached, list):
        return cached

    places = await _lookup_places(text, limit)
    await _cache_set(key, places)
    return places


async def coords_from(
    pin: str | None,
    lat: float | None,
    lng: float | None,
    default_lat: float,
    default_lng: float,
) -> tuple[float, float]:
    """Pick the coordinates a search should run against.

    Browser coordinates win over a PIN code, which wins over the defaults. A
    single coordinate without its pair is rejected: filling the missing half
    with a default would shop a plausible but wrong location.
    """
    if (lat is None) != (lng is None):
        raise ValueError("provide both lat and lng, or neither")

    if lat is not None:
        return lat, lng

    if pin is not None:
        resolved = await resolve_pincode(pin)
        return resolved.lat, resolved.lng

    return default_lat, default_lng
