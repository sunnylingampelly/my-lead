"""Payment providers for wallet top-ups: hosted pages, so card details never touch this platform.

* Stripe Checkout (USD): POST /v1/checkout/sessions; webhooks signed with the Stripe-Signature
  header, an HMAC-SHA256 of "{timestamp}.{raw body}" with the endpoint secret, with a tolerance window.
* Razorpay Payment Links (INR, and AED as international payments): POST /v1/payment_links; webhooks signed
  with X-Razorpay-Signature, an HMAC-SHA256 of the raw body with the webhook secret.
* Cashfree (INR): payment links (POST /pg/links) or orders (POST /pg/orders), and refunds of a paid order
  (POST /pg/orders/{order_id}/refunds, GET /pg/orders/{order_id}/refunds/{refund_id}); webhooks signed with
  x-webhook-signature, Base64(HMAC-SHA256(client secret, timestamp + raw body)).

Requests follow each provider's published API. They have not been run against the live services from
this codebase; use test-mode keys first.
"""
import hashlib
import hmac
import time
from dataclasses import dataclass
from decimal import Decimal

import httpx


class PaymentError(Exception):
    """`status` is the provider's HTTP status when it answered (a definite refusal), None when it could not be
    reached (the outcome is unknown)."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class Checkout:
    provider_ref: str
    url: str


def minor_units(amount: Decimal) -> int:
    """Paise, cents or fils: INR, USD and AED all have two decimal places."""
    return int((amount * 100).quantize(Decimal("1")))


def stripe_checkout(secret_key: str, *, amount: Decimal, currency: str, payment_id: str, org_name: str,
                    success_url: str, cancel_url: str, email: str | None) -> Checkout:
    data = {
        "mode": "payment",
        "success_url": success_url,
        "cancel_url": cancel_url,
        "client_reference_id": payment_id,
        "metadata[payment_id]": payment_id,
        "line_items[0][quantity]": "1",
        "line_items[0][price_data][currency]": currency.lower(),
        "line_items[0][price_data][unit_amount]": str(minor_units(amount)),
        "line_items[0][price_data][product_data][name]": f"Wallet credit for {org_name}"[:250],
    }
    if email:
        data["customer_email"] = email
    try:
        r = httpx.post("https://api.stripe.com/v1/checkout/sessions", data=data, auth=(secret_key, ""), timeout=20,
                       headers={"Idempotency-Key": f"checkout-{payment_id}"})
    except httpx.HTTPError as exc:
        raise PaymentError(f"Stripe is unreachable ({type(exc).__name__})") from exc
    body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    if r.status_code >= 400 or not body.get("url"):
        raise PaymentError((body.get("error") or {}).get("message") or f"Stripe returned {r.status_code}")
    return Checkout(provider_ref=body["id"], url=body["url"])


def verify_stripe(secret: str, header: str, body: bytes, tolerance: int = 300) -> bool:
    try:
        parts = dict(p.split("=", 1) for p in header.split(",") if "=" in p)
        ts = int(parts["t"])
    except (KeyError, ValueError):
        return False
    if abs(time.time() - ts) > tolerance:
        return False
    expected = hmac.new(secret.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    sigs = [v for k, v in (p.split("=", 1) for p in header.split(",") if "=" in p) if k == "v1"]
    return any(hmac.compare_digest(expected, s) for s in sigs)


def stripe_signature(secret: str, body: bytes, ts: int | None = None) -> str:
    ts = ts or int(time.time())
    return f"t={ts},v1={hmac.new(secret.encode(), f'{ts}.'.encode() + body, hashlib.sha256).hexdigest()}"


def razorpay_link(key_id: str, key_secret: str, *, amount: Decimal, payment_id: str, org_name: str,
                  callback_url: str, email: str | None, description: str | None = None,
                  currency: str = "INR") -> Checkout:
    """`amount` is what the customer pays (wallet credit plus GST). AED links are Razorpay international
    payments (international payments must be activated on the account); amounts are in fils (x100)."""
    payload = {
        "amount": minor_units(amount), "currency": currency.upper(), "accept_partial": False,
        "reference_id": payment_id[:40],
        "description": (f"{description} for {org_name}" if description else f"Wallet credit for {org_name}")[:2048],
        "notes": {"payment_id": payment_id}, "callback_url": callback_url, "callback_method": "get",
        "notify": {"email": False, "sms": False},
    }
    if email:
        payload["customer"] = {"email": email}
    try:
        r = httpx.post("https://api.razorpay.com/v1/payment_links", json=payload, auth=(key_id, key_secret), timeout=20)
    except httpx.HTTPError as exc:
        raise PaymentError(f"Razorpay is unreachable ({type(exc).__name__})") from exc
    try:
        body = r.json()
    except ValueError:
        body = {}
    if r.status_code >= 400 or not body.get("short_url"):
        raise PaymentError((body.get("error") or {}).get("description") or f"Razorpay returned {r.status_code}")
    return Checkout(provider_ref=body["id"], url=body["short_url"])


def _razorpay_get(key_id: str, key_secret: str, path: str) -> dict:
    try:
        r = httpx.get(f"https://api.razorpay.com/v1/{path}", auth=(key_id, key_secret), timeout=15)
    except httpx.HTTPError as exc:
        raise PaymentError(f"Razorpay is unreachable ({type(exc).__name__})") from exc
    try:
        body = r.json()
    except ValueError:
        body = {}
    if r.status_code >= 400:
        raise PaymentError((body.get("error") or {}).get("description") or f"Razorpay returned {r.status_code}")
    return body


def razorpay_fetch_link(key_id: str, key_secret: str, link_id: str) -> dict:
    """A payment link as Razorpay has it: status (created|partially_paid|paid|expired|cancelled), amount_paid
    (minor units), currency and `payments` ([{payment_id, amount, status, method, ...}])."""
    return _razorpay_get(key_id, key_secret, f"payment_links/{link_id}")


def razorpay_fetch_payment(key_id: str, key_secret: str, payment_id: str) -> dict:
    """One payment: method (upi|card|netbanking|wallet|emi), card/bank/vpa/wallet details, fee and tax (minor)."""
    return _razorpay_get(key_id, key_secret, f"payments/{payment_id}")


def razorpay_method_details(pay: dict) -> dict:
    """What the customer paid with, for receipts and the admin console (no full card numbers ever exist here)."""
    method = (pay.get("method") or "").lower()
    card = pay.get("card") or {}
    label = {"upi": "UPI", "card": "Card", "netbanking": "Net banking", "wallet": "Wallet", "emi": "EMI",
             "bank_transfer": "Bank transfer", "paylater": "Pay later"}.get(method, method.replace("_", " ").title())
    detail = None
    if method == "upi":
        detail = pay.get("vpa") or (pay.get("upi") or {}).get("vpa")
    elif method in ("card", "emi") and card:
        detail = " ".join(x for x in (card.get("network"), card.get("type"), f"•••• {card['last4']}"
                                      if card.get("last4") else None) if x)
    elif method == "netbanking":
        detail = pay.get("bank")
    elif method == "wallet":
        detail = (pay.get("wallet") or "").title() or None
    out = {"method": method or None, "method_label": label or None, "method_detail": detail,
           "payer_email": pay.get("email"), "payer_contact": pay.get("contact"),
           "international": bool(pay.get("international"))}
    for k in ("fee", "tax"):  # Razorpay's own charges (minor units), known once captured
        if pay.get(k) is not None:
            out[f"provider_{k}_minor"] = int(pay[k])
    return {k: v for k, v in out.items() if v not in (None, "")}


def verify_razorpay_callback(key_secret: str, *, link_id: str, reference_id: str, status: str, payment_id: str,
                             signature: str) -> bool:
    """The signature Razorpay adds to a payment link's redirect back to us."""
    msg = f"{link_id}|{reference_id}|{status}|{payment_id}".encode()
    expected = hmac.new(key_secret.encode(), msg, hashlib.sha256).hexdigest()
    return bool(signature) and hmac.compare_digest(expected, signature)


