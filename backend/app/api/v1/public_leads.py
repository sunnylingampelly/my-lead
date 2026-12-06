"""Inbound lead webhooks: JustDial, IndiaMART, 99acres, MagicBricks, Housing.com, Google Ads lead forms,
Zapier/Make and customers' own websites post leads to /public/leads/{key}.

No authentication beyond the unguessable key in the URL (plus Google's `google_key` for Google Ads sources).
Requests are rate limited per IP and per source, and bodies are capped at intake.MAX_BYTES. GET is accepted
with the lead in the query string, for portals that can only call a URL."""
from fastapi import APIRouter, Depends, Request
from starlette.concurrency import run_in_threadpool

from app.api.deps import DB
from app.core.errors import Forbidden, ValidationFailed
from app.core.rate_limit import client_ip, rate_limit
from app.services.lead_sources import intake

router = APIRouter(prefix="/public/leads", tags=["Lead sources (public)"])


async def _read_body(request: Request) -> bytes:
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > intake.MAX_BYTES:
        raise intake.PayloadTooLarge(f"The body is larger than {intake.MAX_BYTES // 1024} KB")
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > intake.MAX_BYTES:
            raise intake.PayloadTooLarge(f"The body is larger than {intake.MAX_BYTES // 1024} KB")
        chunks.append(chunk)
    return b"".join(chunks)


@router.api_route("/{key}", methods=["GET", "POST"],
                  dependencies=[Depends(rate_limit("lead_webhook", 300))])
async def receive_lead(key: str, request: Request, db: DB):
    body = await _read_body(request) if request.method == "POST" else b""
    ct = request.headers.get("content-type") or ""
    form_items = None
    if body and ct.lower().startswith("multipart/form-data"):
        request._body = body  # let Starlette parse the bytes already read (and size-checked)
        try:
            form = await request.form(max_files=0, max_fields=intake.MAX_FIELDS)
        except Exception as exc:  # noqa: BLE001 - malformed multipart from the internet
            raise ValidationFailed("Couldn't read the form data", code="INVALID_PAYLOAD") from exc
        form_items = [(k, v) for k, v in form.multi_items() if isinstance(v, str)]
    return await run_in_threadpool(_process, db, key, body, ct, list(request.query_params.multi_items()),
                                   form_items, client_ip(request))


def _process(db, key: str, body: bytes, ct: str, query: list, form_items: list | None, ip: str):
    src = intake.public_source(db, key)
    intake.check_rate(src, ip)
    try:
        payloads = intake.parse_payloads(body, ct, query, form_items)
    except intake.LeadError as exc:
        intake.log_delivery(db, src, "error", str(exc),
                            {"_body": body[:2000].decode("utf-8", errors="replace")} if body else {}, ip=ip)
        intake.trim_log(db, src.id)
        db.commit()
        raise ValidationFailed(str(exc), code="INVALID_PAYLOAD") from None
    try:
        intake.check_access(db, src, payloads, ip)
    except Forbidden:
        db.commit()  # keep the "rejected" log entry
        raise
    results = intake.receive(db, src, payloads, ip=ip)
    db.commit()
    out = [{"ok": r.delivery.status == "ok", "status": r.delivery.outcome or "error", "message": r.delivery.message,
            "id": r.delivery.id} for r in results]
    if len(out) == 1:
        if not out[0]["ok"]:
            raise ValidationFailed(out[0]["message"] or "The lead was not accepted", code="LEAD_REJECTED")
        return out[0]
    return {"ok": all(o["ok"] for o in out), "results": out}
