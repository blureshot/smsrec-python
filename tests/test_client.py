import json
import os
import unittest
from typing import Any
from unittest import mock

import smsrec
from smsrec import (
    ActivationClosedError,
    ActivationTimeoutError,
    APIConnectionError,
    AuthenticationError,
    BadRequestError,
    InsufficientBalanceError,
    NoNumbersError,
    NotFoundError,
    RateLimitError,
    ServiceUnavailableError,
    SMSRec,
)

KEY = "smsrec_live_test"


def activation(**overrides: Any) -> dict[str, Any]:
    data = {
        "id": 42,
        "service": "telegram",
        "country": "indonesia",
        "phone": "+628123456789",
        "status": "waiting",
        "code": None,
        "sms_text": None,
        "price_usd": "0.68",
        "seconds_left": 1190,
        "created_at": "2026-12-16T10:00:00+00:00",
        "expires_at": "2026-12-16T10:20:00+00:00",
    }
    data.update(overrides)
    return data


class FakeTransport:
    """Replays queued responses and records every request."""

    def __init__(self, *responses: Any) -> None:
        self.responses: list[Any] = list(responses)
        self.calls: list[dict[str, Any]] = []

    def __call__(self, method, url, headers, body, timeout) -> tuple[int, dict[str, str], bytes]:
        self.calls.append(
            {
                "method": method,
                "url": url,
                "headers": dict(headers),
                "body": body,
                "timeout": timeout,
            }
        )
        if not self.responses:
            raise AssertionError(f"unexpected request {method} {url}")
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        status, payload = item[0], item[1]
        headers_out = item[2] if len(item) > 2 else {}
        raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        return status, headers_out, raw


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def time(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def make(*responses: Any, **kwargs: Any) -> tuple[SMSRec, FakeTransport, FakeClock]:
    transport = FakeTransport(*responses)
    clock = FakeClock()
    client = SMSRec(KEY, transport=transport, sleep=clock.sleep, clock=clock.time, **kwargs)
    return client, transport, clock


def err(code: str, message: str = "x") -> dict[str, Any]:
    return {"ok": False, "error": {"code": code, "message": message}}


class ConfigTests(unittest.TestCase):
    def test_version(self) -> None:
        self.assertEqual(smsrec.__version__, "1.0.0")

    def test_key_from_env(self) -> None:
        with mock.patch.dict(os.environ, {"SMSREC_API_KEY": " smsrec_live_env "}):
            self.assertEqual(SMSRec().api_key, "smsrec_live_env")

    def test_missing_key(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=True), self.assertRaises(ValueError):
            SMSRec()

    def test_repr_hides_key(self) -> None:
        self.assertNotIn(KEY, repr(SMSRec(KEY)))


class EndpointTests(unittest.TestCase):
    def test_balance_and_headers(self) -> None:
        client, t, _ = make((200, {"ok": True, "balance": {"currency": "USD", "amount": "12.50"}}))
        self.assertEqual(client.balance(), {"currency": "USD", "amount": "12.50"})
        call = t.calls[0]
        self.assertEqual(call["method"], "GET")
        self.assertEqual(call["url"], "https://smsrec.com/api/v1/balance")
        self.assertEqual(call["headers"]["Authorization"], f"Bearer {KEY}")
        self.assertTrue(call["headers"]["User-Agent"].startswith("smsrec-python/1.0.0"))
        self.assertIsNone(call["body"])

    def test_services(self) -> None:
        svc = [{"key": "telegram", "name": "Telegram", "from": 0.31, "icon": "telegram", "rank": 1}]
        client, _, _ = make((200, {"ok": True, "services": svc}))
        self.assertEqual(client.services()[0]["from"], 0.31)

    def test_prices_query(self) -> None:
        row = {
            "service": "telegram",
            "service_name": "Telegram",
            "country": "usa",
            "country_name": "USA",
            "price_usd": "0.90",
            "stock": 10,
            "success_rate": None,
        }
        client, t, _ = make((200, {"ok": True, "prices": [row]}))
        self.assertEqual(client.prices(service="telegram", country="usa"), [row])
        self.assertEqual(
            t.calls[0]["url"], "https://smsrec.com/api/v1/prices?service=telegram&country=usa"
        )

    def test_prices_requires_filter(self) -> None:
        client, t, _ = make()
        with self.assertRaises(ValueError):
            client.prices()
        self.assertEqual(t.calls, [])

    def test_buy_sends_json_and_idempotency_key(self) -> None:
        client, t, _ = make((201, {"ok": True, "activation": activation()}))
        result = client.buy("telegram", "indonesia", idempotency_key="order-1")
        self.assertEqual(result["phone"], "+628123456789")
        call = t.calls[0]
        self.assertEqual(call["method"], "POST")
        self.assertEqual(call["url"], "https://smsrec.com/api/v1/activations")
        self.assertEqual(json.loads(call["body"]), {"service": "telegram", "country": "indonesia"})
        self.assertEqual(call["headers"]["Idempotency-Key"], "order-1")
        self.assertEqual(call["headers"]["Content-Type"], "application/json")

    def test_buy_retry_reuses_generated_key(self) -> None:
        client, t, _ = make(
            APIConnectionError("reset"),
            (503, err("provider_unavailable")),
            (201, {"ok": True, "activation": activation()}),
        )
        client.buy("telegram", "indonesia")
        keys = {c["headers"]["Idempotency-Key"] for c in t.calls}
        self.assertEqual(len(t.calls), 3)
        self.assertEqual(len(keys), 1)
        self.assertTrue(next(iter(keys)).startswith("py-"))

    def test_get_cancel_finish_paths(self) -> None:
        client, t, _ = make(
            (200, {"ok": True, "activation": activation()}),
            (200, {"ok": True, "activation": activation(status="refunded")}),
            (200, {"ok": True, "activation": activation(status="finished")}),
        )
        client.get_activation(42)
        self.assertEqual(client.cancel(42)["status"], "refunded")
        client.finish(42)
        self.assertEqual(
            [(c["method"], c["url"].rsplit("/v1", 1)[1]) for c in t.calls],
            [
                ("GET", "/activations/42"),
                ("POST", "/activations/42/cancel"),
                ("POST", "/activations/42/finish"),
            ],
        )
        self.assertEqual(t.calls[1]["body"], b"")


class ErrorTests(unittest.TestCase):
    def check(self, status: int, code: str, exc: type) -> None:
        client, _, _ = make((status, err(code, "msg")), max_retries=0)
        with self.assertRaises(exc) as ctx:
            client.balance()
        self.assertEqual(ctx.exception.code, code)
        self.assertEqual(ctx.exception.status, status)
        self.assertIn(code, str(ctx.exception))

    def test_status_mapping(self) -> None:
        self.check(400, "missing_fields", BadRequestError)
        self.check(401, "invalid_api_key", AuthenticationError)
        self.check(402, "insufficient_balance", InsufficientBalanceError)
        self.check(404, "not_found", NotFoundError)
        self.check(409, "out_of_stock", NoNumbersError)
        self.check(409, "low_delivery", NoNumbersError)
        self.check(429, "rate_limit_exceeded", RateLimitError)
        self.check(503, "provider_unavailable", ServiceUnavailableError)

    def test_non_json_5xx(self) -> None:
        client, _, _ = make((502, b"<html>bad gateway</html>"), max_retries=0)
        with self.assertRaises(ServiceUnavailableError):
            client.balance()

    def test_no_retry_on_client_errors(self) -> None:
        client, t, _ = make((402, err("insufficient_balance")))
        with self.assertRaises(InsufficientBalanceError):
            client.buy("telegram", "usa")
        self.assertEqual(len(t.calls), 1)

    def test_rate_limit_retry_after(self) -> None:
        client, t, clock = make(
            (429, err("rate_limit_exceeded"), {"Retry-After": "7"}),
            (200, {"ok": True, "balance": {"currency": "USD", "amount": "1.00"}}),
        )
        client.balance()
        self.assertEqual(clock.sleeps, [7.0])
        self.assertEqual(len(t.calls), 2)

    def test_retries_exhausted(self) -> None:
        client, t, _ = make(*[APIConnectionError("down")] * 3, max_retries=2)
        with self.assertRaises(APIConnectionError):
            client.balance()
        self.assertEqual(len(t.calls), 3)


class WaitTests(unittest.TestCase):
    def test_wait_returns_code(self) -> None:
        client, _t, clock = make(
            (200, {"ok": True, "activation": activation()}),
            (200, {"ok": True, "activation": activation()}),
            (200, {"ok": True, "activation": activation(status="received", code="482913")}),
        )
        result = client.wait_for_code(42, timeout=60, interval=4)
        self.assertEqual(result["code"], "482913")
        self.assertEqual(clock.sleeps, [4, 4])

    def test_wait_timeout_cancels_and_refunds(self) -> None:
        client, t, _ = make(
            (200, {"ok": True, "activation": activation()}),
            (200, {"ok": True, "activation": activation()}),
            (200, {"ok": True, "activation": activation()}),
            (200, {"ok": True, "activation": activation(status="refunded")}),
        )
        with self.assertRaises(ActivationTimeoutError) as ctx:
            client.wait_for_code(42, timeout=8, interval=4)
        self.assertTrue(ctx.exception.cancelled)
        self.assertEqual(ctx.exception.activation["status"], "refunded")
        self.assertTrue(t.calls[-1]["url"].endswith("/activations/42/cancel"))

    def test_wait_timeout_code_at_last_moment(self) -> None:
        client, _, _ = make(
            (200, {"ok": True, "activation": activation()}),
            (200, {"ok": True, "activation": activation(status="finished", code="111")}),
        )
        self.assertEqual(client.wait_for_code(42, timeout=0)["code"], "111")

    def test_wait_timeout_without_cancel(self) -> None:
        client, t, _ = make((200, {"ok": True, "activation": activation()}))
        with self.assertRaises(ActivationTimeoutError) as ctx:
            client.wait_for_code(42, timeout=0, cancel_on_timeout=False)
        self.assertFalse(ctx.exception.cancelled)
        self.assertEqual(len(t.calls), 1)

    def test_wait_closed(self) -> None:
        client, _, _ = make((200, {"ok": True, "activation": activation(status="refunded")}))
        with self.assertRaises(ActivationClosedError):
            client.wait_for_code(42)


class NumberContextTests(unittest.TestCase):
    def test_cancels_when_no_code(self) -> None:
        client, t, _ = make(
            (201, {"ok": True, "activation": activation()}),
            (200, {"ok": True, "activation": activation()}),
            (200, {"ok": True, "activation": activation(status="refunded")}),
        )
        with self.assertRaises(RuntimeError), client.number("telegram", "indonesia") as num:
            self.assertEqual(num["id"], 42)
            raise RuntimeError("signup failed")
        self.assertTrue(t.calls[-1]["url"].endswith("/activations/42/cancel"))

    def test_finishes_when_code_received(self) -> None:
        client, t, _ = make(
            (201, {"ok": True, "activation": activation()}),
            (200, {"ok": True, "activation": activation(status="received", code="9")}),
            (200, {"ok": True, "activation": activation(status="finished", code="9")}),
        )
        with client.number("telegram", "indonesia"):
            pass
        self.assertTrue(t.calls[-1]["url"].endswith("/activations/42/finish"))

    def test_skips_final(self) -> None:
        client, t, _ = make(
            (201, {"ok": True, "activation": activation()}),
            (200, {"ok": True, "activation": activation(status="finished", code="9")}),
        )
        with client.number("telegram", "indonesia"):
            pass
        self.assertEqual(len(t.calls), 2)


if __name__ == "__main__":
    unittest.main()
