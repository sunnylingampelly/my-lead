"""Inbound email parsing: provider payloads and raw MIME to one shape, classification (a real reply, an
auto-reply / out-of-office, a bounce, spam) and trimming quoted history and signatures for display.

Nothing here touches the database or the network.
"""
import email
import email.policy
import re
from dataclasses import asdict, dataclass, field
from email.utils import getaddresses, parseaddr

from app.services.email.render import html_to_text

MAX_TEXT = 200_000
MSGID_RE = re.compile(r"<([^<>\s]+)>")


@dataclass
class Parsed:
    from_email: str = ""
    from_name: str = ""
    recipients: list[str] = field(default_factory=list)  # To, Cc, Delivered-To, X-Original-To and the envelope
    subject: str = ""
    text: str = ""
    html: str = ""
    headers: dict[str, str] = field(default_factory=dict)  # lower-case names; repeated headers joined by ", "
    message_id: str = ""
    in_reply_to: list[str] = field(default_factory=list)
    references: list[str] = field(default_factory=list)
    # Provider hints: a pre-extracted reply (Brevo), spam / virus verdicts (SES).
    extracted: str = ""
    spam: bool = False

    def to_dict(self) -> dict:
        d = asdict(self)
        d["text"], d["html"] = d["text"][:MAX_TEXT], d["html"][:MAX_TEXT]
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Parsed":
        return cls(**{k: v for k, v in (d or {}).items() if k in cls.__dataclass_fields__})


def message_ids(value: str | None) -> list[str]:
    """Message-ID values (without angle brackets) in a header such as References or In-Reply-To."""
    if not value:
        return []
    found = MSGID_RE.findall(value)
    if not found and value.strip() and " " not in value.strip():
        found = [value.strip().strip("<>")]
    return [f[:490] for f in found]


def _addr_list(*values: str | None) -> list[str]:
    out: list[str] = []
    for _, addr in getaddresses([v for v in values if v]):
        a = addr.strip().lower()
        if a and "@" in a and a not in out:
            out.append(a)
    return out


def _finish(p: Parsed) -> Parsed:
    h = p.headers
    if not p.message_id:
        ids = message_ids(h.get("message-id"))
        p.message_id = ids[0] if ids else ""
    if not p.in_reply_to:
        p.in_reply_to = message_ids(h.get("in-reply-to"))
    if not p.references:
        p.references = message_ids(h.get("references"))
    p.recipients = _addr_list(*p.recipients, h.get("to"), h.get("cc"), h.get("delivered-to"), h.get("x-original-to"),
                              h.get("envelope-to"))
    p.from_email = (p.from_email or "").strip().lower()
    p.subject = (p.subject or "").replace("\r", " ").replace("\n", " ").strip()[:500]
    if not p.text and p.html:
        p.text = html_to_text(p.html)
    p.text = (p.text or "").replace("\r\n", "\n")[:MAX_TEXT]
    return p


# ------------------------------------------------------------------ sources


def from_mime(raw: bytes | str, envelope: list[str] | None = None) -> Parsed:
    if isinstance(raw, str):
        raw = raw.encode("utf-8", "surrogateescape")
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    headers: dict[str, str] = {}
    for k, v in msg.items():
        key = k.lower()
        headers[key] = f"{headers[key]}, {v}" if key in headers and key not in ("subject", "from") else str(v)
    name, addr = parseaddr(headers.get("from", ""))
    text = html = ""
    if msg.get_content_type() == "multipart/report" or msg.get_content_maintype() != "multipart":
        part = msg.get_body(preferencelist=("plain", "html"))
        if part is not None:
            content = _content(part)
            if part.get_content_type() == "text/html":
                html = content
            else:
                text = content
    else:
        plain = msg.get_body(preferencelist=("plain",))
        rich = msg.get_body(preferencelist=("html",))
        text = _content(plain) if plain is not None else ""
        html = _content(rich) if rich is not None else ""
    headers["content-type"] = msg.get_content_type() + (
        f"; report-type={msg.get_param('report-type')}" if msg.get_param("report-type") else "")
    return _finish(Parsed(from_email=addr, from_name=name, recipients=list(envelope or []),
                          subject=headers.get("subject", ""), text=text, html=html, headers=headers))


