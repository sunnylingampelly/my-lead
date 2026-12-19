"""Platform (system) emails: one responsive, email-client-safe design for every message Lead Orbit sends.

Rules every template follows
* Tables and inline styles only (Gmail, Outlook and Apple Mail strip <style> blocks in places); a small <style>
  block adds mobile padding and dark-mode hints where supported.
* No remote images: the logo is drawn with HTML, so it shows even when images are blocked. Inter and the serif
  accent load from Google Fonts where the mail app allows it, with system fonts as the fallback.
* The header is the brand gradient (solid indigo in Outlook), matching the Lead Orbit app and website.
* A hidden preheader (the grey preview line in the inbox) and a plain-text part for every email.
* Every interpolated value is HTML-escaped.

`_layout(title, body_html, cta_label, cta_url, footer)` is the shared building block other modules use (invoices,
form notifications, AI Team reports...); `render()` is the full version with codes, details and notes."""
import contextvars
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from html import escape

from app.core.config import settings
from app.utils.time import utcnow

BRAND = "#4f46e5"
BRAND_DARK = "#4338ca"
VIOLET = "#7c3aed"
GRADIENT = f"linear-gradient(135deg,{BRAND} 0%,#6d28d9 100%)"
INK = "#0f172a"
TEXT = "#334155"
MUTED = "#64748b"
LINE = "#e8ebf2"
SOFT = "#f7f8fc"
TINT = "#f3f1ff"
CANVAS = "#eef0f7"
FONT = "Inter,-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"
SERIF = "'Instrument Serif',Georgia,'Times New Roman',serif"
MONO = "'SFMono-Regular',Consolas,'Liberation Mono',Menlo,monospace"


@dataclass(frozen=True)
class RenderedEmail:
    subject: str
    html: str
    text: str


# ------------------------------------------------------------------ white label (agencies)

# The agency brand for emails being rendered and queued now: {"name", "color", "support_email"}; {} forces Lead Orbit.
# Unset: the brand of the agency whose own address the current request came in on (core/host_org.py), if any.
_mail_brand: contextvars.ContextVar[dict | None] = contextvars.ContextVar("mail_brand", default=None)


def current_brand() -> dict | None:
    explicit = _mail_brand.get()
    if explicit is not None:
        return explicit or None
    from app.core import host_org

    return host_org.org_brand(host_org.current.get())


@contextmanager
def branded(organization_id: str | None):
    """Emails rendered and queued inside carry the organization's brand when it has white label (an agency on the
    Agency plan with a brand profile): its name, colour and support email instead of Lead Orbit's."""
    from app.core import host_org

    token = _mail_brand.set(host_org.org_brand(organization_id) or {})
    try:
        yield
    finally:
        _mail_brand.reset(token)


def product_name() -> str:
    """What the product is called in an email: the agency's name on white label, else Lead Orbit."""
    agency = current_brand()
    return agency["name"] if agency is not None else settings.APP_NAME


def _rebrand(html: str, b: dict) -> str:
    """Lead Orbit's indigo and violet become the agency's colour."""
    color = b.get("color") or BRAND
    for c in (BRAND, BRAND_DARK, "#6d28d9", VIOLET):
        html = html.replace(c, color)
    return html


# ------------------------------------------------------------------ building blocks


def _support() -> str:
    return settings.SUPPORT_EMAIL or settings.SYSTEM_EMAIL_REPLY_TO or settings.SYSTEM_EMAIL_FROM_ADDRESS


def _when(at: datetime | None = None) -> str:
    return (at or utcnow()).strftime("%d %b %Y, %H:%M UTC").lstrip("0")


