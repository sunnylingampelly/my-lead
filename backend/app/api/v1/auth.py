from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi.responses import RedirectResponse

from app.api.deps import DB, CurrentUser, ip_of
from app.core import host_org
from app.core.config import settings
from app.core.errors import Forbidden, NotFound, Unauthorized
from app.core.rate_limit import rate_limit
from app.schemas.auth import (
    AuthResponse,
    CodeRequest,
    EmailRequest,
    GoogleFinishRequest,
    GoogleStartRequest,
    LoginRequest,
    MfaChallengeOut,
    MfaLoginRequest,
    RegisterRequest,
    ResetPasswordRequest,
    TokenRequest,
    UserOut,
)
from app.schemas.common import Message
from app.services import auth_service, google_login, invitation_service, mfa_service

router = APIRouter(prefix="/auth", tags=["Authentication"])


def _set_refresh_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        settings.REFRESH_COOKIE_NAME,
        token,
        max_age=settings.REFRESH_TOKEN_TTL_DAYS * 86400,
        httponly=True,
        secure=settings.COOKIE_SECURE,
        samesite="strict",
        path=f"{settings.API_V1_PREFIX}/auth",
    )


def _clear_refresh_cookie(response: Response) -> None:
    response.delete_cookie(settings.REFRESH_COOKIE_NAME, path=f"{settings.API_V1_PREFIX}/auth",
                           secure=settings.COOKIE_SECURE, httponly=True, samesite="strict")


def user_out(db, user) -> UserOut:
    out = UserOut.model_validate(user)
    out.mfa_setup_required = mfa_service.setup_required(db, user)
    out.mfa_recommended = bool(user.is_platform_admin) and not user.mfa_enabled
    return out


def _auth_response(response: Response, issued: auth_service.IssuedTokens, db=None) -> AuthResponse:
    _set_refresh_cookie(response, issued.refresh_token)
    user = user_out(db, issued.user) if db is not None else UserOut.model_validate(issued.user)
    return AuthResponse(access_token=issued.access_token, expires_in=issued.expires_in, user=user)


@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED,
             dependencies=[Depends(rate_limit("register", settings.RATE_LIMIT_REGISTER_PER_MINUTE))])
def register(body: RegisterRequest, request: Request, response: Response, db: DB):
    """Create an account and sign in. A verification email is sent unless the user registered
    through an invitation link addressed to the same email, which proves inbox ownership."""
    ip = ip_of(request)
    if not body.invitation_token:
        from app.services.agency import domains

        if domains.org_for_host(db, request.headers.get("host")):
            # An agency's own address (white label): only people the agency invites can make an account there.
            raise Forbidden("Sign-up is by invitation only here. Ask whoever runs this workspace to invite you.",
                            code="SIGNUP_CLOSED")
    user = auth_service.register(db, email=body.email, password=body.password, full_name=body.full_name, ip=ip)
    token = None
    if body.invitation_token:
        invitation_service.accept(db, user, body.invitation_token)
    if user.email_verified_at is None:
        # No invitation, or one whose link the admin copied by hand (that doesn't prove the inbox).
        token, code = auth_service.create_email_verification(db, user)
    issued = auth_service.issue_session(db, user, family_id=None, user_agent=request.headers.get("user-agent"), ip=ip)
    db.commit()
    if token:
        auth_service.send_verification_email(user, token, code)
    else:
        auth_service.send_welcome_email(user)
    return _auth_response(response, issued)


@router.post("/login", response_model=AuthResponse | MfaChallengeOut, dependencies=[Depends(rate_limit("login"))])
def login(body: LoginRequest, request: Request, response: Response, db: DB):
    """Password sign-in. Accounts with two-factor authentication get `{"mfa_required": true,
    "code": "MFA_REQUIRED", "mfa_token": ...}` instead of tokens; finish with POST /auth/login/mfa."""
    issued = auth_service.login(db, email=body.email, password=body.password,
                                user_agent=request.headers.get("user-agent"), ip=ip_of(request))
    if not host_org.allows_user(db, issued.user):  # before the session is saved
        raise host_org.wrong_address_error()
    db.commit()
    if isinstance(issued, auth_service.MfaChallenge):
        return MfaChallengeOut(mfa_token=issued.token, expires_in=mfa_service.CHALLENGE_TTL_SECONDS)
    return _auth_response(response, issued, db)


