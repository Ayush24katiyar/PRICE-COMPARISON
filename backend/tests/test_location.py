import asyncio
from datetime import datetime, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from app import main
from app.models.location import ResolvedLocation
from app.models.search import SearchResponse
from app.providers import registry
from app.routers import search as search_router
from app.services import location as location_service
from app.services.cache import TTLMemoryCache
from app.services.location import (
    UNAVAILABLE,
    LocationLookupError,
    LocationNotFound,
    coords_from,
    resolve_pincode,
    search_places,
)

BENGALURU_PAYLOAD = [
    {
        "lat": "12.9797",
        "lon": "77.5947",
        "display_name": "Bengaluru, Bangalore North, Bengaluru Urban, Karnataka, India",
        "address": {
            "suburb": "Gandhinagar",
            "city": "Bengaluru",
            "state_district": "Bengaluru Urban",
            "state": "Karnataka",
            "postcode": "560001",
            "country_code": "in",
            "country": "India",
        },
    }
]

DELHI_PAYLOAD = [
    {
        "lat": "28.6289",
        "lon": "77.2193",
        "display_name": "Connaught Place, New Delhi, Delhi, India",
        "address": {
            "suburb": "Connaught Place",
            "city": "New Delhi",
            "state_district": "New Delhi",
            "state": "Delhi",
            "postcode": "110001",
            "country_code": "in",
            "country": "India",
        },
    }
]

# Nominatim answers some PIN codes with a bare postcode place: no locality
# field and the PIN itself as the display name.
BARE_POSTCODE_PAYLOAD = [
    {
        "lat": "28.6291910",
        "lon": "77.2191424",
        "name": "110001",
        "display_name": "110001, New Delhi, Delhi, India",
        "address": {
            "postcode": "110001",
            "city": "New Delhi",
            "state_district": "New Delhi",
            "state": "Delhi",
            "country_code": "in",
        },
    }
]

# What the fallback dataset says for 110001; deliberately distinct from
# DELHI_PAYLOAD so tests can tell which source answered.
ZIPPOPOTAM_DELHI = {
    "post code": "110001",
    "country": "India",
    "country abbreviation": "IN",
    "places": [
        {
            "place name": "Connaught Place",
            "longitude": "77.2167",
            "state": "Delhi",
            "state abbreviation": "DL",
            "latitude": "28.6333",
        }
    ],
}

ZIPPOPOTAM_PARIS = {
    "places": [
        {
            "place name": "Paris",
            "longitude": "2.3522",
            "state": "Ile-de-France",
            "latitude": "48.8566",
        }
    ]
}

NOIDA_PLACES = [
    {
        "lat": "28.5563",
        "lon": "77.3455",
        "display_name": "Sector 45, Noida, Gautam Buddh Nagar, Uttar Pradesh, India",
        "address": {
            "suburb": "Sector 45",
            "city": "Noida",
            "state_district": "Gautam Buddh Nagar",
            "state": "Uttar Pradesh",
            "postcode": "201303",
            "country_code": "in",
            "country": "India",
        },
    },
    {
        "lat": "28.5512",
        "lon": "77.3521",
        "display_name": "Sector 45A, Noida, Gautam Buddh Nagar, Uttar Pradesh, India",
        "address": {
            "suburb": "Sector 45A",
            "town": "Noida",
            "state_district": "Gautam Buddh Nagar",
            "state": "Uttar Pradesh",
            "postcode": "201303",
            "country_code": "in",
            "country": "India",
        },
    },
]

PARIS_HIT = {
    "lat": "48.8566",
    "lon": "2.3522",
    "display_name": "Paris, France",
    "address": {"city": "Paris", "country_code": "fr"},
}


class StubBrowserEngine:
    """Replaces BrowserEngine so tests never launch a real browser."""

    def __init__(self, settings=None) -> None:
        self.settings = settings
        self.available = False

    async def start(self) -> None:
        self.available = True

    async def stop(self) -> None:
        self.available = False


class FakeResponse:
    def __init__(self, status_code: int, payload: object | None = None) -> None:
        self.status_code = status_code
        self._payload = payload

    def json(self) -> object:
        if self._payload is None:
            raise ValueError("no json body")
        return self._payload


