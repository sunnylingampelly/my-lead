"""Server-rendered booking pages (hosted link and embed iframe) and the visitor's manage page (cancel / reschedule).

Same approach as hosted lead forms (services/forms/render.py): plain HTML with the forms stylesheet (self-hosted
Inter, Lead Orbit look) plus a small booking stylesheet and one vanilla script (static/booking). Every value is
HTML-escaped; script config is JSON in a non-executable tag. Starter pages show "Powered by Lead Orbit"."""
import hashlib
from functools import lru_cache
from pathlib import Path

from app.core.config import settings
from app.models.booking import Booking, BookingPage
from app.services.booking.service import LOCATION_LABELS, meeting_url
from app.services.forms.render import asset as form_asset
from app.services.forms.render import e, json_for_script

STATIC = Path(__file__).resolve().parents[2] / "static" / "booking"


@lru_cache(maxsize=8)
def asset(name: str) -> tuple[str, str]:
    text = (STATIC / name).read_text(encoding="utf-8")
    return text, hashlib.sha256(text.encode()).hexdigest()[:10]


def _head(title: str, color: str, *, hosted: bool, description: str = "", url: str = "") -> str:
    _, form_v = form_asset("form.css")
    _, css_v = asset("booking.css")
    meta = ""
    if hosted and url:
        meta = (f'<meta name="description" content="{e(description or title)}">'
                f'<meta property="og:type" content="website"><meta property="og:title" content="{e(title)}">'
                f'<meta property="og:description" content="{e(description or title)}">'
                f'<meta property="og:url" content="{e(url)}"><link rel="canonical" href="{e(url)}">')
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<title>{e(title)}</title>{meta}<meta name="robots" content="{"index,follow" if hosted else "noindex"}">'
            f'<link rel="stylesheet" href="/embed/forms-assets/form.css?v={form_v}">'
            f'<link rel="stylesheet" href="/embed/booking-assets/booking.css?v={css_v}">'
            f'<style>:root{{--sc-primary:{e(color)};--sc-bg:#ffffff;--sc-text:#0f172a;--sc-radius:12px;'
            f"--sc-btn:{e(color)};--sc-btn-text:#ffffff;"
            "--sc-font:'Inter',system-ui,-apple-system,'Segoe UI',Roboto,sans-serif;--sc-maxw:860px}</style></head>")


def _brand(branding: bool) -> str:
    return (f'<p class="sc-brand"><a href="{e(settings.FRONTEND_URL)}" target="_blank" rel="noopener">'
            f'Powered by {e(settings.APP_NAME)}</a></p>' if branding else "")


def _script(config: dict) -> str:
    _, js_v = asset("booking.js")
    return (f'<script type="application/json" id="bk-config">{json_for_script(config)}</script>'
            f'<script src="/embed/booking-assets/booking.js?v={js_v}" defer></script>')


def _details(page: BookingPage, business: str, host_names: list[str]) -> str:
    where = LOCATION_LABELS.get(page.location_type, "Meeting")
    if page.location_type == "in_person" and page.location_value:
        where = f"{where}: {page.location_value}"
    hosts = f'<li class="bk-meta-host">{e(", ".join(host_names))}</li>' if host_names else ""
    if page.price:
        hosts += f'<li class="bk-meta-price">₹{float(page.price):,.2f}, paid by UPI after booking</li>'
    desc = f'<p class="sc-desc bk-desc" dir="auto">{e(page.description)}</p>' if page.description else ""
    return (f'<aside class="bk-info"><p class="bk-business">{e(business)}</p>'
            f'<h1 class="sc-title" dir="auto">{e(page.name)}</h1>'
            f'<ul class="bk-meta"><li class="bk-meta-time">{int(page.duration_minutes)} min</li>'
            f'<li class="bk-meta-where">{e(where)}</li>{hosts}</ul>{desc}</aside>')


