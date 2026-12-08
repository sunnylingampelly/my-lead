"""Cold email rendering: variables with fallbacks, then the message itself (plain-ish HTML plus a text alternative,
signature, the sender's postal address / footer, a visible unsubscribe link and the List-Unsubscribe headers).

Variables: {{first_name}}, {{last_name}}, {{company}}, {{city}}, {{website}}, {{title}}, {{sender_name}} and
{{personal_line}}. A fallback is written {{first_name|there}} (or {{first_name | default: "there"}}). A variable
with no value and no fallback is "missing": that email is not sent and the prospect needs attention.
Nothing is evaluated; values are HTML-escaped in the HTML part.
"""
import html as html_lib
import re
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formataddr, formatdate

from app.services.email import tokens
from app.services.email.render import public_url

VARIABLES = {
    "first_name": "First name", "last_name": "Last name", "company": "Company", "city": "City",
    "website": "Website", "title": "Job title", "sender_name": "Your name", "personal_line": "Personal line (AI)",
}
VAR_RE = re.compile(
    r"\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*(?:\|\s*(?:default\s*:\s*)?(\"[^\"]*\"|'[^']*'|[^}]*?))?\s*\}\}")
LOOSE_RE = re.compile(r"\{\{.*?\}\}", re.S)
URL_RE = re.compile(r"(https?://[^\s<>\"']+)")
UNSUB_PURPOSE = "ou"


def variables_in(*parts: str | None) -> set[str]:
    return {m.group(1) for p in parts if p for m in VAR_RE.finditer(p)}


def template_issues(*parts: str | None) -> list[str]:
    """Unknown variables and malformed {{ }} in a subject or body."""
    out = [f"Unknown variable {{{{{v}}}}}" for v in sorted(variables_in(*parts)) if v not in VARIABLES]
    for p in parts:
        for m in LOOSE_RE.finditer(VAR_RE.sub("", p or "")):
            out.append(f"Can't read {m.group(0)[:40]}")
    return out


def _fallback(raw: str | None) -> str | None:
    if raw is None:
        return None
    raw = raw.strip()
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "\"'":
        return raw[1:-1]
    return raw


def fill(template: str | None, values: dict[str, str]) -> tuple[str, list[str]]:
    """(text, missing variable names). Values are inserted as they are (escape later for HTML)."""
    missing: list[str] = []

    def repl(m: re.Match) -> str:
        name, fb = m.group(1), _fallback(m.group(2))
        val = (values.get(name) or "").strip()
        if val:
            return val
        if fb is not None and m.group(2) is not None:
            return fb
        if name not in missing:
            missing.append(name)
        return ""

    return VAR_RE.sub(repl, template or ""), missing


def unsubscribe_token(enrollment_id: str) -> str:
    return tokens.make(UNSUB_PURPOSE, enrollment_id)


def read_unsubscribe_token(token: str) -> str | None:
    return tokens.read(UNSUB_PURPOSE, token)


def unsubscribe_url(enrollment_id: str | None) -> str:
    if not enrollment_id:
        return public_url("/public/outreach/unsubscribe/preview")
    return public_url(f"/public/outreach/unsubscribe/{unsubscribe_token(enrollment_id)}")


@dataclass
class Draft:
    subject: str
    text: str  # the body as written, variables filled (no footer)
    missing: list[str]


def draft(subject_tpl: str, body_tpl: str, values: dict[str, str]) -> Draft:
    subject, m1 = fill(subject_tpl, values)
    body, m2 = fill(body_tpl, values)
    subject = " ".join(subject.split())[:300]
    text = re.sub(r"\n[ \t]*\n(?:[ \t]*\n)+", "\n\n", body.replace("\r\n", "\n")).strip()  # an empty line left out
    return Draft(subject=subject, text=text, missing=list(dict.fromkeys(m1 + m2)))


def _html_paragraphs(text: str) -> str:
    out = []
    for para in re.split(r"\n\s*\n", text.strip()):
        if not para.strip():
            continue
        esc = html_lib.escape(para.strip())
        esc = URL_RE.sub(lambda m: f'<a href="{m.group(1)}">{m.group(1)}</a>', esc)
        out.append(f"<p style=\"margin:0 0 12px\">{esc.replace(chr(10), '<br>')}</p>")
    return "".join(out)


def footer_lines(footer: str | None) -> list[str]:
    return [line.strip() for line in (footer or "").splitlines() if line.strip()]


def compose_text(body: str, signature: str | None, footer: str | None, unsub: str) -> str:
    parts = [body.strip()]
    if signature and signature.strip():
        parts.append(signature.strip())
    tail = footer_lines(footer) + [f"Don't want these emails? Unsubscribe: {unsub}"]
    parts.append("--\n" + "\n".join(tail))
    return "\n\n".join(parts)


def compose_html(body: str, signature: str | None, footer: str | None, unsub: str) -> str:
    sig = _html_paragraphs(signature) if signature and signature.strip() else ""
    foot = "<br>".join(html_lib.escape(line) for line in footer_lines(footer))
    link = (f'Don\'t want these emails? <a href="{html_lib.escape(unsub, quote=True)}" '
            'style="color:#6b7280">Unsubscribe</a>')
    return ('<!doctype html><html><head><meta charset="utf-8"></head>'
            '<body style="font-family:Arial,Helvetica,sans-serif;font-size:14px;line-height:1.5;color:#111827">'
            f"{_html_paragraphs(body)}{sig}"
            '<p style="margin:24px 0 0;font-size:12px;line-height:1.5;color:#6b7280">'
            f"{foot + '<br>' if foot else ''}{link}</p></body></html>")


def build_message(*, from_email: str, from_name: str, to_email: str, subject: str, body: str,
                  signature: str | None, footer: str | None, enrollment_id: str, message_id: str,
                  in_reply_to: str | None = None, references: list[str] | None = None,
                  reply_to: str | None = None) -> EmailMessage:
    unsub = unsubscribe_url(enrollment_id)
    msg = EmailMessage()
    msg["From"] = formataddr((from_name, from_email))
    msg["To"] = to_email
    if reply_to:  # send-only mailboxes (Gmail sign-in): replies come back through Lead Orbit's inbound domain
        msg["Reply-To"] = formataddr((from_name, reply_to))
    msg["Subject"] = subject
    msg["Date"] = formatdate(localtime=False)
    msg["Message-ID"] = message_id
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
        msg["References"] = " ".join(references or [in_reply_to])
    # One-click unsubscribe (RFC 8058) and a mailto fallback that lands where Lead Orbit reads replies (the mailbox,
    # or the inbound domain for send-only mailboxes).
    msg["List-Unsubscribe"] = f"<{unsub}>, <mailto:{reply_to or from_email}?subject=unsubscribe>"
    msg["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
    msg.set_content(compose_text(body, signature, footer, unsub))
    msg.add_alternative(compose_html(body, signature, footer, unsub), subtype="html")
    return msg
