from fastapi import APIRouter, Depends, Request, status
from sqlalchemy import select

from app.api.deps import DB, CurrentUser, ip_of
from app.api.v1.auth import user_out
from app.core.errors import NotFound, ValidationFailed
from app.core.rate_limit import rate_limit
from app.models import UserSession
from app.schemas.auth import (
    ChangePasswordRequest,
    MfaCodeRequest,
    MfaDisableRequest,
    MfaSetupOut,
    MfaStatusOut,
    PasswordConfirmRequest,
    RecoveryCodesOut,
    SessionOut,
    UpdateContextRequest,
    UpdateProfileRequest,
    UserOut,
)
from app.schemas.common import Message
from app.schemas.email_alerts import (
    EmailAlertCategoryOut,
    EmailAlertPrefsOut,
    EmailAlertPrefsUpdate,
    PushPrefsUpdate,
    PushStatusOut,
    PushSubscriptionIn,
    PushUnsubscribeIn,
)
from app.services import audit_service, auth_service, email_alerts, mfa_service, web_push
from app.services.tenancy import resolve_app_context, resolve_org_context
from app.utils.time import utcnow

router = APIRouter(prefix="/users/me", tags=["Profile"])


@router.get("", response_model=UserOut)
def me(user: CurrentUser, db: DB):
    return user_out(db, user)


@router.patch("", response_model=UserOut)
def update_profile(body: UpdateProfileRequest, user: CurrentUser, db: DB):
    if body.full_name is not None:
        user.full_name = body.full_name.strip() or user.full_name
    if body.timezone is not None:
        user.timezone = body.timezone
    audit_service.record(db, "user.profile_updated", actor_user_id=user.id, target_type="user", target_id=user.id)
    db.commit()
    return user_out(db, user)


@router.post("/password", response_model=Message)
def change_password(body: ChangePasswordRequest, request: Request, user: CurrentUser, db: DB):
    auth_service.change_password(db, user, current_password=body.current_password, new_password=body.new_password,
                                 current_session_id=getattr(request.state, "session_id", None))
    db.commit()
    auth_service.send_password_changed_email(user, via_reset=False, ip=ip_of(request))
    return Message(message="Password changed. Other sessions were signed out.")


@router.put("/context", response_model=UserOut)
def set_context(body: UpdateContextRequest, user: CurrentUser, db: DB):
    """Remember the organization and application the user last worked in. Membership is verified."""
    if body.application_id:
        ctx = resolve_app_context(db, user, body.application_id)
        user.last_organization_id = ctx.organization_id
        user.last_application_id = ctx.application_id
    elif body.organization_id:
        resolve_org_context(db, user, body.organization_id)
        if user.last_organization_id != body.organization_id:
            user.last_application_id = None
        user.last_organization_id = body.organization_id
    db.commit()
    return user_out(db, user)


def _alert_prefs_out(prefs: dict[str, bool]) -> EmailAlertPrefsOut:
    return EmailAlertPrefsOut(categories=[
        EmailAlertCategoryOut(key=k, label=label, description=desc, enabled=prefs[k])
        for k, (label, desc) in email_alerts.CATEGORIES.items()])


@router.get("/email-alerts", response_model=EmailAlertPrefsOut)
def get_email_alerts(user: CurrentUser):
    """Which notifications are also emailed to you. Every category is on until you turn it off."""
    return _alert_prefs_out(email_alerts.preferences(user))


@router.put("/email-alerts", response_model=EmailAlertPrefsOut)
def update_email_alerts(body: EmailAlertPrefsUpdate, user: CurrentUser, db: DB):
    prefs = email_alerts.set_preferences(user, body.model_dump(exclude_none=True))
    audit_service.record(db, "user.email_alerts_updated", actor_user_id=user.id, target_type="user",
                         target_id=user.id)
    db.commit()
    return _alert_prefs_out(prefs)


# ---------------------------------------------------------------- web push (alerts as device notifications)


def _push_out(user) -> PushStatusOut:
    return PushStatusOut(configured=web_push.configured(), public_key=web_push.public_key(),
                         categories=_alert_prefs_out(email_alerts.push_preferences(user)).categories)


@router.get("/push", response_model=PushStatusOut)
def get_push(user: CurrentUser):
    """Whether push notifications are available, the VAPID public key to subscribe with, and your push categories."""
    return _push_out(user)


@router.put("/push", response_model=PushStatusOut)
def update_push(body: PushPrefsUpdate, user: CurrentUser, db: DB):
    email_alerts.set_push_preferences(user, body.model_dump(exclude_none=True))
    audit_service.record(db, "user.push_alerts_updated", actor_user_id=user.id, target_type="user", target_id=user.id)
    db.commit()
    return _push_out(user)


