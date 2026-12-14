import asyncio
import logging
import re
import time
from typing import Any
from urllib.parse import quote

from app.core.errors import ProviderError
from app.models.search import Location, Offer, PlatformResult
from app.providers.base import BaseProvider

logger = logging.getLogger(__name__)

HOME_URL = "https://www.bigbasket.com/"
SEARCH_URL = "https://www.bigbasket.com/listing-svc/v2/products"
BASE_URL = "https://www.bigbasket.com"

_SLUG = re.compile(r"[^a-z0-9]+")


def _slug(text: str) -> str:
    return _SLUG.sub("-", text.lower()).strip("-")


def _number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def _positive(value: float | None) -> float | None:
    return value if value is not None and value > 0 else None


def _first_tab(payload: dict[str, Any]) -> dict[str, Any] | None:
    tabs = payload.get("tabs")
    if not isinstance(tabs, list) or not tabs:
        return None
    tab = tabs[0]
    return tab if isinstance(tab, dict) else None


def _products(tab: dict[str, Any]) -> list[dict[str, Any]]:
    product_info = tab.get("product_info")
    products = product_info.get("products") if isinstance(product_info, dict) else None
    if not isinstance(products, list):
        return []
    return [product for product in products if isinstance(product, dict)]


def _pack_size(product: dict[str, Any]) -> str | None:
    weight = product.get("w")
    if isinstance(weight, str) and weight.strip():
        return weight.strip()

    magnitude = product.get("magnitude")
    unit = product.get("unit")
    base = ""
    if magnitude is not None and unit:
        base = f"{magnitude} {unit}".strip()

    pack_desc = product.get("pack_desc")
    if isinstance(pack_desc, str) and pack_desc.strip():
        pack_desc = pack_desc.strip()
        return f"{base} {pack_desc}".strip() if base else pack_desc
    return base or None


def _image_url(product: dict[str, Any]) -> str | None:
    images = product.get("images")
    if not isinstance(images, list) or not images:
        return None
    image = images[0]
    url = image.get("m") if isinstance(image, dict) else None
    return url if isinstance(url, str) and url.strip() else None


def _in_stock(product: dict[str, Any]) -> bool:
    availability = product.get("availability")
    if isinstance(availability, dict):
        if availability.get("not_for_sale"):
            return False
        status = availability.get("avail_status")
        if isinstance(status, str) and status.strip().lower() in {
            "0",
            "000",
            "oos",
            "out_of_stock",
            "unavailable",
        }:
            return False
    elif availability is False:
        return False

    inventory = product.get("inventory")
    if isinstance(inventory, bool):
        return inventory
    if isinstance(inventory, (int, float)) and inventory <= 0:
        return False

    # UNVERIFIED: live payloads carry availability.avail_status == "001" and no
    # inventory count, so treat anything that does not explicitly say otherwise
    # as purchasable.
    return True


def _offer(product: dict[str, Any]) -> Offer | None:
    product_id = product.get("id")
    title = product.get("desc")
    absolute_url = product.get("absolute_url")
    if product_id is None or not isinstance(title, str) or not title.strip():
        return None
    if not isinstance(absolute_url, str) or not absolute_url.strip():
        return None

    pricing = product.get("pricing")
    discount = pricing.get("discount") if isinstance(pricing, dict) else None
    prim_price = discount.get("prim_price") if isinstance(discount, dict) else None
    price = _number(prim_price.get("sp")) if isinstance(prim_price, dict) else None
    if price is None:
        return None

    mrp = _positive(_number(discount.get("mrp"))) if isinstance(discount, dict) else None

    return Offer(
        platform="bigbasket",
        title=title.strip(),
        pack_size=_pack_size(product),
        price=price,
        mrp=mrp,
        image_url=_image_url(product),
        product_url=f"{BASE_URL}{absolute_url.strip()}",
        in_stock=_in_stock(product),
    )


def _log_search_info(tab: dict[str, Any]) -> None:
    info = tab.get("search_info")
    if not isinstance(info, dict):
        return
    corrected = info.get("corrected_term")
    if corrected:
        logger.debug(
            "bigbasket corrected %r -> %r",
            info.get("query_term"),
            corrected,
        )
    message = info.get("display_message")
    if message:
        logger.debug("bigbasket search message: %s", message)


def parse_search_response(payload: dict[str, Any]) -> list[Offer]:
    """Map BigBasket listing products to normalized offers. Pure function."""
    tab = _first_tab(payload)
    if tab is None:
        return []
    _log_search_info(tab)

    by_id: dict[Any, Offer] = {}
    for product in _products(tab):
        offer = _offer(product)
        if offer is None:
            continue
        product_id = product.get("id")
        existing = by_id.get(product_id)
        if existing is None or offer.price < existing.price:
            by_id[product_id] = offer
    return list(by_id.values())


class BigBasketProvider(BaseProvider):
    name = "bigbasket"
    display_name = "BigBasket (BB Now)"

    async def warm_up(self) -> bool:
        if not self.browser.available:
            return False

        started = time.perf_counter()
        warm = False
        page = None
        error: str | None = None
        try:
            context = await self.browser.profile_context("bigbasket")
            page = await context.new_page()
            await page.goto(
                HOME_URL,
                wait_until="domcontentloaded",
                timeout=45000,
            )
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
                        "failed to close bigbasket warm-up page", exc_info=True
                    )
            logger.info(
                "bigbasket warm-up in %d ms%s",
                int((time.perf_counter() - started) * 1000),
                f" ({error})" if error else "",
            )
        return warm

    async def search(self, query: str, location: Location) -> PlatformResult:
        started = time.perf_counter()
        context = await self.browser.profile_context("bigbasket")
        page = await context.new_page()
        data: Any = None
        try:
            await page.goto(
                HOME_URL,
                wait_until="domcontentloaded",
                timeout=45000,
            )
            slug = quote(_slug(query), safe="-")
            url = f"{SEARCH_URL}?type=ps&slug={slug}&page=1"
            # No custom headers: an x-channel header fails the CORS
            # preflight, and the defaults already carry the session cookies.
            data = await self.browser.fetch_json_in_page(page, url)
        finally:
            try:
                await asyncio.shield(page.close())
            except Exception:
                logger.warning("failed to close bigbasket page", exc_info=True)

        if not isinstance(data, dict):
            raise ProviderError("bigbasket search returned a non-object payload")
        if "tabs" not in data:
            raise ProviderError("bigbasket search response is missing the 'tabs' key")

        return PlatformResult(
            platform=self.name,
            display_name=self.display_name,
            status="ok",
            offers=parse_search_response(data),
            latency_ms=int((time.perf_counter() - started) * 1000),
        )
