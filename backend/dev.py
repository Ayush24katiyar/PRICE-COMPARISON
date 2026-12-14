"""Windows-safe equivalent of ``fastapi dev`` (same reload, but an event loop Playwright can use)."""

import os
import sys

import uvicorn


def _port() -> int:
    try:
        return int(os.environ.get("PORT", "8000"))
    except ValueError:
        return 8000


def _host() -> str:
    return os.environ.get("HOST") or "127.0.0.1"


if __name__ == "__main__":
    uvicorn.run(
        "app.main:app",
        host=_host(),
        port=_port(),
        reload=True,
        loop="app.core.winloop:event_loop" if sys.platform == "win32" else "auto",
    )
