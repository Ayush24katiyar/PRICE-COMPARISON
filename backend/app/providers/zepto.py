import asyncio
import logging
import re
import time
from typing import Any
from urllib.parse import quote, urlencode

from playwright.async_api import Page, Request, Response

from app.core.errors import ProviderError
from app.models.search import Location, Offer, PlatformResult
from app.providers.base import BaseProvider

logger = logging.getLogger(__name__)

HOME_URL = "https://www.zepto.com/"
SEARCH_PAGE_URL = "https://www.zepto.com/search?query={}"
SEARCH_API = (
    "https://bff-gateway.zepto.com/search-federator-service/api/v1/search"
)
IMAGE_PREFIX = (
    "https://cdn.zeptonow.com/production/ik-seo/"
    "tr:w-403,ar-1000-1000,pr-true,f-auto,q-40,dpr-2/"
)
PRODUCT_URL_PREFIX = "https://www.zepto.com/pn/"
API_MARKER = "/search-federator-service/"
STORE_PAGE_MARKER = "get_page"

_SLUG = re.compile(r"[^a-z0-9]+")
_UNAVAILABLE_MARKERS = ("out_of_stock", "outofstock", "unavailable", "sold_out")
# Headers the browser refuses to set on fetch() (or HTTP/2 pseudo-headers); the
# page's own request carries them, but replaying them would either throw or be
# silently dropped.
_UNFETCHABLE_HEADERS = {
    "accept-encoding",
    "connection",
    "content-length",
    "cookie",
    "host",
}


def _slug(text: str) -> str:
    return _SLUG.sub("-", text.lower()).strip("-")


