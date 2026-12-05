"""Platform (system) emails: one responsive, email-client-safe design for every message Lead Orbit sends.

Rules every template follows
* Tables and inline styles only (Gmail, Outlook and Apple Mail strip <style> blocks in places); a small <style>
  block adds mobile padding and dark-mode hints where supported.
* No remote images: the logo is drawn with HTML, so it shows even when images are blocked.
* A hidden preheader (the grey preview line in the inbox) and a plain-text part for every email.
* Every interpolated value is HTML-escaped.

`_layout(title, body_html, cta_label, cta_url, footer)` is the shared building block other modules use (invoices,
form notifications, AI Team reports...); `render()` is the full version with codes, details and notes."""
from dataclasses import dataclass
from datetime import datetime
from html import escape

from app.core.config import settings
from app.utils.time import utcnow

BRAND = "#4f46e5"
BRAND_DARK = "#4338ca"
INK = "#0f172a"
TEXT = "#334155"
MUTED = "#64748b"
LINE = "#e2e8f0"
CANVAS = "#f1f5f9"
FONT = "-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Inter,Helvetica,Arial,sans-serif"


@dataclass(frozen=True)
class RenderedEmail:
    subject: str
    html: str
    text: str


# ------------------------------------------------------------------ building blocks


def _support() -> str:
    return settings.SUPPORT_EMAIL or settings.SYSTEM_EMAIL_REPLY_TO or settings.SYSTEM_EMAIL_FROM_ADDRESS


def _when(at: datetime | None = None) -> str:
    return (at or utcnow()).strftime("%d %b %Y, %H:%M UTC").lstrip("0")


def _mark(brand: str) -> str:
    """The logo: a rounded indigo tile with the brand's initials, then the name. Pure HTML, no image."""
    initials = "".join(w[0] for w in brand.split()[:2]).upper() or "L"
    return (f'<table role="presentation" cellpadding="0" cellspacing="0" border="0"><tr>'
            f'<td width="36" height="36" align="center" valign="middle" bgcolor="{BRAND}" '
            f'style="width:36px;height:36px;border-radius:10px;background:{BRAND};color:#ffffff;font-family:{FONT};'
            f'font-size:15px;font-weight:700;letter-spacing:.5px;line-height:36px">{escape(initials)}</td>'
            f'<td style="padding-left:10px;font-family:{FONT};font-size:18px;font-weight:700;color:{INK};'
            f'letter-spacing:-.2px">{escape(brand)}</td></tr></table>')


def button(label: str, url: str) -> str:
    """A 'bulletproof' button: a table cell with a background colour, so it renders in Outlook too."""
    return (f'<table role="presentation" cellpadding="0" cellspacing="0" border="0" style="margin:28px 0 8px">'
            f'<tr><td align="center" bgcolor="{BRAND}" style="border-radius:10px;background:{BRAND}">'
            f'<a href="{escape(url, quote=True)}" target="_blank" style="display:inline-block;padding:14px 28px;'
            f'font-family:{FONT};font-size:15px;font-weight:600;color:#ffffff;text-decoration:none;'
            f'border-radius:10px">{escape(label)}&nbsp;&rarr;</a></td></tr></table>')


def code_box(code: str, caption: str) -> str:
    spaced = escape(code)
    return (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:24px 0">'
            f'<tr><td align="center" style="background:#eef2ff;border:1px dashed #a5b4fc;border-radius:12px;'
            f'padding:22px 12px">'
            f'<div style="font-family:{FONT};font-size:12px;font-weight:600;text-transform:uppercase;'
            f'letter-spacing:1.5px;color:{BRAND_DARK};margin-bottom:8px">{escape(caption)}</div>'
            f'<div class="code" style="font-family:\'SFMono-Regular\',Consolas,\'Liberation Mono\',Menlo,monospace;'
            f'font-size:34px;font-weight:700;letter-spacing:10px;color:{INK};padding-left:10px">{spaced}</div>'
            f'</td></tr></table>')


def details_table(rows: list[tuple[str, str]]) -> str:
    cells = "".join(
        f'<tr><td style="padding:10px 0;border-top:1px solid {LINE};font-family:{FONT};font-size:13px;color:{MUTED};'
        f'width:38%;vertical-align:top">{escape(k)}</td><td style="padding:10px 0;border-top:1px solid {LINE};'
        f'font-family:{FONT};font-size:13px;color:{INK};font-weight:600;vertical-align:top;word-break:break-word">'
        f'{escape(v)}</td></tr>' for k, v in rows)
    return (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" '
            f'style="margin:20px 0 4px;border-bottom:1px solid {LINE}">{cells}</table>')


