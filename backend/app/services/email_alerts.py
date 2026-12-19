"""Owner email alerts: the important in-app notifications (a lead assigned to you, a hot lead, a missed response
time, a task due, a chat handed to a person, a low or empty wallet, a failed Pro renewal) also go out by email, so
people who are not in the app don't miss leads or money problems.

How it works
* `notify()` calls `queue()` for every notification. Only the types in ALERT_TYPES are emailed; trivial ones
  (campaign sent, import finished, role changed, new chat message in an open conversation...) stay in the bell.
  Form submissions are not here: each form already has its own "email me" setting (forms/submit.py).
* Nothing is sent before the database commit: queued alerts are delivered from the session's after_commit hook,
  and dropped on rollback (or when their savepoint was rolled back), so an email never describes something that
  didn't happen. Delivery uses its own short session; any failure is logged and never reaches the request.
* Who gets it: an active, not deleted user with a verified email address who is still a member of the
  notification's organization, and who hasn't turned the alert's category off (Account > Email alerts; every
  category is on by default, stored in users.email_alert_prefs).
* Floods: at most one email per user per alert target (type + link, e.g. one per lead, task or chat) every
  EMAIL_ALERT_THROTTLE_MINUTES, and at most EMAIL_ALERT_MAX_PER_HOUR emails per user and alert type, whatever the
  targets (a bulk rescore that makes 500 leads hot sends a handful of emails; the bell still lists them all).
  The bookkeeping is the email_alert_sends table, claimed atomically so parallel workers can't both send.
* Web push: the same alerts also go to the user's subscribed devices (app.services.web_push) when push is
  configured, with separate per-category switches (users.push_alert_prefs, all on by default). Email and push share
  the recipient rules and the throttle above (one claim covers both channels), but not the verified-email rule.
"""
import hashlib
from dataclasses import dataclass
from datetime import timedelta
from html import escape

from sqlalchemy import event, func, inspect, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.logging import get_logger
from app.models import Application, Organization, OrganizationMember, User
from app.models.notification import EmailAlertSend, Notification
from app.services import mail_templates as mt
from app.services import web_push
from app.services.agency import brand as brand_links
from app.services.notifications import enqueue_system_email
from app.utils.time import local_text, utcnow

log = get_logger(__name__)

# key -> (label, description), in the order the settings page shows them.
CATEGORIES: dict[str, tuple[str, str]] = {
    "leads": ("Leads", "A lead is assigned to you or comes in from a lead source, becomes hot, is waiting too long "
                       "for a first response, books, cancels or reschedules an appointment with you, waits for you in "
                       "a video meeting, or replies to an email."),
    "deals": ("Deals & payments", "A deal is given to you or won, a buyer opens, accepts or declines a quote, a "
                                  "payment is reported, a deal goes quiet, or meeting notes are ready."),
    "tasks": ("Tasks & mentions", "A task is assigned to you, is due soon or is overdue, or someone mentions you."),
    "chat": ("Live chat", "A website visitor asks for a person, a chat or an email conversation is assigned to you, "
                          "or a visitor leaves a message while nobody is online."),
    "privacy": ("Privacy requests", "Someone asks to see, correct or erase their data, withdraws consent or raises a "
                                    "grievance from your Manage my data page (people who handle privacy requests)."),
    "billing": ("Billing", "Your wallet runs low or empty, a chatbot reaches its monthly spend cap, a Pro renewal or "
                         "an AutoPay debit fails, or a paid number can't be renewed."),
    "system": ("Problems", "Something stopped working and needs you: a campaign or import failed, a mailbox, webhook "
                           "or integration was turned off, or an AI agent failed."),
}

