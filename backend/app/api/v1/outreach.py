"""Outreach: cold email sequences to prospects from the customer's own mailboxes (SMTP + IMAP with an app password),
never through the platform's shared sending. Scoped to /apps/{app_id}/outreach; Pro only (the prospects feature).
Sending and reading replies run as Celery tasks on the "prospects" queue. The public unsubscribe page and the
RFC 8058 one-click target live under /public/outreach/unsubscribe/{token}."""
import html

from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi.responses import HTMLResponse, RedirectResponse

from app.api.deps import DB, AppCtx, ip_of, not_own_records_role
from app.core.config import settings
from app.core.permissions import Perm
from app.core.rate_limit import hit_key, rate_limit
from app.models import Application, ApplicationSettings, Organization
from app.models.outreach import OutreachEnrollment, OutreachMailbox
from app.schemas.outreach import (
    AddProspects,
    ApproveAll,
    EnrollmentUpdate,
    Launch,
    MailboxCreate,
    MailboxTest,
    MailboxUpdate,
    OAuthStart,
    SequenceCreate,
    SequenceUpdate,
)
from app.services.agency import oauth_hop
from app.services.outreach import oauth, results, service
from app.utils.contact_normalize import mask_email

router = APIRouter(prefix="/apps/{app_id}/outreach", tags=["Outreach"], dependencies=[Depends(not_own_records_role)])
public = APIRouter(tags=["Public outreach"])
oauth_public = APIRouter(prefix="/integrations/outreach", tags=["Public outreach"])


@router.get("/meta")
def outreach_meta(ctx: AppCtx, db: DB):
    return service.meta(db, ctx)


# ------------------------------------------------------------------ mailboxes


@router.get("/mailboxes")
def list_mailboxes(ctx: AppCtx, db: DB):
    return service.list_mailboxes(db, ctx)


@router.post("/mailboxes/test")
def test_settings(body: MailboxTest, ctx: AppCtx, db: DB):
    """Check SMTP and IMAP sign-in with settings that aren't saved yet."""
    return service.test_settings(db, ctx, body)


@router.post("/mailboxes", status_code=status.HTTP_201_CREATED)
def create_mailbox(body: MailboxCreate, ctx: AppCtx, db: DB):
    mb = service.create_mailbox(db, ctx, body)
    db.commit()
    return service.mailbox_out(mb)


@router.patch("/mailboxes/{mailbox_id}")
def update_mailbox(mailbox_id: str, body: MailboxUpdate, ctx: AppCtx, db: DB):
    mb, result = service.update_mailbox(db, ctx, mailbox_id, body)
    db.commit()
    return {**service.mailbox_out(mb), "test": result}


@router.post("/mailboxes/{mailbox_id}/test")
def test_mailbox(mailbox_id: str, ctx: AppCtx, db: DB):
    result = service.test_mailbox(db, ctx, mailbox_id)
    db.commit()
    return result


@router.get("/mailboxes/{mailbox_id}/dns")
def mailbox_dns(mailbox_id: str, ctx: AppCtx, db: DB, selector: str | None = None, force: bool = False):
    return service.mailbox_dns(db, ctx, mailbox_id, selector, force)


