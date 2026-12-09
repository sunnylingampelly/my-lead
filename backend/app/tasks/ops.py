"""Operations: worker heartbeat, off-site backups and backup checks (see app/services/ops)."""
from app.core.logging import get_logger
from app.workers.celery_app import celery_app

log = get_logger(__name__)


@celery_app.task(name="app.tasks.ops.heartbeat")
def heartbeat() -> None:
    from app.services.ops import backups

    backups.beat()


@celery_app.task(name="app.tasks.ops.backups_tick", soft_time_limit=1500, time_limit=1800)
def backups_tick() -> dict:
    from app.services.ops import backups

    return backups.check_and_sync()
