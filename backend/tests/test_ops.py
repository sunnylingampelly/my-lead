"""Backups (local files, S3 copy and retention) and operations alerts (API crashes, failed jobs, late backups)."""
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.cli import main as cli
from app.core.config import settings
from app.main import app
from app.services.ops import alerts, backups
from tests.conftest import mailbox


@pytest.fixture(autouse=True)
def _ops(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "BACKUP_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "BACKUP_S3_BUCKET", None)
    monkeypatch.setattr(settings, "OPS_ALERTS_ENABLED", True)
    monkeypatch.setattr(settings, "OPS_ALERT_EMAILS", ["ops@example.com"])
    alerts.reset_for_tests()
    yield
    alerts.reset_for_tests()


def _stamp(dt: datetime) -> str:
    return dt.strftime("%Y%m%d_%H%M")


def _write(name: str, body: bytes = b"x" * 10):
    p = Path(settings.BACKUP_DIR) / name
    p.write_bytes(body)
    return p


class FakeS3:
    def __init__(self, keys=()):
        self.objects = {k: b"" for k in keys}
        self.uploads = []

    def list_objects_v2(self, Bucket, Prefix, **_):
        return {"Contents": [{"Key": k} for k in sorted(self.objects) if k.startswith(Prefix)], "IsTruncated": False}

    def upload_file(self, path, bucket, key, ExtraArgs=None):
        assert ExtraArgs == {"ServerSideEncryption": "AES256"}
        self.objects[key] = b"1"
        self.uploads.append(key)

    def delete_objects(self, Bucket, Delete):
        for o in Delete["Objects"]:
            self.objects.pop(o["Key"], None)


def test_scrub_hides_personal_data_and_tokens():
    out = alerts.scrub("Failed for jane.doe@acme.io, call +91 98765 43210, key sk_live_" + "a" * 40)
    assert "jane" not in out and "98765" not in out and "aaaa" not in out
    assert "[email]" in out and "[number]" in out and "[token]" in out


def test_alerts_are_emailed_once_per_key_and_recorded():
    assert alerts.alert("x:1", "Something broke", "Boom for bob@example.com") is True
    assert alerts.alert("x:1", "Something broke", "Again") is False  # throttled
    assert alerts.alert("x:2", "Other thing", "Different key") is True
    mails = mailbox("ops@example.com")
    assert len(mails) == 2 and "Something broke" in mails[0]["subject"] and "bob@" not in mails[0]["text"]
    assert [a["key"] for a in alerts.recent()] == ["x:2", "x:1"]


def test_alerts_off_and_forced(monkeypatch):
    monkeypatch.setattr(settings, "OPS_ALERTS_ENABLED", False)
    assert alerts.alert("y", "Quiet", "nothing") is False
    assert alerts.alert("y", "Test", "forced", force=True) is True
    assert len(mailbox("ops@example.com")) == 1


def test_recipients_fall_back_to_super_admins(monkeypatch, api_factory):
    monkeypatch.setattr(settings, "OPS_ALERT_EMAILS", [])
    api_factory().register("root@example.com", "Root")
    assert alerts.recipients() == []
    assert cli(["grant-admin", "root@example.com"]) == 0
    assert alerts.recipients() == ["root@example.com"]


def test_keep_daily_and_weekly_per_kind():
    start = datetime(2026, 1, 1, 21, 0, tzinfo=UTC)
    names = [f"signalcraft_{_stamp(start + timedelta(days=i))}.sql.gz" for i in range(60)]
    names += [f"signalcraft_files_{_stamp(start + timedelta(days=i))}.tar.gz" for i in range(3)]
    names.append(f"signalcraft_{_stamp(start + timedelta(days=59, hours=1))}.sql.gz")  # second run on the last day
    kept = backups.keep(names, daily=7, weekly=4)
    db = sorted(n for n in kept if "files" not in n)
    assert names[-1] in kept and names[59] not in kept  # newest of the day wins
    assert 7 <= len(db) <= 11  # 7 days plus up to 4 older week representatives
    assert len([n for n in kept if "files" in n]) == 3
    assert backups.parse("other.sql.gz") is None and backups.parse("signalcraft_20260101_2100.sql.gz")[0] == "db"


def test_sync_offsite_uploads_encrypted_and_prunes(monkeypatch):
    monkeypatch.setattr(settings, "BACKUP_S3_BUCKET", "lo-backups")
    monkeypatch.setattr(settings, "BACKUP_OFFSITE_KEEP_DAILY", 2)
    monkeypatch.setattr(settings, "BACKUP_OFFSITE_KEEP_WEEKLY", 0)
    now = datetime.now(UTC)
    old = [f"backups/signalcraft_{_stamp(now - timedelta(days=d))}.sql.gz" for d in (5, 6)]
    s3 = FakeS3(old + ["backups/unrelated.txt"])
    fresh = _write(f"signalcraft_{_stamp(now)}.sql.gz").name
    _write(f"signalcraft_{_stamp(now - timedelta(days=1))}.sql.gz")
    _write("notes.txt")
    r = backups.sync_offsite(s3)
    assert r["ok"] and len(r["uploaded"]) == 2 and r["newest_db"] == fresh
    assert sorted(r["deleted"]) == sorted(k.removeprefix("backups/") for k in old)
    assert "backups/unrelated.txt" in s3.objects and f"backups/{fresh}" in s3.objects
    assert backups.sync_offsite(s3)["uploaded"] == []  # already there


def test_no_bucket_means_no_offsite(monkeypatch):
    monkeypatch.setattr(settings, "S3_BUCKET", "app-uploads")  # never reused for backups
    assert backups.bucket() is None and backups.sync_offsite()["ok"] is None


def test_check_and_sync_alerts_on_stale_and_failed_runs():
    backups.check_and_sync()  # nothing yet
    assert [a["key"] for a in alerts.recent()] == ["backup:stale"]
    _write(f"signalcraft_{_stamp(datetime.now(UTC))}.sql.gz")
    (backups.folder() / "last-run.json").write_text(json.dumps({"ok": False, "error": "Access denied for root@x.io"}))
    backups.check_and_sync()
    latest = alerts.recent()[0]
    assert latest["key"] == "backup:failed" and "root@" not in latest["detail"]
    st = backups.status()
    assert st["stale"] is False and st["last_run_ok"] is False and st["count"] == 1


def _verify(ok: bool, days_ago: float = 0, **kw):
    at = (datetime.now(UTC) - timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")
    body = {"ok": ok, "at": at, "file": "signalcraft_20261220_2100.sql.gz", "seconds": 42, "tables": 180,
            "schema_version": "0082", "roles": 6, "organizations": 12, "users": 30, "files_checked": True,
            "error": "", **kw}
    (backups.folder() / "last-verify.json").write_text(json.dumps(body))


def test_restore_test_results_show_and_alert():
    _write(f"signalcraft_{_stamp(datetime.now(UTC))}.sql.gz")
    assert backups.status()["verify"] is None and backups.status()["verify_stale"] is False
    _verify(True, days_ago=1)
    backups.check_and_sync()
    st = backups.status()
    assert st["verify"]["ok"] is True and st["verify"]["schema_version"] == "0082" and st["verify_stale"] is False
    assert alerts.recent() == []
    _verify(False, error="the backup did not load: ERROR 1064 near admin@acme.io")
    backups.check_and_sync()
    latest = alerts.recent()[0]
    assert latest["key"] == "backup:verify" and "acme" not in latest["detail"] and "did not load" in latest["detail"]


def test_an_old_restore_test_alerts(monkeypatch):
    _write(f"signalcraft_{_stamp(datetime.now(UTC))}.sql.gz")
    _verify(True, days_ago=12)
    assert backups.status()["verify_stale"] is True
    backups.check_and_sync()
    assert [a["key"] for a in alerts.recent()] == ["backup:verify-stale"]
    monkeypatch.setattr(settings, "BACKUP_VERIFY_MAX_AGE_DAYS", 0)  # 0 turns the age alert off
    assert backups.status()["verify_stale"] is False


def test_unreadable_restore_result_counts_as_failed():
    (backups.folder() / "last-verify.json").write_text("{not json")
    assert backups.status()["verify"]["ok"] is False


def test_offsite_failure_alerts(monkeypatch):
    monkeypatch.setattr(settings, "BACKUP_S3_BUCKET", "lo-backups")

    def boom(*_a, **_k):
        raise RuntimeError("AccessDenied")

    monkeypatch.setattr(backups, "sync_offsite", boom)
    backups.check_and_sync()
    assert "backup:offsite" in [a["key"] for a in alerts.recent()]


def test_admin_backup_now_test_alert_and_status(api_factory, owner):
    root = api_factory().register("root@example.com", "Root")
    cli(["grant-admin", "root@example.com"])
    assert owner.post("/admin/ops/backup-now").status_code == 403
    assert root.post("/admin/ops/backup-now").json() == {"requested": True}
    assert (backups.folder() / "run-now").is_file()
    assert owner.post("/admin/ops/verify-backup").status_code == 403
    assert root.post("/admin/ops/verify-backup").json() == {"requested": True}
    assert (backups.folder() / "verify-now").is_file()
    assert root.post("/admin/ops/test-alert").json() == {"recipients": 1}
    assert len(mailbox("ops@example.com")) == 1
    s = root.get("/admin/settings").json()
    assert s["backups"]["stale"] is True and s["backups"]["offsite_configured"] is False
    assert s["backups"]["verify"] is None and s["backups"]["verify_stale"] is False
    assert s["ops"]["alert_recipients"] == 1 and s["ops"]["recent_alerts"][0]["key"] == "test"


def test_health_deep_reports_backups():
    c = TestClient(app)
    r = c.get("/api/v1/health/deep")
    assert r.status_code == 503 and r.json()["checks"]["backups"] == "error"
    _write(f"signalcraft_{_stamp(datetime.now(UTC))}.sql.gz")
    r = c.get("/api/v1/health/deep")
    assert r.status_code == 200 and r.json()["checks"]["backups"] == "ok"


def test_unhandled_api_error_and_failed_job_alert(monkeypatch):
    from app.api.v1 import health
    from app.workers.celery_app import _alert_on_task_failure

    monkeypatch.setattr(health, "settings", None)  # /health/live is fine; /metrics touches settings and crashes
    c = TestClient(app, raise_server_exceptions=False)
    assert c.get("/api/v1/metrics").status_code == 500
    first = alerts.recent()[0]
    assert first["key"] == "api:GET /api/v1/metrics:AttributeError"

    class Task:
        name = "app.tasks.email.send_campaign"

    _alert_on_task_failure(sender=Task(), exception=ValueError("bad"))
    assert alerts.recent()[0]["key"] == "task:app.tasks.email.send_campaign:ValueError"
    assert len(mailbox("ops@example.com")) == 2


def test_heartbeat_age_without_redis_is_unknown():
    backups.beat()
    assert backups.heartbeat_age_minutes() is None or backups.heartbeat_age_minutes() < 1