def _questions(page: BookingPage) -> str:
    q = page.questions or {}

    def field(fid: str, label: str, control: str, required: bool) -> str:
        star = '<span class="sc-req" aria-hidden="true"> *</span>' if required else ""
        return (f'<div class="sc-field" data-field="{e(fid)}"><label class="sc-label" for="f_{e(fid)}">{e(label)}'
                f'{star}</label><div class="sc-control">{control}</div><p class="sc-error" id="e_{e(fid)}"></p></div>')

    def attrs(fid: str, required: bool) -> str:
        return (f'id="f_{e(fid)}" name="{e(fid)}" aria-describedby="e_{e(fid)}" dir="auto"'
                + (' required aria-required="true"' if required else ""))

    out = [field("name", "Your name", f'<input type="text" autocomplete="name" maxlength="160" {attrs("name", True)}>',
                 True)]
    em_req = q.get("email", "required") == "required"
    out.append(field("email", "Email", f'<input type="email" autocomplete="email" maxlength="320" '
                                       f'{attrs("email", em_req)}>', em_req))
    if q.get("phone", "optional") != "hidden":
        ph_req = q.get("phone") == "required"
        out.append(field("phone", "Phone", f'<input type="tel" inputmode="tel" autocomplete="tel" maxlength="40" '
                                           f'{attrs("phone", ph_req)}>', ph_req))
    for c in q.get("custom") or []:
        fid, req = f"q_{c['id']}", bool(c.get("required"))
        if c["type"] == "textarea":
            ctl = f'<textarea rows="3" maxlength="5000" {attrs(fid, req)}></textarea>'
        elif c["type"] == "select":
            opts = "".join(f'<option value="{e(o)}">{e(o)}</option>' for o in c.get("options") or [])
            ctl = f'<select {attrs(fid, req)}><option value="">Select…</option>{opts}</select>'
        else:
            ctl = f'<input type="text" maxlength="500" {attrs(fid, req)}>'
        out.append(field(fid, c["label"], ctl, req))
    mc = q.get("marketing_consent") or {}
    if mc.get("enabled") and mc.get("text"):  # optional and never pre-ticked
        out.append(f'<div class="sc-field" data-field="marketing_consent"><div class="sc-consent">'
                   f'<input type="checkbox" id="f_marketing_consent" name="marketing_consent" value="true">'
                   f'<label for="f_marketing_consent" dir="auto">{e(mc["text"])}</label></div></div>')
    return "".join(out)


def _notice(privacy: dict | None) -> str:
    if not privacy or not (privacy.get("text") or privacy.get("url")):
        return ""
    a = (f' <a href="{e(privacy["url"])}" target="_blank" rel="noopener noreferrer">Privacy notice</a>'
         if privacy.get("url") else "")
    return f'<p class="sc-consent-text sc-privacy" dir="auto">{e(privacy.get("text"))}{a}</p>'


def page_html(page: BookingPage, *, business: str, host_names: list[str], branding: bool, hosted: bool,
              render_token: str, default_country: str | None, iid: str = "", privacy: dict | None = None) -> str:
    url = f"{settings.BACKEND_PUBLIC_URL.rstrip('/')}/embed/book/{page.slug}"
    q = page.questions or {}
    config = {"mode": "book", "public_id": page.public_id, "api": f"{settings.API_V1_PREFIX}/public/booking",
              "token": render_token, "iid": iid, "hosted": hosted, "max_days_ahead": page.max_days_ahead,
              "duration": page.duration_minutes, "default_country": default_country,
              "custom": [{"id": c["id"], "required": bool(c.get("required"))} for c in q.get("custom") or []],
              "email_required": q.get("email", "required") == "required",
              "phone_required": q.get("phone") == "required", "phone_shown": q.get("phone", "optional") != "hidden"}
    body_cls = "sc-hosted" if hosted else "sc-embedded"
    return (
        _head(page.name, page.color, hosted=hosted, description=page.description or "", url=url)
        + f'<body class="{body_cls} sc-theme-light"><main class="sc-wrap"><div class="sc-form bk-card">'
        + _details(page, business, host_names)
        + '<section class="bk-main">'
        # Step 1: date and time.
        + '<div class="bk-step" data-step="pick"><h2 class="bk-h">Select a date and time</h2>'
          '<div class="bk-cal" id="bk-cal" aria-live="polite"></div>'
          '<div class="bk-tz"><label class="sc-label" for="bk-tz">Time zone</label>'
          '<div class="sc-control"><select id="bk-tz"></select></div></div>'
          '<div class="bk-slots" id="bk-slots" aria-live="polite"></div></div>'
        # Step 2: details.
        + '<form class="bk-step" data-step="details" id="bk-form" novalidate hidden>'
          '<button type="button" class="bk-back" id="bk-back">← Back</button>'
          '<h2 class="bk-h">Your details</h2><p class="bk-chosen" id="bk-chosen"></p>'
          '<div class="sc-summary" id="sc-summary" role="alert" aria-live="assertive"></div>'
        + _questions(page)
        + '<div class="sc-hp" aria-hidden="true"><label for="bk_website">Leave this field empty</label>'
          '<input type="text" id="bk_website" name="bk_website" tabindex="-1" autocomplete="off"></div>'
        + _notice(privacy)
        + '<div class="sc-actions"><button type="submit" class="sc-btn sc-submit" id="bk-submit">'
          'Confirm booking</button></div>'
          '<p class="sc-status" id="sc-status" role="status" aria-live="polite"></p></form>'
        # Step 3: done.
        + '<div class="bk-step bk-done" data-step="done" hidden tabindex="-1">'
          '<div class="sc-message-icon" aria-hidden="true">✓</div><h2 class="bk-h">You\'re booked</h2>'
          '<p class="bk-when" id="bk-done-when"></p><p class="bk-msg" id="bk-done-msg" dir="auto"></p>'
          '<p class="bk-pay" id="bk-done-pay" hidden></p>'
          '<p class="bk-cal-links" id="bk-done-links"></p></div>'
        + '</section></div>' + _brand(branding) + '</main>' + _script(config) + '</body></html>')


