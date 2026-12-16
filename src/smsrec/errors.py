"""Exceptions raised by the SMSREC client."""

from __future__ import annotations


class SMSRecError(Exception):
    """Base class for every error raised by this package."""


class APIError(SMSRecError):
    """The SMSREC API answered with ``"ok": false`` or an unexpected status.

    ``code`` is the machine readable error code from the API, for example
    ``"insufficient_balance"``; ``status`` is the HTTP status code.
    """

    def __init__(
        self,
        message: str,
        *,
        code: str = "api_error",
        status: int | None = None,
        retry_after: float | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status = status
        self.retry_after = retry_after

    def __str__(self) -> str:
        prefix = f"[{self.status}] " if self.status is not None else ""
        return f"{prefix}{self.code}: {self.message}"


class BadRequestError(APIError):
    """HTTP 400: a required field or the Idempotency-Key is missing or invalid."""


class AuthenticationError(APIError):
    """HTTP 401: the API key is missing, invalid or revoked."""


class InsufficientBalanceError(APIError):
    """HTTP 402: the balance is too low for this purchase. Top up at smsrec.com."""


class NotFoundError(APIError):
    """HTTP 404: the activation does not exist or belongs to another account."""


class NoNumbersError(APIError):
    """HTTP 409: no numbers are available for this service and country right now.

    ``code`` is ``"out_of_stock"`` or ``"low_delivery"``. Try another country.
    """


class RateLimitError(APIError):
    """HTTP 429: more than 60 requests per minute for this API key."""


class ServiceUnavailableError(APIError):
    """HTTP 5xx: SMSREC is temporarily unable to serve the request."""


class APIConnectionError(SMSRecError):
    """The API could not be reached (DNS, TLS, refused connection)."""


class APITimeoutError(APIConnectionError):
    """The API did not answer within the configured timeout."""


class ActivationTimeoutError(SMSRecError):
    """``wait_for_code`` gave up before an SMS arrived.

    ``activation`` holds the last known state. When ``cancelled`` is true the
    number was cancelled and its price returned to your balance.
    """

    def __init__(self, message: str, activation: object, cancelled: bool) -> None:
        super().__init__(message)
        self.activation = activation
        self.cancelled = cancelled


class ActivationClosedError(SMSRecError):
    """The activation ended (cancelled, refunded or finished) without a code."""

    def __init__(self, message: str, activation: object) -> None:
        super().__init__(message)
        self.activation = activation


STATUS_EXCEPTIONS: dict[int, type[APIError]] = {
    400: BadRequestError,
    401: AuthenticationError,
    402: InsufficientBalanceError,
    404: NotFoundError,
    409: NoNumbersError,
    429: RateLimitError,
}