def _mark(brand: str, *, on_dark: bool = True) -> str:
    """The logo, then the name. Lead Orbit's own emails show its logo mark (frontend/public/icons/logo-mark.png);
    a business's or agency's show a rounded tile with its initials: on the gradient header white with indigo letters,
    elsewhere indigo with white letters. Pure HTML, so it shows with images off."""
    initials = "".join(w[0] for w in brand.split()[:2]).upper() or "L"
    tile_bg, tile_fg, name_fg = ("#ffffff", BRAND, "#ffffff") if on_dark else (BRAND, "#ffffff", INK)
    if brand == settings.APP_NAME:
        # Lead Orbit's own logo mark (the alt text and the violet cell stand in when images are off).
        src = f"{settings.website_url.rstrip('/')}/icons/logo-mark.png"
        tile = (f'<td width="34" height="34" align="center" valign="middle" bgcolor="#593af0" '
                f'style="width:34px;height:34px;border-radius:10px;background:#593af0;color:#ffffff;font-family:{FONT};'
                f'font-size:13px;font-weight:800;line-height:34px"><img src="{escape(src, quote=True)}" width="34" '
                f'height="34" alt="LO" style="display:block;width:34px;height:34px;border:0;border-radius:10px"></td>')
    else:
        tile = (f'<td width="34" height="34" align="center" valign="middle" bgcolor="{tile_bg}" '
                f'style="width:34px;height:34px;border-radius:10px;background:{tile_bg};color:{tile_fg};'
                f'font-family:{FONT};font-size:13px;font-weight:800;letter-spacing:.3px;line-height:34px">'
                f'{escape(initials)}</td>')
    return (f'<table role="presentation" cellpadding="0" cellspacing="0" border="0"><tr>{tile}'
            f'<td style="padding-left:10px;font-family:{FONT};font-size:16px;font-weight:700;color:{name_fg};'
            f'letter-spacing:-.2px">{escape(brand)}</td></tr></table>')


def button(label: str, url: str) -> str:
    """A 'bulletproof' button: a table cell with a background colour (gradient where supported, solid indigo in
    Outlook), so it renders everywhere."""
    return (f'<table role="presentation" cellpadding="0" cellspacing="0" border="0" style="margin:30px 0 6px">'
            f'<tr><td align="center" bgcolor="{BRAND}" style="border-radius:12px;background:{BRAND};'
            f'background-image:{GRADIENT};box-shadow:0 8px 20px -8px rgba(79,70,229,.55)">'
            f'<a href="{escape(url, quote=True)}" target="_blank" style="display:inline-block;padding:15px 30px;'
            f'font-family:{FONT};font-size:15px;font-weight:600;color:#ffffff;text-decoration:none;letter-spacing:-.1px;'
            f'border-radius:12px">{escape(label)}&nbsp;&nbsp;&rarr;</a></td></tr></table>')


def code_box(code: str, caption: str) -> str:
    """A one-time code: each character in its own tile, easy to read and to type."""
    tiles = "".join(
        f'<td align="center" valign="middle" style="padding:0 4px"><div class="digit" style="width:44px;height:56px;'
        f'border-radius:12px;background:#ffffff;border:1px solid #ddd8fe;box-shadow:0 1px 2px rgba(15,23,42,.05);'
        f'font-family:{MONO};font-size:28px;font-weight:700;line-height:56px;color:{INK};text-align:center">'
        f'{escape(ch)}</div></td>' for ch in code)
    return (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:26px 0">'
            f'<tr><td align="center" bgcolor="{TINT}" style="background:{TINT};border-radius:16px;padding:24px 10px">'
            f'<div style="font-family:{FONT};font-size:11px;font-weight:700;text-transform:uppercase;'
            f'letter-spacing:1.6px;color:{BRAND_DARK};margin-bottom:14px">{escape(caption)}</div>'
            f'<table role="presentation" cellpadding="0" cellspacing="0" border="0"><tr>{tiles}</tr></table>'
            f'</td></tr></table>')


def details_table(rows: list[tuple[str, str]]) -> str:
    """Label / value pairs on a soft rounded panel."""
    last = len(rows) - 1
    cells = "".join(
        f'<tr><td style="padding:12px 18px;{"" if i == last else f"border-bottom:1px solid {LINE};"}font-family:{FONT};'
        f'font-size:13px;color:{MUTED};width:38%;vertical-align:top">{escape(k)}</td>'
        f'<td style="padding:12px 18px;{"" if i == last else f"border-bottom:1px solid {LINE};"}font-family:{FONT};'
        f'font-size:13px;color:{INK};font-weight:600;vertical-align:top;word-break:break-word">{escape(v)}</td></tr>'
        for i, (k, v) in enumerate(rows))
    return (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" bgcolor="{SOFT}" '
            f'style="margin:22px 0 6px;background:{SOFT};border:1px solid {LINE};border-radius:14px;'
            f'border-collapse:separate">{cells}</table>')


