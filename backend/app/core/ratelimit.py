import time
from collections import OrderedDict, deque
from collections.abc import Callable


class SlidingWindowLimiter:
    """Per-key sliding-window limiter; when over ``max_keys`` it evicts the least-recently-seen keys."""

    def __init__(
        self,
        limit: int,
        window: float,
        max_keys: int = 10_000,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.limit = limit
        self.window = window
        self.max_keys = max_keys
        self.clock = clock
        self._hits: OrderedDict[str, deque[float]] = OrderedDict()

    def allow(self, key: str) -> tuple[bool, float]:
        if self.limit <= 0:
            return True, 0.0

        now = self.clock()
        hits = self._hits.get(key)
        if hits is None:
            hits = deque()
            self._hits[key] = hits
        else:
            self._hits.move_to_end(key)

        cutoff = now - self.window
        while hits and hits[0] <= cutoff:
            hits.popleft()

        if len(hits) < self.limit:
            hits.append(now)
            self._hits.move_to_end(key)
            while len(self._hits) > self.max_keys and self._hits:
                self._hits.popitem(last=False)
            return True, 0.0

        return False, hits[0] + self.window - now