# ------------------------------------------------------------------ Cashfree (payment links, API 2026-01-01)

def cashfree_base(env: str) -> str:
    return "https://sandbox.cashfree.com/pg" if env == "sandbox" else "https://api.cashfree.com/pg"


def _cf_headers(client_id: str, secret: str, version: str) -> dict:
    return {"x-client-id": client_id, "x-client-secret": secret, "x-api-version": version,
            "Content-Type": "application/json"}


def _cf_body(r) -> dict:
    try:
        b = r.json()
    except ValueError:
        b = {}
    return b if isinstance(b, dict) else {"items": b}


def cashfree_link(client_id: str, secret: str, *, env: str, version: str, amount: Decimal, payment_id: str,
                  org_name: str, return_url: str, notify_url: str | None, email: str | None, phone: str,
                  name: str | None, description: str, expires_at: str, currency: str = "INR") -> Checkout:
    """A hosted Cashfree payment link. link_id is our payment id (a UUID: 36 chars, letters, digits and '-')."""
    payload = {
        "link_id": payment_id, "link_amount": float(amount), "link_currency": currency.upper(),
        "link_purpose": f"{description} for {org_name}"[:500], "link_expiry_time": expires_at,
        "customer_details": {k: v for k, v in (("customer_phone", phone), ("customer_email", email),
                                                ("customer_name", (name or "")[:100] or None)) if v},
        "link_meta": {k: v for k, v in (("return_url", return_url), ("notify_url", notify_url)) if v},
        "link_notify": {"send_sms": False, "send_email": False},
        "link_notes": {"payment_id": payment_id},
    }
    try:
        r = httpx.post(f"{cashfree_base(env)}/links", json=payload, timeout=20,
                       headers={**_cf_headers(client_id, secret, version), "x-idempotency-key": payment_id})
    except httpx.HTTPError as exc:
        raise PaymentError(f"Cashfree is unreachable ({type(exc).__name__})") from exc
    body = _cf_body(r)
    if r.status_code >= 400 or not body.get("link_url"):
        raise PaymentError(body.get("message") or f"Cashfree returned {r.status_code}")
    return Checkout(provider_ref=str(body.get("link_id") or payment_id), url=body["link_url"])


