"""Backups and background-job health.

The Docker `backup` service (infrastructure/docker/backup/backup.sh, MySQL's own mysqldump) writes
    signalcraft_YYYYmmdd_HHMM.sql.gz          the database
    signalcraft_files_YYYYmmdd_HHMM.tar.gz    uploaded files (recordings, attachments, form uploads)
    last-run.json                             the outcome of its newest run
    last-verify.json                          the newest restore test (the backup restored into a throwaway server)
into the shared `backups` volume (BACKUP_DIR, /app/var/backups in the backend containers). The worker:
* uploads each finished file to S3 (server-side encrypted) once, then keeps the newest backup of each of the last
  BACKUP_OFFSITE_KEEP_DAILY days and BACKUP_OFFSITE_KEEP_WEEKLY weeks there (the server keeps a week locally);
* alerts when the newest database backup is older than BACKUP_MAX_AGE_HOURS, a run failed, or uploads fail;
* alerts when a restore test failed, or the newest one is older than BACKUP_VERIFY_MAX_AGE_DAYS;
* writes a heartbeat every minute, which the API checks (see `watchdog`) so a stopped worker or scheduler is noticed.
"""
import json
import re
import time
from datetime import UTC, datetime
from pathlib import Path

from app.core.config import settings
from app.core.logging import get_logger
from app.services.ops import alerts

log = get_logger(__name__)

NAME_RE = re.compile(r"^signalcraft_(?:(files)_)?(\d{8}_\d{4})\.(sql\.gz|tar\.gz)$")
HEARTBEAT_KEY = "ops:hb:worker"
OFFSITE_KEY = "ops:backup:offsite"
WATCH_EVERY = 300  # seconds between watchdog checks per API process
_last_watch = 0.0


def folder() -> Path:
    return Path(settings.BACKUP_DIR) if settings.BACKUP_DIR else Path(__file__).resolve().parents[3] / "var" / "backups"


def parse(name: str) -> tuple[str, datetime] | None:
    m = NAME_RE.match(name)
    if not m:
        return None
    return ("files" if m.group(1) else "db"), datetime.strptime(m.group(2), "%Y%m%d_%H%M").replace(tzinfo=UTC)


def local_files() -> list[Path]:
    d = folder()
    return sorted((p for p in d.iterdir() if p.is_file() and parse(p.name)), key=lambda p: p.name) if d.is_dir() else []


def keep(names: list[str], daily: int, weekly: int) -> set[str]:
    """The newest backup of each of the last `daily` days and `weekly` ISO weeks, per kind; the newest always."""
    out: set[str] = set()
    for kind in ("db", "files"):
        dated = sorted(((p[1], n) for n in names if (p := parse(n)) and p[0] == kind), reverse=True)
        if not dated:
            continue
        out.add(dated[0][1])
        days: dict = {}
        weeks: dict = {}
        for stamp, n in dated:
            days.setdefault(stamp.date(), n)
            weeks.setdefault(stamp.isocalendar()[:2], n)
        out.update(list(days.values())[:max(daily, 0)])
        out.update(list(weeks.values())[:max(weekly, 0)])
    return out


def last_run() -> dict | None:
    p = folder() / "last-run.json"
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None
    except (OSError, ValueError):
        return {"ok": False, "error": "last-run.json is unreadable"}


def last_verify() -> dict | None:
    """The newest restore test, with its age in days."""
    p = folder() / "last-verify.json"
    try:
        v = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None
    except (OSError, ValueError):
        return {"ok": False, "error": "last-verify.json is unreadable", "age_days": None}
    if not isinstance(v, dict):
        return None
    try:
        at = datetime.fromisoformat(str(v.get("at")).replace("Z", "+00:00"))
        v["age_days"] = round((datetime.now(UTC) - at).total_seconds() / 86400, 1)
    except ValueError:
        v["age_days"] = None
    v["error"] = alerts.scrub(v.get("error") or "", 300) or None
    return v


def _request(flag: str) -> bool:
    d = folder()
    try:
        d.mkdir(parents=True, exist_ok=True)
        (d / flag).write_text(str(int(time.time())), encoding="utf-8")
        return True
    except OSError:
        log.exception("backup_request_failed", flag=flag)
        return False