@router.post("/push/subscriptions", response_model=Message, status_code=status.HTTP_201_CREATED,
             dependencies=[Depends(rate_limit("push_subscribe", 30))])
def push_subscribe(body: PushSubscriptionIn, request: Request, user: CurrentUser, db: DB):
    """Receive alerts on this device. Send the browser's PushSubscription (endpoint and keys)."""
    if not web_push.configured():
        raise ValidationFailed("Push notifications aren't available yet.", code="PUSH_NOT_CONFIGURED")
    try:
        web_push.subscribe(db, user.id, endpoint=body.endpoint, p256dh=body.keys.p256dh, auth=body.keys.auth,
                           user_agent=request.headers.get("user-agent"))
    except web_push.InvalidSubscription as exc:
        raise ValidationFailed(str(exc), code="INVALID_PUSH_SUBSCRIPTION") from exc
    db.commit()
    return Message(message="Push notifications are on for this device.")


@router.post("/push/unsubscribe", response_model=Message)
def push_unsubscribe(body: PushUnsubscribeIn, user: CurrentUser, db: DB):
    """Stop alerts on this device (a device that isn't subscribed is fine)."""
    web_push.unsubscribe(db, user.id, body.endpoint)
    db.commit()
    return Message(message="Push notifications are off for this device.")


@router.get("/sessions", response_model=list[SessionOut])
def sessions(request: Request, user: CurrentUser, db: DB):
    rows = db.scalars(
        select(UserSession).where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None),
                                  UserSession.expires_at > utcnow()).order_by(UserSession.last_used_at.desc())
    )
    current = getattr(request.state, "session_id", None)
    out = []
    for s in rows:
        item = SessionOut.model_validate(s)
        item.current = s.id == current
        out.append(item)
    return out


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_session(session_id: str, user: CurrentUser, db: DB):
    s = db.scalar(select(UserSession).where(UserSession.id == session_id, UserSession.user_id == user.id))
    if s is None:
        raise NotFound("Session not found")
    auth_service.revoke_family(db, user.id, s.family_id, reason="user_revoked")
    db.commit()


# ---------------------------------------------------------------- two-factor authentication

@router.get("/mfa", response_model=MfaStatusOut)
def mfa_status(user: CurrentUser, db: DB):
    return MfaStatusOut(**mfa_service.status(db, user))


@router.post("/mfa/setup", response_model=MfaSetupOut, dependencies=[Depends(rate_limit("mfa_setup", 10))])
def mfa_setup(user: CurrentUser, db: DB):
    """Start setup: a new secret as a QR code (SVG data URI) and a manual key. Nothing changes until it
    is confirmed with POST /users/me/mfa/enable."""
    out = mfa_service.start_setup(db, user)
    db.commit()
    return MfaSetupOut(**out)


@router.post("/mfa/enable", response_model=RecoveryCodesOut, dependencies=[Depends(rate_limit("mfa_enable", 10))])
def mfa_enable(body: MfaCodeRequest, request: Request, user: CurrentUser, db: DB):
    """Confirm setup with a code from the app. Returns 10 one-time recovery codes, shown only this once.
    Other sessions are signed out."""
    codes = mfa_service.enable(db, user, body.code, current_session_id=getattr(request.state, "session_id", None),
                               ip=ip_of(request))
    db.commit()
    auth_service.send_mfa_changed_email(user, enabled=True, ip=ip_of(request))
    return RecoveryCodesOut(recovery_codes=codes)


@router.post("/mfa/recovery-codes", response_model=RecoveryCodesOut,
             dependencies=[Depends(rate_limit("mfa_codes", 10))])
def mfa_regenerate_codes(body: PasswordConfirmRequest, request: Request, user: CurrentUser, db: DB):
    """Replace all recovery codes (the old ones stop working). Requires the password."""
    codes = mfa_service.regenerate_recovery_codes(db, user, body.password, ip=ip_of(request))
    db.commit()
    return RecoveryCodesOut(recovery_codes=codes)


@router.post("/mfa/disable", response_model=Message, dependencies=[Depends(rate_limit("mfa_disable", 10))])
def mfa_disable(body: MfaDisableRequest, request: Request, user: CurrentUser, db: DB):
    """Turn two-factor off. Requires the password and a current code (or a recovery code)."""
    mfa_service.disable(db, user, body.password, body.code, ip=ip_of(request))
    db.commit()
    auth_service.send_mfa_changed_email(user, enabled=False, ip=ip_of(request))
    return Message(message="Two-factor authentication is off")