# notification type -> (category, button label)
ALERT_TYPES: dict[str, tuple[str, str]] = {
    "crm_lead_assigned": ("leads", "View lead"),
    "lead_received": ("leads", "View lead"),
    "meeting_guest_waiting": ("leads", "Join meeting"),
    "meeting_missed": ("leads", "View meeting"),
    "crm_deal_assigned": ("deals", "Open deal"),
    "crm_deal_won": ("deals", "Open deal"),
    "crm_deal_rotting": ("deals", "Open deal"),
    "quote_viewed": ("deals", "Open deal"),
    "quote_accepted": ("deals", "Open deal"),
    "quote_declined": ("deals", "Open deal"),
    "payment_reported": ("deals", "Check payment"),
    "meeting_notes_ready": ("deals", "Read notes"),
    "crm_mention": ("tasks", "Open"),
    "autopay_failed": ("billing", "Review billing"),
    "receptionist_unpaid": ("billing", "Add credit"),
    "campaign_failed": ("system", "Open campaign"),
    "import_failed": ("system", "Open import"),
    "outreach_mailbox_paused": ("system", "Fix mailbox"),
    "webhook_disabled": ("system", "Fix webhook"),
    "integration_disconnected": ("system", "Reconnect"),
    "ai_agent_failed": ("system", "Open agent"),
    "crm_hot_lead": ("leads", "View lead"),
    "crm_sla_breached": ("leads", "Respond now"),
    "crm_sla_escalated": ("leads", "Open lead"),
    "lead_source_pull_paused": ("leads", "Fix lead source"),
    "email_reply": ("leads", "Open reply"),
    "booking_created": ("leads", "View booking"),
    "booking_cancelled": ("leads", "View booking"),
    "booking_rescheduled": ("leads", "View booking"),
    "calendar_disconnected": ("leads", "Reconnect calendar"),
    "crm_task_assigned": ("tasks", "Open task"),
    "crm_task_due": ("tasks", "Open task"),
    "crm_task_overdue": ("tasks", "Open task"),
    "chat_handoff": ("chat", "Open chat"),
    "chat_assigned": ("chat", "Open chat"),
    "email_thread_assigned": ("chat", "Open conversation"),
    "chat_offline_message": ("chat", "Open chat"),
    "privacy_request": ("privacy", "Open request"),
    "privacy_request_due": ("privacy", "Open request"),
    "privacy_breach": ("privacy", "Open breach"),
    "low_balance": ("billing", "Add credit"),
    "wallet_empty": ("billing", "Add credit"),
    "wallet_runway": ("billing", "Add credit"),
    "chat_wallet_empty": ("billing", "Add credit"),
    "chat_spend_cap": ("billing", "Review chatbot"),
    "ai_wallet_empty": ("billing", "Add credit"),
    "prospects_wallet_empty": ("billing", "Add credit"),
    "plan_past_due": ("billing", "Add credit"),
    "plan_expired": ("billing", "Review billing"),
    "client_budget_alert": ("billing", "Review budget"),
    "client_budget_reached": ("billing", "Review budget"),
}

_PENDING = "email_alerts_pending"


# ------------------------------------------------------------------ preferences


def preferences(user: User) -> dict[str, bool]:
    saved = user.email_alert_prefs or {}
    return {k: bool(saved.get(k, True)) for k in CATEGORIES}


def set_preferences(user: User, changes: dict[str, bool]) -> dict[str, bool]:
    """Apply a partial update; unknown categories are rejected by the API schema."""
    merged = {**preferences(user), **{k: bool(v) for k, v in changes.items() if k in CATEGORIES}}
    user.email_alert_prefs = merged  # a new dict, so SQLAlchemy sees the change
    return merged


def push_preferences(user: User) -> dict[str, bool]:
    saved = user.push_alert_prefs or {}
    return {k: bool(saved.get(k, True)) for k in CATEGORIES}


def set_push_preferences(user: User, changes: dict[str, bool]) -> dict[str, bool]:
    merged = {**push_preferences(user), **{k: bool(v) for k, v in changes.items() if k in CATEGORIES}}
    user.push_alert_prefs = merged
    return merged


# ------------------------------------------------------------------ queueing (inside the request's transaction)


@dataclass(frozen=True)
class _Alert:
    id: str
    user_id: str
    type: str
    title: str
    body: str | None
    link: str | None
    organization_id: str | None
    application_id: str | None


def queue(db: Session, n: Notification) -> None:
    """Remember an emailable notification; it is delivered after the session commits."""
    if n.type not in ALERT_TYPES or not (settings.EMAIL_ALERTS_ENABLED or web_push.configured()):
        return
    pending = db.info.get(_PENDING)
    if pending is None:
        pending = db.info[_PENDING] = []
        event.listen(db, "after_commit", _after_commit)
        event.listen(db, "after_rollback", _after_rollback)
    pending.append(n)


def _after_rollback(session: Session) -> None:
    # Notifications added in the rolled-back (sub)transaction were expunged; the rest are still to be committed.
    session.info[_PENDING] = [n for n in session.info.get(_PENDING) or [] if n in session]


def _after_commit(session: Session) -> None:
    items, session.info[_PENDING] = session.info.get(_PENDING) or [], []
    try:
        # A notification added inside a savepoint that was rolled back is no longer persistent: skip it.
        alerts = [_Alert(n.id, n.user_id, n.type, n.title, n.body, n.link, n.organization_id, n.application_id)
                  for n in items if inspect(n).persistent]
        if alerts:
            deliver(session.get_bind(), alerts)
    except Exception:  # noqa: BLE001 - an alert email must never break the request that committed
        log.exception("email_alerts_failed")


# ------------------------------------------------------------------ delivery (after commit, own session)


def _alert_key(a: _Alert) -> str:
    return hashlib.sha256(f"{a.type}|{a.link or ''}".encode()).hexdigest()