def note_box(html: str, tone: str = "info") -> str:
    bg, border, color = {"info": ("#f8fafc", LINE, TEXT), "warning": ("#fffbeb", "#fcd34d", "#78350f"),
                         "success": ("#f0fdf4", "#86efac", "#14532d")}[tone]
    return (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:24px 0 0">'
            f'<tr><td style="background:{bg};border:1px solid {border};border-radius:10px;padding:14px 16px;'
            f'font-family:{FONT};font-size:13px;line-height:20px;color:{color}">{html}</td></tr></table>')


def amount_hero(label: str, amount: str, caption: str = "", badge: str = "") -> str:
    """A receipt's headline: a big amount on a soft green card, with an optional 'Paid' badge and a caption."""
    pill = (f'<div style="display:inline-block;margin-bottom:10px;padding:4px 12px;border-radius:999px;background:#dcfce7;'
            f'color:#166534;font-family:{FONT};font-size:12px;font-weight:700;letter-spacing:.4px">&#10003;&nbsp;'
            f'{escape(badge)}</div><br>' if badge else "")
    cap = (f'<div style="margin-top:6px;font-family:{FONT};font-size:13px;color:{MUTED}">{escape(caption)}</div>'
           if caption else "")
    return (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:8px 0 24px">'
            f'<tr><td align="center" style="background:#f0fdf4;border:1px solid #bbf7d0;border-radius:14px;padding:26px 16px">'
            f'{pill}<div style="font-family:{FONT};font-size:12px;font-weight:600;text-transform:uppercase;'
            f'letter-spacing:1.2px;color:{MUTED}">{escape(label)}</div>'
            f'<div style="margin-top:4px;font-family:{FONT};font-size:34px;line-height:42px;font-weight:800;color:{INK};'
            f'letter-spacing:-.5px">{escape(amount)}</div>{cap}</td></tr></table>')


def line_items(rows: list[tuple[str, str]], total: tuple[str, str], heading: str = "") -> str:
    """A small bill: one line per charge, then a bold total row."""
    head = (f'<tr><td colspan="2" style="padding:0 0 8px;font-family:{FONT};font-size:12px;font-weight:700;'
            f'text-transform:uppercase;letter-spacing:1px;color:{MUTED}">{escape(heading)}</td></tr>' if heading else "")
    body = "".join(
        f'<tr><td style="padding:9px 0;font-family:{FONT};font-size:14px;color:{TEXT}">{escape(k)}</td>'
        f'<td align="right" style="padding:9px 0;font-family:{FONT};font-size:14px;color:{INK};white-space:nowrap">'
        f'{escape(v)}</td></tr>' for k, v in rows)
    tot = (f'<tr><td style="padding:12px 0 2px;border-top:2px solid {INK};font-family:{FONT};font-size:15px;'
           f'font-weight:700;color:{INK}">{escape(total[0])}</td><td align="right" style="padding:12px 0 2px;'
           f'border-top:2px solid {INK};font-family:{FONT};font-size:15px;font-weight:800;color:{INK};'
           f'white-space:nowrap">{escape(total[1])}</td></tr>')
    return (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" '
            f'style="margin:20px 0 8px">{head}{body}{tot}</table>')


def section_title(text: str) -> str:
    return (f'<div style="margin:26px 0 0;font-family:{FONT};font-size:12px;font-weight:700;text-transform:uppercase;'
            f'letter-spacing:1px;color:{MUTED}">{escape(text)}</div>')


def steps_list(steps: list[tuple[str, str]]) -> str:
    rows = "".join(
        f'<tr><td width="34" valign="top" style="padding:10px 0"><div style="width:26px;height:26px;border-radius:13px;'
        f'background:#eef2ff;color:{BRAND_DARK};font-family:{FONT};font-size:13px;font-weight:700;line-height:26px;'
        f'text-align:center">{i}</div></td><td valign="top" style="padding:10px 0;font-family:{FONT};font-size:14px;'
        f'line-height:21px;color:{TEXT}"><strong style="color:{INK}">{escape(t)}</strong><br>{escape(d)}</td></tr>'
        for i, (t, d) in enumerate(steps, 1))
    return (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:16px 0 0">'
            f'{rows}</table>')


def p(html: str) -> str:
    """A body paragraph. `html` must already be escaped."""
    return f'<p style="margin:0 0 14px;font-family:{FONT};font-size:15px;line-height:24px;color:{TEXT}">{html}</p>'


