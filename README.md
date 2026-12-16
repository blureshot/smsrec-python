# smsrec: official Python SDK for the SMSREC API

[![Tests](https://github.com/blureshot/smsrec-python/actions/workflows/test.yml/badge.svg)](https://github.com/blureshot/smsrec-python/actions/workflows/test.yml)
[![PyPI](https://img.shields.io/pypi/v/smsrec.svg)](https://pypi.org/project/smsrec/)
[![Python](https://img.shields.io/pypi/pyversions/smsrec.svg)](https://pypi.org/project/smsrec/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Python client for [SMSREC](https://smsrec.com/?utm_source=github&utm_medium=sdk&utm_campaign=smsrec_python),
a service for receiving SMS verification codes (OTP) on virtual phone numbers from 150+ countries.

- Get a number for a service and country, wait for the code, close the number.
- Live prices with stock and measured delivery rate for every country.
- Automatic refund: a number that never received a code is cancelled and its price goes back to your balance.
- Safe retries: purchases carry an `Idempotency-Key`, so a network retry never buys a second number.
- Standard library only, fully typed (`py.typed`, `TypedDict` responses), Python 3.10+.

API reference: [smsrec.com/api](https://smsrec.com/api/?utm_source=github&utm_medium=sdk&utm_campaign=smsrec_python).
Maintained by BuildTM LLC, the company behind SMSREC.

## Install

```bash
pip install smsrec
```

Create an API key in your [SMSREC account settings](https://smsrec.com/?utm_source=github&utm_medium=sdk&utm_campaign=smsrec_python)
and keep it on your server:

```bash
export SMSREC_API_KEY=smsrec_live_...
```

## Get a number and wait for the OTP code

```python
from smsrec import SMSRec, ActivationTimeoutError

client = SMSRec()  # reads SMSREC_API_KEY

print(client.balance())                    # {'currency': 'USD', 'amount': '12.50'}

number = client.buy("telegram", "indonesia")
print("Send the code to", number["phone"])  # +628123456789

try:
    done = client.wait_for_code(number["id"], timeout=300)
    print("Code:", done["code"])            # 482913
    client.finish(number["id"])
except ActivationTimeoutError as exc:
    # No SMS in 5 minutes: the number was cancelled and refunded.
    print("No code, refunded:", exc.cancelled)
```

## Automatic refund with a context manager

`client.number()` closes the activation for you. If no code arrived, or your code raised
an exception, the number is cancelled and the money returns to your balance. If a code
arrived, the activation is finished.

```python
with client.number("whatsapp", "usa") as num:
    start_signup(num["phone"])
    code = client.wait_for_code(num["id"], timeout=300)["code"]
    confirm_signup(code)
```

## Pick the best country by price and delivery rate

```python
offers = client.prices(service="telegram")           # cheapest first, up to 500 rows
good = [o for o in offers if (o["success_rate"] or 0) >= 30]
best = good[0] if good else offers[0]
print(best["country_name"], best["price_usd"], best["stock"], best["success_rate"])

for service in client.services()[:5]:                # services with live stock
    print(service["key"], service["name"], "from $", service["from"])
```

## Errors

Every API error is an `smsrec.APIError` with `.code`, `.status` and `.message`:

| Exception | HTTP | When |
| --- | --- | --- |
| `BadRequestError` | 400 | missing field or invalid Idempotency-Key |
| `AuthenticationError` | 401 | key missing, invalid or revoked |
| `InsufficientBalanceError` | 402 | top up your balance |
| `NotFoundError` | 404 | activation does not exist |
| `NoNumbersError` | 409 | `out_of_stock` or `low_delivery`, try another country |
| `RateLimitError` | 429 | more than 60 requests per minute (retried automatically) |
| `ServiceUnavailableError` | 5xx | temporary problem (retried automatically) |

Network problems raise `APIConnectionError` (and `APITimeoutError`). `wait_for_code` raises
`ActivationTimeoutError` when the time is up and `ActivationClosedError` when the activation
ended without a code. All of them inherit from `smsrec.SMSRecError`.

```python
from smsrec import NoNumbersError

for country in ("indonesia", "india", "usa"):
    try:
        number = client.buy("telegram", country)
        break
    except NoNumbersError:
        continue
```

## Configuration

```python
SMSRec(
    api_key="smsrec_live_...",   # default: SMSREC_API_KEY
    timeout=30,                  # seconds per request
    max_retries=3,               # network errors, 429 and 5xx
)
```

Pass `idempotency_key="order-123"` to `buy()` to tie a purchase to your own order id.
Pass `transport=` to plug in your own HTTP layer (proxies, tests).

## Endpoints covered

| Method | Endpoint | SDK |
| --- | --- | --- |
| GET | `/api/v1/balance` | `client.balance()` |
| GET | `/api/v1/services` | `client.services()` |
| GET | `/api/v1/prices` | `client.prices(service=..., country=...)` |
| POST | `/api/v1/activations` | `client.buy(service, country)` |
| GET | `/api/v1/activations/{id}` | `client.get_activation(id)`, `client.wait_for_code(id)` |
| POST | `/api/v1/activations/{id}/cancel` | `client.cancel(id)` |
| POST | `/api/v1/activations/{id}/finish` | `client.finish(id)` |

## Development

```bash
python -m pip install -e .
python -m unittest discover -s tests -v
```

## Links

- Website: https://smsrec.com
- API docs: https://smsrec.com/api/
- Prices: https://smsrec.com/prices/
- Support: support@smsrec.com

## License

MIT, see [LICENSE](LICENSE). Copyright (c) 2026 BuildTM LLC.
