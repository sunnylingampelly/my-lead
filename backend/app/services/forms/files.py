"""File uploads, drawn signatures and UPI payments on lead forms.

File upload field ("file")
* The visitor's browser uploads the file first (POST /public/forms/{id}/upload, one file, rate limited, the form's
  render token required) and gets back a signed token naming the stored object. The submission carries the token;
  `_coerce` accepts it only for the same form and field and within a day, and stores {name, size, type, key}.
* Allowed: PDF, images (JPEG, PNG, WebP, GIF, HEIC), Word, Excel, PowerPoint, CSV and plain text; the content is
  sniffed, not just the extension. At most the field's max_mb (1-10 MB). Keys are generated here; the visitor's file
  name is only ever shown, never used as a path. Files are downloaded by the team as attachments (never rendered
  inline), from an authenticated endpoint.

Signature field ("signature")
* A PNG drawn on a canvas, sent as a data URL (at most 300 KB). Stored as a file at submit time with the moment it
  was signed; the submission records {name, size, type, key, signed_at}.

UPI payment field ("payment")
* The business's own UPI ID (VPA): the form shows a QR code and a "Pay with a UPI app" link
  (upi://pay?pa=..&pn=..&am=..&cu=INR&tn=..). Money goes straight to the business; Lead Orbit never holds it, so
  nothing is verified automatically. The visitor enters the UPI transaction reference (UTR), and the submission
  records {amount, reference, upi_id, status: "unverified"} for the team to match against their bank statement.
"""
import base64
import hashlib
import hmac
import io
import json
import re
import time
from datetime import UTC, datetime
from urllib.parse import quote

from app.core.config import settings
from app.core.logging import get_logger
from app.integrations.storage import build_key, get_storage
from app.utils.contact_normalize import InvalidValue

log = get_logger(__name__)

TOKEN_AGE = 86400
MAX_MB = 10
SIGNATURE_MAX = 300 * 1024
VPA_RE = re.compile(r"^[a-zA-Z0-9.\-_]{2,256}@[a-zA-Z][a-zA-Z0-9]{1,63}$")
UTR_RE = re.compile(r"^[A-Za-z0-9]{6,35}$")
# extension -> (content type, sniff); sniff(bytes) -> bool
_ZIP = b"PK\x03\x04"
_OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


def _text(b: bytes) -> bool:
    try:
        b[:65536].decode("utf-8")
    except UnicodeDecodeError:
        return False
    return b"\x00" not in b[:65536]


ALLOWED = {
    "pdf": ("application/pdf", lambda b: b.startswith(b"%PDF-")),
    "jpg": ("image/jpeg", lambda b: b.startswith(b"\xff\xd8\xff")),
    "jpeg": ("image/jpeg", lambda b: b.startswith(b"\xff\xd8\xff")),
    "png": ("image/png", lambda b: b.startswith(b"\x89PNG\r\n\x1a\n")),
    "gif": ("image/gif", lambda b: b[:6] in (b"GIF87a", b"GIF89a")),
    "webp": ("image/webp", lambda b: b[:4] == b"RIFF" and b[8:12] == b"WEBP"),
    "heic": ("image/heic", lambda b: b[4:8] == b"ftyp"),
    "docx": ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", lambda b: b.startswith(_ZIP)),
    "xlsx": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", lambda b: b.startswith(_ZIP)),
    "pptx": ("application/vnd.openxmlformats-officedocument.presentationml.presentation", lambda b: b.startswith(_ZIP)),
    "doc": ("application/msword", lambda b: b.startswith(_OLE)),
    "xls": ("application/vnd.ms-excel", lambda b: b.startswith(_OLE)),
    "csv": ("text/csv", _text),
    "txt": ("text/plain", _text),
}
ACCEPT = ",".join(f".{x}" for x in ALLOWED)


def _sign(payload: dict) -> str:
    raw = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode()).decode().rstrip("=")
    mac = hmac.new(settings.SECRET_KEY.encode(), f"form-file.{raw}".encode(), hashlib.sha256).hexdigest()[:32]
    return f"{raw}.{mac}"


def _unsign(token: str) -> dict | None:
    try:
        raw, mac = str(token).rsplit(".", 1)
    except ValueError:
        return None
    good = hmac.new(settings.SECRET_KEY.encode(), f"form-file.{raw}".encode(), hashlib.sha256).hexdigest()[:32]
    if not hmac.compare_digest(good, mac):
        return None
    try:
        return json.loads(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)))
    except ValueError:
        return None


def safe_name(name: str) -> str:
    name = re.sub(r"[\x00-\x1f\x7f/\\]", "", (name or "").strip())[-120:]
    return name or "file"


