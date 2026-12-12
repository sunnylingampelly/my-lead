"""Send at each person's best time: when a campaign with `smart_send` launches, each recipient's message waits until
the hour of day they have most often opened this application's emails over the last 180 days, at most 24 hours
ahead (messages go out within a few minutes of that hour, spread so they don't all leave at once). People without
an open history get it straight away. The engine already holds a message until its `next_attempt_at`."""
from collections import Counter, defaultdict
from datetime import timedelta
from zlib import crc32

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.models.email import EmailCampaign, EmailMessage
from app.utils.time import utcnow

HISTORY_DAYS = 180


def best_hours(db: Session, application_id: str, contact_ids: list[str]) -> dict[str, int]:
    """contact id -> the UTC hour (0-23) they most often open emails, for people with at least one open."""
    since = utcnow() - timedelta(days=HISTORY_DAYS)
    counts: dict[str, Counter] = defaultdict(Counter)
    for i in range(0, len(contact_ids), 1000):
        chunk = contact_ids[i:i + 1000]
        hour = func.hour(EmailMessage.first_opened_at)
        for cid, h, n in db.execute(select(EmailMessage.contact_id, hour, func.count()).where(
                EmailMessage.application_id == application_id, EmailMessage.contact_id.in_(chunk),
                EmailMessage.first_opened_at.is_not(None), EmailMessage.first_opened_at >= since)
                .group_by(EmailMessage.contact_id, hour)):
            counts[cid][int(h)] += int(n)
    # The most frequent hour; ties go to the earliest hour of the day.
    return {cid: min(c.items(), key=lambda kv: (-kv[1], kv[0]))[0] for cid, c in counts.items()}


def plan(db: Session, c: EmailCampaign, now=None) -> dict:
    """Hold each queued message until its recipient's best hour (within 24 hours). Returns counts."""
    now = now or utcnow()
    rows = list(db.execute(select(EmailMessage.id, EmailMessage.contact_id).where(
        EmailMessage.campaign_id == c.id, EmailMessage.status == "queued", EmailMessage.contact_id.is_not(None))))
    best = best_hours(db, c.application_id, list({cid for _, cid in rows}))
    top = now.replace(minute=0, second=0, microsecond=0)
    by_time: dict = defaultdict(list)
    for mid, cid in rows:
        h = best.get(cid)
        if h is None or h == now.hour:
            continue  # no history, or this is their hour: send now
        at = top.replace(hour=h)
        if at <= now:
            at += timedelta(days=1)
        by_time[at + timedelta(minutes=crc32(cid.encode()) % 30)].append(mid)
    for at, ids in by_time.items():
        db.execute(update(EmailMessage).where(EmailMessage.id.in_(ids)).values(next_attempt_at=at))
    held = sum(len(v) for v in by_time.values())
    return {"held": held, "now": len(rows) - held, "last": max(by_time) if by_time else None}