def note_box(html: str, tone: str = "info") -> str:
    """A callout with a coloured accent bar on the left."""
    bg, bar, color = {"info": (TINT, BRAND, "#3730a3"), "warning": ("#fffbeb", "#f59e0b", "#78350f"),
                      "success": ("#ecfdf5", "#10b981", "#065f46")}[tone]
    return (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:26px 0 0">'
            f'<tr><td width="4" bgcolor="{bar}" style="width:4px;background:{bar};border-radius:4px 0 0 4px;'
            f'font-size:0;line-height:0">&nbsp;</td>'
            f'<td bgcolor="{bg}" style="background:{bg};border-radius:0 12px 12px 0;padding:15px 18px;'
            f'font-family:{FONT};font-size:13px;line-height:21px;color:{color}">{html}</td></tr></table>')


def amount_hero(label: str, amount: str, caption: str = "", badge: str = "") -> str:
    """A receipt's headline: the amount, big, on a soft card, with an optional 'Paid' badge and a caption."""
    pill = (f'<table role="presentation" cellpadding="0" cellspacing="0" border="0" align="center" '
            f'style="margin:0 auto 14px"><tr><td bgcolor="#d1fae5" style="background:#d1fae5;border-radius:999px;'
            f'padding:5px 13px;font-family:{FONT};font-size:12px;font-weight:700;color:#065f46;letter-spacing:.2px">'
            f'&#10003;&nbsp;{escape(badge)}</td></tr></table>' if badge else "")
    cap = (f'<div style="margin-top:8px;font-family:{FONT};font-size:13px;color:{MUTED}">{escape(caption)}</div>'
           if caption else "")
    return (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:6px 0 26px">'
            f'<tr><td align="center" bgcolor="{SOFT}" style="background:{SOFT};border:1px solid {LINE};border-radius:18px;'
            f'padding:30px 16px">{pill}<div style="font-family:{FONT};font-size:11px;font-weight:700;'
            f'text-transform:uppercase;letter-spacing:1.6px;color:{MUTED}">{escape(label)}</div>'
            f'<div style="margin-top:6px;font-family:{FONT};font-size:40px;line-height:46px;font-weight:800;color:{INK};'
            f'letter-spacing:-1px">{escape(amount)}</div>{cap}</td></tr></table>')


def line_items(rows: list[tuple[str, str]], total: tuple[str, str], heading: str = "") -> str:
    """A small bill: one line per charge, then a bold total row."""
    head = (f'<tr><td colspan="2" style="padding:0 0 10px;font-family:{FONT};font-size:11px;font-weight:700;'
            f'text-transform:uppercase;letter-spacing:1.4px;color:{MUTED}">{escape(heading)}</td></tr>' if heading else "")
    body = "".join(
        f'<tr><td style="padding:10px 0;border-bottom:1px solid {LINE};font-family:{FONT};font-size:14px;color:{TEXT}">'
        f'{escape(k)}</td><td align="right" style="padding:10px 0;border-bottom:1px solid {LINE};font-family:{FONT};'
        f'font-size:14px;color:{INK};white-space:nowrap">{escape(v)}</td></tr>' for k, v in rows)
    tot = (f'<tr><td style="padding:14px 0 2px;font-family:{FONT};font-size:15px;font-weight:700;color:{INK}">'
           f'{escape(total[0])}</td><td align="right" style="padding:14px 0 2px;font-family:{FONT};font-size:17px;'
           f'font-weight:800;color:{BRAND};white-space:nowrap;letter-spacing:-.2px">{escape(total[1])}</td></tr>')
    return (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" '
            f'style="margin:22px 0 8px">{head}{body}{tot}</table>')


def section_title(text: str) -> str:
    return (f'<div style="margin:30px 0 0;font-family:{FONT};font-size:11px;font-weight:700;text-transform:uppercase;'
            f'letter-spacing:1.4px;color:{MUTED}">{escape(text)}</div>')


def steps_list(steps: list[tuple[str, str]]) -> str:
    rows = "".join(
        f'<tr><td width="44" valign="top" style="padding:12px 0"><div style="width:30px;height:30px;border-radius:10px;'
        f'background:{BRAND};background-image:{GRADIENT};color:#ffffff;font-family:{FONT};font-size:13px;'
        f'font-weight:700;line-height:30px;text-align:center">{i}</div></td><td valign="top" style="padding:12px 0;'
        f'{"" if i == len(steps) else f"border-bottom:1px solid {LINE};"}font-family:{FONT};font-size:14px;'
        f'line-height:21px;color:{TEXT}"><strong style="color:{INK};font-weight:600">{escape(t)}</strong><br>'
        f'{escape(d)}</td></tr>'
        for i, (t, d) in enumerate(steps, 1))
    return (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:18px 0 0">'
            f'{rows}</table>')


