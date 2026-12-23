"""Platform administration (/admin) and payment endpoints (checkout and provider webhooks)."""
import json
import time
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, SecretStr
from sqlalchemy import select

from app.api.deps import DB, CurrentUser, OrgCtx
from app.core.config import settings
from app.core.errors import AppError, Forbidden, NotFound, Unauthorized, ValidationFailed
from app.core.rate_limit import client_ip, rate_limit
from app.models import User
from app.models.email import WebhookEvent
from app.schemas.common import PageParams
from app.schemas.voice_ai import PoolAdd
from app.services import admin
from app.services.billing import payments

Paging = Annotated[PageParams, Depends()]


def platform_staff(user: CurrentUser) -> User:
    # The role is read from the database on every request, never trusted from the token.
    if user.platform_role not in ("super_admin", "support"):
        raise Forbidden("Platform staff only", code="NOT_PLATFORM_ADMIN")
    return user


def super_admin(user: CurrentUser) -> User:
    if user.platform_role != "super_admin":
        raise Forbidden("Only super admins can make this change", code="SUPER_ADMIN_REQUIRED")
    return user


Admin = Annotated[User, Depends(platform_staff)]
Super = Annotated[User, Depends(super_admin)]
router = APIRouter(prefix="/admin", tags=["Platform admin"])
public = APIRouter(tags=["Payments"])


class Reason(BaseModel):
    reason: str = Field(min_length=3, max_length=200)


class Adjust(BaseModel):
    kind: str = Field(pattern="^(credit|adjustment|refund)$")
    amount: Decimal = Field(max_digits=12, decimal_places=2)
    reason: str = Field(min_length=3, max_length=200)
    idempotency_key: str = Field(min_length=8, max_length=64)


@router.get("/overview")
def overview(_: Admin, db: DB):
    return admin.overview(db)


@router.get("/settings")
def effective_settings(_: Admin):
    return admin.effective_settings()


@router.post("/ops/backup-now")
def backup_now(me: Super, db: DB):
    """Ask the backup service for a run now (it picks the request up within a minute)."""
    from app.services import audit_service
    from app.services.ops import backups

    ok = backups.request_backup_now()
    audit_service.record(db, "platform.backup_requested", actor_user_id=me.id, target_type="platform", target_id=None)
    db.commit()
    return {"requested": ok}


@router.post("/ops/verify-backup")
def verify_backup(me: Super, db: DB):
    """Ask the backup service to restore-test the newest backup now (it picks the request up within a minute)."""
    from app.services import audit_service
    from app.services.ops import backups

    ok = backups.request_verify_now()
    audit_service.record(db, "platform.backup_verify_requested", actor_user_id=me.id, target_type="platform",
                         target_id=None)
    db.commit()
    return {"requested": ok}


# ------------------------------------------------------------------ platform keys (Admin > Keys)


class KeyAuth(BaseModel):
    # SecretStr: never shown by repr, so a value can't end up in a log line or an error report.
    password: SecretStr = Field(min_length=1, max_length=200)
    code: SecretStr | None = Field(None, max_length=20)


class KeySet(KeyAuth):
    value: SecretStr = Field(min_length=1, max_length=4096)


class KeyTest(BaseModel):
    value: SecretStr | None = Field(None, max_length=4096)


_keys_limit = Depends(rate_limit("admin_keys", 10, 60))
KEY_AUTH_FAILURES = 5  # wrong passwords per user per KEY_AUTH_WINDOW before Admin > Keys locks for that user
KEY_AUTH_WINDOW = 900