def cashfree_order(client_id: str, secret: str, *, env: str, version: str, amount: Decimal, payment_id: str,
                   customer_id: str, return_url: str, notify_url: str | None, email: str | None, phone: str,
                   name: str | None, note: str, expires_at: str, currency: str = "INR") -> str:
    """A Cashfree order (standard checkout). order_id is our payment id. Returns the payment_session_id, which
    the browser hands to Cashfree's checkout script (orders have no plain redirect URL)."""
    payload = {
        "order_id": payment_id, "order_amount": float(amount), "order_currency": currency.upper(),
        "customer_details": {k: v for k, v in (("customer_id", customer_id), ("customer_phone", phone),
                                                ("customer_email", email),
                                                ("customer_name", (name or "")[:100] or None)) if v},
        "order_meta": {k: v for k, v in (("return_url", return_url), ("notify_url", notify_url)) if v},
        "order_expiry_time": expires_at, "order_note": note[:200], "order_tags": {"payment_id": payment_id},
    }
    try:
        r = httpx.post(f"{cashfree_base(env)}/orders", json=payload, timeout=20,
                       headers={**_cf_headers(client_id, secret, version), "x-idempotency-key": payment_id})
    except httpx.HTTPError as exc:
        raise PaymentError(f"Cashfree is unreachable ({type(exc).__name__})") from exc
    body = _cf_body(r)
    if r.status_code >= 400 or not body.get("payment_session_id"):
        raise PaymentError(body.get("message") or f"Cashfree returned {r.status_code}")
    return body["payment_session_id"]


def cashfree_fetch_order(client_id: str, secret: str, env: str, version: str, order_id: str) -> dict:
    """order_status: ACTIVE | PAID | EXPIRED | TERMINATED | TERMINATION_REQUESTED; order_amount in rupees."""
    return _cf_get(client_id, secret, env, version, f"orders/{order_id}")


def cashfree_order_paid_payment(client_id: str, secret: str, env: str, version: str, order_id: str) -> dict | None:
    """The successful payment of an order, or None."""
    pays = _cf_get(client_id, secret, env, version, f"orders/{order_id}/payments")
    for p in pays if isinstance(pays, list) else []:
        if p.get("payment_status") == "SUCCESS":
            return {**p, "order_id": order_id}
    return None


def _cf_get(client_id: str, secret: str, env: str, version: str, path: str):
    try:
        r = httpx.get(f"{cashfree_base(env)}/{path}", headers=_cf_headers(client_id, secret, version), timeout=15)
    except httpx.HTTPError as exc:
        raise PaymentError(f"Cashfree is unreachable ({type(exc).__name__})") from exc
    try:
        body = r.json()
    except ValueError:
        body = {}
    if r.status_code >= 400:
        msg = body.get("message") if isinstance(body, dict) else None
        raise PaymentError(msg or f"Cashfree returned {r.status_code}", status=r.status_code)
    return body


def cashfree_fetch_link(client_id: str, secret: str, env: str, version: str, link_id: str) -> dict:
    """link_status: ACTIVE | PAID | PARTIALLY_PAID | EXPIRED | CANCELLED; link_amount_paid in rupees."""
    return _cf_get(client_id, secret, env, version, f"links/{link_id}")


