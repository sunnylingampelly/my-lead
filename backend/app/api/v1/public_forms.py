"""Public lead form endpoints called from customers' websites (CORS handled for /public/forms in main.py).

No authentication: the form's public id identifies it, and every request is rate limited, checked
against the form's allowed domains and validated against the published definition."""
from fastapi import APIRouter, File, Form, Request, Response, UploadFile, status

from app.api.deps import DB
from app.core.rate_limit import client_ip
from app.schemas.forms import EventIn, SubmitIn
from app.services.forms import submit as svc
from app.services.notifications import enqueue_system_email

router = APIRouter(prefix="/public/forms/{public_id}", tags=["Lead forms (public)"])


@router.get("")
def form_config(public_id: str, db: DB, response: Response):
    """What the loader needs to decide when and how to show a popup / slide-in / floating form."""
    f = svc.public_form(db, public_id)
    d = f.published
    response.headers["Cache-Control"] = "public, max-age=60"
    return {"public_id": f.public_id, "name": f.name, "version": f.published_version, "display": d["display"],
            "button_color": d["design"]["button_color"], "button_text_color": d["design"]["button_text_color"]}


@router.post("/event", status_code=status.HTTP_204_NO_CONTENT)
def form_event(public_id: str, body: EventIn, request: Request, db: DB):
    """A view, the first interaction (start), or leaving after starting without submitting (abandon, with the
    last field), for the funnel. Cheap and silently rate limited."""
    f = svc.public_form(db, public_id)
    svc.track_event(db, f, body.type, client_ip(request), body.field)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/upload")
async def upload_file(public_id: str, request: Request, db: DB, field: str = Form(..., max_length=40),
                      render_token: str = Form("", max_length=200), file: UploadFile = File(...)):
    """A file for a file-upload field, before the form is sent. Returns a token the submission carries."""
    from app.core.errors import RateLimited, ValidationFailed
    from app.services.forms import files, security
    from app.utils.contact_normalize import InvalidValue

    f = svc.public_form(db, public_id)
    ip = client_ip(request)
    if security.over_limit("upload_ip", f"{ip}:{f.id}") or security.over_limit("upload_form", f.id):
        raise RateLimited("Too many uploads. Please wait a few minutes and try again.")
    if security.rendered_at(f.public_id, render_token) is None:
        raise ValidationFailed("This form has expired. Reload the page and try again.", code="INVALID_TOKEN")
    fld = next((x for x in f.published["fields"] if x["id"] == field and x["type"] == "file"), None)
    if fld is None:
        raise ValidationFailed("Unknown file field", code="INVALID_FIELD")
    data = await file.read(files.MAX_MB * 1024 * 1024 + 1)
    try:
        return files.store_upload(f, fld, file.filename or "file", data)
    except InvalidValue as exc:
        raise ValidationFailed(str(exc), code="INVALID_FILE") from exc


@router.post("/submit")
def submit_form(public_id: str, body: SubmitIn, request: Request, db: DB):
    f = svc.public_form(db, public_id)
    out = svc.submit(db, f, body, ip=client_ip(request), origin=request.headers.get("origin"),
                     user_agent=request.headers.get("user-agent"),
                     country=request.headers.get("cf-ipcountry"))
    db.commit()
    from app.services.mail_templates import branded

    with branded(f.organization_id):  # the agency's name as the sender on white label
        for kind, to, name, email in out.emails:
            enqueue_system_email(kind, to, name, email)
    if out.confirm:
        svc.send_confirmation(db, out.confirm[0])
    if out.autoreply:
        from app.tasks.email import send_form_autoreply
        from app.workers.dispatch import dispatch

        dispatch(send_form_autoreply, out.autoreply)
    return out.response