def _step_up(db, me: User, body: KeyAuth, request: Request, name: str) -> User:
    """Changing a platform key needs the super admin's 2FA, their password and a fresh code, every time. Locks
    the user's row so a code can't be used twice in parallel; the caller commits (which saves the used code)."""
    from sqlalchemy import select as _select

    from app.core.errors import RateLimited
    from app.core.rate_limit import _get_backend
    from app.core.security import verify_password
    from app.services import audit_service, mfa_service

    ip = client_ip(request)
    me = db.scalar(_select(User).where(User.id == me.id).with_for_update())
    if not me.mfa_enabled and settings.ADMIN_KEYS_REQUIRE_MFA:
        raise Forbidden("Turn on two-factor authentication in your profile before changing platform keys.",
                        code="MFA_REQUIRED")
    # Per user, not per IP (which a client can vary): wrong passwords lock this page for a while.
    fails_key = f"rl:admin_keys_pw:{me.id}:{int(time.time() // KEY_AUTH_WINDOW)}"
    backend = _get_backend()
    if settings.RATE_LIMIT_ENABLED and backend.peek(fails_key) >= KEY_AUTH_FAILURES:
        raise RateLimited("Too many wrong passwords. Try again in 15 minutes.", code="KEY_AUTH_LOCKED")
    if not me.has_password or not verify_password(body.password.get_secret_value(), me.password_hash):
        if settings.RATE_LIMIT_ENABLED:
            backend.hit(fails_key, KEY_AUTH_WINDOW)
        audit_service.record(db, "platform.key_auth_failed", actor_user_id=me.id, target_type="platform_key",
                             target_id=name, ip_address=ip)
        db.commit()
        raise AppError("Your password is not correct", code="INVALID_PASSWORD")
    if me.mfa_enabled:
        code = body.code.get_secret_value().strip() if body.code else ""
        if not code:
            raise ValidationFailed("Enter the code from your authenticator app", code="MFA_CODE_REQUIRED")
        mfa_service.check_code(db, me, code, ip=ip, context="platform_key", allow_recovery=False)
    return me


@router.get("/keys")
def list_keys(me: Super, db: DB):
    """Platform keys: where each one comes from (console, server environment or not set) and a hint of its last
    characters. Values are never returned."""
    from app.services.ops import platform_keys as secrets

    return {**secrets.listing(db), "mfa_enabled": me.mfa_enabled, "mfa_required": settings.ADMIN_KEYS_REQUIRE_MFA}


def _one(db, name: str) -> dict:
    from app.services.ops import platform_keys as secrets

    return next(i for i in secrets.listing(db)["items"] if i["name"] == name)


@router.put("/keys/{name}", dependencies=[_keys_limit])
def set_key(name: str, body: KeySet, request: Request, me: Super, db: DB):
    from app.services import audit_service
    from app.services.ops import platform_keys as secrets

    if name not in secrets.BY_NAME:
        raise NotFound("This key can't be set from the console")
    try:
        value = secrets.clean(name, body.value.get_secret_value())
    except ValueError as exc:
        raise ValidationFailed(str(exc), code="INVALID_KEY") from exc
    me = _step_up(db, me, body, request, name)
    secrets.set_value(db, name, value, me)
    audit_service.record(db, "platform.key_set", actor_user_id=me.id, target_type="platform_key", target_id=name,
                         ip_address=client_ip(request))
    db.commit()
    secrets.notify(name, "set", me)
    return _one(db, name)


@router.post("/keys/{name}/remove", dependencies=[_keys_limit])
def remove_key(name: str, body: KeyAuth, request: Request, me: Super, db: DB):
    from app.services import audit_service
    from app.services.ops import platform_keys as secrets

    if name not in secrets.BY_NAME:
        raise NotFound("This key can't be set from the console")
    me = _step_up(db, me, body, request, name)
    removed = secrets.remove(db, name)
    if removed:
        audit_service.record(db, "platform.key_removed", actor_user_id=me.id, target_type="platform_key",
                             target_id=name, ip_address=client_ip(request))
    db.commit()  # always: also saves the authenticator code as used
    if removed:
        secrets.notify(name, "removed", me)
    return _one(db, name)


@router.post("/keys/{name}/test", dependencies=[_keys_limit])
def test_key(name: str, body: KeyTest, me: Super):
    """Check a key with its provider: the value typed (before saving it) or the one in use."""
    from app.services.ops import platform_keys as secrets

    try:
        return secrets.test(name, body.value.get_secret_value() if body.value else None)
    except ValueError as exc:
        raise ValidationFailed(str(exc), code="NO_KEY_TEST") from exc