def manage_html(page: BookingPage, b: Booking, *, business: str, branding: bool, payment: dict | None = None) -> str:
    open_ = b.status == "confirmed"
    extra = ""
    if open_ and meeting_url(b):
        extra += (f'<p class="bk-meet">Video call: <a href="{e(meeting_url(b))}" target="_blank" '
                  f'rel="noopener noreferrer">Join with {e(LOCATION_LABELS.get(page.location_type, "the call"))}'
                  '</a></p>')
    if open_ and payment:
        amount = f"₹{payment['amount']:,.2f}"
        if payment["status"] == "pending":
            extra += (f'<p class="bk-pay">Payment due: {e(amount)}. <a class="sc-btn bk-pay-btn" '
                      f'href="{e(payment["url"])}">Pay now by UPI</a></p>')
        elif payment["status"] in ("claimed", "paid"):
            extra += (f'<p class="bk-pay">Payment of {e(amount)}: '
                      f'{"received, thank you" if payment["status"] == "paid" else "reported, being checked"}.</p>')
    config = {"mode": "manage", "public_id": page.public_id, "api": f"{settings.API_V1_PREFIX}/public/booking",
              "manage_token": b.manage_token, "start": b.start_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
              "timezone": b.visitor_timezone or "UTC", "status": b.status, "open": open_ and page.enabled,
              "max_days_ahead": page.max_days_ahead, "duration": page.duration_minutes, "hosted": True, "iid": ""}
    status_text = {"cancelled": "This booking was cancelled.", "rescheduled": "This booking was moved to a new time. "
                   "Use the link in your latest email.", "completed": "This booking has taken place.",
                   "no_show": "This booking has passed."}.get(b.status, "")
    actions = ('<div class="sc-actions bk-manage-actions"><button type="button" class="sc-btn sc-btn-secondary" '
               'id="bk-show-cancel">Cancel booking</button><button type="button" class="sc-btn" '
               'id="bk-show-reschedule">Reschedule</button></div>'
               '<form id="bk-cancel-form" hidden novalidate><div class="sc-field"><label class="sc-label" '
               'for="bk-reason">Reason (optional)</label><div class="sc-control"><textarea id="bk-reason" rows="3" '
               'maxlength="500"></textarea></div></div><div class="sc-actions"><button type="submit" '
               'class="sc-btn" id="bk-cancel-confirm">Yes, cancel it</button></div></form>'
               '<div id="bk-resched" hidden><h2 class="bk-h">Pick a new time</h2><div class="bk-cal" id="bk-cal">'
               '</div><div class="bk-tz"><label class="sc-label" for="bk-tz">Time zone</label><div class="sc-control">'
               '<select id="bk-tz"></select></div></div><div class="bk-slots" id="bk-slots"></div></div>'
               if open_ and page.enabled else "")
    return (
        _head(f"Your booking: {page.name}", page.color, hosted=False)
        + '<body class="sc-hosted sc-theme-light"><main class="sc-wrap"><div class="sc-form bk-card bk-manage">'
        + _details(page, business, [])
        + '<section class="bk-main"><h2 class="bk-h">Your booking</h2>'
          f'<p class="bk-when" id="bk-current">{e(b.start_at.strftime("%Y-%m-%d %H:%M UTC"))}</p>'
          f'<p class="bk-status" id="bk-status">{e(status_text)}</p>' + extra +
          '<p class="sc-status" id="sc-status" role="status" aria-live="polite"></p>'
        + actions + '</section></div>' + _brand(branding) + '</main>' + _script(config) + '</body></html>')
