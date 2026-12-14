import asyncio
import json
import logging
import re
import time
from typing import Any
from urllib.parse import urlencode

from app.core.errors import ProviderError
from app.models.search import Location, Offer, PlatformResult
from app.providers.base import BaseProvider

logger = logging.getLogger(__name__)

SEARCH_URL = "https://blinkit.com/v1/layout/search"
PRODUCT_CARD = "product_card_snippet_type_2"
_PRICE_CLEANUP = re.compile(r"[^\d.]")


def _text(node: Any) -> str | None:
    if isinstance(node, dict):
        text = node.get("text")
        if isinstance(text, str) and text.strip():
            return text.strip()
    return None


def _money(node: Any) -> float | None:
    text = _text(node)
    if text is None:
        return None
    cleaned = _PRICE_CLEANUP.sub("", text)
    if not cleaned:
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def _in_stock(data: dict[str, Any]) -> bool:
    if data.get("is_sold_out"):
        return False
    inventory = data.get("inventory")
    if inventory is not None:
        return bool(inventory)
    # UNVERIFIED: observed payloads carry neither stock flag, so assume in stock.
    return True


def parse_search_response(payload: dict[str, Any], location: Location) -> list[Offer]:
    """Map Blinkit search cards to normalized offers. Pure, no browser needed."""
    response = payload.get("response")
    if not isinstance(response, dict):
        return []

    snippets = response.get("snippets")
    if not isinstance(snippets, list):
        return []

    offers: list[Offer] = []
    for snippet in snippets:
        if not isinstance(snippet, dict) or snippet.get("widget_type") != PRODUCT_CARD:
            continue

        data = snippet.get("data")
        if not isinstance(data, dict):
            continue

        title = _text(data.get("name"))
        price = _money(data.get("normal_price"))
        product_id = data.get("product_id")
        if not title or price is None or not product_id:
            continue

        image = data.get("image")
        image_url = image.get("url") if isinstance(image, dict) else None

        offers.append(
            Offer(
                platform="blinkit",
                title=title,
                pack_size=_text(data.get("variant")),
                price=price,
                mrp=_money(data.get("mrp")),
                image_url=image_url if isinstance(image_url, str) else None,
                product_url=f"https://blinkit.com/prn/x/prid/{product_id}",
                in_stock=_in_stock(data),
            )
        )
    return offers


class BlinkitProvider(BaseProvider):
    name = "blinkit"
    display_name = "Blinkit"

    async def warm_up(self) -> bool:
        if not self.browser.available:
            return False

        started = time.perf_counter()
        warm = False
        page = None
        error: str | None = None
        try:
            context = await self.browser.profile_context("blinkit")
            page = await context.new_page()
            await page.goto(
                "https://blinkit.com/",
                wait_until="domcontentloaded",
                timeout=30000,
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
                        "failed to close blinkit warm-up page", exc_info=True
                    )
            logger.info(
                "blinkit warm-up in %d ms%s",
                int((time.perf_counter() - started) * 1000),
                f" ({error})" if error else "",
            )
        return warm

    async def search(self, query: str, location: Location) -> PlatformResult:
        started = time.perf_counter()
        context = await self.browser.profile_context("blinkit")
        page = await context.new_page()
        try:
            await page.goto(
                "https://blinkit.com/",
                wait_until="domcontentloaded",
                timeout=30000,
            )
            url = f"{SEARCH_URL}?{urlencode({'q': query, 'search_type': 'type_to_search'})}"
            data = await self.browser.fetch_json_in_page(
                page,
                url,
                method="POST",
                headers={
                    "content-type": "application/json",
                    "lat": f"{location.lat}",
                    "lon": f"{location.lng}",
                },
                body=json.dumps({"q": query, "search_type": "type_to_search"}),
            )
        finally:
            try:
                await asyncio.shield(page.close())
            except Exception:
                logger.warning("failed to close blinkit page", exc_info=True)

        if not isinstance(data, dict):
            raise ProviderError("blinkit search returned a non-object payload")
        if not data.get("is_success"):
            raise ProviderError("blinkit search failed: is_success is not true")
        if "response" not in data:
            raise ProviderError("blinkit search response is missing the 'response' key")

        return PlatformResult(
            platform=self.name,
            display_name=self.display_name,
            status="ok",
            offers=parse_search_response(data, location),
            latency_ms=int((time.perf_counter() - started) * 1000),
        )