def p(html: str) -> str:
    """A body paragraph. `html` must already be escaped."""
    return f'<p style="margin:0 0 16px;font-family:{FONT};font-size:15px;line-height:25px;color:{TEXT}">{html}</p>'


def render(*, title: str, body_html: str, preheader: str = "", cta: tuple[str, str] | None = None,
           after_html: str = "", footer: str = "", brand: str | None = None, show_link: bool = True) -> str:
    """The full email document: a gradient header with the logo and title, a white body, and a quiet footer."""
    agency = current_brand()
    if agency is not None:
        # A client business's own email (chat transcript...) keeps its name; everything else carries the agency's.
        name = brand if brand and brand != settings.APP_NAME else agency["name"]
        return _rebrand(_render(title=title, body_html=body_html, preheader=preheader, cta=cta,
                                after_html=after_html, footer=footer, brand=name, show_link=show_link,
                                support=agency.get("support_email"), white_label=True), agency)
    return _render(title=title, body_html=body_html, preheader=preheader, cta=cta, after_html=after_html,
                   footer=footer, brand=brand, show_link=show_link)


def _render(*, title: str, body_html: str, preheader: str, cta: tuple[str, str] | None, after_html: str,
            footer: str, brand: str | None, show_link: bool, support: str | None = None,
            white_label: bool = False) -> str:
    brand = brand or settings.APP_NAME
    link = ""
    if cta and show_link:
        link = (f'<p style="margin:10px 0 0;font-family:{FONT};font-size:12px;line-height:18px;color:{MUTED}">'
                f'Button not working? Paste this link into your browser:<br>'
                f'<a href="{escape(cta[1], quote=True)}" style="color:{BRAND};word-break:break-all">{escape(cta[1])}</a></p>')
    footer_html = (f'<p style="margin:0 0 8px">{escape(footer)}</p>' if footer else "")
    platform = brand == settings.APP_NAME
    help_line = (f'Questions? Write to <a href="mailto:{escape(_support(), quote=True)}" style="color:{BRAND};'
                 f'text-decoration:none;font-weight:600">{escape(_support())}</a><br>' if platform else "")
    sent_by = (f"&copy; {utcnow().year} {escape(settings.APP_NAME)}. All rights reserved." if platform
               else f"Sent by {escape(brand)}." if white_label
               else f"Sent by {escape(brand)} using {escape(settings.APP_NAME)}.")
    if white_label and support:
        help_line = (f'Questions? Write to <a href="mailto:{escape(support, quote=True)}" style="color:{BRAND};'
                     f'text-decoration:none;font-weight:600">{escape(support)}</a><br>')
    tagline = ("" if not platform else
               f'<div style="font-family:{FONT};font-size:14px;font-weight:600;color:{INK};margin:0 0 12px;'
               f'letter-spacing:-.2px">Capture every lead. Follow up <span style="font-family:{SERIF};font-style:italic;'
               f'font-weight:400;font-size:17px;color:{BRAND}">everywhere.</span></div>')
    pre = escape(preheader)
    return f"""<!doctype html>
<html lang="en" xmlns="http://www.w3.org/1999/xhtml">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="x-apple-disable-message-reformatting">
<meta name="color-scheme" content="light">
<meta name="supported-color-schemes" content="light">
<title>{escape(title)}</title>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&amp;family=Instrument+Serif:ital@1&amp;display=swap" rel="stylesheet">
<style>
  @media (max-width:600px) {{ .card {{ padding:30px 22px !important; }} .head {{ padding:26px 22px 28px !important; }}
    .outer {{ padding:16px 8px !important; }} .digit {{ width:38px !important; height:50px !important;
    line-height:50px !important; font-size:24px !important; }} h1 {{ font-size:23px !important; line-height:30px !important; }} }}
  a {{ color:{BRAND}; }}
</style>
</head>
<body style="margin:0;padding:0;background:{CANVAS};-webkit-text-size-adjust:100%">
<div style="display:none;max-height:0;overflow:hidden;opacity:0;color:transparent;mso-hide:all">{pre}&#8202;&zwnj;&nbsp;&#8202;&zwnj;&nbsp;&#8202;&zwnj;&nbsp;&#8202;&zwnj;&nbsp;&#8202;&zwnj;&nbsp;&#8202;&zwnj;&nbsp;</div>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" bgcolor="{CANVAS}" style="background:{CANVAS}">
<tr><td align="center" class="outer" style="padding:40px 16px">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="max-width:580px">
<tr><td style="background:#ffffff;border-radius:20px;overflow:hidden;box-shadow:0 1px 3px rgba(15,23,42,.06),0 24px 48px -24px rgba(30,27,75,.25)">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">
<tr><td class="head" bgcolor="{BRAND}" style="background:{BRAND};background-image:{GRADIENT};padding:30px 40px 34px">
{_mark(brand)}
<h1 style="margin:26px 0 0;font-family:{FONT};font-size:27px;line-height:34px;font-weight:700;color:#ffffff;letter-spacing:-.5px">{escape(title)}</h1>
</td></tr>
<tr><td class="card" style="padding:36px 40px 38px">
{body_html}
{button(*cta) if cta else ""}
{link}
{after_html}
</td></tr></table>
</td></tr>
<tr><td align="center" style="padding:28px 12px 0;font-family:{FONT};font-size:12px;line-height:19px;color:{MUTED};text-align:center">
{tagline}{footer_html}{help_line}{sent_by}
</td></tr>
</table>
</td></tr></table>
</body>
</html>"""


