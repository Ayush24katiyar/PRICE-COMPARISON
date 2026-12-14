"""Windows-safe event loop for uvicorn reload mode.

With ``reload=True`` uvicorn picks a Selector loop on Windows, which cannot spawn
child processes, so Playwright's driver fails with ``NotImplementedError``. Returning
a Proactor loop lets the reloader and the browser driver coexist.
"""

import asyncio
import sys


def event_loop() -> asyncio.AbstractEventLoop:
    if sys.platform == "win32":
        return asyncio.ProactorEventLoop()
    return asyncio.new_event_loop()