@router.post("/ops/test-alert")
def test_alert(me: Super):
    """Send a test operations alert to every alert recipient."""
    from app.services.ops import alerts

    to = alerts.recipients()
    alerts.alert("test", "Test alert", "This is a test of Lead Orbit's operations alerts. No action is needed.",
                 rows=[("Sent by", me.full_name)], severity="info", force=True)
    return {"recipients": len(to)}


@router.get("/organizations")
def organizations(_: Admin, db: DB, paging: Paging, search: str | None = Query(None, max_length=100),
                  status: str | None = Query(None, max_length=20)):
    return admin.list_organizations(db, paging, search, status)


@router.get("/agencies")
def agencies(_: Admin, db: DB):
    """Every organization on the Agency plan: clients, client logins, spend this month, wallet and domains."""
    from app.services.agency import admin_view

    return admin_view.list_agencies(db)


@router.post("/agency-domains/{domain_id}/suspend")
def suspend_agency_domain(domain_id: str, body: Reason, me: Super, db: DB):
    from app.services.agency import admin_view

    out = admin_view.set_domain_status(db, me, domain_id, True, body.reason)
    db.commit()
    return out


@router.post("/agency-domains/{domain_id}/restore")
def restore_agency_domain(domain_id: str, body: Reason, me: Super, db: DB):
    from app.services.agency import admin_view

    out = admin_view.set_domain_status(db, me, domain_id, False, body.reason)
    db.commit()
    return out


@router.get("/organizations/{org_id}")
def organization(org_id: str, _: Admin, db: DB):
    return admin.organization_detail(db, org_id)


@router.post("/organizations/{org_id}/suspend")
def suspend_org(org_id: str, body: Reason, me: Super, db: DB):
    admin.set_org_status(db, me, org_id, "suspended", body.reason)
    db.commit()
    return admin.organization_detail(db, org_id)


@router.post("/organizations/{org_id}/reactivate")
def reactivate_org(org_id: str, body: Reason, me: Super, db: DB):
    admin.set_org_status(db, me, org_id, "active", body.reason)
    db.commit()
    return admin.organization_detail(db, org_id)


@router.post("/organizations/{org_id}/wallet")
def adjust_wallet(org_id: str, body: Adjust, me: Super, db: DB):
    out = admin.adjust_wallet(db, me, org_id, body.kind, body.amount, body.reason, body.idempotency_key)
    db.commit()
    return out


@router.get("/users")
def users(_: Admin, db: DB, paging: Paging, search: str | None = Query(None, max_length=100)):
    return admin.list_users(db, paging, search)


@router.post("/users/{user_id}/suspend")
def suspend_user(user_id: str, body: Reason, me: Super, db: DB):
    admin.set_user_active(db, me, user_id, False, body.reason)
    db.commit()
    return {"ok": True}


@router.post("/users/{user_id}/reactivate")
def reactivate_user(user_id: str, body: Reason, me: Super, db: DB):
    admin.set_user_active(db, me, user_id, True, body.reason)
    db.commit()
    return {"ok": True}


@router.get("/webhooks")
def webhooks(_: Admin, db: DB, paging: Paging, status: str | None = Query(None, max_length=20),
             provider: str | None = Query(None, max_length=30)):
    return admin.list_webhooks(db, paging, status, provider)


@router.post("/webhooks/{webhook_id}/retry")
def retry_webhook(webhook_id: str, me: Super, db: DB):
    return {"status": admin.retry_webhook(db, me, webhook_id)}


# ------------------------------------------------------------------ staff & support sessions