def _layout(title: str, body_html: str, cta_label: str | None = None, cta_url: str | None = None,
            footer: str = "", brand: str | None = None) -> str:
    """Shared by other modules: a title, some (already escaped) HTML, an optional button and a footer line."""
    styled = body_html.replace("<p>", f'<p style="margin:0 0 14px;font-family:{FONT};font-size:15px;'
                                      f'line-height:24px;color:{TEXT}">')
    cta = (cta_label, cta_url) if cta_label and cta_url else None
    return render(title=title, body_html=styled, preheader=title, cta=cta, footer=footer, brand=brand)


def _text(*parts: str) -> str:
    agency = current_brand()
    if agency is not None:
        sig = f"\n\n— {agency['name']}" + (f"\nHelp: {agency['support_email']}" if agency.get("support_email") else "")
    else:
        sig = f"\n\n— The {settings.APP_NAME} team\nHelp: {_support()}"
    return "\n\n".join(x.strip() for x in parts if x and x.strip()) + sig


def _first(full_name: str | None) -> str:
    return ((full_name or "").strip().split(" ")[0] or "there")


# ------------------------------------------------------------------ account emails


def verification_email(full_name: str, url: str, code: str | None = None) -> RenderedEmail:
    hours = settings.EMAIL_VERIFICATION_TTL_HOURS
    mins = settings.EMAIL_CODE_TTL_MINUTES
    name = _first(full_name)
    app = product_name()
    body = p(f"Hi {escape(name)},") + p(f"Welcome to {escape(app)}! Confirm your email address to finish setting "
                                         "up your account. Enter this code on the sign-up screen:")
    if code:
        body += code_box(code, "Your verification code")
    else:
        body = p(f"Hi {escape(name)},") + p(f"Welcome to {escape(app)}! Confirm your email address to finish "
                                             "setting up your account.")
    if code:
        body += p("Or confirm with one click:")
    after = note_box(f"The code works for {mins} minutes and the button for {hours} hours. "
                     f"{escape(app)} will never ask you for this code by phone, chat or email. "
                     "If you didn't create an account, you can safely ignore this email.")
    subject = f"{code} is your {app} verification code" if code else f"Confirm your email for {app}"
    return RenderedEmail(
        subject=subject,
        html=render(title="Confirm your email address", body_html=body, cta=("Verify my email", url),
                    preheader=f"Your code is {code}. It expires in {mins} minutes." if code else
                    "One click and your account is ready.", after_html=after,
                    footer="You're receiving this because this address was used to create an account."),
        text=_text(f"Hi {name},", f"Welcome to {app}! Confirm your email address to finish setting up your account.",
                   f"Your verification code: {code}\n(works for {mins} minutes)" if code else "",
                   f"Or open this link: {url}\n(works for {hours} hours)",
                   f"{app} will never ask you for this code. If you didn't create an account, ignore this email."))