def _claim(s: Session, a: _Alert) -> bool:
    """Reserve the right to email this alert now; False when throttled. Commits."""
    now = utcnow()
    hour_count = s.scalar(select(func.count()).select_from(EmailAlertSend).where(
        EmailAlertSend.user_id == a.user_id, EmailAlertSend.type == a.type,
        EmailAlertSend.sent_at > now - timedelta(hours=1))) or 0
    if hour_count >= settings.EMAIL_ALERT_MAX_PER_HOUR:
        return False
    key = _alert_key(a)
    try:
        with s.begin_nested():
            s.add(EmailAlertSend(user_id=a.user_id, alert_key=key, type=a.type, sent_at=now))
        claimed = True
    except IntegrityError:
        cutoff = now - timedelta(minutes=settings.EMAIL_ALERT_THROTTLE_MINUTES)
        claimed = s.execute(update(EmailAlertSend).where(
            EmailAlertSend.user_id == a.user_id, EmailAlertSend.alert_key == key, EmailAlertSend.sent_at <= cutoff)
            .values(sent_at=now, type=a.type)).rowcount == 1
    s.commit()
    return claimed


def deliver(bind, alerts: list[_Alert]) -> int:
    """Email (and push) each alert to its user if they want it and it isn't throttled. Returns the number of emails
    queued."""
    sent = 0
    with Session(bind=bind, expire_on_commit=False) as s:
        user_ids = {a.user_id for a in alerts}
        users = {u.id: u for u in s.scalars(select(User).where(User.id.in_(user_ids)))}
        push_users = web_push.users_with_subscriptions(s, user_ids) if web_push.configured() else set()
        for a in alerts:
            u = users.get(a.user_id)
            if u is None or not u.is_active or u.deleted_at is not None:
                continue
            category, cta_label = ALERT_TYPES[a.type]
            want_email = (settings.EMAIL_ALERTS_ENABLED and u.email_verified_at is not None and bool(u.email)
                          and preferences(u).get(category, True))
            want_push = u.id in push_users and push_preferences(u).get(category, True)
            if not (want_email or want_push):
                continue
            org = s.get(Organization, a.organization_id) if a.organization_id else None
            if a.organization_id and (org is None or not s.scalar(select(OrganizationMember.id).where(
                    OrganizationMember.organization_id == a.organization_id,
                    OrganizationMember.user_id == u.id))):
                continue
            app = s.get(Application, a.application_id) if a.application_id else None
            if not _claim(s, a):
                log.info("email_alert_throttled", type=a.type)
                continue
            if want_push:
                body = a.body or (org.name if org else None)
                web_push.enqueue(u.id, web_push.alert_payload(a.title, body, a.link, tag=_alert_key(a)[:32],
                                                              type_=a.type))
            if not want_email:
                continue
            with mt.branded(org.id if org else None):
                email = alert_email(u.full_name, a.title, a.body, category, cta_label, a.link,
                                    org_name=org.name if org else None, app_name=app.name if app else None,
                                    tz_name=(app.timezone if app else None) or "Asia/Kolkata",
                                    organization_id=org.id if org else None)
                queued = enqueue_system_email(f"alert_{a.type}", u.email, u.full_name, email,
                                              idempotency_key=f"alert:{a.id}")
            if queued:
                sent += 1
    return sent


def alert_email(full_name: str | None, title: str, body: str | None, category: str, cta_label: str,
                link: str | None, *, org_name: str | None = None, app_name: str | None = None,
                tz_name: str | None = None, organization_id: str | None = None) -> mt.RenderedEmail:
    app = mt.product_name()
    base = brand_links.frontend_base(organization_id)
    url = f"{base}{link}" if link and link.startswith("/") else base
    manage = f"{base}/account#email-alerts"
    label = CATEGORIES[category][0]
    rows = [(k, v) for k, v in (("Organization", org_name), ("Workspace", app_name),
                                ("When", local_text(utcnow(), tz_name) if tz_name else mt._when())) if v]
    html_body = (mt.p(f"Hi {escape(mt._first(full_name))},") + (mt.p(escape(body)) if body else "")
                 + mt.details_table(rows))
    manage_html = (f'<p style="margin:22px 0 0;font-family:{mt.FONT};font-size:12px;line-height:18px;color:{mt.MUTED}">'
                   f"You get this email because {escape(label)} alerts are on. "
                   f'<a href="{escape(manage, quote=True)}" style="color:{mt.BRAND}">Change your email alerts</a>.</p>')
    return mt.RenderedEmail(
        subject=title[:200],
        html=mt.render(title=title, body_html=html_body, cta=(cta_label, url), show_link=False,
                       preheader=body or f"{title}. Open {app} to follow up.", after_html=manage_html),
        text=mt._text(f"Hi {mt._first(full_name)},", title, body or "",
                      "\n".join(f"{k}: {v}" for k, v in rows), f"{cta_label}: {url}",
                      f"You get this email because {label} alerts are on. Change your email alerts: {manage}"))
