"""Operator commands.

    python -m app.cli create-superadmin someone@example.com "Full Name"   (prompts for a password)
    python -m app.cli grant-admin someone@example.com      (make an existing user a super admin)
    python -m app.cli grant-support someone@example.com    (platform support: answers tickets, read-only elsewhere)
    python -m app.cli revoke-admin someone@example.com
    python -m app.cli set-password someone@example.com   (prompts twice; signs the account out everywhere)
    python -m app.cli settle-usage
    python -m app.cli sync-rbac        (roles and permissions; migrations do this automatically)
    python -m app.cli generate-vapid-keys   (a key pair for web push: WEB_PUSH_VAPID_PUBLIC_KEY / _PRIVATE_KEY)
    python -m app.cli import-overture-places FILE [--release 2026-11-19.0] [--country IN]
        (optional local Overture Maps places for prospect discovery: GeoJSON, newline-delimited GeoJSON or CSV made
        with Overture's official tooling; see docs/SERVER_SETUP.md)
    python -m app.cli clear-overture-places [--country IN]
    python -m app.cli agency-domains               (agency addresses the web server should serve, one per line)
    python -m app.cli agency-domains served|unserved DOMAIN...   (used by infrastructure/scripts/agency-domain.sh)
    python -m app.cli site-domains                 (domains connected to published websites, with www., one per line)
    python -m app.cli site-domains served|unserved DOMAIN...   (used by infrastructure/scripts/site-domain.sh)
"""
import sys

from sqlalchemy import func, select

from app.core.database import SessionLocal
from app.models import User


def _set_admin(email: str, value: bool, role: str = "super_admin") -> int:
    with SessionLocal() as db:
        u = db.scalar(select(User).where(func.lower(User.email) == email.strip().lower()))
        if u is None:
            print(f"No user with email {email}. They must register first.")
            return 1
        u.is_platform_admin = value
        u.platform_role = role if value else None
        from app.services import audit_service

        audit_service.record(db, "admin.platform_admin_granted" if value else "admin.platform_admin_revoked",
                             actor_user_id=None, target_type="user", target_id=u.id, summary=f"{u.email} (via CLI)")
        db.commit()
        print(f"{u.email} is {'now a platform ' + role.replace('_', ' ') if value else 'no longer platform staff'}.")
        return 0


def _set_password(email: str, password: str | None = None) -> int:
    """Set a new password for an account (e.g. a super admin who can't receive the reset email). Like a reset, it
    signs the account out of every session and is recorded in the audit log. Two-factor authentication stays on."""
    import getpass

    from app.core.security import hash_password
    from app.services import audit_service
    from app.services.auth_service import revoke_all_sessions

    with SessionLocal() as db:
        u = db.scalar(select(User).where(func.lower(User.email) == email.strip().lower(), User.deleted_at.is_(None)))
        if u is None:
            print(f"No user with email {email}.")
            return 1
        if password is None:
            password = getpass.getpass("New password (12+ characters): ")
            if password != getpass.getpass("Repeat it: "):
                print("The passwords don't match. Nothing was changed.")
                return 1
        if len(password) < 12:
            print("Use at least 12 characters. Nothing was changed.")
            return 1
        u.password_hash = hash_password(password)
        revoke_all_sessions(db, u.id, reason="password_reset")
        audit_service.record(db, "user.password_changed", actor_user_id=None, target_type="user", target_id=u.id,
                             summary=f"{u.email}: password set from the server (CLI)")
        db.commit()
        print(f"Password changed for {u.email}. They were signed out everywhere"
              + (" and still need their two-factor code to sign in." if u.mfa_enabled else "."))
    return 0


def _create_superadmin(email: str, name: str, password: str | None) -> int:
    import getpass

    from app.core.security import hash_password
    from app.utils.time import utcnow

    with SessionLocal() as db:
        exists = db.scalar(select(User.id).where(func.lower(User.email) == email.strip().lower())) is not None
    if exists:
        return _set_admin(email, True)
    password = password or getpass.getpass("Password (12+ characters): ")
    if len(password) < 12:
        print("Use at least 12 characters.")
        return 1
    with SessionLocal() as db:
        u = User(email=email.strip().lower(), full_name=name.strip() or "Super Admin", password_hash=hash_password(password),
                 email_verified_at=utcnow(), is_active=True, is_platform_admin=True, platform_role="super_admin")
        db.add(u)
        db.commit()
        print(f"Created super admin {u.email}. Sign in at /login and open Platform admin from your profile menu.")
    return 0