def welcome_email(full_name: str, url: str) -> RenderedEmail:
    name = _first(full_name)
    app = product_name()
    steps = [("Create your organization", "Your company's home for teams, billing and apps."),
             ("Bring in your contacts", "Import a CSV, or capture leads with a form or website chatbot."),
             ("Launch your first campaign", "Email or AI calls, with simulation mode to try everything safely."),
             ("Let AI do the follow-up", "Train a chatbot and calling agent once; they answer from the same knowledge.")]
    body = (p(f"Hi {escape(name)},")
            + p(f"Your email is confirmed and your {escape(app)} account is ready. Here's the fastest way to your "
                "first results:") + steps_list(steps))
    return RenderedEmail(
        subject=f"Welcome to {app}, {name}!",
        html=render(title=f"You're in. Welcome to {app}!", body_html=body, cta=(f"Open {app}", url), show_link=False,
                    preheader="Your account is ready. Here's how to get your first leads in minutes.",
                    after_html=note_box("Tip: every new workspace starts in <strong>simulation mode</strong>, so you "
                                        "can test campaigns and calls without sending anything for real.",
                                        "success")),
        text=_text(f"Hi {name},", f"Your email is confirmed and your {app} account is ready.",
                   "\n".join(f"{i}. {t}: {d}" for i, (t, d) in enumerate(steps, 1)), f"Open {app}: {url}"))


def password_reset_email(full_name: str, url: str, ip: str | None = None, at: datetime | None = None) -> RenderedEmail:
    mins = settings.PASSWORD_RESET_TTL_MINUTES
    name = _first(full_name)
    app = product_name()
    rows = [("Requested", _when(at))] + ([("From IP address", ip)] if ip else [])
    body = (p(f"Hi {escape(name)},")
            + p(f"We received a request to reset the password for your {escape(app)} account. Choose a new one "
                "with the button below.") + details_table(rows))
    return RenderedEmail(
        subject=f"Reset your {app} password",
        html=render(title="Reset your password", body_html=body, cta=("Choose a new password", url),
                    preheader=f"This link works for {mins} minutes. Didn't ask? You can ignore this email.",
                    after_html=note_box(f"This link works for {mins} minutes and only once. If you didn't ask for a "
                                        "reset, ignore this email: your password stays the same and nobody can "
                                        "change it without this link.", "warning")),
        text=_text(f"Hi {name},", f"We received a request to reset the password for your {app} account.",
                   f"Choose a new password: {url}", f"Requested: {_when(at)}" + (f" from IP {ip}" if ip else ""),
                   f"The link works for {mins} minutes. If you didn't ask for this, ignore this email."))


def password_changed_email(full_name: str, reset_url: str, *, via_reset: bool, ip: str | None = None,
                           at: datetime | None = None) -> RenderedEmail:
    name = _first(full_name)
    app = product_name()
    how = "reset with an email link" if via_reset else "changed from your account settings"
    rows = [("When", _when(at)), ("How", how[0].upper() + how[1:])] + ([("IP address", ip)] if ip else [])
    signed_out = "All devices were signed out." if via_reset else "Your other devices were signed out."
    body = (p(f"Hi {escape(name)},") + p(f"The password for your {escape(app)} account was just {how}. "
                                           f"{signed_out}") + details_table(rows))
    return RenderedEmail(
        subject=f"Your {app} password was changed",
        html=render(title="Your password was changed", body_html=body, preheader="If this was you, no action is needed.",
                    after_html=note_box(f"<strong>Wasn't you?</strong> Secure your account now: "
                                        f'<a href="{escape(reset_url, quote=True)}" style="color:#78350f;font-weight:600">'
                                        "reset your password</a> and contact us.", "warning"),
                    footer="We send this notice for your security whenever your password changes."),
        text=_text(f"Hi {name},", f"The password for your {app} account was just {how}. {signed_out}",
                   f"When: {_when(at)}" + (f"\nIP address: {ip}" if ip else ""),
                   f"Wasn't you? Reset your password now: {reset_url}"))


