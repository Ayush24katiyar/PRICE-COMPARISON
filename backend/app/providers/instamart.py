import asyncio
import json
import logging
import time
from typing import Any
from urllib.parse import quote

from playwright.async_api import Page, Response

from app.core.errors import ProviderError
from app.models.search import Location, Offer, PlatformResult
from app.providers.base import BaseProvider

logger = logging.getLogger(__name__)

SEARCH_API = (
    "https://www.swiggy.com/api/instamart/search/v2"
    "?offset=0&ageConsent=false&voiceSearchTrackingId="
    "&storeId=&primaryStoreId=&secondaryStoreId="
)
IMAGE_PREFIX = (
    "https://instamart-media-assets.swiggy.com/swiggy/image/upload/"
    "fl_lossy,f_auto,q_auto,h_544,w_504/"
)
_CHALLENGE_MARKERS = ("we'll be back shortly", "try again")
_WARM_UP_BUDGET = 30.0


def _to_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        cleaned = value.replace("₹", "").replace(",", "").strip()
        if not cleaned:
            return None
        try:
            return float(cleaned)
        except ValueError:
            return None
    return None


def _pack_size(variation: dict[str, Any]) -> str | None:
    quantity = variation.get("quantityDescription")
    if isinstance(quantity, str) and quantity.strip():
        return quantity.strip()
    grams = variation.get("weightInGrams")
    if grams is not None:
        return f"{grams} g"
    return None


def _image_url(variation: dict[str, Any]) -> str | None:
    image_ids = variation.get("imageIds")
    if isinstance(image_ids, list) and image_ids:
        return f"{IMAGE_PREFIX}{image_ids[0]}"
    return None


def _in_stock(variation: dict[str, Any]) -> bool:
    if variation.get("inStock") in (0, False):
        return False
    if variation.get("isOutOfStock"):
        return False
    return True


def _parse_variation(
    product_id: str, variation: dict[str, Any]
) -> Offer | None:
    title = variation.get("displayName")
    if not isinstance(title, str) or not title.strip():
        return None

    price_node = variation.get("price")
    if not isinstance(price_node, dict):
        return None
    price = _to_float((price_node.get("offerPrice") or {}).get("units"))
    if price is None:
        return None
    mrp_node = price_node.get("mrp")
    mrp = _to_float((mrp_node or {}).get("units")) if isinstance(mrp_node, dict) else None

    variation_id = variation.get("skuId") or variation.get("spinId")
    # UNVERIFIED but unique: the item page is keyed by product id, so add the
    # variation id to deep-link the exact priced pack.
    variation_suffix = (
        f"?variation={quote(str(variation_id), safe='')}" if variation_id else ""
    )

    return Offer(
        platform="instamart",
        title=title.strip(),
        pack_size=_pack_size(variation),
        price=price,
        mrp=mrp or None,
        image_url=_image_url(variation),
        product_url=(
            f"https://www.swiggy.com/instamart/item/{product_id}"
            f"{variation_suffix}"
        ),
        in_stock=_in_stock(variation),
    )


def parse_search_response(payload: dict[str, Any]) -> list[Offer]:
    """Flatten Swiggy's search cards into normalized offers. Pure function."""
    data = payload.get("data")
    cards = data.get("cards") if isinstance(data, dict) else None
    if not isinstance(cards, list):
        return []

    by_key: dict[tuple[str, str | None], Offer] = {}
    for card in cards:
        if not isinstance(card, dict):
            continue
        card_node = card.get("card")
        if not isinstance(card_node, dict):
            continue
        # The grid widget is nested one level deeper on real responses.
        nested = card_node.get("card")
        if isinstance(nested, dict):
            card_node = nested
        grid = card_node.get("gridElements")
        info = (grid or {}).get("infoWithStyle")
        items = (info or {}).get("items")
        if not isinstance(items, list):
            continue

        for item in items:
            if not isinstance(item, dict):
                continue
            product_id = item.get("productId")
            if product_id in (None, ""):
                continue
            product_key = str(product_id)

            variations = item.get("variations")
            entries = (
                variations
                if isinstance(variations, list) and variations
                else [item]
            )
            for variation in entries:
                if not isinstance(variation, dict):
                    continue
                offer = _parse_variation(product_key, variation)
                if offer is None:
                    continue
                key = (product_key, offer.pack_size)
                existing = by_key.get(key)
                if existing is None or offer.price < existing.price:
                    by_key[key] = offer

    return list(by_key.values())


def _attach_capture(page: Page) -> list[dict[str, Any]]:
    captured: list[dict[str, Any]] = []

    async def capture(response: Response) -> None:
        if "/api/instamart/search/v2" not in response.url:
            return
        if response.status != 200:
            return
        try:
            captured.append(await response.json())
        except Exception:
            logger.debug("could not read captured swiggy search response", exc_info=True)

    page.on("response", lambda response: asyncio.create_task(capture(response)))
    return captured


