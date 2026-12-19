"""Calendar connection for the signed-in user (booking page hosts): /users/me/calendar, and the OAuth callbacks
Google and Microsoft redirect the browser to (/integrations/{google,microsoft}-calendar/oauth/callback)."""
from fastapi import APIRouter, Query, Request, Response, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from app.api.deps import DB, CurrentUser
from app.core.config import settings
from app.core.rate_limit import hit_key
from app.services import audit_service
from app.services.agency import oauth_hop
from app.services.calendar import connections

router = APIRouter(prefix="/users/me/calendar", tags=["Calendar sync"])
public = APIRouter(prefix="/integrations/google-calendar", tags=["Calendar sync"])
public_microsoft = APIRouter(prefix="/integrations/microsoft-calendar", tags=["Calendar sync"])
public_zoom = APIRouter(prefix="/integrations/zoom", tags=["Calendar sync"])


class CalendarSettingsIn(BaseModel):
    calendar_id: str | None = Field(None, min_length=1, max_length=255)
    check_conflicts: bool | None = None


@router.get("")
def calendar_status(user: CurrentUser, db: DB):
    return connections.status(db, user)


def _connect(provider: str, request: Request, response: Response, user, db) -> dict:
    hit_key(f"calendar_connect:{user.id}", 20, 600)
    url, browser = connections.start(db, user, getattr(request.state, "session_id", None), provider,
                                     oauth_hop.agency_host(request))
    db.commit()
    response.set_cookie(connections.BROWSER_COOKIE, browser, max_age=connections.STATE_TTL,
                        path=connections.cookie_path(provider), secure=settings.COOKIE_SECURE, httponly=True,
                        samesite="lax")
    return {"url": url}


@router.post("/google/connect")
def connect(request: Request, response: Response, user: CurrentUser, db: DB):
    """Start "Connect Google Calendar": returns the Google consent URL to open in this browser tab."""
    return _connect("google", request, response, user, db)


@router.post("/microsoft/connect")
def connect_microsoft(request: Request, response: Response, user: CurrentUser, db: DB):
    """Start "Connect Outlook Calendar": returns the Microsoft consent URL to open in this browser tab."""
    return _connect("microsoft", request, response, user, db)


@router.post("/zoom/connect")
def connect_zoom(request: Request, response: Response, user: CurrentUser, db: DB):
    """Start "Connect Zoom" (meetings for bookings on Zoom pages): returns the Zoom consent URL."""
    return _connect("zoom", request, response, user, db)


@router.delete("/zoom", status_code=status.HTTP_204_NO_CONTENT)
def disconnect_zoom(user: CurrentUser, db: DB):
    connections.disconnect(db, user, "zoom")
    audit_service.record(db, "calendar.disconnected", actor_user_id=user.id, target_type="user", target_id=user.id,
                         summary="Disconnected Zoom")
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/calendars")
def calendars(user: CurrentUser, db: DB):
    out = connections.calendars(db, user)
    db.commit()  # a refreshed access token
    return out


@router.patch("")
def update_settings(body: CalendarSettingsIn, user: CurrentUser, db: DB):
    connections.update(db, user, calendar_id=body.calendar_id, check_conflicts=body.check_conflicts)
    db.commit()
    return connections.status(db, user)


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
def disconnect(user: CurrentUser, db: DB):
    c = connections.get(db, user.id)
    label = connections.LABELS.get(c.provider, "calendar") if c else "calendar"
    connections.disconnect(db, user)
    audit_service.record(db, "calendar.disconnected", actor_user_id=user.id, target_type="user", target_id=user.id,
                         summary=f"Disconnected {label}")
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@public.get("/oauth/callback", include_in_schema=False)
def oauth_callback(request: Request, db: DB, code: str | None = Query(None, max_length=2000),
                   state: str | None = Query(None, max_length=2000), error: str | None = Query(None, max_length=100)):
    """Google sends the browser here after the consent screen. The signed, single-use state names the user and
    their login session; the cookie set by /connect proves it is the same browser."""
    return _callback("google", request, db, code, state, error)


def _callback(provider: str, request: Request, db, code, state, error):
    # A flow started on an agency's address is forwarded there to finish (services/agency/oauth_hop.py).
    if hop := oauth_hop.forward(request, state, code=code, error=error):
        return oauth_hop.forward_response(hop)
    url = connections.callback(db, code=code, state=state, error=error,
                               browser_secret=request.cookies.get(connections.BROWSER_COOKIE), provider=provider)
    resp = RedirectResponse(url, status_code=302)
    resp.delete_cookie(connections.BROWSER_COOKIE, path=connections.cookie_path(provider),
                       secure=settings.COOKIE_SECURE, httponly=True, samesite="lax")
    return resp


@public_microsoft.get("/oauth/callback", include_in_schema=False)
def oauth_callback_microsoft(request: Request, db: DB, code: str | None = Query(None, max_length=4000),
                             state: str | None = Query(None, max_length=2000),
                             error: str | None = Query(None, max_length=100)):
    """Microsoft sends the browser here after the consent screen (same checks as Google's callback)."""
    return _callback("microsoft", request, db, code, state, error)


@public_zoom.get("/oauth/callback", include_in_schema=False)
def oauth_callback_zoom(request: Request, db: DB, code: str | None = Query(None, max_length=4000),
                        state: str | None = Query(None, max_length=2000),
                        error: str | None = Query(None, max_length=100)):
    return _callback("zoom", request, db, code, state, error)


# ------------------------------------------------------------------ finishing on an agency's address


def _finish(provider: str, request: Request, db, t: str):
    """Finish a calendar connection started on an agency's own address (services/agency/oauth_hop.py)."""
    return oauth_hop.finish_response(request, t, cookie=connections.BROWSER_COOKIE,
                                     cookie_path=connections.cookie_path(provider),
                                     run=lambda h, browser: connections.callback(
                                         db, code=h["code"], state=h["state"], error=h["error"],
                                         browser_secret=browser, provider=provider))


@public.get("/oauth/finish", include_in_schema=False)
def oauth_finish(request: Request, db: DB, t: str = Query(..., max_length=6000)):
    return _finish("google", request, db, t)


@public_microsoft.get("/oauth/finish", include_in_schema=False)
def oauth_finish_microsoft(request: Request, db: DB, t: str = Query(..., max_length=6000)):
    return _finish("microsoft", request, db, t)


@public_zoom.get("/oauth/finish", include_in_schema=False)
def oauth_finish_zoom(request: Request, db: DB, t: str = Query(..., max_length=6000)):
    return _finish("zoom", request, db, t)