@router.post("/login/mfa", response_model=AuthResponse, dependencies=[Depends(rate_limit("login_mfa", 20))])
def login_mfa(body: MfaLoginRequest, request: Request, response: Response, db: DB):
    """Second sign-in step: the challenge token from /auth/login plus a 6-digit authenticator code or a
    one-time recovery code. Five wrong codes in a row lock the second step for 15 minutes."""
    issued = auth_service.complete_mfa_login(db, token=body.mfa_token, code=body.code,
                                             user_agent=request.headers.get("user-agent"), ip=ip_of(request))
    if not host_org.allows_user(db, issued.user):
        raise host_org.wrong_address_error()
    db.commit()
    return _auth_response(response, issued, db)


@router.post("/refresh", response_model=AuthResponse, dependencies=[Depends(rate_limit("refresh", 120))])
def refresh(request: Request, response: Response, db: DB):
    """Exchange the httpOnly refresh cookie for a new access token. The refresh token rotates."""
    token = request.cookies.get(settings.REFRESH_COOKIE_NAME)
    if not token:
        raise Unauthorized("Not signed in", code="NO_REFRESH_TOKEN")
    try:
        issued = auth_service.refresh(db, refresh_token=token, user_agent=request.headers.get("user-agent"),
                                      ip=ip_of(request))
    except Unauthorized:
        _clear_refresh_cookie(response)
        raise
    db.commit()
    return _auth_response(response, issued, db)


@router.post("/logout", response_model=Message)
def logout(request: Request, response: Response, db: DB):
    """Revoke the current session family. Works with an expired access token, using the cookie."""
    auth_service.logout(db, session_id=None, refresh_token=request.cookies.get(settings.REFRESH_COOKIE_NAME))
    db.commit()
    _clear_refresh_cookie(response)
    return Message(message="Signed out")


@router.post("/verify-email", response_model=UserOut, dependencies=[Depends(rate_limit("verify", 30))])
def verify_email(body: TokenRequest, db: DB):
    user, newly = auth_service.verify_email(db, body.token)
    db.commit()
    if newly:
        auth_service.send_welcome_email(user)
    return UserOut.model_validate(user)


@router.post("/verify-email-code", response_model=UserOut, dependencies=[Depends(rate_limit("verify_code", 10))])
def verify_email_code(body: CodeRequest, user: CurrentUser, db: DB):
    """The signed-in user types the 6-digit code from their verification email."""
    if user.email_verified:
        return UserOut.model_validate(user)
    newly = auth_service.verify_email_code(db, user, body.code)
    db.commit()
    if newly:
        auth_service.send_welcome_email(user)
    return UserOut.model_validate(user)


@router.post("/resend-verification", response_model=Message, dependencies=[Depends(rate_limit("resend", 5))])
def resend_verification(user: CurrentUser, db: DB):
    if user.email_verified:
        return Message(message="Email already verified")
    token, code = auth_service.create_email_verification(db, user)
    db.commit()
    auth_service.send_verification_email(user, token, code)
    return Message(message="We sent a new code to your email")


@router.post("/forgot-password", response_model=Message, status_code=status.HTTP_202_ACCEPTED,
             dependencies=[Depends(rate_limit("forgot", 5))])
def forgot_password(body: EmailRequest, request: Request, db: DB):
    auth_service.request_password_reset(db, email=body.email, ip=ip_of(request))
    return Message(message="If an account exists for that email, a reset link has been sent")