async def _challenge_visible(page: Page) -> bool:
    try:
        body = (await page.inner_text("body")).lower()
    except Exception:
        return False

    if any(marker in body for marker in _CHALLENGE_MARKERS):
        return True

    try:
        dialogs = page.locator('[role="dialog"]')
        for index in range(await dialogs.count()):
            text = (await dialogs.nth(index).inner_text()).lower()
            if "login" in text or "sign in" in text:
                return True
    except Exception:
        return False
    return False


class InstamartProvider(BaseProvider):
    name = "instamart"
    display_name = "Swiggy Instamart"

    async def warm_up(self) -> bool:
        """Clear the WAF challenge on the persistent profile before a real search."""
        started = time.perf_counter()
        warm = False
        error: str | None = None
        page: Page | None = None

        try:
            context = await self.browser.profile_context("swiggy")
            page = await context.new_page()
            await page.goto(
                "https://www.swiggy.com/instamart/search?query=milk",
                wait_until="domcontentloaded",
                timeout=30000,
            )

            # The WAF challenge is invisible (no marker text), so absence of a
            # dialog proves nothing; only a payload that parses to offers does.
            deadline = time.monotonic() + _WARM_UP_BUDGET
            while time.monotonic() < deadline:
                try:
                    if not await _challenge_visible(page):
                        payload = await self._fetch_payload(page, "milk")
                        if isinstance(payload, dict) and parse_search_response(payload):
                            warm = True
                            break
                except asyncio.CancelledError:
                    raise
                except Exception:
                    # A failed probe just means the challenge is still up.
                    logger.debug("instamart warm-up probe failed", exc_info=True)
                await page.wait_for_timeout(1000)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}".replace("\n", " ").strip()[:200]
        finally:
            if page is not None:
                # The context is shared and owned by BrowserEngine; never close
                # it here, and keep the page close cancellation-safe.
                try:
                    await asyncio.shield(page.close())
                except Exception:
                    logger.warning(
                        "failed to close instamart warm-up page", exc_info=True
                    )

            logger.info(
                "instamart warm-up %s in %d ms%s",
                "warm" if warm else "not warm",
                int((time.perf_counter() - started) * 1000),
                f" ({error})" if error else "",
            )
        return warm

    async def _fetch_payload(self, page: Page, query: str) -> Any:
        return await self.browser.fetch_json_in_page(
            page,
            SEARCH_API,
            method="POST",
            headers={"content-type": "application/json"},
            body=json.dumps(
                {
                    "facets": [],
                    "sortAttribute": "",
                    "query": query,
                    "search_results_offset": "0",
                    "page_type": "INSTAMART_SEARCH_PAGE",
                    "is_pre_search_tag": False,
                }
            ),
        )

    async def search(self, query: str, location: Location) -> PlatformResult:
        started = time.perf_counter()
        context = await self.browser.profile_context("swiggy")
        page = await context.new_page()
        captured: list[dict[str, Any]] = []

        try:
            captured = _attach_capture(page)
            await page.goto(
                f"https://www.swiggy.com/instamart/search?query={quote(query)}",
                wait_until="domcontentloaded",
                timeout=45000,
            )

            for attempt in range(3):
                await page.wait_for_timeout(10000)

                challenged = await _challenge_visible(page)
                empty_capture = bool(captured) and not any(
                    parse_search_response(payload)
                    for payload in captured
                    if isinstance(payload, dict)
                )
                if challenged or empty_capture:
                    if attempt == 2:
                        raise ProviderError("swiggy WAF challenge not cleared")
                    captured.clear()
                    await page.reload(
                        wait_until="domcontentloaded",
                        timeout=45000,
                    )
                    continue

                try:
                    payload = await self._fetch_payload(page, query)
                except ProviderError:
                    payload = captured[-1] if captured else None
                    if payload is None:
                        raise

                if not isinstance(payload, dict):
                    raise ProviderError("instamart search returned a non-object payload")

                # WAF rejections come back as HTTP 200 with a non-zero app status.
                if payload.get("statusCode") not in (0, None) or not isinstance(
                    payload.get("data"), dict
                ):
                    if attempt == 2:
                        raise ProviderError("swiggy WAF challenge not cleared")
                    captured.clear()
                    await page.reload(
                        wait_until="domcontentloaded",
                        timeout=45000,
                    )
                    continue

                offers = parse_search_response(payload)
                if offers or attempt == 2:
                    return PlatformResult(
                        platform=self.name,
                        display_name=self.display_name,
                        status="ok",
                        offers=offers,
                        latency_ms=int((time.perf_counter() - started) * 1000),
                    )

                captured.clear()
                await page.reload(
                    wait_until="domcontentloaded",
                    timeout=45000,
                )

            raise ProviderError("swiggy WAF challenge not cleared")
        finally:
            # The context is shared and owned by BrowserEngine; never close it
            # here. The page must close even when this search is cancelled.
            try:
                await asyncio.shield(page.close())
            except Exception:
                logger.warning("failed to close instamart page", exc_info=True)