def mfa_changed_email(full_name: str, enabled: bool, settings_url: str, ip: str | None = None,
                      at: datetime | None = None) -> RenderedEmail:
    name = _first(full_name)
    app = product_name()
    state = "turned on" if enabled else "turned off"
    rows = [("When", _when(at))] + ([("IP address", ip)] if ip else [])
    lead = ("Two-step verification is now on: signing in needs your password and a code from your authenticator "
            "app. Keep your recovery codes somewhere safe." if enabled else
            "Two-step verification is now off: your account is protected by your password alone. We recommend "
            "turning it back on.")
    body = p(f"Hi {escape(name)},") + p(escape(lead)) + details_table(rows)
    return RenderedEmail(
        subject=f"Two-step verification was {state} for your {app} account",
        html=render(title=f"Two-step verification {state}", body_html=body, cta=("Review security settings", settings_url),
                    show_link=False, preheader="If this was you, no action is needed.",
                    after_html=note_box("<strong>Wasn't you?</strong> Change your password right away and contact us.",
                                        "success" if enabled else "warning"),
                    footer="We send this notice for your security whenever sign-in settings change."),
        text=_text(f"Hi {name},", lead, f"When: {_when(at)}" + (f"\nIP address: {ip}" if ip else ""),
                   f"Review: {settings_url}", "Wasn't you? Change your password right away and contact us."))


def google_linked_email(full_name: str, settings_url: str, ip: str | None = None,
                        at: datetime | None = None) -> RenderedEmail:
    name = _first(full_name)
    app = product_name()
    rows = [("When", _when(at))] + ([("IP address", ip)] if ip else [])
    lead = (f"You can now sign in to {app} with Google, using this email address. Your password (if you set one) "
            "still works too.")
    body = p(f"Hi {escape(name)},") + p(escape(lead)) + details_table(rows)
    return RenderedEmail(
        subject=f"Google sign-in was linked to your {app} account",
        html=render(title="Google sign-in linked", body_html=body, cta=("Review security settings", settings_url),
                    show_link=False, preheader="If this was you, no action is needed.",
                    after_html=note_box("<strong>Wasn't you?</strong> Change your password right away and contact us.",
                                        "warning"),
                    footer="We send this notice for your security whenever sign-in settings change."),
        text=_text(f"Hi {name},", lead, f"When: {_when(at)}" + (f"\nIP address: {ip}" if ip else ""),
                   f"Review: {settings_url}", "Wasn't you? Change your password right away and contact us."))


def invitation_email(org_name: str, inviter_name: str, role_label: str, url: str) -> RenderedEmail:
    app = product_name()
    days = settings.INVITATION_TTL_DAYS
    body = (p(f"<strong style=\"color:{INK}\">{escape(inviter_name)}</strong> invited you to join "
              f"<strong style=\"color:{INK}\">{escape(org_name)}</strong> on {escape(app)}.")
            + details_table([("Organization", org_name), ("Your role", role_label), ("Invited by", inviter_name)])
            + p(f"<br>{escape(app)} brings your contacts, email and AI-call campaigns, website chat and CRM into "
                "one place."))
    return RenderedEmail(
        subject=f"{inviter_name} invited you to {org_name} on {app}",
        html=render(title=f"Join {org_name} on {app}", body_html=body, cta=("Accept invitation", url),
                    preheader=f"{inviter_name} invited you as {role_label}. The invitation expires in {days} days.",
                    after_html=note_box(f"This invitation expires in {days} days. If you weren't expecting it, you "
                                        "can ignore this email."),
                    footer="You're receiving this because someone invited this address to their organization."),
        text=_text(f"{inviter_name} invited you to join {org_name} on {app} as {role_label}.",
                   f"Accept the invitation: {url}", f"The invitation expires in {days} days."))


def test_email(to_email: str) -> RenderedEmail:
    """Sent by `python -m app.scripts.send_test_email` to check the mail settings."""
    app = product_name()
    body = (p(f"This is a test from {escape(app)}. If you can read it, platform emails are set up correctly.")
            + details_table([("Sent", _when()), ("Provider", settings.SYSTEM_EMAIL_PROVIDER),
                             ("From", settings.SYSTEM_EMAIL_FROM_ADDRESS), ("To", to_email)]))
    return RenderedEmail(subject=f"{app} email test", html=render(title="Your email settings work", body_html=body,
                                                                  preheader="Platform email delivery is working."),
                         text=_text(f"This is a test from {app}. Platform emails are set up correctly."))