@router.delete("/mailboxes/{mailbox_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_mailbox(mailbox_id: str, ctx: AppCtx, db: DB):
    service.delete_mailbox(db, ctx, mailbox_id)
    db.commit()


@router.post("/mailboxes/oauth/{provider}/start")
def oauth_start(provider: str, body: OAuthStart, request: Request, response: Response, ctx: AppCtx, db: DB):
    """Start "Sign in with Microsoft / Google" for a mailbox: returns the consent URL to open in this browser tab.
    With mailbox_id, reconnects that mailbox (the same account must sign in)."""
    ctx.require(Perm.SETTINGS_WRITE)
    service._gate(db, ctx)
    hit_key(f"outreach_oauth:{ctx.user.id if ctx.user else 'x'}", 20, 600)
    url, browser = oauth.start(db, ctx, provider, getattr(request.state, "session_id", None), body.mailbox_id,
                               oauth_hop.agency_host(request))
    db.commit()
    response.set_cookie(oauth.BROWSER_COOKIE, browser, max_age=oauth.STATE_TTL, path=oauth.cookie_path(),
                        secure=settings.COOKIE_SECURE, httponly=True, samesite="lax")
    return {"url": url}


@oauth_public.get("/{provider}/oauth/callback", include_in_schema=False)
def oauth_callback(provider: str, request: Request, db: DB, code: str | None = Query(None, max_length=4000),
                   state: str | None = Query(None, max_length=2000), error: str | None = Query(None, max_length=100),
                   error_description: str | None = Query(None, max_length=2000),
                   admin_consent: str | None = Query(None, max_length=10),
                   tenant: str | None = Query(None, max_length=64)):
    """Microsoft or Google send the browser here after the consent screen. The signed, single-use state names the
    user, the application and their login session; the cookie set by /start proves it is the same browser. Always
    redirects to our own frontend. A flow started on an agency's address is forwarded there to finish."""
    if hop := oauth_hop.forward(request, state, code=code, error=error, error_description=error_description):
        return oauth_hop.forward_response(hop)
    url = oauth.callback(db, provider, code=code, state=state, error=error, error_description=error_description,
                         browser_secret=request.cookies.get(oauth.BROWSER_COOKIE), admin_consent=admin_consent,
                         tenant=tenant)
    resp = RedirectResponse(url, status_code=302)
    resp.delete_cookie(oauth.BROWSER_COOKIE, path=oauth.cookie_path(), secure=settings.COOKIE_SECURE, httponly=True,
                       samesite="lax")
    return resp


@oauth_public.get("/{provider}/oauth/finish", include_in_schema=False)
def oauth_finish(provider: str, request: Request, db: DB, t: str = Query(..., max_length=6000)):
    """Finish a mailbox connection started on an agency's own address (services/agency/oauth_hop.py)."""
    return oauth_hop.finish_response(request, t, cookie=oauth.BROWSER_COOKIE, cookie_path=oauth.cookie_path(),
                                     run=lambda h, browser: oauth.callback(
                                         db, provider, code=h["code"], state=h["state"], error=h["error"],
                                         error_description=h["error_description"], browser_secret=browser))


# ------------------------------------------------------------------ sequences


@router.get("/results")
def outreach_results(ctx: AppCtx, db: DB, days: int = Query(30, ge=0, le=90), sequence_id: str | None = None):
    """Results for a period (7, 30, 90 days, or 0 for all time), for every sequence or one."""
    return results.results(db, ctx, days, sequence_id)


@router.get("/sequences")
def list_sequences(ctx: AppCtx, db: DB):
    return service.list_sequences(db, ctx)


@router.post("/sequences", status_code=status.HTTP_201_CREATED)
def create_sequence(body: SequenceCreate, ctx: AppCtx, db: DB):
    s = service.create_sequence(db, ctx, body)
    db.commit()
    return service.sequence_out(db, s)


@router.get("/sequences/{sequence_id}")
def get_sequence(sequence_id: str, ctx: AppCtx, db: DB):
    return service.get_sequence(db, ctx, sequence_id)


@router.patch("/sequences/{sequence_id}")
def update_sequence(sequence_id: str, body: SequenceUpdate, ctx: AppCtx, db: DB):
    s = service.update_sequence(db, ctx, sequence_id, body)
    db.commit()
    return service.sequence_out(db, s)


@router.delete("/sequences/{sequence_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_sequence(sequence_id: str, ctx: AppCtx, db: DB):
    service.delete_sequence(db, ctx, sequence_id)
    db.commit()


@router.post("/sequences/{sequence_id}/launch")
def launch_sequence(sequence_id: str, body: Launch, request: Request, ctx: AppCtx, db: DB):
    s = service.launch(db, ctx, sequence_id, body.acknowledge, ip_of(request))
    db.commit()
    return service.sequence_out(db, s)


@router.post("/sequences/{sequence_id}/pause")
def pause_sequence(sequence_id: str, ctx: AppCtx, db: DB):
    s = service.set_status(db, ctx, sequence_id, "paused")
    db.commit()
    return service.sequence_out(db, s)


@router.post("/sequences/{sequence_id}/resume")
def resume_sequence(sequence_id: str, ctx: AppCtx, db: DB):
    s = service.set_status(db, ctx, sequence_id, "active")
    db.commit()
    return service.sequence_out(db, s)


@router.get("/sequences/{sequence_id}/preview")
def preview_sequence(sequence_id: str, ctx: AppCtx, db: DB, enrollment_id: str | None = Query(None, max_length=36)):
    return service.preview(db, ctx, sequence_id, enrollment_id)


@router.post("/sequences/{sequence_id}/enrollments")
def add_prospects(sequence_id: str, body: AddProspects, ctx: AppCtx, db: DB):
    out = service.add_prospects(db, ctx, sequence_id, body)
    if body.dry_run:
        db.rollback()
    else:
        db.commit()
    return out


@router.get("/sequences/{sequence_id}/enrollments")
def list_enrollments(sequence_id: str, ctx: AppCtx, db: DB, status_: str | None = Query(None, alias="status"),
                     q: str | None = Query(None, max_length=80), page: int = Query(1, ge=1),
                     page_size: int = Query(25, ge=1, le=100)):
    return service.list_enrollments(db, ctx, sequence_id, status=status_, q=q, page=page, page_size=page_size)


@router.get("/sequences/{sequence_id}/approvals")
def list_approvals(sequence_id: str, ctx: AppCtx, db: DB, limit: int = Query(50, ge=1, le=200)):
    return service.approvals(db, ctx, sequence_id, limit)


@router.post("/sequences/{sequence_id}/approve-all")
def approve_all(sequence_id: str, body: ApproveAll, ctx: AppCtx, db: DB):
    out = service.approve_all(db, ctx, sequence_id, body.enrollment_ids)
    db.commit()
    return out


@router.post("/sequences/{sequence_id}/personal-lines", status_code=status.HTTP_202_ACCEPTED)
def personal_lines(sequence_id: str, ctx: AppCtx, db: DB, body: ApproveAll | None = None):
    """Write the AI personal line ({{personal_line}}) for prospects that don't have one yet (metered)."""
    from app.tasks.outreach import personal_lines_task
    from app.workers.dispatch import dispatch

    n = service.request_personal_lines(db, ctx, sequence_id, body.enrollment_ids if body else None)
    db.commit()
    if n:
        dispatch(personal_lines_task, sequence_id)
    return {"queued": n}


# ------------------------------------------------------------------ one prospect in a sequence


@router.get("/enrollments/{enrollment_id}")
def get_enrollment(enrollment_id: str, ctx: AppCtx, db: DB):
    return service.get_enrollment(db, ctx, enrollment_id)


@router.patch("/enrollments/{enrollment_id}")
def update_enrollment(enrollment_id: str, body: EnrollmentUpdate, ctx: AppCtx, db: DB):
    e = service.update_enrollment(db, ctx, enrollment_id, body)
    db.commit()
    return service.get_enrollment(db, ctx, e.id)


@router.post("/enrollments/{enrollment_id}/approve")
def approve(enrollment_id: str, ctx: AppCtx, db: DB):
    e = service.approve(db, ctx, enrollment_id)
    db.commit()
    return service.get_enrollment(db, ctx, e.id)


@router.post("/enrollments/{enrollment_id}/skip")
def skip(enrollment_id: str, ctx: AppCtx, db: DB):
    e = service.stop(db, ctx, enrollment_id, "Skipped in review")
    db.commit()
    return service.get_enrollment(db, ctx, e.id)


@router.post("/enrollments/{enrollment_id}/stop")
def stop(enrollment_id: str, ctx: AppCtx, db: DB):
    e = service.stop(db, ctx, enrollment_id, "Stopped")
    db.commit()
    return service.get_enrollment(db, ctx, e.id)


@router.post("/enrollments/{enrollment_id}/resume")
def resume(enrollment_id: str, ctx: AppCtx, db: DB):
    e = service.resume_enrollment(db, ctx, enrollment_id)
    db.commit()
    return service.get_enrollment(db, ctx, e.id)


@router.delete("/enrollments/{enrollment_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove(enrollment_id: str, ctx: AppCtx, db: DB):
    service.remove(db, ctx, enrollment_id)
    db.commit()


# ------------------------------------------------------------------ public unsubscribe (no sign-in)

NO_STORE = {"Cache-Control": "no-store, no-cache, must-revalidate, private", "Pragma": "no-cache"}


def _page(title: str, body: str) -> HTMLResponse:
    return HTMLResponse(
        "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" "
        "content=\"width=device-width,initial-scale=1\"><meta name=\"robots\" content=\"noindex\">"
        f"<title>{html.escape(title)}</title><style>body{{font-family:Arial,Helvetica,sans-serif;background:#f6f7f9;"
        "color:#111827;margin:0;padding:48px 16px}}main{{max-width:440px;margin:0 auto;background:#fff;"
        "border:1px solid #e5e7eb;border-radius:12px;padding:28px}}h1{{font-size:20px;margin:0 0 12px}}"
        "p{{font-size:14px;line-height:1.5;color:#374151}}button{{background:#111827;color:#fff;border:0;"
        "border-radius:8px;padding:10px 16px;font-size:14px;cursor:pointer}}</style></head><body><main>"
        f"<h1>{html.escape(title)}</h1>{body}</main></body></html>", headers=NO_STORE)


def _sender_name(db, e: OutreachEnrollment) -> str:
    mb = db.get(OutreachMailbox, e.mailbox_id) if e.mailbox_id else None
    s = db.query(ApplicationSettings).filter(ApplicationSettings.application_id == e.application_id).first()
    org = db.get(Organization, e.organization_id)
    app = db.get(Application, e.application_id)
    return ((s.business_name if s and s.business_name else None) or (mb.from_name if mb else None)
            or (org.name if org else None) or (app.name if app else "the sender"))


def _enrollment_from(db, token: str) -> OutreachEnrollment | None:
    from app.services.outreach.render import read_unsubscribe_token

    eid = read_unsubscribe_token(token)
    return db.get(OutreachEnrollment, eid) if eid else None


@public.get("/public/outreach/unsubscribe/{token}", include_in_schema=False,
            dependencies=[Depends(rate_limit("outreach_unsub", 60))])
def unsubscribe_page(token: str, db: DB):
    e = _enrollment_from(db, token)
    if e is None:
        return _page("Link not valid", "<p>This unsubscribe link isn't valid. Reply to the email with "
                                       "“unsubscribe” and the sender will remove you.</p>")
    who = html.escape(_sender_name(db, e))
    if e.status == "unsubscribed":
        return _page("You’re unsubscribed", f"<p>{html.escape(mask_email(e.email_key))} won't get more emails from "
                                            f"{who}.</p>")
    return _page("Unsubscribe", f"<p>Stop emails from {who} to {html.escape(mask_email(e.email_key))}?</p>"
                                f"<form method=\"post\"><button type=\"submit\">Unsubscribe</button></form>")


@public.post("/public/outreach/unsubscribe/{token}", include_in_schema=False,
             dependencies=[Depends(rate_limit("outreach_unsub", 60))])
def unsubscribe(token: str, db: DB):
    """The confirm button on the page, and the RFC 8058 List-Unsubscribe-Post one-click target."""
    from app.services.outreach.replies import unsubscribe as do_unsubscribe

    e = _enrollment_from(db, token)
    if e is None:
        return _page("Link not valid", "<p>This unsubscribe link isn't valid.</p>")
    do_unsubscribe(db, e, "Unsubscribed (link)")
    db.commit()
    who = html.escape(_sender_name(db, e))
    return _page("You’re unsubscribed", f"<p>{html.escape(mask_email(e.email_key))} won't get more emails from "
                                        f"{who}.</p>")
