BROWSER_UNAVAILABLE = "browser engine not available"


class ProviderError(RuntimeError):
    """A platform adapter could not complete a request."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        body: str | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.body = body