def render(*, title: str, body_html: str, preheader: str = "", cta: tuple[str, str] | None = None,
           after_html: str = "", footer: str = "", brand: str | None = None, show_link: bool = True) -> str:
    """The full email document."""
    brand = brand or settings.APP_NAME
    link = ""
    if cta and show_link:
        link = (f'<p style="margin:8px 0 0;font-family:{FONT};font-size:12px;line-height:18px;color:{MUTED}">'
                f'Button not working? Paste this link into your browser:<br>'
                f'<a href="{escape(cta[1], quote=True)}" style="color:{BRAND};word-break:break-all">{escape(cta[1])}</a></p>')
    footer_html = (f'<p style="margin:0 0 6px">{escape(footer)}</p>' if footer else "")
    platform = brand == settings.APP_NAME
    help_line = (f'Questions? Write to <a href="mailto:{escape(_support(), quote=True)}" style="color:{MUTED}">'
                 f'{escape(_support())}</a>.<br>' if platform else "")
    sent_by = (f"&copy; {utcnow().year} {escape(settings.APP_NAME)}. All rights reserved." if platform
               else f"Sent by {escape(brand)} using {escape(settings.APP_NAME)}.")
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
<style>
  @media (max-width:600px) {{ .card {{ padding:28px 22px !important; }} .outer {{ padding:20px 10px !important; }}
    .code {{ font-size:28px !important; letter-spacing:7px !important; }} h1 {{ font-size:22px !important; }} }}
  a {{ color:{BRAND}; }}
</style>
</head>
<body style="margin:0;padding:0;background:{CANVAS};-webkit-text-size-adjust:100%">
<div style="display:none;max-height:0;overflow:hidden;opacity:0;color:transparent;mso-hide:all">{pre}&#8202;&zwnj;&nbsp;&#8202;&zwnj;&nbsp;&#8202;&zwnj;&nbsp;&#8202;&zwnj;&nbsp;&#8202;&zwnj;&nbsp;&#8202;&zwnj;&nbsp;</div>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" bgcolor="{CANVAS}" style="background:{CANVAS}">
<tr><td align="center" class="outer" style="padding:40px 16px">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="max-width:560px">
<tr><td style="padding:0 4px 20px">{_mark(brand)}</td></tr>
<tr><td style="background:#ffffff;border:1px solid {LINE};border-radius:16px;overflow:hidden">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">
<tr><td height="4" bgcolor="{BRAND}" style="height:4px;line-height:4px;font-size:0;background:{BRAND}">&nbsp;</td></tr>
<tr><td class="card" style="padding:36px 40px">
<h1 style="margin:0 0 16px;font-family:{FONT};font-size:24px;line-height:32px;font-weight:700;color:{INK};letter-spacing:-.3px">{escape(title)}</h1>
{body_html}
{button(*cta) if cta else ""}
{link}
{after_html}
</td></tr></table>
</td></tr>
<tr><td style="padding:24px 8px 0;font-family:{FONT};font-size:12px;line-height:18px;color:{MUTED};text-align:center">
{footer_html}{help_line}{sent_by}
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
    sig = f"\n\n— The {settings.APP_NAME} team\nHelp: {_support()}"
    return "\n\n".join(x.strip() for x in parts if x and x.strip()) + sig


def _first(full_name: str | None) -> str:
    return ((full_name or "").strip().split(" ")[0] or "there")


# ------------------------------------------------------------------ account emails


def verification_email(full_name: str, url: str, code: str | None = None) -> RenderedEmail:
    hours = settings.EMAIL_VERIFICATION_TTL_HOURS
    mins = settings.EMAIL_CODE_TTL_MINUTES
    name = _first(full_name)
    app = settings.APP_NAME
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
    app = settings.APP_NAME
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
    app = settings.APP_NAME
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
    app = settings.APP_NAME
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
    app = settings.APP_NAME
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


def invitation_email(org_name: str, inviter_name: str, role_label: str, url: str) -> RenderedEmail:
    app = settings.APP_NAME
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
    app = settings.APP_NAME
    body = (p(f"This is a test from {escape(app)}. If you can read it, platform emails are set up correctly.")
            + details_table([("Sent", _when()), ("Provider", settings.SYSTEM_EMAIL_PROVIDER),
                             ("From", settings.SYSTEM_EMAIL_FROM_ADDRESS), ("To", to_email)]))
    return RenderedEmail(subject=f"{app} email test", html=render(title="Your email settings work", body_html=body,
                                                                  preheader="Platform email delivery is working."),
                         text=_text(f"This is a test from {app}. Platform emails are set up correctly."))