def store_upload(form, field: dict, filename: str, data: bytes) -> dict:
    """Check and store one uploaded file. Returns {"token", "name", "size"}; raises InvalidValue."""
    limit = min(int(field.get("max_mb") or MAX_MB), MAX_MB) * 1024 * 1024
    if not data:
        raise InvalidValue("The file is empty")
    if len(data) > limit:
        raise InvalidValue(f"Files can be at most {limit // (1024 * 1024)} MB")
    ext = (filename.rsplit(".", 1)[-1] if "." in filename else "").lower()
    if ext not in ALLOWED:
        raise InvalidValue("This file type isn't accepted. Use PDF, an image, Word, Excel, PowerPoint, CSV or text.")
    ctype, sniff = ALLOWED[ext]
    if not sniff(data):
        raise InvalidValue("The file's content doesn't match its type")
    key = build_key(form.organization_id, form.application_id, f"form-uploads/{form.id}", ext)
    get_storage().put(key, data, ctype)
    name = safe_name(filename)
    token = _sign({"f": form.id, "fid": field["id"], "k": key, "n": name, "s": len(data), "t": ctype,
                   "at": int(time.time())})
    return {"token": token, "name": name, "size": len(data)}


def coerce_file(form_id: str | None, f: dict, v) -> dict:
    p = _unsign(v) if isinstance(v, str) else None
    if not p or p.get("f") != form_id or p.get("fid") != f["id"] or time.time() - int(p.get("at") or 0) > TOKEN_AGE:
        raise InvalidValue("Upload the file again")
    return {"name": p["n"], "size": int(p["s"]), "type": p["t"], "key": p["k"]}


def coerce_signature(v) -> str:
    """Validated here, stored by `persist` (it needs the form's tenant)."""
    s = str(v or "")
    prefix = "data:image/png;base64,"
    if not s.startswith(prefix) or len(s) > SIGNATURE_MAX * 4 // 3 + 100:
        raise InvalidValue("Sign in the box")
    try:
        raw = base64.b64decode(s[len(prefix):], validate=True)
    except ValueError as exc:
        raise InvalidValue("Sign in the box") from exc
    if not raw.startswith(b"\x89PNG\r\n\x1a\n") or len(raw) > SIGNATURE_MAX:
        raise InvalidValue("Sign in the box")
    return s


def coerce_payment(f: dict, v) -> dict:
    if not isinstance(v, dict):
        raise InvalidValue("Enter the UPI transaction reference")
    ref = re.sub(r"\s", "", str(v.get("reference") or ""))
    if f.get("amount"):
        amount = float(f["amount"])
    else:
        try:
            amount = float(str(v.get("amount") or "").replace(",", ""))
        except ValueError as exc:
            raise InvalidValue("Enter the amount you paid") from exc
        if not 1 <= amount <= 100000:
            raise InvalidValue("Enter an amount between ₹1 and ₹1,00,000")
    if not ref:
        raise InvalidValue("Enter the UPI transaction reference (UTR) from your payment app")
    if not UTR_RE.match(ref):
        raise InvalidValue("Enter the transaction reference exactly as your UPI app shows it")
    return {"amount": round(amount, 2), "currency": "INR", "reference": ref.upper(), "upi_id": f.get("upi_id"),
            "status": "unverified"}


def persist(form, defn: dict, values: dict) -> None:
    """Store drawn signatures as files (values change in place)."""
    for f in defn["fields"]:
        v = values.get(f["id"])
        if f["type"] == "signature" and isinstance(v, str):
            raw = base64.b64decode(v.split(",", 1)[1])
            key = build_key(form.organization_id, form.application_id, f"form-uploads/{form.id}", "png")
            get_storage().put(key, raw, "image/png")
            values[f["id"]] = {"name": "signature.png", "size": len(raw), "type": "image/png", "key": key,
                               "signed_at": datetime.now(UTC).isoformat(timespec="seconds")}


def delete_files(values: dict | None) -> None:
    """Remove a submission's stored files (erasure / deletion). Errors are ignored: the record goes anyway."""
    st = get_storage()
    for v in (values or {}).values():
        if isinstance(v, dict) and v.get("key"):
            try:
                st.delete(v["key"])
            except Exception:  # noqa: BLE001
                log.warning("form_file_delete_failed")


def value_text(v) -> str | None:
    """Readable text for file, signature and payment values (None = not one of these)."""
    if not isinstance(v, dict):
        return None
    if v.get("age_check"):
        return f"Under 18 (parent or guardian: {v.get('guardian_email')})" if v.get("minor") else "18 or older"
    if v.get("signed_at"):
        return f"Signed ({v['signed_at'][:16].replace('T', ' ')} UTC)"
    if v.get("key"):
        return f"{v.get('name') or 'file'} ({max(1, int(v.get('size') or 0) // 1024)} KB)"
    if "reference" in v:
        return f"₹{v.get('amount')} by UPI, reference {v.get('reference')} (check it in your bank account)"
    return None


def upi_link(f: dict) -> str:
    parts = [f"pa={quote(f['upi_id'], safe='@.-_')}", f"pn={quote((f.get('payee_name') or '')[:50])}", "cu=INR"]
    if f.get("amount"):
        parts.append(f"am={float(f['amount']):.2f}")
    if f.get("payment_note"):
        parts.append(f"tn={quote(f['payment_note'][:50])}")
    return "upi://pay?" + "&".join(parts)


def upi_qr_svg(f: dict) -> str:
    import segno

    out = io.BytesIO()
    segno.make(upi_link(f), error="m").save(out, kind="svg", scale=4, border=2, xmldecl=False, svgns=True,
                                           title="UPI payment QR code")
    return out.getvalue().decode()
