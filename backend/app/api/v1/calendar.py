"""Google Calendar connection for the signed-in user (booking page hosts): /users/me/calendar, and the OAuth
callback Google redirects the browser to (/integrations/google-calendar/oauth/callback)."""
from fastapi import APIRouter, Query, Request, Response, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from app.api.deps import DB, CurrentUser
from app.core.config import settings
from app.core.rate_limit import hit_key
from app.services import audit_service
from app.services.calendar import connections

router = APIRouter(prefix="/users/me/calendar", tags=["Calendar sync"])
public = APIRouter(prefix="/integrations/google-calendar", tags=["Calendar sync"])


class CalendarSettingsIn(BaseModel):
    calendar_id: str | None = Field(None, min_length=1, max_length=255)
    check_conflicts: bool | None = None


@router.get("")
def calendar_status(user: CurrentUser, db: DB):
    return connections.status(db, user)


@router.post("/google/connect")
def connect(request: Request, response: Response, user: CurrentUser, db: DB):
    """Start "Connect Google Calendar": returns the Google consent URL to open in this browser tab."""
    hit_key(f"calendar_connect:{user.id}", 20, 600)
    url, browser = connections.start(db, user, getattr(request.state, "session_id", None))
    db.commit()
    response.set_cookie(connections.BROWSER_COOKIE, browser, max_age=connections.STATE_TTL,
                        path=connections.cookie_path(), secure=settings.COOKIE_SECURE, httponly=True, samesite="lax")
    return {"url": url}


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
    connections.disconnect(db, user)
    audit_service.record(db, "calendar.disconnected", actor_user_id=user.id, target_type="user", target_id=user.id,
                         summary="Disconnected Google Calendar")
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@public.get("/oauth/callback", include_in_schema=False)
def oauth_callback(request: Request, db: DB, code: str | None = Query(None, max_length=2000),
                   state: str | None = Query(None, max_length=2000), error: str | None = Query(None, max_length=100)):
    """Google sends the browser here after the consent screen. The signed, single-use state names the user and
    their login session; the cookie set by /connect proves it is the same browser."""
    url = connections.callback(db, code=code, state=state, error=error,
                               browser_secret=request.cookies.get(connections.BROWSER_COOKIE))
    resp = RedirectResponse(url, status_code=302)
    resp.delete_cookie(connections.BROWSER_COOKIE, path=connections.cookie_path(), secure=settings.COOKIE_SECURE,
                       httponly=True, samesite="lax")
    return resp