def _paise(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    cleaned = str(value).replace("₹", "").replace(",", "").strip()
    if not cleaned:
        return None
    try:
        return float(cleaned) / 100.0
    except ValueError:
        return None


def _positive(value: float | None) -> float | None:
    return value if value is not None and value > 0 else None


def _walk_products(payload: dict[str, Any]):
    layout = payload.get("layout")
    if not isinstance(layout, list):
        return
    for block in layout:
        if not isinstance(block, dict):
            continue
        data = block.get("data")
        resolver = data.get("resolver") if isinstance(data, dict) else None
        resolved = resolver.get("data") if isinstance(resolver, dict) else None
        items = resolved.get("items") if isinstance(resolved, dict) else None
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            product = item.get("productResponse")
            if isinstance(product, dict):
                yield product


def _title(product: dict[str, Any]) -> str | None:
    name = product.get("name")
    if not isinstance(name, str) or not name.strip():
        return None
    name = name.strip()
    brand = product.get("brand")
    if isinstance(brand, str) and brand.strip():
        brand = brand.strip()
        if not name.casefold().startswith(brand.casefold()):
            return f"{brand} {name}"
    return name


def _pack_size(variant: dict[str, Any]) -> str | None:
    formatted = variant.get("formattedPacksize")
    if isinstance(formatted, str) and formatted.strip():
        return formatted.strip()
    size = variant.get("packsize")
    if size is None:
        return None
    unit = variant.get("unitOfMeasure")
    if isinstance(unit, str) and unit.strip():
        return f"{size} {unit.strip()}"
    return str(size)


def _image_url(variant: dict[str, Any]) -> str | None:
    images = variant.get("images")
    if not isinstance(images, list) or not images:
        return None
    first = images[0]
    path = first.get("path") if isinstance(first, dict) else None
    if isinstance(path, str) and path.strip():
        return f"{IMAGE_PREFIX}{path.strip()}"
    return None


def _in_stock(product: dict[str, Any], variant: dict[str, Any]) -> bool:
    if product.get("outOfStock") or variant.get("outOfStock"):
        return False
    for node in (variant, product):
        status = node.get("availabilityStatus")
        if isinstance(status, str):
            lowered = status.lower()
            if any(marker in lowered for marker in _UNAVAILABLE_MARKERS):
                return False
    return True


def _offer(product: dict[str, Any]) -> Offer | None:
    variant = product.get("productVariant")
    catalog = product.get("product")
    if not isinstance(variant, dict) or not isinstance(catalog, dict):
        return None

    name = catalog.get("name")
    variant_id = variant.get("id")
    title = _title(catalog)
    if not title or not isinstance(name, str) or not isinstance(variant_id, str):
        return None
    if not variant_id.strip():
        return None

    price = _positive(_paise(product.get("sellingPrice")))
    if price is None:
        price = _positive(_paise(product.get("discountedSellingPrice")))
    if price is None:
        return None

    mrp = _positive(_paise(product.get("mrp")))
    if mrp is None:
        mrp = _positive(_paise(variant.get("mrp")))

    return Offer(
        platform="zepto",
        title=title,
        pack_size=_pack_size(variant),
        price=price,
        mrp=mrp,
        image_url=_image_url(variant),
        product_url=f"{PRODUCT_URL_PREFIX}{_slug(name)}/pvid/{variant_id.strip()}",
        in_stock=_in_stock(product, variant),
    )


def parse_search_response(payload: dict[str, Any]) -> list[Offer]:
    """Map Zepto search products to normalized offers. Pure function."""
    by_url: dict[str, Offer] = {}
    for product in _walk_products(payload):
        offer = _offer(product)
        if offer is None:
            continue
        existing = by_url.get(offer.product_url)
        if existing is None or offer.price < existing.price:
            by_url[offer.product_url] = offer
    return list(by_url.values())


def _replay_headers(headers: dict[str, str]) -> dict[str, str]:
    return {
        name: value
        for name, value in headers.items()
        if not name.startswith(":")
        and name.lower() not in _UNFETCHABLE_HEADERS
        and isinstance(value, str)
    }


def _record(
    page: Page,
    captured: list[dict[str, Any]],
    api_requests: list[dict[str, str]],
    store_requests: list[dict[str, str]],
    failures: list[str],
) -> None:
    async def on_response(response: Response) -> None:
        if API_MARKER not in response.url:
            return
        try:
            body = await response.json()
        except Exception:
            logger.debug("could not read captured zepto response", exc_info=True)
            if response.status != 200:
                try:
                    text = await response.text()
                except Exception:
                    text = ""
                failures.append(f"HTTP {response.status}: {text[:300]}")
            return
        if isinstance(body, dict) and ("layout" in body or "totalProductCount" in body):
            captured.append(body)
        elif response.status != 200:
            failures.append(f"HTTP {response.status}: {str(body)[:300]}")

    async def on_request(request: Request) -> None:
        if "zepto.com" not in request.url:
            return
        if API_MARKER not in request.url and STORE_PAGE_MARKER not in request.url:
            return
        try:
            headers = await request.all_headers()
        except Exception:
            logger.debug("could not read zepto request headers", exc_info=True)
            return
        if API_MARKER in request.url:
            api_requests.append(headers)
        else:
            store_requests.append(headers)

    page.on("response", lambda response: asyncio.create_task(on_response(response)))
    page.on("request", lambda request: asyncio.create_task(on_request(request)))


class ZeptoProvider(BaseProvider):
    name = "zepto"
    display_name = "Zepto"

    async def _replay(
        self,
        page: Page,
        query: str,
        api_requests: list[dict[str, str]],
        store_requests: list[dict[str, str]],
        failures: list[str],
    ) -> Any:
        if not api_requests:
            detail = failures[-1] if failures else "no search API request observed"
            raise ProviderError(f"zepto search was not captured ({detail})")

        headers = dict(api_requests[-1])
        if store_requests:
            for name, value in store_requests[-1].items():
                if name.lower().startswith("store"):
                    headers[name] = value

        url = f"{SEARCH_API}?{urlencode({'query': query, 'mode': 'SHOW_ALL_RESULTS', 'pageNumber': 0})}"
        return await self.browser.fetch_json_in_page(
            page, url, headers=_replay_headers(headers)
        )

    async def warm_up(self) -> bool:
        if not self.browser.available:
            return False

        started = time.perf_counter()
        warm = False
        page = None
        error: str | None = None
        try:
            context = await self.browser.profile_context("zepto")
            page = await context.new_page()
            await page.goto(
                HOME_URL, wait_until="domcontentloaded", timeout=45000
            )
            await page.goto(
                SEARCH_PAGE_URL.format(quote("milk", safe="")),
                wait_until="domcontentloaded",
                timeout=45000,
            )
            # Give the search page's BFF headers and store context time to exist.
            await page.wait_for_timeout(3000)
            warm = True
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}".replace("\n", " ").strip()[:200]
        finally:
            if page is not None:
                try:
                    await asyncio.shield(page.close())
                except Exception:
                    logger.warning(
                        "failed to close zepto warm-up page", exc_info=True
                    )
            logger.info(
                "zepto warm-up in %d ms%s",
                int((time.perf_counter() - started) * 1000),
                f" ({error})" if error else "",
            )
        return warm

    async def search(self, query: str, location: Location) -> PlatformResult:
        started = time.perf_counter()
        context = await self.browser.profile_context("zepto")
        page = await context.new_page()
        captured: list[dict[str, Any]] = []
        api_requests: list[dict[str, str]] = []
        store_requests: list[dict[str, str]] = []
        failures: list[str] = []

        try:
            _record(page, captured, api_requests, store_requests, failures)
            await page.goto(
                HOME_URL, wait_until="domcontentloaded", timeout=45000
            )
            await page.goto(
                SEARCH_PAGE_URL.format(quote(query, safe="")),
                wait_until="domcontentloaded",
                timeout=45000,
            )

            for _ in range(25):
                if captured:
                    break
                await page.wait_for_timeout(1000)

            if captured:
                payload = captured[-1]
                logger.info("zepto search payload captured from page traffic")
            else:
                await page.wait_for_timeout(500)
                logger.info("zepto search payload not captured; replaying harvested headers")
                payload = await self._replay(
                    page, query, api_requests, store_requests, failures
                )
        finally:
            try:
                await asyncio.shield(page.close())
            except Exception:
                logger.warning("failed to close zepto page", exc_info=True)

        if not isinstance(payload, dict):
            raise ProviderError("zepto search returned a non-object payload")

        return PlatformResult(
            platform=self.name,
            display_name=self.display_name,
            status="ok",
            offers=parse_search_response(payload),
            latency_ms=int((time.perf_counter() - started) * 1000),
        )
