import asyncio
import time
from typing import Any


class TTLMemoryCache:
    """Small in-process TTL cache; suitable for a single worker only."""

    def __init__(self) -> None:
        self._store: dict[str, tuple[float, Any]] = {}
        self.async_lock = asyncio.Lock()

    def get(self, key: str) -> Any | None:
        entry = self._store.get(key)
        if entry is None:
            return None

        expires_at, value = entry
        if time.monotonic() >= expires_at:
            self._store.pop(key, None)
            return None
        return value

    def set(self, key: str, value: Any, ttl: float) -> None:
        self._store[key] = (time.monotonic() + ttl, value)