def cashfree_paid_payment(client_id: str, secret: str, env: str, version: str, link_id: str) -> dict | None:
    """The successful payment behind a link (orders of the link, then that order's payments), or None."""
    orders = _cf_get(client_id, secret, env, version, f"links/{link_id}/orders?status=ALL")
    for o in orders if isinstance(orders, list) else []:
        if o.get("order_status") != "PAID" or not o.get("order_id"):
            continue
        pays = _cf_get(client_id, secret, env, version, f"orders/{o['order_id']}/payments")
        for p in pays if isinstance(pays, list) else []:
            if p.get("payment_status") == "SUCCESS":
                return {**p, "order_id": o["order_id"]}
    return None


REFUND_STATUSES = {"SUCCESS": "success", "CANCELLED": "failed", "REJECTED": "failed", "PENDING": "pending",
                   "PENDING_APPROVAL": "pending", "ONHOLD": "pending"}


def cashfree_refund(client_id: str, secret: str, *, env: str, version: str, order_id: str, refund_id: str,
                    amount: Decimal, note: str, idempotency_key: str) -> dict:
    """Refund (part of) a paid order to the customer's payment method. refund_id is ours: 3-40 letters and digits;
    refund_note 3-100 characters; the amount at most what was paid (Cashfree allows refunds up to six months
    after the payment). Returns the refund entity (refund_status SUCCESS | PENDING | CANCELLED | ONHOLD | ...).
    x-idempotency-key (a UUID) makes a retry after a timeout safe."""
    note = " ".join((note or "").split())[:100]
    payload = {"refund_amount": float(amount), "refund_id": refund_id, "refund_note": note if len(note) >= 3
               else "Refund", "refund_speed": "STANDARD"}
    try:
        r = httpx.post(f"{cashfree_base(env)}/orders/{order_id}/refunds", json=payload, timeout=20,
                       headers={**_cf_headers(client_id, secret, version), "x-idempotency-key": idempotency_key})
    except httpx.HTTPError as exc:
        raise PaymentError(f"Cashfree is unreachable ({type(exc).__name__})") from exc
    body = _cf_body(r)
    if r.status_code == 409:  # already created (a retry): read it back
        return cashfree_fetch_refund(client_id, secret, env, version, order_id, refund_id)
    if r.status_code >= 400:
        raise PaymentError(body.get("message") or f"Cashfree returned {r.status_code}", status=r.status_code)
    return body


def cashfree_fetch_refund(client_id: str, secret: str, env: str, version: str, order_id: str, refund_id: str) -> dict:
    """One refund as Cashfree has it now (refund_status, cf_refund_id, refund_arn, status_description...)."""
    body = _cf_get(client_id, secret, env, version, f"orders/{order_id}/refunds/{refund_id}")
    return body if isinstance(body, dict) else {}


def cashfree_method_details(pay: dict) -> dict:
    """What the customer paid with, from a Cashfree payment (masked card numbers only)."""
    group = (pay.get("payment_group") or "").lower()
    m = pay.get("payment_method") or {}
    label, detail = None, None
    if "upi" in m or group == "upi":
        label, detail = "UPI", (m.get("upi") or {}).get("upi_id")
    elif "card" in m or "card" in group:
        c = m.get("card") or {}
        label = "Card"
        last4 = (c.get("card_number") or "")[-4:]
        detail = " ".join(x for x in ((c.get("card_network") or "").title() or None,
                                      (c.get("card_type") or "").replace("_card", "") or None,
                                      f"•••• {last4}" if last4 else None) if x)
    elif "netbanking" in m or "net_banking" in group:
        label, detail = "Net banking", (m.get("netbanking") or {}).get("netbanking_bank_name")
    elif "app" in m or "wallet" in group:
        label, detail = "Wallet", ((m.get("app") or {}).get("provider") or "").title() or None
    elif group:
        label = group.replace("_", " ").capitalize()
    out = {"method": group or None, "method_label": label, "method_detail": detail,
           "payer_email": (pay.get("customer_details") or {}).get("customer_email")}
    return {k: v for k, v in out.items() if v not in (None, "")}


def verify_cashfree(secret: str, timestamp: str, signature: str, body: bytes) -> bool:
    """x-webhook-signature = Base64(HMAC-SHA256(client secret, timestamp + raw body))."""
    import base64

    if not (timestamp and signature):
        return False
    expected = base64.b64encode(hmac.new(secret.encode(), timestamp.encode() + body, hashlib.sha256).digest()).decode()
    return hmac.compare_digest(expected, signature)


