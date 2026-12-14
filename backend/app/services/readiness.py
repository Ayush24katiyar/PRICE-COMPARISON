import time
from typing import Literal

ReadinessState = Literal["pending", "ready", "failed"]

_VALID_STATES = {"pending", "ready", "failed"}


class Readiness:
    """Small single-threaded tracker of platform warm-up state."""

    def __init__(self, provider_names: list[str]) -> None:
        self._states: dict[str, ReadinessState] = {
            name: "pending" for name in provider_names
        }
        self._started = time.monotonic()

    def mark(self, name: str, state: str) -> None:
        if name not in self._states or state not in _VALID_STATES:
            return
        # Once a provider has finished its first warm-up it never returns to
        # pending; periodic re-warms must not reopen the cold window.
        if state == "pending" and self._states[name] != "pending":
            return
        self._states[name] = state  # type: ignore[assignment]

    def state(self, name: str) -> str:
        return self._states.get(name, "pending")

    @property
    def pending(self) -> list[str]:
        return [name for name, state in self._states.items() if state == "pending"]

    @property
    def failed(self) -> list[str]:
        return [name for name, state in self._states.items() if state == "failed"]

    @property
    def ready(self) -> bool:
        return not any(state == "pending" for state in self._states.values())

    def snapshot(self) -> dict[str, str]:
        return dict(self._states)

    @property
    def elapsed_s(self) -> float:
        return time.monotonic() - self._started