def request_backup_now() -> bool:
    """Ask the backup service for a run now (it checks every minute)."""
    return _request("run-now")


def request_verify_now() -> bool:
    """Ask the backup service to restore-test the newest backup now (it checks every minute)."""
    return _request("verify-now")


# ------------------------------------------------------------------ off-site (S3)


def bucket() -> str | None:
    # Never the app's uploads bucket: backups need their own private bucket.
    return settings.BACKUP_S3_BUCKET or None


def _prefix() -> str:
    p = (settings.BACKUP_S3_PREFIX or "").strip("/")
    return f"{p}/" if p else ""


def _s3():
    import boto3

    return boto3.client("s3", endpoint_url=settings.S3_ENDPOINT_URL, region_name=settings.AWS_REGION,
                        aws_access_key_id=settings.AWS_ACCESS_KEY_ID or None,
                        aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY or None)


def _remote_names(client, b: str) -> list[str]:
    names, token = [], None
    while True:
        kw = {"Bucket": b, "Prefix": _prefix()}
        if token:
            kw["ContinuationToken"] = token
        page = client.list_objects_v2(**kw)
        names += [o["Key"][len(_prefix()):] for o in page.get("Contents", [])]
        if not page.get("IsTruncated"):
            return names
        token = page.get("NextContinuationToken")


def sync_offsite(client=None) -> dict:
    """Upload finished local backups missing from S3, then apply off-site retention."""
    b = bucket()
    if not b:
        return {"ok": None, "reason": "no_bucket"}
    client = client or _s3()
    remote = set(n for n in _remote_names(client, b) if parse(n))
    uploaded = []
    for p in local_files():
        if p.name in remote:
            continue
        client.upload_file(str(p), b, _prefix() + p.name, ExtraArgs={"ServerSideEncryption": "AES256"})
        uploaded.append(p.name)
        remote.add(p.name)
    kept = keep(sorted(remote), settings.BACKUP_OFFSITE_KEEP_DAILY, settings.BACKUP_OFFSITE_KEEP_WEEKLY)
    deleted = sorted(remote - kept)
    for i in range(0, len(deleted), 1000):
        client.delete_objects(Bucket=b, Delete={"Objects": [{"Key": _prefix() + n} for n in deleted[i:i + 1000]]})
    newest_db = max((n for n in kept if parse(n)[0] == "db"), default=None)
    return {"ok": True, "uploaded": uploaded, "deleted": deleted, "kept": len(kept), "newest_db": newest_db}


# ------------------------------------------------------------------ status, checks, heartbeat


def _r():
    return alerts._redis()


def _set_json(key: str, value: dict) -> None:
    r = _r()
    if r is not None:
        try:
            r.set(key, json.dumps(value), ex=14 * 86400)
        except Exception:
            log.warning("ops_redis_write_failed", key=key)


def _get_json(key: str) -> dict | None:
    r = _r()
    if r is None:
        return None
    try:
        v = r.get(key)
        return json.loads(v) if v else None
    except Exception:
        return None


def beat() -> None:
    r = _r()
    if r is not None:
        try:
            r.set(HEARTBEAT_KEY, str(time.time()), ex=7 * 86400)
        except Exception:
            log.warning("ops_heartbeat_write_failed")


def heartbeat_age_minutes() -> float | None:
    r = _r()
    if r is None:
        return None
    try:
        v = r.get(HEARTBEAT_KEY)
    except Exception:
        return None
    return round((time.time() - float(v)) / 60, 1) if v else None