def cashfree_signature(secret: str, timestamp: str, body: bytes) -> str:
    import base64

    return base64.b64encode(hmac.new(secret.encode(), timestamp.encode() + body, hashlib.sha256).digest()).decode()


def verify_razorpay(secret: str, header: str, body: bytes) -> bool:
    expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return bool(header) and hmac.compare_digest(expected, header)


def razorpay_signature(secret: str, body: bytes) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


# ------------------------------------------------------------------ Cashfree UPI AutoPay (on-demand subscriptions)

def _cf_post(client_id: str, secret: str, env: str, version: str, path: str, payload: dict,
             idempotency_key: str | None = None) -> dict:
    headers = _cf_headers(client_id, secret, version)
    if idempotency_key:
        headers["x-idempotency-key"] = idempotency_key
    try:
        r = httpx.post(f"{cashfree_base(env)}/{path}", json=payload, headers=headers, timeout=20)
    except httpx.HTTPError as exc:
        raise PaymentError(f"Cashfree is unreachable ({type(exc).__name__})") from exc
    body = _cf_body(r)
    if r.status_code >= 400:
        raise PaymentError(body.get("message") or f"Cashfree returned {r.status_code}", status=r.status_code)
    return body


def cashfree_create_mandate(client_id: str, secret: str, *, env: str, version: str, subscription_id: str,
                            max_amount: Decimal, email: str, phone: str, name: str | None, return_url: str,
                            expires_at: str, plan_name: str) -> dict:
    """POST /pg/subscriptions: an ON_DEMAND UPI mandate up to `max_amount` per debit. The customer approves it in
    their UPI app through Cashfree's checkout (subscriptionsCheckout with the returned subscription_session_id).
    The ₹1 authorisation is refunded."""
    payload = {
        "subscription_id": subscription_id,
        "customer_details": {k: v for k, v in (("customer_email", email), ("customer_phone", phone),
                                                ("customer_name", (name or "")[:100] or None)) if v},
        "plan_details": {"plan_name": plan_name[:40], "plan_type": "ON_DEMAND", "plan_max_amount": float(max_amount),
                         "plan_currency": "INR", "plan_note": "Wallet top-ups"},
        "authorization_details": {"authorization_amount": 1, "authorization_amount_refund": True,
                                  "payment_methods": ["upi"]},
        "subscription_meta": {"return_url": return_url},
        "subscription_expiry_time": expires_at,
        "subscription_tags": {"subscription_id": subscription_id},
    }
    body = _cf_post(client_id, secret, env, version, "subscriptions", payload, idempotency_key=subscription_id)
    if not body.get("subscription_session_id"):
        raise PaymentError(body.get("message") or "Cashfree did not return a session")
    return body


def cashfree_fetch_mandate(client_id: str, secret: str, env: str, version: str, subscription_id: str) -> dict:
    """subscription_status: INITIALIZED | BANK_APPROVAL_PENDING | ACTIVE | ON_HOLD | CUSTOMER_PAUSED | LINK_EXPIRED |
    CANCELLED | CUSTOMER_CANCELLED | EXPIRED | COMPLETED | CARD_EXPIRED."""
    return _cf_get(client_id, secret, env, version, f"subscriptions/{subscription_id}")


def cashfree_mandate_payments(client_id: str, secret: str, env: str, version: str, subscription_id: str) -> list:
    """Every payment of a subscription (payment_id is ours; payment_status SUCCESS | FAILED | PENDING | ...)."""
    out = _cf_get(client_id, secret, env, version, f"subscriptions/{subscription_id}/payments")
    return out if isinstance(out, list) else []


def cashfree_charge_mandate(client_id: str, secret: str, *, env: str, version: str, subscription_id: str,
                            payment_id: str, amount: Decimal, schedule_date: str, remarks: str) -> dict:
    """POST /pg/subscriptions/pay (CHARGE). Cashfree sends the UPI pre-debit notification and debits at least 24
    hours later, on `schedule_date` (1 to 14 days ahead)."""
    payload = {"subscription_id": subscription_id, "payment_id": payment_id, "payment_type": "CHARGE",
               "payment_amount": float(amount), "payment_schedule_date": schedule_date,
               "payment_remarks": remarks[:100]}
    return _cf_post(client_id, secret, env, version, "subscriptions/pay", payload, idempotency_key=payment_id)


def cashfree_cancel_mandate(client_id: str, secret: str, env: str, version: str, subscription_id: str) -> dict:
    return _cf_post(client_id, secret, env, version, f"subscriptions/{subscription_id}/manage",
                    {"subscription_id": subscription_id, "action": "CANCEL"})
