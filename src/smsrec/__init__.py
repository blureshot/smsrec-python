"""Official Python client for the SMSREC virtual number and SMS verification API.

Docs: https://smsrec.com/api/
"""

__version__ = "1.0.0"

from .client import DEFAULT_BASE_URL, SMSRec, Transport
from .errors import (
    ActivationClosedError,
    ActivationTimeoutError,
    APIConnectionError,
    APIError,
    APITimeoutError,
    AuthenticationError,
    BadRequestError,
    InsufficientBalanceError,
    NoNumbersError,
    NotFoundError,
    RateLimitError,
    ServiceUnavailableError,
    SMSRecError,
)
from .types import FINAL_STATUSES, Activation, ActivationStatus, Balance, Price, Service

Client = SMSRec

__all__ = [
    "DEFAULT_BASE_URL",
    "FINAL_STATUSES",
    "APIConnectionError",
    "APIError",
    "APITimeoutError",
    "Activation",
    "ActivationClosedError",
    "ActivationStatus",
    "ActivationTimeoutError",
    "AuthenticationError",
    "BadRequestError",
    "Balance",
    "Client",
    "InsufficientBalanceError",
    "NoNumbersError",
    "NotFoundError",
    "Price",
    "RateLimitError",
    "SMSRec",
    "SMSRecError",
    "Service",
    "ServiceUnavailableError",
    "Transport",
    "__version__",
]