def _opt(argv: list[str], name: str) -> str | None:
    return argv[argv.index(name) + 1] if name in argv and argv.index(name) + 1 < len(argv) else None


def _import_overture(path: str, release: str | None, country: str | None) -> int:
    from pathlib import Path

    from app.services.prospects.overture import import_file

    if not Path(path).is_file():
        print(f"No such file: {path}")
        return 1
    if path.lower().endswith((".parquet", ".geoparquet")):
        print("GeoParquet isn't read here (it would need an extra library). Convert the extract with Overture's "
              "tooling: overturemaps download --bbox=... -f geojsonseq --type=place -o places.geojsonseq")
        return 1
    with SessionLocal() as db:
        n = import_file(db, path, release=release, country=country.upper() if country else None)
    print(f"Imported {n} Overture places (CDLA Permissive 2.0; attribution is shown with the results).")
    return 0


def main(argv: list[str]) -> int:
    if len(argv) >= 2 and argv[0] == "create-superadmin":
        return _create_superadmin(argv[1], argv[2] if len(argv) > 2 else "", argv[3] if len(argv) > 3 else None)
    if len(argv) >= 2 and argv[0] == "set-password":
        return _set_password(argv[1], argv[2] if len(argv) > 2 else None)
    if len(argv) >= 2 and argv[0] in ("grant-admin", "revoke-admin", "grant-support"):
        return _set_admin(argv[1], argv[0] != "revoke-admin", "support" if argv[0] == "grant-support" else "super_admin")
    if argv[:1] == ["sync-rbac"]:
        from app.core.database import engine
        from app.core.rbac_sync import sync_rbac

        with engine.begin() as conn:
            sync_rbac(conn)
        print("Roles and permissions are up to date.")
        return 0
    if argv[:1] == ["generate-vapid-keys"]:
        from app.services.web_push import generate_vapid_keys

        public, private = generate_vapid_keys()
        print(f"WEB_PUSH_VAPID_PUBLIC_KEY={public}")
        print(f"WEB_PUSH_VAPID_PRIVATE_KEY={private}")
        return 0
    if argv[:1] == ["agency-domains"]:
        from app.services.agency import domains

        with SessionLocal() as db:
            if len(argv) >= 3 and argv[1] in ("served", "unserved"):
                unknown = [n for n in argv[2:] if not domains.mark_served(db, n, argv[1] == "served")]
                db.commit()
                for n in unknown:
                    print(f"No agency domain {n}.")
                return 1 if unknown else 0
            if len(argv) != 1:
                print("Usage: agency-domains [served|unserved DOMAIN...]")
                return 2
            for name in domains.to_serve(db):
                print(name)
        return 0
    if argv[:1] == ["site-domains"]:
        from app.services.sites import service as sites

        with SessionLocal() as db:
            if len(argv) >= 3 and argv[1] in ("served", "unserved"):
                unknown = [n for n in argv[2:] if not sites.mark_served(db, n, argv[1] == "served")]
                db.commit()
                for n in unknown:
                    print(f"No website domain {n}.")
                return 1 if unknown else 0
            if len(argv) != 1:
                print("Usage: site-domains [served|unserved DOMAIN...]")
                return 2
            for name in sites.to_serve(db):
                print(name)
        return 0
    if argv[:1] == ["settle-usage"]:
        from app.services.billing.wallet import run_settlement

        print(run_settlement())
        return 0
    if argv[:1] == ["import-overture-places"] and len(argv) >= 2:
        return _import_overture(argv[1], _opt(argv, "--release"), _opt(argv, "--country"))
    if argv[:1] == ["clear-overture-places"]:
        from sqlalchemy import delete

        from app.models.prospects import ProspectPlace

        country = _opt(argv, "--country")
        with SessionLocal() as db:
            stmt = delete(ProspectPlace)
            if country:
                stmt = stmt.where(ProspectPlace.country == country.upper())
            n = db.execute(stmt).rowcount
            db.commit()
        print(f"Removed {n} Overture places.")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
