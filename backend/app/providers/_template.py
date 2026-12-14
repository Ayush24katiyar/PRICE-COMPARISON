"""Template for a new platform adapter. Copy, do not register.

An adapter owns everything specific to one quick-commerce platform:

1. Subclass BaseProvider and set ``name`` (stable, lowercase, used as the API
   id and in cache keys) and ``display_name`` (shown to users).
2. Open a context with ``await self.browser.new_context()`` and close it in a
   finally block with ``await asyncio.shield(self.browser.close_context(context))``
   inside a try/except that logs, so cancellation cannot skip cleanup.
3. Search the way a real user would. For JSON endpoints discovered inside the
   page, use ``await self.browser.fetch_json_in_page(page, url, ...)`` so the
   request carries the session cookies and headers of the browsing context.
   For DOM-driven platforms, navigate and read the rendered page.
4. Map products to Offer models. ``product_url`` must deep-link to the product
   page on that platform, and ``price``/``mrp`` must be numeric rupees.
5. Return exactly one PlatformResult with status "ok", the measured
   ``latency_ms``, and offers sorted as the caller expects. Raise ProviderError
   for expected failures; the orchestrator converts timeouts and exceptions
   into status "timeout"/"error" automatically.
6. Register it in app/providers/registry.py under "add adapters here".

The orchestrator and API are platform-agnostic: nothing outside the adapter
may know about selectors, endpoints, cookies or response shapes.
"""

from app.providers.base import BaseProvider
from app.models.search import Location, PlatformResult


class TemplateProvider(BaseProvider):
    name = "template"
    display_name = "Template"

    async def search(self, query: str, location: Location) -> PlatformResult:
        raise NotImplementedError("implement a platform adapter here")