def status() -> dict:
    files = local_files()
    dbs = [p for p in files if parse(p.name)[0] == "db"]
    newest = dbs[-1] if dbs else None
    # File time, not the name: scripts/backup_db.py names files in local time, the Docker service in UTC.
    at = datetime.fromtimestamp(newest.stat().st_mtime, UTC) if newest else None
    age = round((datetime.now(UTC) - at).total_seconds() / 3600, 1) if at else None
    run = last_run()
    off = _get_json(OFFSITE_KEY)
    hb = heartbeat_age_minutes()
    ver = last_verify()
    max_days = settings.BACKUP_VERIFY_MAX_AGE_DAYS
    return {
        "last_backup_at": at.isoformat() if at else None, "last_backup_file": newest.name if newest else None,
        "last_backup_bytes": newest.stat().st_size if newest else None, "age_hours": age,
        "count": len(dbs), "files_backups": len(files) - len(dbs),
        "stale": age is None or age > settings.BACKUP_MAX_AGE_HOURS,
        "last_run_ok": None if run is None else bool(run.get("ok")),
        "last_run_error": (alerts.scrub(run.get("error") or "", 300) or None) if run else None,
        "offsite_configured": bool(bucket()), "offsite": off,
        "verify": ver,
        "verify_stale": bool(max_days and ver and ver.get("age_days") is not None and ver["age_days"] > max_days),
        "heartbeat_age_minutes": hb,
        "jobs_stalled": hb is not None and hb > settings.OPS_HEARTBEAT_STALE_MINUTES,
        "alerts_to": len(alerts.recipients()) if settings.OPS_ALERTS_ENABLED else 0,
    }


def check_and_sync() -> dict:
    """Worker task body (every 15 minutes): upload, prune, and alert on anything wrong."""
    result: dict = {}
    if bucket():
        try:
            result = sync_offsite()
            _set_json(OFFSITE_KEY, {"at": time.time(), "ok": True, "kept": result.get("kept"),
                                    "uploaded": len(result.get("uploaded") or []), "newest_db": result.get("newest_db")})
        except Exception as exc:
            log.exception("backup_offsite_failed")
            _set_json(OFFSITE_KEY, {"at": time.time(), "ok": False, "error": alerts.scrub(str(exc), 300)})
            alerts.alert("backup:offsite", "Backups are not reaching S3",
                         f"Uploading backups to s3://{bucket()} failed: {type(exc).__name__}: {exc}",
                         rows=[("Bucket", bucket() or ""), ("Check", "AWS keys, bucket name and IAM permissions")])
    st = status()
    if st["last_run_ok"] is False:
        alerts.alert("backup:failed", "The nightly backup failed",
                     st["last_run_error"] or "The backup service reported a failure.",
                     rows=[("Last good backup", st["last_backup_at"] or "none")])
    elif st["stale"]:
        alerts.alert("backup:stale", "No recent database backup",
                     f"The newest database backup is {st['age_hours'] or 'missing'}"
                     f"{' hours old' if st['age_hours'] else ''}. Is the backup service running?",
                     rows=[("Last backup", st["last_backup_at"] or "none"),
                           ("Fix", "docker compose ... ps backup; docker compose ... logs backup")])
    ver = st["verify"]
    if ver and ver.get("ok") is False:
        alerts.alert("backup:verify", "A backup could not be restored",
                     f"The restore test of {ver.get('file') or 'the newest backup'} failed: "
                     f"{ver.get('error') or 'unknown error'}. Until this is fixed, the backups may not be usable.",
                     rows=[("Tested at", ver.get("at") or ""),
                           ("Rerun", "docker compose ... exec backup /backup.sh verify")])
    elif st["verify_stale"]:
        alerts.alert("backup:verify-stale", "Backups have not been restore-tested recently",
                     f"The last restore test was {ver.get('age_days')} days ago. Is the backup service running?",
                     rows=[("Last test", ver.get("at") or ""),
                           ("Rerun", "docker compose ... exec backup /backup.sh verify")])
    return result


def watchdog() -> None:
    """Called by the API on requests, at most every WATCH_EVERY seconds per process: notices a stopped worker or
    scheduler (the heartbeat stops) even when nothing else would."""
    global _last_watch
    now = time.time()
    if now - _last_watch < WATCH_EVERY or settings.CELERY_TASK_ALWAYS_EAGER or settings.ENVIRONMENT == "test":
        return
    _last_watch = now
    age = heartbeat_age_minutes()
    if age is not None and age > settings.OPS_HEARTBEAT_STALE_MINUTES:
        alerts.alert("jobs:stalled", "Background jobs have stopped",
                     f"The worker's last heartbeat was {age:.0f} minutes ago: campaigns, sequences, automations and "
                     "emails are not being processed. Check the worker and scheduler containers.",
                     rows=[("Fix", "docker compose ... ps; docker compose ... restart worker scheduler")])