class StaffBody(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    role: str = Field(pattern="^(super_admin|support)$")


class RoleBody(BaseModel):
    role: str = Field(pattern="^(super_admin|support)$")


class SupportBody(BaseModel):
    reason: str = Field(min_length=5, max_length=200)
    minutes: int = Field(default=60, ge=15, le=240)


@router.get("/me")
def me(user: Admin):
    return {"id": user.id, "email": user.email, "name": user.full_name, "platform_role": user.platform_role}


@router.get("/staff")
def staff(_: Admin, db: DB):
    return admin.list_staff(db)


@router.post("/staff")
def add_staff(body: StaffBody, me: Super, db: DB):
    out = admin.set_staff_role(db, me, body.email, body.role)
    db.commit()
    return out


@router.patch("/staff/{user_id}")
def change_staff(user_id: str, body: RoleBody, me: Super, db: DB):
    out = admin.change_staff_role(db, me, user_id, body.role)
    db.commit()
    return out


@router.delete("/staff/{user_id}", status_code=204)
def remove_staff(user_id: str, me: Super, db: DB):
    admin.remove_staff(db, me, user_id)
    db.commit()


@router.get("/support-sessions")
def support_sessions(me: Admin, db: DB, mine: bool = False):
    return admin.list_support_sessions(db, me.id if mine else None)


@router.post("/organizations/{org_id}/support-session")
def start_support(org_id: str, body: SupportBody, me: Admin, db: DB):
    out = admin.start_support_session(db, me, org_id, body.reason, body.minutes)
    db.commit()
    return out


@router.post("/support-sessions/{grant_id}/end")
def end_support(grant_id: str, me: Admin, db: DB):
    admin.end_support_session(db, me, grant_id)
    db.commit()
    return {"ended": True}


# ------------------------------------------------------------------ phone number pool


@router.get("/phone-numbers")
def phone_number_pool(_: Admin, db: DB, paging: Paging, status: str | None = Query(None, max_length=20),
                      country: str | None = Query(None, max_length=2), kind: str | None = Query(None, max_length=20),
                      search: str | None = Query(None, max_length=40)):
    """Numbers the platform owns, who rents them and when they renew."""
    from app.services.voice import numbers

    return numbers.admin_list(db, paging, status=status, country=country, kind=kind, search=search)


@router.post("/phone-numbers")
def add_phone_numbers(body: PoolAdd, me: Super, db: DB):
    """Load numbers bought from Telnyx into the pool: a list, or a bulk paste (one per line)."""
    from app.services.voice import numbers

    items = [n.model_dump() for n in body.numbers]
    if body.bulk:
        if not (body.country and body.kind):
            raise ValidationFailed("Choose the country and type for pasted numbers", code="BULK_DEFAULTS")
        items += numbers.parse_bulk(body.bulk, body.country, body.kind, body.provider)
    if not items:
        raise ValidationFailed("Add at least one number", code="NO_NUMBERS")
    out = numbers.admin_add(db, me.id, items)
    db.commit()
    return out


@router.post("/phone-numbers/{phone_number_id}/retire")
def retire_phone_number(phone_number_id: str, me: Super, db: DB):
    from app.services.voice import numbers

    out = numbers.admin_retire(db, me.id, phone_number_id)
    db.commit()
    return out


# ------------------------------------------------------------------ transactions (super admins only: money)


def _payment_filters(status: str | None = Query(None, max_length=20), currency: str | None = Query(None, max_length=3),
                     search: str | None = Query(None, max_length=100),
                     date_from: str | None = Query(None, alias="from", max_length=10),
                     date_to: str | None = Query(None, alias="to", max_length=10),
                     provider: str | None = Query(None, max_length=20)) -> dict:
    return {"status": status, "currency": currency, "search": search, "date_from": date_from, "date_to": date_to,
            "provider": provider}


PaymentFilters = Annotated[dict, Depends(_payment_filters)]


@router.get("/payments")
def admin_payments(_: Super, db: DB, paging: Paging, filters: PaymentFilters):
    from app.services.billing import payments_admin

    return payments_admin.list_payments(db, paging, **filters)


@router.get("/payments/summary")
def admin_payments_summary(_: Super, db: DB, days: int = Query(30, ge=7, le=365)):
    from app.services.billing import payments_admin

    return payments_admin.summary(db, days)


@router.get("/payments/export.csv")
def admin_payments_csv(_: Super, db: DB, filters: PaymentFilters):
    from fastapi.responses import Response

    from app.services.billing import payments_admin

    return Response(payments_admin.export_csv(db, **filters), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="lead-orbit-transactions.csv"'})


@router.get("/payments/{payment_id}")
def admin_payment(payment_id: str, _: Super, db: DB):
    from app.services.billing import payments_admin

    return payments_admin.detail(db, payment_id)


@router.post("/payments/{payment_id}/sync")
def admin_payment_sync(payment_id: str, me: Super, db: DB):
    from app.services.billing import payments_admin

    out = payments_admin.resync(db, me, payment_id)
    db.commit()
    payments.send_issued_invoices(db)
    return {**out, "payment": payments_admin.detail(db, payment_id)}


@router.post("/payments/{payment_id}/resend-invoice")
def admin_resend_invoice(payment_id: str, me: Super, db: DB):
    from app.services.billing import payments_admin
    from app.tasks.payments import send_invoice_email
    from app.workers.dispatch import dispatch

    inv = payments_admin.resend_invoice(db, me, payment_id)
    db.commit()
    dispatch(send_invoice_email, inv.id)
    return {"invoice_number": inv.number, "to": (inv.buyer or {}).get("email")}


class RefundBody(BaseModel):
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)  # back to the customer, inclusive of GST
    reason: str = Field(min_length=3, max_length=200)
    allow_negative_balance: bool = False  # default: refuse when the wallet can't cover the credit taken back


@router.post("/payments/{payment_id}/refunds")
def admin_refund_payment(payment_id: str, body: RefundBody, me: Super, db: DB):
    """Refund all or part of a paid Cashfree top-up to the customer's payment method."""
    from app.services.billing import payments_admin, refunds

    r = refunds.create(db, me, payment_id, body.amount, body.reason, body.allow_negative_balance)
    db.commit()
    payments.send_issued_invoices(db)  # the credit note / refund receipt, when Cashfree refunded at once
    return {"refund": refunds.one(db, r), "payment": payments_admin.detail(db, payment_id)}


@router.post("/refunds/{refund_id}/sync")
def admin_refund_sync(refund_id: str, me: Super, db: DB):
    from app.services.billing import payments_admin, refunds

    out = refunds.resync(db, me, refund_id)
    db.commit()
    payments.send_issued_invoices(db)
    r = refunds.get(db, refund_id)
    return {**out, "payment": payments_admin.detail(db, r.payment_id)}


# ------------------------------------------------------------------ referrals (super admins only: wallet credit)


class ReferralDecision(BaseModel):
    note: str | None = Field(default=None, max_length=300)


@router.get("/referrals")
def admin_referrals(_: Super, db: DB, paging: Paging,
                    status: Literal["flagged", "review", "pending", "qualified", "rewarded", "void"] | None = None):
    """Referrals, newest activity first; "flagged" = waiting for review or ended as linked (services/referrals.py)."""
    from app.services import referrals

    return referrals.admin_list(db, status, paging.page, paging.page_size)


@router.post("/referrals/{referral_id}/{decision}")
def admin_referral_decide(referral_id: str, decision: Literal["approve", "reject"], body: ReferralDecision, me: Super,
                          db: DB):
    from app.services import referrals

    return referrals.decide(db, me, referral_id, decision, body.note)


@router.get("/invoices/{invoice_id}.pdf")
def admin_invoice_pdf(invoice_id: str, _: Super, db: DB):
    from fastapi.responses import Response

    from app.services.billing import invoices, payments_admin

    i = payments_admin.invoice(db, invoice_id)
    return Response(invoices.render_pdf(i), media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{invoices.pdf_filename(i)}"'})


# ------------------------------------------------------------------ payments


class CheckoutBody(BaseModel):
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    provider: str | None = Field(None, pattern="^(razorpay|cashfree|stripe)$")
    phone: str | None = Field(None, max_length=20)  # Cashfree needs the payer's mobile


@public.get("/organizations/{organization_id}/billing/payments")
def list_payments(ctx: OrgCtx, db: DB, paging: Paging):
    return payments.list_payments(db, ctx, paging)


@public.get("/organizations/{organization_id}/billing/payments/options")
def payment_options(ctx: OrgCtx, db: DB):
    from app.services.billing.wallet import get_wallet

    w = get_wallet(db, ctx.organization_id)
    db.commit()
    return {"currency": w.currency, **payments.availability(w.currency)}


@public.post("/organizations/{organization_id}/billing/checkout")
def checkout(body: CheckoutBody, ctx: OrgCtx, db: DB):
    p = payments.create_checkout(db, ctx, body.amount, body.provider, body.phone)
    db.commit()
    return {**payments.out(p), "checkout_url": p.checkout_url}


@public.get("/organizations/{organization_id}/billing/payments/{payment_id}")
def payment(payment_id: str, ctx: OrgCtx, db: DB):
    return payments.get_payment(db, ctx, payment_id)


class ConfirmBody(BaseModel):
    """The query parameters Razorpay adds when it sends the customer back (all optional)."""
    razorpay_payment_id: str | None = Field(None, max_length=64)
    razorpay_payment_link_id: str | None = Field(None, max_length=64)
    razorpay_payment_link_reference_id: str | None = Field(None, max_length=64)
    razorpay_payment_link_status: str | None = Field(None, max_length=30)
    razorpay_signature: str | None = Field(None, max_length=128)


@public.post("/organizations/{organization_id}/billing/payments/{payment_id}/confirm")
def confirm_payment(payment_id: str, ctx: OrgCtx, db: DB, body: ConfirmBody | None = None):
    out = payments.confirm(db, ctx, payment_id, body.model_dump(exclude_none=True) if body else None)
    db.commit()
    payments.send_issued_invoices(db)
    return out


def _store(db, provider: str, event_id: str, event_type: str, payload: dict) -> None:
    if not event_id or db.scalar(select(WebhookEvent.id).where(WebhookEvent.provider == provider,
                                                               WebhookEvent.event_id == event_id[:255])):
        return
    w = WebhookEvent(provider=provider, channel="payments", event_id=event_id[:255], event_type=event_type[:60],
                     payload=payload, signature_valid=True)
    db.add(w)
    db.commit()
    from app.tasks.payments import process_payment_webhook
    from app.workers.dispatch import dispatch

    dispatch(process_payment_webhook, w.id)


@public.post("/webhooks/payments/stripe", include_in_schema=False)
async def stripe_webhook(request: Request, db: DB):
    from app.providers.payments import verify_stripe

    if not settings.STRIPE_WEBHOOK_SECRET:
        raise NotFound()
    body = await request.body()
    if not verify_stripe(settings.STRIPE_WEBHOOK_SECRET, request.headers.get("stripe-signature", ""), body):
        raise Unauthorized("Invalid signature", code="INVALID_SIGNATURE")
    try:
        evt = json.loads(body)
    except ValueError:
        return JSONResponse({"error": "invalid json"}, status_code=400)
    _store(db, "stripe", str(evt.get("id", "")), str(evt.get("type", "")), evt)
    return {"received": True}


@public.get("/public/pay/cashfree/{payment_id}", include_in_schema=False)
def cashfree_checkout(payment_id: str, db: DB):
    """Opens Cashfree's standard checkout for a pending order: Cashfree's script takes the payment session id
    (orders have no plain redirect URL). Paid or closed payments go straight back to Billing."""
    from fastapi.responses import RedirectResponse

    page = payments.cashfree_checkout_page(db, payment_id)
    if page is None:
        raise NotFound("Payment not found")
    if page["status"] != "pending":
        return RedirectResponse(page["back"], status_code=303)
    return _cashfree_page(page, 'Cashfree({mode: d.mode}).checkout({paymentSessionId: d.session, redirectTarget: "_self"});',
                          "Opening Cashfree checkout", "Opening the secure Cashfree checkout")


@public.get("/public/pay/cashfree-autopay/{mandate_id}", include_in_schema=False)
def cashfree_autopay_checkout(mandate_id: str, db: DB):
    """Opens Cashfree's subscription checkout, where the customer approves the UPI AutoPay mandate in their UPI app."""
    from fastapi.responses import RedirectResponse

    from app.services.billing import autopay

    page = autopay.checkout_page(db, mandate_id)
    if page is None:
        raise NotFound("Mandate not found")
    if page["status"] != "pending":
        return RedirectResponse(page["back"], status_code=303)
    call = 'Cashfree({mode: d.mode}).subscriptionsCheckout({subsSessionId: d.session, redirectTarget: "_self"});'
    return _cashfree_page(page, call, "Set up UPI AutoPay", "Opening the secure Cashfree page to approve UPI AutoPay")


def _cashfree_page(page: dict, call: str, title: str, opening: str):
    import html
    import secrets

    from fastapi.responses import HTMLResponse

    nonce = secrets.token_urlsafe(16)
    data = html.escape(json.dumps({"session": page["session"], "mode": page["mode"], "back": page["back"]}))
    body = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex">
<title>{title}</title>
<style>body{{font-family:system-ui,sans-serif;display:grid;place-items:center;min-height:90vh;color:#334155}}
a{{color:#4f46e5}}</style></head><body><main id="m" data-pay="{data}"><p>{opening}&hellip;</p>
<p><small>Nothing happening? <a id="back" href="#">Go back to Billing</a></small></p></main>
<script src="https://sdk.cashfree.com/js/v3/cashfree.js"></script>
<script nonce="{nonce}">
var d = JSON.parse(document.getElementById("m").dataset.pay);
document.getElementById("back").href = d.back;
try {{ {call} }}
catch (e) {{ document.querySelector("p").textContent = "The Cashfree checkout could not be opened. Go back and try again."; }}
</script></body></html>"""
    csp = (f"default-src 'self' https://*.cashfree.com; script-src 'nonce-{nonce}' https://sdk.cashfree.com "
           "https://*.cashfree.com; style-src 'unsafe-inline' https:; img-src https: data:; font-src https: data:; "
           "connect-src https:; frame-src https:; form-action https:; base-uri 'none'")
    return HTMLResponse(body, headers={"Content-Security-Policy": csp, "Cache-Control": "no-store",
                                       "Referrer-Policy": "no-referrer"})


@public.post("/webhooks/payments/cashfree", include_in_schema=False)
async def cashfree_webhook(request: Request, db: DB):
    """Signed with the client secret: Base64(HMAC-SHA256(timestamp + raw body)). JSON or form data."""
    from urllib.parse import parse_qs

    from app.providers.payments import verify_cashfree

    if not settings.CASHFREE_CLIENT_SECRET:
        raise NotFound()
    body = await request.body()
    ts = request.headers.get("x-webhook-timestamp", "")
    if not verify_cashfree(settings.CASHFREE_CLIENT_SECRET, ts, request.headers.get("x-webhook-signature", ""), body):
        raise Unauthorized("Invalid signature", code="INVALID_SIGNATURE")
    try:
        evt = json.loads(body)
    except ValueError:
        form = {k: v[-1] for k, v in parse_qs(body.decode("utf-8", "replace")).items()}
        evt = {"type": form.get("type") or "PAYMENT_LINK_EVENT", "data": form}
    if not isinstance(evt, dict):
        return JSONResponse({"error": "invalid payload"}, status_code=400)
    data = evt.get("data") if isinstance(evt.get("data"), dict) else {}
    refund = data.get("refund") if isinstance(data.get("refund"), dict) else {}
    sub = data.get("subscription_details") if isinstance(data.get("subscription_details"), dict) else {}
    ref = (data.get("link_id") or (data.get("order") or {}).get("order_id") or refund.get("refund_id")
           or data.get("payment_id") or data.get("subscription_id") or sub.get("subscription_id"))
    event_id = request.headers.get("x-idempotency-key") or f"{evt.get('type')}:{ref}:{ts}"
    _store(db, "cashfree", event_id, str(evt.get("type", "")), evt)
    return {"received": True}


@public.post("/webhooks/payments/razorpay", include_in_schema=False)
async def razorpay_webhook(request: Request, db: DB):
    from app.providers.payments import verify_razorpay

    if not settings.RAZORPAY_WEBHOOK_SECRET:
        raise NotFound()
    body = await request.body()
    if not verify_razorpay(settings.RAZORPAY_WEBHOOK_SECRET, request.headers.get("x-razorpay-signature", ""), body):
        raise Unauthorized("Invalid signature", code="INVALID_SIGNATURE")
    try:
        evt = json.loads(body)
    except ValueError:
        return JSONResponse({"error": "invalid json"}, status_code=400)
    # Razorpay sends a unique id per delivery in this header; the event body has none.
    event_id = request.headers.get("x-razorpay-event-id") or f"{evt.get('event')}:{evt.get('created_at')}"
    _store(db, "razorpay", event_id, str(evt.get("event", "")), evt)
    return {"received": True}
