"""Exceptions raised by Matador.py."""
from __future__ import annotations

from typing import Any


class MatadorException(Exception):
    """Base SDK exception."""


class HTTPException(MatadorException):
    def __init__(self, status: int, code: str | None, message: str,
                 *, retry_after: float | None = None) -> None:
        self.status = status
        self.code = code
        self.message = message
        self.retry_after = retry_after
        super().__init__(f"HTTP {status}" + (f" ({code})" if code else "") + f": {message}")


class AuthenticationError(HTTPException):
    pass


class Forbidden(HTTPException):
    pass


class NotFound(HTTPException):
    pass


class RateLimited(HTTPException):
    pass


class ServerError(HTTPException):
    pass


class GatewayError(MatadorException):
    pass


class InvalidData(MatadorException):
    pass


class PermissionUnavailable(MatadorException):
    """Current, scoped membership/permission evidence could not be verified."""


class InteractionResponded(MatadorException):
    pass


class CommandError(MatadorException):
    pass


class CommandNotFound(CommandError):
    pass


class BadArgument(CommandError):
    pass


class CheckFailure(CommandError):
    pass


def http_error(status: int, body: Any, retry_after: float | None = None) -> HTTPException:
    code = body.get("code") if isinstance(body, dict) else None
    message = body.get("message") if isinstance(body, dict) else None
    # Never include raw HTML, tokens embedded in URLs, or arbitrary response bodies.
    if not isinstance(message, str):
        message = "Request failed"
    cls = {401: AuthenticationError, 403: Forbidden, 404: NotFound,
           429: RateLimited}.get(status, ServerError if status >= 500 else HTTPException)
    return cls(status, str(code) if code is not None else None, message,
               retry_after=retry_after)
