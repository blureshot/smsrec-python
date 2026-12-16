"""HTTP client for the SMSREC REST API v1 (standard library only).

API reference: https://smsrec.com/api/
"""

from __future__ import annotations

import json
import os
import platform
import random
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from typing import Any, cast

from . import __version__
from .errors import (
    STATUS_EXCEPTIONS,
    ActivationClosedError,
    ActivationTimeoutError,
    APIConnectionError,
    APIError,
    APITimeoutError,
    ServiceUnavailableError,
)
from .types import FINAL_STATUSES, Activation, Balance, PriceList, ServiceList

DEFAULT_BASE_URL = "https://smsrec.com/api/v1"
DEFAULT_TIMEOUT = 30.0
DEFAULT_MAX_RETRIES = 3
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})

#: ``transport(method, url, headers, body, timeout) -> (status, headers, body)``
Transport = Callable[
    [str, str, Mapping[str, str], bytes | None, float],
    tuple[int, Mapping[str, str], bytes],
]


def _default_transport(
    method: str,
    url: str,
    headers: Mapping[str, str],
    body: bytes | None,
    timeout: float,
) -> tuple[int, Mapping[str, str], bytes]:
    request = urllib.request.Request(url, data=body, headers=dict(headers), method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, dict(response.headers.items()), response.read()
    except urllib.error.HTTPError as error:
        return error.code, dict(error.headers.items()), error.read()
    except TimeoutError as error:
        raise APITimeoutError(f"SMSREC API did not answer within {timeout}s") from error
    except urllib.error.URLError as error:
        if isinstance(error.reason, socket.timeout):
            raise APITimeoutError(f"SMSREC API did not answer within {timeout}s") from error
        raise APIConnectionError(f"Could not connect to the SMSREC API: {error.reason}") from error
    except OSError as error:
        raise APIConnectionError(f"Could not connect to the SMSREC API: {error}") from error


def _retry_after(headers: Mapping[str, str]) -> float | None:
    for name, value in headers.items():
        if name.lower() == "retry-after":
            try:
                return max(0.0, float(value))
            except (TypeError, ValueError):
                return None
    return None


class SMSRec:
    """Client for the SMSREC virtual number API.

    >>> from smsrec import SMSRec
    >>> client = SMSRec()  # reads SMSREC_API_KEY from the environment
    >>> number = client.buy("telegram", "indonesia")
    >>> done = client.wait_for_code(number["id"], timeout=300)
    >>> print(done["phone"], done["code"])

    :param api_key: key from https://smsrec.com account settings, starts with
        ``smsrec_live_``. Defaults to the ``SMSREC_API_KEY`` environment variable.
    :param base_url: API root, defaults to ``https://smsrec.com/api/v1``.
    :param timeout: socket timeout per request, in seconds.
    :param max_retries: retries on network errors, HTTP 429 and 5xx. Purchases
        are retried with the same Idempotency-Key, so a retry never buys twice.
    :param transport: optional callable replacing the HTTP layer (tests, proxies).
    """

    def __init__(
        self,
        api_key: str | None = None,
        *,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = DEFAULT_TIMEOUT,
        max_retries: int = DEFAULT_MAX_RETRIES,
        backoff: float = 0.5,
        user_agent: str | None = None,
        transport: Transport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        key = api_key if api_key is not None else os.environ.get("SMSREC_API_KEY", "")
        key = key.strip()
        if not key:
            raise ValueError(
                "An SMSREC API key is required: pass api_key=... or set SMSREC_API_KEY. "
                "Create one at https://smsrec.com/ in account settings."
            )
        self.api_key = key
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.max_retries = max(0, int(max_retries))
        self.backoff = backoff
        self.user_agent = user_agent or (
            f"smsrec-python/{__version__} (Python {platform.python_version()})"
        )
        self._transport: Transport = transport or _default_transport
        self._sleep = sleep
        self._clock = clock

    def __repr__(self) -> str:
        return f"SMSRec(base_url={self.base_url!r})"

    # ------------------------------------------------------------------ HTTP

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, str | None] | None = None,
        json_body: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> dict[str, Any]:
        url = self.base_url + path
        query = {k: v for k, v in (params or {}).items() if v}
        if query:
            url += "?" + urllib.parse.urlencode(query)
        request_headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Accept": "application/json",
            "User-Agent": self.user_agent,
        }
        body: bytes | None = None
        if json_body is not None:
            body = json.dumps(json_body).encode("utf-8")
            request_headers["Content-Type"] = "application/json"
        elif method == "POST":
            body = b""
        if headers:
            request_headers.update(headers)

        attempt = 0
        while True:
            try:
                status, response_headers, raw = self._transport(
                    method, url, request_headers, body, self.timeout
                )
            except APIConnectionError:
                if attempt >= self.max_retries:
                    raise
                self._sleep(self._delay(attempt, None))
                attempt += 1
                continue

            if status in RETRY_STATUSES and attempt < self.max_retries:
                self._sleep(self._delay(attempt, _retry_after(response_headers)))
                attempt += 1
                continue
            return self._parse(status, response_headers, raw)

    def _delay(self, attempt: int, retry_after: float | None) -> float:
        if retry_after is not None:
            return min(retry_after, 60.0)
        return self.backoff * (2.0**attempt) + random.uniform(0, self.backoff / 2)

    @staticmethod
    def _parse(status: int, headers: Mapping[str, str], raw: bytes) -> dict[str, Any]:
        try:
            data = json.loads(raw.decode("utf-8")) if raw else {}
        except (UnicodeDecodeError, json.JSONDecodeError):
            data = None
        if not isinstance(data, dict):
            cls = ServiceUnavailableError if status >= 500 else APIError
            raise cls(
                "SMSREC API returned a non-JSON response", code="invalid_response", status=status
            )
        if status < 400 and data.get("ok", True):
            return data
        raw_err = data.get("error")
        err: dict[str, Any] = raw_err if isinstance(raw_err, dict) else {}
        code = str(err.get("code") or "api_error")
        message = str(err.get("message") or f"HTTP {status}")
        fallback = ServiceUnavailableError if status >= 500 else APIError
        cls = STATUS_EXCEPTIONS.get(status, fallback)
        raise cls(message, code=code, status=status, retry_after=_retry_after(headers))

    # ------------------------------------------------------------- endpoints

    def balance(self) -> Balance:
        """Current account balance (``GET /balance``)."""
        return cast(Balance, self._request("GET", "/balance")["balance"])

    def services(self) -> ServiceList:
        """Services with live stock and their lowest price (``GET /services``)."""
        return cast(ServiceList, self._request("GET", "/services")["services"])

    def prices(self, service: str | None = None, country: str | None = None) -> PriceList:
        """Live offers for a service, a country or both (``GET /prices``).

        Sorted from the cheapest, at most 500 rows. Each row has ``price_usd``,
        ``stock`` and ``success_rate`` (percent of delivered SMS, or ``None``).
        """
        if not service and not country:
            raise ValueError("Provide service, country or both")
        data = self._request("GET", "/prices", params={"service": service, "country": country})
        return cast(PriceList, data["prices"])

    def buy(self, service: str, country: str, *, idempotency_key: str | None = None) -> Activation:
        """Buy a virtual number for one SMS code (``POST /activations``).

        An Idempotency-Key is generated when not given and reused on retries,
        so the same number is never bought twice by accident.
        """
        if not service or not country:
            raise ValueError("Both service and country are required")
        key = idempotency_key or f"py-{uuid.uuid4().hex}"
        data = self._request(
            "POST",
            "/activations",
            json_body={"service": service, "country": country},
            headers={"Idempotency-Key": key},
        )
        return cast(Activation, data["activation"])

    def get_activation(self, activation_id: int) -> Activation:
        """Current state of an activation (``GET /activations/{id}``)."""
        data = self._request("GET", f"/activations/{int(activation_id)}")
        return cast(Activation, data["activation"])

    def cancel(self, activation_id: int) -> Activation:
        """Cancel a waiting activation and get its price back on the balance.

        A number that already received its code is completed without a refund.
        """
        data = self._request("POST", f"/activations/{int(activation_id)}/cancel")
        return cast(Activation, data["activation"])

    def finish(self, activation_id: int) -> Activation:
        """Mark an activation as done after the code was used."""
        data = self._request("POST", f"/activations/{int(activation_id)}/finish")
        return cast(Activation, data["activation"])

    # --------------------------------------------------------------- helpers

    def wait_for_code(
        self,
        activation_id: int,
        timeout: float = 600.0,
        *,
        interval: float = 4.0,
        cancel_on_timeout: bool = True,
    ) -> Activation:
        """Poll an activation until its SMS code arrives and return it.

        :param timeout: seconds to wait. The number also expires on the server
            side (see ``seconds_left``); waiting stops at whichever comes first.
        :param interval: seconds between polls (the API recommends 3 to 5).
        :param cancel_on_timeout: cancel the number when no code arrived, which
            returns its price to the balance.
        :raises ActivationTimeoutError: no code within ``timeout``.
        :raises ActivationClosedError: the activation ended without a code.
        """
        deadline = self._clock() + max(0.0, timeout)
        interval = max(1.0, interval)
        while True:
            activation = self.get_activation(activation_id)
            if activation.get("code"):
                return activation
            if activation.get("status") in FINAL_STATUSES:
                raise ActivationClosedError(
                    f"Activation {activation_id} is {activation.get('status')} without a code",
                    activation,
                )
            remaining = deadline - self._clock()
            if remaining <= 0:
                break
            self._sleep(min(interval, remaining))

        cancelled = False
        if cancel_on_timeout:
            activation = self.cancel(activation_id)
            if activation.get("code"):
                return activation  # the SMS arrived at the last moment
            cancelled = activation.get("status") in ("cancelled", "refunded")
        raise ActivationTimeoutError(
            f"No SMS code for activation {activation_id} within {timeout:g}s"
            + (", the number was cancelled and refunded" if cancelled else ""),
            activation,
            cancelled,
        )

    @contextmanager
    def number(
        self, service: str, country: str, *, idempotency_key: str | None = None
    ) -> Iterator[Activation]:
        """Buy a number and close it automatically when the block ends.

        If no code arrived (or the block raised before using it), the number is
        cancelled and its price goes back to the balance. If a code arrived,
        the activation is finished.

        >>> with client.number("telegram", "indonesia") as num:
        ...     send_code_to(num["phone"])
        ...     code = client.wait_for_code(num["id"], timeout=300)["code"]
        """
        activation = self.buy(service, country, idempotency_key=idempotency_key)
        try:
            yield activation
        finally:
            self._close(activation["id"])

    def _close(self, activation_id: int) -> None:
        try:
            state = self.get_activation(activation_id)
            if state.get("status") in FINAL_STATUSES:
                return
            if state.get("code"):
                self.finish(activation_id)
            else:
                self.cancel(activation_id)
        except APIError:
            # Never hide the original exception; the server refunds expired
            # numbers by itself.
            pass
        except APIConnectionError:
            pass