def _content(part) -> str:
    try:
        return str(part.get_content())
    except (LookupError, ValueError, AssertionError):
        payload = part.get_payload(decode=True) or b""
        return payload.decode("utf-8", "replace") if isinstance(payload, bytes) else str(payload)


def from_generic(body: dict) -> Parsed:
    """Our documented JSON shape (Cloudflare Email Workers, Mailgun/Postmark-style relays, a Postfix pipe script):
    {"raw": "<RFC 822 message>"} or {"from", "to", "cc", "subject", "text", "html", "headers", "message_id",
    "in_reply_to", "references"}. `headers` may be an object or a list of {"name", "value"}."""
    envelope = body.get("envelope_to") or body.get("recipients") or []
    if isinstance(envelope, str):
        envelope = [envelope]
    if body.get("raw"):
        return from_mime(str(body["raw"]), envelope=list(envelope))
    raw_headers = body.get("headers") or {}
    if isinstance(raw_headers, list):
        raw_headers = {str(h.get("name", "")): str(h.get("value", "")) for h in raw_headers if isinstance(h, dict)}
    headers = {str(k).lower(): str(v) for k, v in raw_headers.items()}
    name, addr = parseaddr(str(body.get("from") or headers.get("from") or ""))
    to = body.get("to") or []
    cc = body.get("cc") or []
    recips = [*(to if isinstance(to, list) else [to]), *(cc if isinstance(cc, list) else [cc]), *envelope]
    for key in ("message_id", "in_reply_to", "references"):
        if body.get(key) and key.replace("_", "-") not in headers:
            v = body[key]
            headers[key.replace("_", "-")] = " ".join(v) if isinstance(v, list) else str(v)
    return _finish(Parsed(from_email=addr, from_name=str(body.get("from_name") or name), recipients=[str(r) for r in recips],
                          subject=str(body.get("subject") or headers.get("subject") or ""),
                          text=str(body.get("text") or ""), html=str(body.get("html") or ""), headers=headers))


def from_ses(notification: dict) -> Parsed | None:
    """An SES receipt-rule notification (SNS action, "Received"). With the SNS action's default encoding the raw
    message is in `content`; without it only the common headers are available."""
    if notification.get("notificationType") != "Received":
        return None
    mail, receipt = notification.get("mail") or {}, notification.get("receipt") or {}
    envelope = list(receipt.get("recipients") or mail.get("destination") or [])
    if notification.get("content"):
        p = from_mime(notification["content"], envelope=envelope)
    else:
        headers = {}
        for h in mail.get("headers") or []:
            key = str(h.get("name", "")).lower()
            headers[key] = f"{headers[key]}, {h.get('value', '')}" if key in headers else str(h.get("value", ""))
        common = mail.get("commonHeaders") or {}
        name, addr = parseaddr((common.get("from") or [mail.get("source", "")])[0])
        p = _finish(Parsed(from_email=addr, from_name=name, recipients=envelope, subject=common.get("subject") or "",
                           headers=headers))
    verdicts = [(receipt.get(k) or {}).get("status") for k in ("spamVerdict", "virusVerdict")]
    p.spam = "FAIL" in verdicts
    return p


def from_brevo(item: dict) -> Parsed:
    """One item of a Brevo inbound-parsing webhook ({"items": [...]})."""
    raw_headers = item.get("Headers") or {}
    headers = {str(k).lower(): (", ".join(map(str, v)) if isinstance(v, list) else str(v))
               for k, v in raw_headers.items()}
    sender = item.get("From") or {}
    recips = [r.get("Address", "") for r in (item.get("To") or []) + (item.get("Cc") or []) if isinstance(r, dict)]
    recips += [str(r) for r in item.get("Recipients") or []]
    if item.get("MessageId") and "message-id" not in headers:
        headers["message-id"] = f"<{str(item['MessageId']).strip('<>')}>"
    if item.get("InReplyTo") and "in-reply-to" not in headers:
        headers["in-reply-to"] = f"<{str(item['InReplyTo']).strip('<>')}>"
    p = _finish(Parsed(from_email=sender.get("Address") or "", from_name=sender.get("Name") or "", recipients=recips,
                       subject=item.get("Subject") or "", text=item.get("RawTextBody") or "",
                       html=item.get("RawHtmlBody") or "", headers=headers,
                       extracted=item.get("ExtractedMarkdownMessage") or ""))
    try:
        p.spam = float(item.get("SpamScore") or 0) >= 5
    except (TypeError, ValueError):
        pass
    return p


