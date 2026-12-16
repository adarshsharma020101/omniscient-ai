"""PayPal REST Payments v2 client. Fixture mode when no credentials are configured; live sandbox otherwise.
Credentials are read ONLY by the Actor worker (see workers/actor.py); the API process never constructs a live client."""
from __future__ import annotations

import os
from decimal import Decimal

import httpx

SANDBOX = "https://api-m.sandbox.paypal.com"
_EXP = {"JPY": 0, "KRW": 0, "HUF": 0, "CLP": 0, "BHD": 3, "KWD": 3, "JOD": 3}


def minor_to_decimal(amount_minor: int, currency: str) -> str:
    exp = _EXP.get(currency.upper(), 2)
    return str((Decimal(amount_minor) / (Decimal(10) ** exp)).quantize(Decimal(1).scaleb(-exp)))


class PayPalClient:
    def __init__(self, client_id: str | None = None, secret: str | None = None, base: str = SANDBOX,
                 transport: httpx.BaseTransport | None = None) -> None:
        self.client_id, self.secret, self.base = client_id, secret, base
        self.http = httpx.Client(transport=transport, timeout=20.0)
        self._tok: str | None = None

    @classmethod
    def from_env(cls) -> "PayPalClient":
        return cls(os.environ.get("PAYPAL_CLIENT_ID") or None, os.environ.get("PAYPAL_CLIENT_SECRET") or None)

    @property
    def mode(self) -> str:
        return "live" if self.client_id and self.secret else "fixture"

    def _auth(self) -> dict:
        if self._tok is None:
            r = self.http.post(f"{self.base}/v1/oauth2/token", data={"grant_type": "client_credentials"},
                               auth=(self.client_id or "", self.secret or ""))
            r.raise_for_status()
            self._tok = r.json()["access_token"]
        return {"Authorization": f"Bearer {self._tok}"}

    def get_capture(self, capture_id: str) -> dict:
        if self.mode == "fixture":
            return {"id": capture_id, "status": "COMPLETED", "fixture": True}
        r = self.http.get(f"{self.base}/v2/payments/captures/{capture_id}", headers=self._auth())
        r.raise_for_status()
        return r.json()

    def refund_capture(self, capture_id: str, amount_minor: int, currency: str, request_id: str) -> dict:
        body = {"amount": {"value": minor_to_decimal(amount_minor, currency), "currency_code": currency.upper()}}
        if self.mode == "fixture":
            return {"id": "FIXTURE-REFUND-" + request_id[-12:], "status": "COMPLETED", "fixture": True, "request": body}
        r = self.http.post(f"{self.base}/v2/payments/captures/{capture_id}/refund", json=body,
                           headers={**self._auth(), "PayPal-Request-Id": request_id, "Prefer": "return=representation"})
        data = r.json() if r.content else {}
        if r.status_code >= 400:
            raise PayPalError(r.status_code, data)  # verbatim upstream error is preserved for the audit log
        return data

    def verify_webhook(self, headers: dict[str, str], event: dict, webhook_id: str) -> bool:
        if self.mode == "fixture":
            return False  # never trust an unverifiable webhook
        h = {k.lower(): v for k, v in headers.items()}
        body = {"auth_algo": h.get("paypal-auth-algo"), "cert_url": h.get("paypal-cert-url"),
                "transmission_id": h.get("paypal-transmission-id"), "transmission_sig": h.get("paypal-transmission-sig"),
                "transmission_time": h.get("paypal-transmission-time"), "webhook_id": webhook_id, "webhook_event": event}
        r = self.http.post(f"{self.base}/v1/notifications/verify-webhook-signature", json=body, headers=self._auth())
        r.raise_for_status()
        return r.json().get("verification_status") == "SUCCESS"


class PayPalError(Exception):
    def __init__(self, status: int, body: dict) -> None:
        super().__init__(f"PayPal {status}: {body}")
        self.status, self.body = status, body