class FakeHttp:
    """Stands in for both lookup services, routed by URL fragment."""

    def __init__(self) -> None:
        self.responses: dict[str, FakeResponse | Exception] = {}
        self.calls: list[tuple[str, dict]] = []
        self.client_kwargs: list[dict] = []

    def route(self, fragment: str, response: FakeResponse | Exception) -> None:
        self.responses[fragment] = response

    def calls_to(self, fragment: str) -> list[dict]:
        return [params for url, params in self.calls if fragment in url]

    def async_client(self, *args, **kwargs) -> "_FakeClient":
        self.client_kwargs.append(kwargs)
        return _FakeClient(self)


class _FakeClient:
    def __init__(self, http: FakeHttp) -> None:
        self._http = http

    async def __aenter__(self) -> "_FakeClient":
        return self

    async def __aexit__(self, *exc_info) -> bool:
        return False

    async def get(self, url: str, params: dict | None = None) -> FakeResponse:
        self._http.calls.append((url, params or {}))
        for fragment, response in self._http.responses.items():
            if fragment in url:
                if isinstance(response, Exception):
                    raise response
                return response
        raise AssertionError(f"unexpected request to {url}")


class FakeClock:
    def __init__(self, start: float = 100.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture(autouse=True)
def fresh_state(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(location_service, "_cache", TTLMemoryCache())
    monkeypatch.setattr(location_service, "_pin_locks", {})
    monkeypatch.setattr(location_service, "_throttle_lock", asyncio.Lock())
    monkeypatch.setattr(location_service, "_last_lookup_at", 0.0)


@pytest.fixture()
def http(monkeypatch: pytest.MonkeyPatch) -> FakeHttp:
    server = FakeHttp()
    monkeypatch.setattr(location_service.httpx, "AsyncClient", server.async_client)
    return server


@pytest.fixture()
def client(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(main, "BrowserEngine", StubBrowserEngine)
    monkeypatch.setattr(registry, "PROVIDERS", [])
    monkeypatch.setattr(registry, "configure", lambda browser: registry.PROVIDERS)
    with TestClient(main.create_app()) as test_client:
        yield test_client


async def test_nominatim_resolves_location(http: FakeHttp) -> None:
    http.route("nominatim", FakeResponse(200, BENGALURU_PAYLOAD))

    location = await resolve_pincode("560001")

    assert location.pincode == "560001"
    assert location.source == "pincode"
    assert (location.lat, location.lng) == pytest.approx((12.9797, 77.5947))
    assert location.area == "Gandhinagar"
    assert location.city == "Bengaluru"
    assert location.state == "Karnataka"
    assert http.calls_to("zippopotam") == []


async def test_nominatim_request_shape(http: FakeHttp) -> None:
    http.route("nominatim", FakeResponse(200, BENGALURU_PAYLOAD))

    await resolve_pincode("560001")

    params = http.calls_to("nominatim")[0]
    assert params["postalcode"] == "560001"
    assert params["countrycodes"] == "in"
    assert params["format"] == "jsonv2"
    assert params["addressdetails"] == 1

    headers = http.client_kwargs[0]["headers"]
    assert "QuickCompare" in headers["user-agent"]


async def test_bare_postcode_area_is_none(http: FakeHttp) -> None:
    http.route("nominatim", FakeResponse(200, BARE_POSTCODE_PAYLOAD))

    location = await resolve_pincode("110001")

    assert location.area is None
    assert location.city == "New Delhi"
    assert location.state == "Delhi"


async def test_suburb_is_preferred_over_postcode_display_name(http: FakeHttp) -> None:
    hit = {
        **BARE_POSTCODE_PAYLOAD[0],
        "address": {
            **BARE_POSTCODE_PAYLOAD[0]["address"],
            "suburb": "Connaught Place",
        },
    }
    http.route("nominatim", FakeResponse(200, [hit]))

    location = await resolve_pincode("110001")

    assert location.area == "Connaught Place"


async def test_nominatim_empty_falls_back_to_zippopotam(http: FakeHttp) -> None:
    http.route("nominatim", FakeResponse(200, []))
    http.route("zippopotam", FakeResponse(200, ZIPPOPOTAM_DELHI))

    location = await resolve_pincode("110001")

    assert len(http.calls_to("nominatim")) == 1
    assert len(http.calls_to("zippopotam")) == 1
    assert (location.lat, location.lng) == pytest.approx((28.6333, 77.2167))
    assert location.area == "Connaught Place"


async def test_nominatim_error_falls_back_to_zippopotam(http: FakeHttp) -> None:
    http.route("nominatim", httpx.ConnectTimeout("connect timed out"))
    http.route("zippopotam", FakeResponse(200, ZIPPOPOTAM_DELHI))

    location = await resolve_pincode("110001")

    assert len(http.calls_to("zippopotam")) == 1
    assert (location.lat, location.lng) == pytest.approx((28.6333, 77.2167))


@pytest.mark.parametrize(
    "payload",
    [
        # Well-formed hit but in Paris.
        [PARIS_HIT],
        # Inside the India bbox but stamped as another country.
        [
            {
                "lat": "27.7172",
                "lon": "85.3240",
                "display_name": "Kathmandu, Nepal",
                "address": {"city": "Kathmandu", "country_code": "np"},
            }
        ],
    ],
)
async def test_out_of_india_result_is_not_found(http: FakeHttp, payload) -> None:
    http.route("nominatim", FakeResponse(200, payload))
    http.route("zippopotam", FakeResponse(200, ZIPPOPOTAM_DELHI))

    location = await resolve_pincode("110001")

    # Rejected by the sanity guard, so the fallback answered instead.
    assert (location.lat, location.lng) == pytest.approx((28.6333, 77.2167))
    assert len(http.calls_to("zippopotam")) == 1


async def test_zippopotam_out_of_india_is_not_found(http: FakeHttp) -> None:
    http.route("nominatim", FakeResponse(200, []))
    http.route("zippopotam", FakeResponse(200, ZIPPOPOTAM_PARIS))

    with pytest.raises(LocationNotFound):
        await resolve_pincode("110001")


async def test_live_lookups_are_throttled_without_serializing(
    http: FakeHttp, monkeypatch
) -> None:
    clock = FakeClock()
    spans: list[tuple[float, float]] = []

    async def fake_sleep(seconds: float) -> None:
        start = clock.now
        spans.append((start, start + seconds))
        # Yield so the other lookups can reserve their slots before this one
        # completes; a lock held across the sleep would prevent that.
        await asyncio.sleep(0)
        clock.now = max(clock.now, start + seconds)

    monkeypatch.setattr(location_service, "_monotonic", clock)
    monkeypatch.setattr(location_service, "_sleep", fake_sleep)
    http.route("nominatim", FakeResponse(200, BENGALURU_PAYLOAD))

    started = clock.now
    await asyncio.gather(
        resolve_pincode("110001"),
        resolve_pincode("560001"),
        resolve_pincode("400001"),
    )

    assert len(http.calls_to("nominatim")) == 3
    assert len(spans) == 2
    # Both queued lookups started waiting at the same moment instead of
    # queueing behind each other on the lock.
    assert [start for start, _ in spans] == [started, started]
    ends = sorted(end for _, end in spans)
    assert ends[1] - ends[0] == pytest.approx(location_service.MIN_LOOKUP_INTERVAL)
    assert clock.now - started == pytest.approx(2 * location_service.MIN_LOOKUP_INTERVAL)


async def test_cache_hit_does_not_call_or_wait(http: FakeHttp, monkeypatch) -> None:
    waits: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        waits.append(seconds)

    monkeypatch.setattr(location_service, "_sleep", fake_sleep)
    http.route("nominatim", FakeResponse(200, BENGALURU_PAYLOAD))

    first = await resolve_pincode("560001")
    second = await resolve_pincode("560001")

    assert first == second
    assert len(http.calls_to("nominatim")) == 1
    assert waits == []


@pytest.mark.parametrize("pin", ["12345", "abcdef", "1100011", ""])
async def test_malformed_pincode_rejected_by_service(pin: str) -> None:
    with pytest.raises(ValueError):
        await resolve_pincode(pin)


@pytest.mark.parametrize("pin", ["12345", "abcdef"])
def test_malformed_pincode_is_422(client: TestClient, pin: str) -> None:
    assert client.get("/api/v1/location/resolve", params={"pincode": pin}).status_code == 422
    assert (
        client.get("/api/v1/search", params={"q": "milk", "pincode": pin}).status_code
        == 422
    )


def test_unknown_pincode_is_404(client: TestClient, http: FakeHttp) -> None:
    http.route("nominatim", FakeResponse(200, []))
    http.route("zippopotam", FakeResponse(404))

    response = client.get("/api/v1/location/resolve", params={"pincode": "999999"})
    assert response.status_code == 404
    assert response.json() == {"detail": "pincode not found"}

    search = client.get("/api/v1/search", params={"q": "milk", "pincode": "999999"})
    assert search.status_code == 404
    assert search.json() == {"detail": "pincode not found"}


def test_lookup_failure_is_502(client: TestClient, http: FakeHttp) -> None:
    http.route("nominatim", httpx.ConnectTimeout("connect timed out"))
    http.route("zippopotam", httpx.ConnectTimeout("connect timed out"))

    response = client.get("/api/v1/location/resolve", params={"pincode": "110001"})
    assert response.status_code == 502
    assert response.json() == {"detail": UNAVAILABLE}


async def test_timeout_is_wrapped_not_leaked(http: FakeHttp) -> None:
    http.route("nominatim", httpx.ReadTimeout("read timed out"))
    http.route("zippopotam", httpx.ReadTimeout("read timed out"))

    with pytest.raises(LocationLookupError) as raised:
        await resolve_pincode("110001")
    assert isinstance(raised.value.__cause__, httpx.HTTPError)


def test_resolve_endpoint_returns_location(client: TestClient, http: FakeHttp) -> None:
    http.route("nominatim", FakeResponse(200, DELHI_PAYLOAD))

    response = client.get("/api/v1/location/resolve", params={"pincode": "110001"})

    assert response.status_code == 200
    assert response.json() == {
        "pincode": "110001",
        "lat": 28.6289,
        "lng": 77.2193,
        "area": "Connaught Place",
        "city": "New Delhi",
        "state": "Delhi",
        "source": "pincode",
    }


async def test_search_places_parses_hits(http: FakeHttp) -> None:
    http.route("nominatim", FakeResponse(200, NOIDA_PLACES))

    places = await search_places("sector 45 noida")

    assert len(places) == 2
    first, second = places
    assert first.source == "search"
    assert first.pincode == "201303"
    assert first.area == "Sector 45"
    assert first.city == "Noida"
    assert first.state == "Uttar Pradesh"
    assert (first.lat, first.lng) == pytest.approx((28.5563, 77.3455))
    assert second.area == "Sector 45A"
    assert second.city == "Noida"
    assert (second.lat, second.lng) == pytest.approx((28.5512, 77.3521))

    params = http.calls_to("nominatim")[0]
    assert params["q"] == "sector 45 noida"
    assert params["countrycodes"] == "in"
    assert params["limit"] == 5
    assert params["addressdetails"] == 1


async def test_search_places_drops_foreign_hits(http: FakeHttp) -> None:
    http.route("nominatim", FakeResponse(200, [PARIS_HIT, *NOIDA_PLACES]))

    places = await search_places("sector 45 noida")

    assert [place.area for place in places] == ["Sector 45", "Sector 45A"]


async def test_search_places_never_returns_digits_area(http: FakeHttp) -> None:
    http.route(
        "nominatim",
        FakeResponse(
            200,
            [
                {
                    "lat": "28.5355",
                    "lon": "77.3910",
                    "display_name": "201303, Noida, Uttar Pradesh, India",
                    "address": {
                        "suburb": "201303",
                        "city": "Noida",
                        "state": "Uttar Pradesh",
                        "postcode": "201303",
                        "country_code": "in",
                    },
                },
                {
                    "lat": "28.5355",
                    "lon": "77.3910",
                    "display_name": "201303, Noida, Uttar Pradesh, India",
                    "address": {
                        "city": "Noida",
                        "state": "Uttar Pradesh",
                        "postcode": "201303",
                        "country_code": "in",
                    },
                },
            ],
        ),
    )

    places = await search_places("201303")

    assert [place.area for place in places] == [None, None]
    assert [place.pincode for place in places] == ["201303", "201303"]


async def test_search_places_no_results_is_empty(http: FakeHttp) -> None:
    http.route("nominatim", FakeResponse(200, []))

    assert await search_places("atlantis") == []


async def test_search_places_cache_hits(http: FakeHttp) -> None:
    http.route("nominatim", FakeResponse(200, NOIDA_PLACES))

    first = await search_places("Sector 45 Noida")
    second = await search_places("sector 45 noida")

    assert first == second
    assert len(http.calls_to("nominatim")) == 1


@pytest.mark.parametrize("query", ["", "a", "  "])
async def test_search_places_rejects_short_query(query: str) -> None:
    with pytest.raises(ValueError):
        await search_places(query)


@pytest.mark.parametrize("query", ["", "a"])
def test_place_search_short_query_is_422(client: TestClient, query: str) -> None:
    response = client.get("/api/v1/location/search", params={"q": query})
    assert response.status_code == 422


def test_place_search_returns_results(client: TestClient, http: FakeHttp) -> None:
    http.route("nominatim", FakeResponse(200, NOIDA_PLACES))

    response = client.get(
        "/api/v1/location/search", params={"q": "sector 45 noida", "limit": 2}
    )

    assert response.status_code == 200
    body = response.json()
    assert len(body) == 2
    assert body[0]["source"] == "search"
    assert body[0]["area"] == "Sector 45"
    assert body[0]["pincode"] == "201303"


def test_place_search_no_results_is_200_empty(
    client: TestClient, http: FakeHttp
) -> None:
    http.route("nominatim", FakeResponse(200, []))

    response = client.get("/api/v1/location/search", params={"q": "atlantis"})

    assert response.status_code == 200
    assert response.json() == []


def test_place_search_lookup_failure_is_502(client: TestClient, http: FakeHttp) -> None:
    http.route("nominatim", FakeResponse(500))

    response = client.get("/api/v1/location/search", params={"q": "sector 45"})

    assert response.status_code == 502
    assert response.json() == {"detail": UNAVAILABLE}


async def test_coords_from_prefers_explicit_coords() -> None:
    assert await coords_from(None, 19.0, 72.0, 28.0, 77.0) == (19.0, 72.0)
    assert await coords_from("110001", 19.0, 72.0, 28.0, 77.0) == (19.0, 72.0)


async def test_coords_from_uses_defaults_when_nothing_supplied() -> None:
    assert await coords_from(None, None, None, 28.6139, 77.2090) == (28.6139, 77.2090)


@pytest.mark.parametrize(
    "lat,lng",
    [(1.0, None), (None, 1.0)],
)
async def test_coords_from_rejects_half_a_coordinate(lat, lng) -> None:
    with pytest.raises(ValueError):
        await coords_from(None, lat, lng, 28.0, 77.0)


@pytest.mark.parametrize("params", [{"lat": 1.0}, {"lng": 1.0}])
def test_half_coordinate_search_is_422(client: TestClient, params: dict) -> None:
    response = client.get("/api/v1/search", params={"q": "milk", **params})

    assert response.status_code == 422
    assert response.json() == {"detail": "provide both lat and lng, or neither"}


def test_search_uses_resolved_pincode(client: TestClient, monkeypatch) -> None:
    seen: dict[str, object] = {}

    async def fake_resolve(pin: str) -> ResolvedLocation:
        assert pin == "110001"
        return ResolvedLocation(
            pincode=pin,
            lat=28.6333,
            lng=77.2167,
            area="Connaught Place",
            state="Delhi",
            source="pincode",
        )

    async def fake_search(query, location, *, cache=None, **_kwargs):
        seen["location"] = location
        return SearchResponse(
            query=query,
            corrected_query=query,
            location=location,
            fetched_at=datetime.now(timezone.utc),
        )

    monkeypatch.setattr(location_service, "resolve_pincode", fake_resolve)
    monkeypatch.setattr(search_router.orchestrator, "search", fake_search)

    response = client.get("/api/v1/search", params={"q": "milk", "pincode": "110001"})

    assert response.status_code == 200
    location = seen["location"]
    assert (location.lat, location.lng) == pytest.approx((28.6333, 77.2167))
    assert response.json()["location"] == {"lat": 28.6333, "lng": 77.2167}


def test_explicit_coords_win_over_pincode(client: TestClient, monkeypatch) -> None:
    seen: dict[str, object] = {}

    async def unexpected(_pin: str) -> ResolvedLocation:
        raise AssertionError("pincode must not be resolved when lat+lng are given")

    async def fake_search(query, location, *, cache=None, **_kwargs):
        seen["location"] = location
        return SearchResponse(
            query=query,
            corrected_query=query,
            location=location,
            fetched_at=datetime.now(timezone.utc),
        )

    monkeypatch.setattr(location_service, "resolve_pincode", unexpected)
    monkeypatch.setattr(search_router.orchestrator, "search", fake_search)

    response = client.get(
        "/api/v1/search",
        params={"q": "milk", "lat": 19.076, "lng": 72.8777, "pincode": "110001"},
    )

    assert response.status_code == 200
    location = seen["location"]
    assert (location.lat, location.lng) == pytest.approx((19.076, 72.8777))