@router.post("/reset-password", response_model=Message, dependencies=[Depends(rate_limit("reset", 10))])
def reset_password(body: ResetPasswordRequest, request: Request, response: Response, db: DB):
    user = auth_service.reset_password(db, token=body.token, new_password=body.new_password, ip=ip_of(request))
    db.commit()
    auth_service.send_password_changed_email(user, via_reset=True, ip=ip_of(request))
    _clear_refresh_cookie(response)
    return Message(message="Password updated. Please sign in with your new password.")



# ------------------------------------------------------------------ Continue with Google


def _clear_google_cookie(response: Response) -> None:
    response.delete_cookie(google_login.COOKIE, path=google_login.cookie_path(), secure=settings.COOKIE_SECURE,
                           httponly=True, samesite="lax")


@router.get("/providers")
def providers() -> dict:
    """Which extra sign-in methods the login and sign-up pages should offer."""
    return {"google": google_login.enabled()}


@router.post("/google/start", dependencies=[Depends(rate_limit("google_start", 20))])
def google_start(body: GoogleStartRequest, request: Request, response: Response) -> dict:
    """Begin "Continue with Google": returns Google's URL for the browser to open. Works for new and existing
    accounts alike."""
    if not google_login.enabled():
        raise NotFound("Sign in with Google isn't available", code="GOOGLE_SIGNIN_DISABLED")
    from app.core import host_org

    agency = request.headers.get("host") if host_org.current.get() else None
    url, browser = google_login.start(body.next, google_login._agency_host(agency))
    # Lax, not Strict: Google's redirect back to /callback is a cross-site top-level navigation.
    response.set_cookie(google_login.COOKIE, browser, max_age=google_login.STATE_TTL, path=google_login.cookie_path(),
                        httponly=True, secure=settings.COOKIE_SECURE, samesite="lax")
    return {"url": url}


@router.get("/google/go", include_in_schema=False, dependencies=[Depends(rate_limit("google_start", 20))])
def google_go(s: str = Query(..., max_length=4000)):
    """The hop for a sign-in started on an agency's own address: sets Lead Orbit's cookie and goes to Google."""
    try:
        url, browser = google_login.go(s)
    except google_login.SignInError as exc:
        return RedirectResponse(google_login._back_error(exc.code), status_code=302)
    resp = RedirectResponse(url, status_code=302)
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.set_cookie(google_login.COOKIE, browser, max_age=google_login.STATE_TTL, path=google_login.cookie_path(),
                    httponly=True, secure=settings.COOKIE_SECURE, samesite="lax")
    return resp


@router.get("/google/callback", include_in_schema=False)
def google_callback(request: Request, db: DB, code: str | None = Query(None, max_length=4000),
                    state: str | None = Query(None, max_length=4000), error: str | None = Query(None, max_length=200)):
    url = google_login.callback(db, code=code, state=state, error=error,
                                browser=request.cookies.get(google_login.COOKIE), ip=ip_of(request))
    resp = RedirectResponse(url, status_code=302)
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["Referrer-Policy"] = "no-referrer"
    if "google_error=" in url:
        _clear_google_cookie(resp)
    return resp


@router.post("/google/finish", response_model=AuthResponse | MfaChallengeOut,
             dependencies=[Depends(rate_limit("google_finish", 20))])
def google_finish(body: GoogleFinishRequest, request: Request, response: Response, db: DB):
    """Last step: the ticket from the URL fragment (with the cookie set by /google/start) opens the session, or
    returns the two-step challenge like /auth/login."""
    issued = google_login.finish(db, ticket=body.ticket, browser=request.cookies.get(google_login.COOKIE),
                                 user_agent=request.headers.get("user-agent"), ip=ip_of(request))
    db.commit()
    _clear_google_cookie(response)
    if isinstance(issued, auth_service.MfaChallenge):
        return MfaChallengeOut(mfa_token=issued.token, expires_in=mfa_service.CHALLENGE_TTL_SECONDS)
    return _auth_response(response, issued, db)
