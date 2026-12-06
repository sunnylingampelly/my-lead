"""Email subject A/B tests at campaign level (Pro feature "ab_testing").

A campaign can try up to three subject lines (A is the campaign's own subject and preview text; B and C come
from `campaign.ab_test["variants"]`, each optionally with its own preview text).

* Launch (engine.launch): recipients are materialised as usual, then shuffled (seeded by the campaign id, so a
  re-run gives the same split). `test_percent` of them are split evenly between the variants and sent; the rest
  are kept as status "held" with no variant.
* When the test sends are done the campaign stays "sending" and waits `wait_hours` (state phase "waiting").
* The beat task (`decide_due`, every minute) then picks the winner by unique opens or unique clicks per
  message sent (ties: the other metric, then the earlier variant), gives the held recipients the winning variant
  and sends them. Each held message is released once (held → queued in one UPDATE), so nobody gets two emails.
* Small audiences (< MIN_AUDIENCE eligible recipients): everybody gets a variant, split evenly, and the report
  just shows how each did (no winner is sent).

The workflow-level A/B split step (services/automation) is separate and unaffected: automation messages have
no variant.
"""
import random
from datetime import datetime, timedelta

from sqlalchemy import case, func, select, update
from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.email import EmailCampaign, EmailMessage
from app.services.billing import plans
from app.utils.time import utcnow

log = get_logger(__name__)
FEATURE = "ab_testing"
MIN_AUDIENCE = 200
LABELS = "ABC"
CHUNK = 1000


def config(c: EmailCampaign) -> dict:
    return dict(c.ab_test or {})


def configured(c: EmailCampaign) -> bool:
    cfg = c.ab_test or {}
    return bool(cfg.get("enabled") and cfg.get("variants"))


def state(c: EmailCampaign) -> dict:
    return dict((c.ab_test or {}).get("state") or {})


def _set_state(c: EmailCampaign, **changes) -> None:
    cfg = config(c)
    cfg["state"] = {**(cfg.get("state") or {}), **changes}
    c.ab_test = cfg  # reassign: JSON columns don't track in-place changes


def variants(c: EmailCampaign) -> list[dict]:
    """[{"subject", "preheader"}] for A, B (and C)."""
    out = [{"subject": c.subject, "preheader": c.preheader}]
    for v in (c.ab_test or {}).get("variants") or []:
        out.append({"subject": v.get("subject") or c.subject, "preheader": v.get("preheader") or c.preheader})
    return out


def content_for(c: EmailCampaign, variant: int | None) -> tuple[str | None, str | None]:
    """Subject and preview text for one message."""
    if variant is None or not c.ab_test:
        return c.subject, c.preheader
    vs = variants(c)
    v = vs[variant] if 0 <= variant < len(vs) else vs[0]
    return v["subject"], v["preheader"]


def texts(c: EmailCampaign) -> list[str | None]:
    """Every variant subject and preview text, for the personalisation check."""
    if not configured(c):
        return []
    return [x for v in variants(c)[1:] for x in (v["subject"], v["preheader"])]


# ------------------------------------------------------------------ launch


def assign(db: Session, c: EmailCampaign) -> dict | None:
    """Split the freshly materialised recipients. Runs once per campaign (no-op when already split or when the
    campaign has no active test, e.g. the organization moved to Starter after scheduling)."""
    if not configured(c) or state(c).get("phase"):
        return None
    if not plans.has_feature(db, c.organization_id, FEATURE):
        log.info("email_ab_skipped_not_pro", campaign_id=c.id)
        return None
    cfg = config(c)
    ids = list(db.scalars(select(EmailMessage.id).where(EmailMessage.campaign_id == c.id,
                                                        EmailMessage.status == "queued").order_by(EmailMessage.id)))
    random.Random(c.id).shuffle(ids)  # noqa: S311 - a reproducible split, not a secret
    k = len(variants(c))
    n = len(ids)
    small = n < MIN_AUDIENCE
    test_n = n if small else min(n, max(k, round(n * int(cfg.get("test_percent") or 20) / 100)))
    test, rest = ids[:test_n], ids[test_n:]
    groups: dict[int, list[str]] = {}
    for i, mid in enumerate(test):
        groups.setdefault(i % k, []).append(mid)
    for variant, mids in groups.items():
        for j in range(0, len(mids), CHUNK):
            db.execute(update(EmailMessage).where(EmailMessage.id.in_(mids[j:j + CHUNK]))
                       .values(ab_variant=variant))
    for j in range(0, len(rest), CHUNK):
        db.execute(update(EmailMessage).where(EmailMessage.id.in_(rest[j:j + CHUNK])).values(status="held"))
    _set_state(c, phase="all" if small else "testing", small=small, audience=n, test_size=len(test),
               held=len(rest), winner=None, decide_at=None, decided_at=None)
    log.info("email_ab_split", campaign_id=c.id, audience=n, test_size=len(test), small=small)
    return state(c)


def on_test_sent(db: Session, c: EmailCampaign) -> bool:
    """Called when no queued messages remain. True while the campaign waits for the winner (it stays "sending";
    the caller must not complete it)."""
    st = state(c)
    if st.get("phase") == "testing":
        hours = int(config(c).get("wait_hours") or 4)
        _set_state(c, phase="waiting", decide_at=(utcnow() + timedelta(hours=hours)).isoformat())
        db.commit()
        log.info("email_ab_waiting", campaign_id=c.id, hours=hours)
        return True
    return st.get("phase") == "waiting"


