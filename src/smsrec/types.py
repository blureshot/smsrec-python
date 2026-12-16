"""Typed shapes of SMSREC API v1 responses."""

from __future__ import annotations

from typing import Literal, TypedDict

ActivationStatus = Literal["waiting", "received", "finished", "cancelled", "refunded"]

#: Statuses after which an activation will not change any more.
FINAL_STATUSES = frozenset({"finished", "cancelled", "refunded"})


class Balance(TypedDict):
    """Account balance. ``amount`` is a decimal string, for example ``"12.50"``."""

    currency: str
    amount: str


#: A service with live stock, as returned by ``GET /services``.
#: ``from`` is the lowest current price in USD across all countries
#: (it is a Python keyword, so read it as ``service["from"]``).
Service = TypedDict(
    "Service",
    {"key": str, "name": str, "from": float, "icon": str, "rank": int},
)


class Price(TypedDict):
    """One service and country offer, as returned by ``GET /prices``."""

    service: str
    service_name: str
    country: str
    country_name: str
    #: Price in USD as a decimal string, for example ``"0.68"``.
    price_usd: str
    stock: int
    #: Share of successful SMS deliveries in percent, ``None`` when unknown.
    success_rate: float | None


class Activation(TypedDict):
    """A purchased virtual number and the state of its SMS code."""

    id: int
    service: str
    country: str
    #: Phone number in international format, for example ``"+628123456789"``.
    phone: str
    status: ActivationStatus
    #: Verification code once the SMS arrived, otherwise ``None``.
    code: str | None
    #: Full text of the received SMS messages, otherwise ``None``.
    sms_text: str | None
    price_usd: str
    seconds_left: int
    created_at: str
    expires_at: str


ServiceList = list[Service]
PriceList = list[Price]