# ------------------------------------------------------------------ classification


AUTO_SUBJECT = re.compile(r"^\s*(automatic reply|auto(matic)?[- ]?(reply|response)|autoreply|out of (the )?office|"
                          r"ooo\b|away from (the )?office|abwesenheitsnotiz|réponse automatique|respuesta automática)",
                          re.I)
BOUNCE_SUBJECT = re.compile(r"^\s*(undeliver(able|ed)|delivery (status notification|has failed|failure)|"
                            r"mail delivery (failed|failure|subsystem)|returned mail|failure notice|"
                            r"delivery notification|message not delivered)", re.I)
BOUNCE_SENDERS = ("mailer-daemon@", "postmaster@", "mail-daemon@")


def classify(p: Parsed) -> str:
    """reply | auto_reply | bounce | spam. Only "reply" counts as the lead answering."""
    h = p.headers
    if p.spam:
        return "spam"
    if (p.from_email.startswith(BOUNCE_SENDERS) or "report-type=delivery-status" in h.get("content-type", "")
            or "x-failed-recipients" in h or BOUNCE_SUBJECT.match(p.subject or "")):
        return "bounce"
    auto = h.get("auto-submitted", "").strip().lower()
    if auto and auto != "no":
        return "auto_reply"
    if "x-autoreply" in h or "x-autorespond" in h or "x-autoresponder" in h:
        return "auto_reply"
    if h.get("precedence", "").strip().lower() in ("auto_reply", "bulk", "junk", "list"):
        return "auto_reply"
    if AUTO_SUBJECT.match(p.subject or ""):
        return "auto_reply"
    if not p.from_email:
        return "bounce"
    return "reply"


# ------------------------------------------------------------------ quoted text and signatures


_CUT = [
    re.compile(r"^\s*On\b.{0,300}\bwrote:\s*$", re.I | re.S),  # Gmail / Apple Mail (may wrap to two lines)
    re.compile(r"^\s*-{2,}\s*Original Message\s*-{2,}", re.I),
    re.compile(r"^\s*-{2,}\s*Forwarded message\s*-{2,}", re.I),
    re.compile(r"^\s*_{10,}\s*$"),  # Outlook separator
    re.compile(r"^\s*From:\s.+", re.I),  # Outlook header block (checked with Sent:/Date: below)
    re.compile(r"^\s*Le .{0,200} a écrit\s*:\s*$", re.I),
    re.compile(r"^\s*Am .{0,200} schrieb .{0,200}:\s*$", re.I),
]
_SIGNATURE = [
    re.compile(r"^--\s?$"),
    re.compile(r"^\s*(Sent from my (iPhone|iPad|Android|mobile|Samsung|phone)|Sent from (Mail|Outlook) for|"
               r"Get Outlook for (iOS|Android))", re.I),
]


def strip_quoted(text: str) -> str:
    """The new part of a reply: everything above the quoted history ("On … wrote:", "-----Original Message-----",
    an Outlook "From: … Sent: …" block, ">" lines) and the signature ("-- "). Falls back to the whole text when
    nothing would be left."""
    lines = (text or "").replace("\r\n", "\n").split("\n")
    out: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        two = line + " " + (lines[i + 1] if i + 1 < len(lines) else "")
        if _CUT[0].match(line) or (line.strip().lower().startswith("on ") and _CUT[0].match(two)):
            break
        if any(r.match(line) for r in _CUT[1:4]) or _CUT[5].match(line) or _CUT[6].match(line):
            break
        if _CUT[4].match(line) and any(re.match(r"^\s*(Sent|Date|To|Subject):", x, re.I) for x in lines[i + 1:i + 4]):
            break
        if any(r.match(line) for r in _SIGNATURE):
            break
        if line.lstrip().startswith(">"):
            i += 1
            continue
        out.append(line)
        i += 1
    result = "\n".join(out).strip()
    result = re.sub(r"\n{3,}", "\n\n", result)
    return result or (text or "").strip()