# ------------------------------------------------------------------ results


def variant_stats(db: Session, c: EmailCampaign) -> dict[int, dict]:
    m = EmailMessage

    def s(cond):
        return func.sum(case((cond, 1), else_=0))

    rows = db.execute(select(m.ab_variant, func.count(), s(m.accepted_at.is_not(None)),
                             s(m.delivered_at.is_not(None) & m.bounced_at.is_(None)),
                             s(m.first_opened_at.is_not(None)), s(m.first_clicked_at.is_not(None)))
                      .where(m.campaign_id == c.id, m.ab_variant.is_not(None)).group_by(m.ab_variant)).all()
    return {int(r[0]): {"recipients": r[1], "sent": int(r[2] or 0), "delivered": int(r[3] or 0),
                        "unique_opens": int(r[4] or 0), "unique_clicks": int(r[5] or 0)} for r in rows}


def pick_winner(results: dict[int, dict], metric: str, count: int) -> int:
    """The best variant by `metric` rate per message sent; ties go to the other metric, then the earlier variant."""
    other = "unique_clicks" if metric == "opens" else "unique_opens"
    key = "unique_opens" if metric == "opens" else "unique_clicks"

    def score(i: int) -> tuple:
        r = results.get(i) or {}
        sent = r.get("sent") or 0
        rate = (r.get(key) or 0) / sent if sent else 0.0
        rate2 = (r.get(other) or 0) / sent if sent else 0.0
        return (rate, rate2, -i)

    return max(range(count), key=score)


def report(db: Session, c: EmailCampaign) -> dict | None:
    if not c.ab_test or not (c.ab_test.get("enabled") or state(c)):
        return None
    cfg, st = config(c), state(c)
    stats = variant_stats(db, c)
    metric = cfg.get("metric") or "opens"
    vs = variants(c)

    def rate(n, d):
        return round(100 * n / d, 2) if d else None

    rows = []
    for i, v in enumerate(vs):
        s = stats.get(i) or {"recipients": 0, "sent": 0, "delivered": 0, "unique_opens": 0, "unique_clicks": 0}
        rows.append({"index": i, "label": LABELS[i], "subject": v["subject"], "preheader": v["preheader"], **s,
                     "open_rate": rate(s["unique_opens"], s["sent"]),
                     "click_rate": rate(s["unique_clicks"], s["sent"])})
    leader = pick_winner(stats, metric, len(vs)) if any(r["sent"] for r in rows) else None
    return {"enabled": bool(cfg.get("enabled")), "metric": metric, "test_percent": cfg.get("test_percent"),
            "wait_hours": cfg.get("wait_hours"), "phase": st.get("phase"), "small_audience": bool(st.get("small")),
            "test_size": st.get("test_size"), "held": st.get("held"), "decide_at": st.get("decide_at"),
            "decided_at": st.get("decided_at"), "winner": st.get("winner"), "leader": leader, "variants": rows}


# ------------------------------------------------------------------ winner


def decide(db: Session, c: EmailCampaign) -> int | None:
    """Pick the winner and release the held recipients with it. Locks the campaign; only acts once."""
    c = db.scalar(select(EmailCampaign).where(EmailCampaign.id == c.id).with_for_update()
                  .execution_options(populate_existing=True))
    st = state(c)
    if c.status != "sending" or st.get("phase") != "waiting":
        db.rollback()
        return None
    results = variant_stats(db, c)
    winner = pick_winner(results, config(c).get("metric") or "opens", len(variants(c)))
    released = db.execute(update(EmailMessage).where(EmailMessage.campaign_id == c.id, EmailMessage.status == "held")
                          .values(status="queued", ab_variant=winner, updated_at=utcnow())).rowcount
    _set_state(c, phase="winner_sent", winner=winner, decided_at=utcnow().isoformat(), released=released)
    db.commit()
    log.info("email_ab_winner", campaign_id=c.id, winner=winner, released=released)
    if c.created_by_id:
        from app.services.notification_service import notify

        subject = variants(c)[winner]["subject"] or ""
        notify(db, c.created_by_id, type_="campaign_ab_winner", level="info",
               title=f"A/B test winner: {c.name}"[:160],
               body=f"Variant {LABELS[winner]} (“{subject[:80]}”) won and is now going to the remaining "
                    f"{released:,} recipients.",
               link=f"/apps/{c.application_id}/email/campaigns/{c.id}/report",
               organization_id=c.organization_id, application_id=c.application_id)
        db.commit()
    return winner


def due(c: EmailCampaign, now: datetime | None = None) -> bool:
    st = state(c)
    if st.get("phase") != "waiting" or not st.get("decide_at"):
        return False
    at = datetime.fromisoformat(st["decide_at"])
    now = now or utcnow()
    if at.tzinfo is None and now.tzinfo is not None:
        at = at.replace(tzinfo=now.tzinfo)
    return at <= now


def decide_due() -> int:
    """Beat: decide every A/B test whose wait is over, then send the winner to the rest."""
    from app.tasks.email import continue_email_campaign
    from app.workers.dispatch import dispatch

    decided: list[str] = []
    with SessionLocal() as db:
        rows = list(db.scalars(select(EmailCampaign).where(EmailCampaign.status == "sending",
                                                           EmailCampaign.ab_test.is_not(None))))
        for c in rows:
            if due(c) and decide(db, c) is not None:
                decided.append(c.id)
    for cid in decided:
        dispatch(continue_email_campaign, cid)
    return len(decided)
