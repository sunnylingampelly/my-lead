"""Outreach results: how cold email is doing, for one application (or one sequence) over a period.

Counted from what was really sent and received, never estimated:
* sent       emails handed to the mailbox in the period (status sent or bounced), by their sent time;
* contacted  distinct people those emails went to;
* replied    distinct people whose real reply (not an auto-reply or bounce) arrived in the period;
* interested / not interested / unsubscribe requests / other: the reply's label (rules, or AI when the sequence
  turns it on); out of office = automatic replies;
* bounced    emails refused in the period (by bounce time); unsubscribed = people who opted out in the period
  (link or reply), by when their enrollment stopped.
Opens are not tracked on purpose (no tracking pixels in cold email), so there is no open rate.

Rates: reply rate = replied / contacted, bounce rate = bounced / sent, each per period; a reply to an email from an
earlier period still counts in the period it arrived, so a rate can't pass 100% (capped). Days are the application's
own calendar days (its timezone)."""
from collections import defaultdict
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import NotFound
from app.core.permissions import Perm
from app.models import Application
from app.models.outreach import OutreachEnrollment, OutreachMailbox, OutreachMessage, OutreachReply, OutreachSequence
from app.models.prospects import ProspectCompany, ProspectPerson
from app.utils.time import utcnow

PERIODS = (7, 30, 90, 0)  # 0 = all time
MIN_SENT_FOR_BEST = 10  # a step needs this many emails before it can be called the best one
HEALTH_MIN_SENT = 20  # a mailbox's bounce rate means something from here on


def _rate(n: int, d: int) -> float:
    return round(min(n / d, 1.0), 4) if d else 0.0


def _tz(db: Session, application_id: str) -> ZoneInfo:
    app = db.get(Application, application_id)
    try:
        return ZoneInfo(app.timezone if app and app.timezone else "UTC")
    except Exception:  # noqa: BLE001
        return ZoneInfo("UTC")


def _bounds(db: Session, ctx, days: int, sequence_id: str | None, tz: ZoneInfo) -> tuple[datetime, datetime, date, date]:
    """[start, end) in UTC (naive, as stored) and the first and last local day shown."""
    now = utcnow()
    today = now.replace(tzinfo=ZoneInfo("UTC")).astimezone(tz).date()
    if days:
        first = today - timedelta(days=days - 1)
    else:
        q = select(func.min(OutreachMessage.sent_at)).where(OutreachMessage.application_id == ctx.application_id,
                                                           OutreachMessage.sent_at.is_not(None))
        if sequence_id:
            q = q.where(OutreachMessage.sequence_id == sequence_id)
        earliest = db.scalar(q)
        first = earliest.replace(tzinfo=ZoneInfo("UTC")).astimezone(tz).date() if earliest else today
        first = max(first, today - timedelta(days=364))  # a year of days at most
    start = datetime.combine(first, datetime.min.time(), tz).astimezone(ZoneInfo("UTC")).replace(tzinfo=None)
    end = now + timedelta(seconds=1)
    return start, end, first, today


def _local_day(ts: datetime, tz: ZoneInfo) -> date:
    return ts.replace(tzinfo=ZoneInfo("UTC")).astimezone(tz).date()


def _collect(db: Session, app_id: str, sequence_id: str | None, start: datetime, end: datetime) -> dict:
    """The raw rows of a period: sent emails, bounces, replies (with the step and sequence they answer), opt-outs."""
    sent_q = select(OutreachMessage.sent_at, OutreachMessage.sequence_id, OutreachMessage.step,
                    OutreachMessage.mailbox_id, OutreachMessage.enrollment_id, OutreachMessage.variant).where(
        OutreachMessage.application_id == app_id, OutreachMessage.status.in_(("sent", "bounced")),
        OutreachMessage.sent_at >= start, OutreachMessage.sent_at < end)
    bounce_q = select(OutreachMessage.bounced_at, OutreachMessage.sequence_id, OutreachMessage.step,
                      OutreachMessage.mailbox_id).where(
        OutreachMessage.application_id == app_id, OutreachMessage.status == "bounced",
        OutreachMessage.bounced_at >= start, OutreachMessage.bounced_at < end)
    reply_q = (select(OutreachReply.id, OutreachReply.received_at, OutreachReply.kind, OutreachReply.classification,
                      OutreachReply.enrollment_id, OutreachReply.mailbox_id, OutreachReply.subject,
                      OutreachReply.thread_id, OutreachReply.from_email,
                      func.coalesce(OutreachMessage.sequence_id, OutreachEnrollment.sequence_id).label("sequence_id"),
                      OutreachMessage.step)
               .outerjoin(OutreachMessage, OutreachMessage.id == OutreachReply.message_id)
               .outerjoin(OutreachEnrollment, OutreachEnrollment.id == OutreachReply.enrollment_id)
               .where(OutreachReply.application_id == app_id, OutreachReply.kind.in_(("reply", "auto_reply")),
                      OutreachReply.received_at >= start, OutreachReply.received_at < end))
    unsub_q = select(OutreachEnrollment.id, OutreachEnrollment.sequence_id).where(
        OutreachEnrollment.application_id == app_id, OutreachEnrollment.status == "unsubscribed",
        OutreachEnrollment.updated_at >= start, OutreachEnrollment.updated_at < end)
    if sequence_id:
        sent_q = sent_q.where(OutreachMessage.sequence_id == sequence_id)
        bounce_q = bounce_q.where(OutreachMessage.sequence_id == sequence_id)
        reply_q = reply_q.where(func.coalesce(OutreachMessage.sequence_id, OutreachEnrollment.sequence_id) == sequence_id)
        unsub_q = unsub_q.where(OutreachEnrollment.sequence_id == sequence_id)
    replies = db.execute(reply_q).all()
    # A reply without a known step (matched by sender address): the last step sent to that person before it.
    missing = {r.enrollment_id for r in replies if r.step is None and r.enrollment_id}
    last_step: dict[str, list[tuple[datetime, int]]] = defaultdict(list)
    if missing:
        for eid, at, step in db.execute(select(OutreachMessage.enrollment_id, OutreachMessage.sent_at,
                                               OutreachMessage.step).where(
                OutreachMessage.enrollment_id.in_(missing), OutreachMessage.sent_at.is_not(None))):
            last_step[eid].append((at, step))
    fixed = []
    for r in replies:
        step = r.step
        if step is None and r.enrollment_id in last_step:
            before = [s for at, s in sorted(last_step[r.enrollment_id]) if at <= r.received_at]
            step = before[-1] if before else None
        fixed.append((r, step))
    return {"sent": db.execute(sent_q).all(), "bounces": db.execute(bounce_q).all(), "replies": fixed,
            "unsubs": db.execute(unsub_q).all()}


def _variants(db: Session, raw: dict) -> dict[int, list[dict]]:
    """Per step with an A/B tested subject: sent, replied and reply rate for each variant, and the winner once
    both have MIN_SENT_FOR_BEST emails and the rates differ."""
    sent: dict[tuple[int, str], int] = defaultdict(int)
    for m in raw["sent"]:
        if m.variant:
            sent[(m.step, m.variant)] += 1
    if not sent:
        return {}
    eids = {r.enrollment_id for r, step in raw["replies"] if _is_real(r) and step is not None and r.enrollment_id}
    which: dict[tuple[str, int], str] = {}
    for chunk in [list(eids)[i:i + 500] for i in range(0, len(eids), 500)]:
        for eid, step, v in db.execute(select(OutreachMessage.enrollment_id, OutreachMessage.step,
                                              OutreachMessage.variant).where(
                OutreachMessage.enrollment_id.in_(chunk), OutreachMessage.variant.is_not(None))):
            which[(eid, step)] = v
    replied: dict[tuple[int, str], set] = defaultdict(set)
    for r, step in raw["replies"]:
        v = which.get((r.enrollment_id, step)) if _is_real(r) and step is not None else None
        if v:
            replied[(step, v)].add(r.enrollment_id)
    out: dict[int, list[dict]] = {}
    for step in sorted({k[0] for k in sent}):
        rows = [{"variant": v, "sent": sent.get((step, v), 0), "replied": len(replied.get((step, v), set())),
                 "reply_rate": _rate(len(replied.get((step, v), set())), sent.get((step, v), 0)), "winner": False}
                for v in ("A", "B")]
        if all(x["sent"] >= MIN_SENT_FOR_BEST for x in rows) and rows[0]["reply_rate"] != rows[1]["reply_rate"]:
            max(rows, key=lambda x: x["reply_rate"])["winner"] = True
        out[step] = rows
    return out


def _is_real(r) -> bool:
    return r.kind == "reply" and r.classification != "out_of_office"


def _totals(raw: dict) -> dict:
    sent = len(raw["sent"])
    contacted = len({m.enrollment_id for m in raw["sent"]})
    real = [r for r, _ in raw["replies"] if _is_real(r)]
    replied = len({r.enrollment_id or r.id for r in real})
    by_class = defaultdict(set)
    for r in real:
        label = r.classification if r.classification in ("interested", "not_interested", "unsubscribe") else "other"
        by_class[label].add(r.enrollment_id or r.id)
    ooo = len({r.enrollment_id or r.id for r, _ in raw["replies"] if not _is_real(r)})
    bounced = len(raw["bounces"])
    return {"sent": sent, "contacted": contacted, "replied": replied, "reply_rate": _rate(replied, contacted),
            "interested": len(by_class["interested"]), "not_interested": len(by_class["not_interested"]),
            "unsubscribe_requests": len(by_class["unsubscribe"]), "other_replies": len(by_class["other"]),
            "out_of_office": ooo, "bounced": bounced, "bounce_rate": _rate(bounced, sent),
            "unsubscribed": len(raw["unsubs"]), "unsubscribe_rate": _rate(len(raw["unsubs"]), contacted)}


def results(db: Session, ctx, days: int = 30, sequence_id: str | None = None) -> dict:
    ctx.require(Perm.OUTREACH_READ)
    from app.services.outreach.service import _gate

    _gate(db, ctx)
    if days not in PERIODS:
        days = 30
    app_id = ctx.application_id
    seq = None
    if sequence_id:
        seq = db.get(OutreachSequence, sequence_id)
        if seq is None or seq.application_id != app_id:
            raise NotFound("Sequence not found")
    tz = _tz(db, app_id)
    start, end, first, last = _bounds(db, ctx, days, sequence_id, tz)
    raw = _collect(db, app_id, sequence_id, start, end)
    totals = _totals(raw)

    previous = None
    if days:
        p_start = start - timedelta(days=days)
        previous = _totals(_collect(db, app_id, sequence_id, p_start, start))

    # Every day of the period, empty days included, so gaps are visible.
    sent_by_day: dict[date, int] = defaultdict(int)
    replies_by_day: dict[date, int] = defaultdict(int)
    for m in raw["sent"]:
        sent_by_day[_local_day(m.sent_at, tz)] += 1
    for r, _ in raw["replies"]:
        if _is_real(r):
            replies_by_day[_local_day(r.received_at, tz)] += 1
    daily = []
    d = first
    while d <= last:
        daily.append({"date": d.isoformat(), "sent": sent_by_day.get(d, 0), "replies": replies_by_day.get(d, 0)})
        d += timedelta(days=1)

    # Steps: which email in the sequence gets answered.
    step_sent: dict[int, int] = defaultdict(int)
    step_replied: dict[int, set] = defaultdict(set)
    step_bounced: dict[int, int] = defaultdict(int)
    for m in raw["sent"]:
        step_sent[m.step] += 1
    for r, step in raw["replies"]:
        if _is_real(r) and step is not None:
            step_replied[step].add(r.enrollment_id or r.id)
    for b in raw["bounces"]:
        step_bounced[b.step] += 1
    variants = _variants(db, raw)
    seq_steps = (seq.steps or []) if seq else []
    n_steps = max([len(seq_steps), *[s + 1 for s in step_sent], *[s + 1 for s in step_replied]] or [0])
    steps = []
    for i in range(n_steps):
        st = seq_steps[i] if i < len(seq_steps) and isinstance(seq_steps[i], dict) else {}
        subject = (st.get("subject") or "").strip() if seq else ""
        steps.append({"step": i + 1, "subject": subject or None, "sent": step_sent.get(i, 0),
                      "replied": len(step_replied.get(i, set())), "bounced": step_bounced.get(i, 0),
                      "reply_rate": _rate(len(step_replied.get(i, set())), step_sent.get(i, 0)),
                      "subject_b": ((st.get("subject_b") or "").strip() or None) if seq else None,
                      "variants": variants.get(i)})
    eligible = [s for s in steps if s["sent"] >= MIN_SENT_FOR_BEST and s["replied"]]
    best = max(eligible, key=lambda s: (s["reply_rate"], s["sent"]))["step"] if eligible else None

    # Sequences: all of them, busiest first (only the chosen one when filtered).
    seq_rows = list(db.scalars(select(OutreachSequence).where(OutreachSequence.application_id == app_id)
                               .order_by(OutreachSequence.created_at.desc())))
    per_seq: dict[str, dict] = {}
    for s in seq_rows:
        if sequence_id and s.id != sequence_id:
            continue
        sub = {"sent": [m for m in raw["sent"] if m.sequence_id == s.id],
               "bounces": [b for b in raw["bounces"] if b.sequence_id == s.id],
               "replies": [(r, st) for r, st in raw["replies"] if r.sequence_id == s.id],
               "unsubs": [u for u in raw["unsubs"] if u.sequence_id == s.id]}
        t = _totals(sub)
        per_seq[s.id] = {"id": s.id, "name": s.name, "status": s.status, "steps": len(s.steps or []), **t}
    sequences = sorted(per_seq.values(), key=lambda x: (-x["sent"], -x["replied"], x["name"].lower()))

    # Mailboxes: volume and bounce health (bounces hurt every later email from that address).
    mb_rows = list(db.scalars(select(OutreachMailbox).where(OutreachMailbox.application_id == app_id)
                              .order_by(OutreachMailbox.created_at)))
    mailboxes = []
    for mb in mb_rows:
        sent = sum(1 for m in raw["sent"] if m.mailbox_id == mb.id)
        bounced = sum(1 for b in raw["bounces"] if b.mailbox_id == mb.id)
        replied = len({r.enrollment_id or r.id for r, _ in raw["replies"] if _is_real(r) and r.mailbox_id == mb.id})
        rate = _rate(bounced, sent)
        health = "new" if sent < HEALTH_MIN_SENT else "good" if rate < 0.02 else "warning" if rate < 0.05 else "serious"
        if sequence_id and not sent and mb.id not in (seq.mailbox_ids or []):
            continue
        mailboxes.append({"id": mb.id, "email": mb.email, "auth_type": mb.auth_type, "status": mb.status,
                          "daily_cap": mb.daily_cap, "sent": sent, "bounced": bounced, "bounce_rate": rate,
                          "replied": replied, "health": health})

    # The latest real replies, to jump into the conversation.
    real = sorted((r for r, _ in raw["replies"] if _is_real(r)), key=lambda r: r.received_at, reverse=True)[:8]
    people: dict[str, tuple] = {}
    eids = [r.enrollment_id for r in real if r.enrollment_id]
    if eids:
        for eid, full, comp in db.execute(
                select(OutreachEnrollment.id, ProspectPerson.full_name, ProspectCompany.name)
                .join(ProspectPerson, ProspectPerson.id == OutreachEnrollment.person_id)
                .join(ProspectCompany, ProspectCompany.id == OutreachEnrollment.company_id)
                .where(OutreachEnrollment.id.in_(eids))):
            people[eid] = (full, comp)
    names = {s.id: s.name for s in seq_rows}
    recent = [{"id": r.id, "received_at": r.received_at, "classification": r.classification or "other",
               "subject": r.subject, "thread_id": r.thread_id,
               "name": people.get(r.enrollment_id, (None, None))[0] or r.from_email,
               "company": people.get(r.enrollment_id, (None, None))[1],
               "sequence": names.get(r.sequence_id)} for r in real]

    return {"days": days, "from": first.isoformat(), "to": last.isoformat(), "timezone": str(tz.key),
            "sequence": {"id": seq.id, "name": seq.name} if seq else None,
            "totals": totals, "previous": previous, "daily": daily, "steps": steps, "best_step": best,
            "sequences": sequences, "mailboxes": mailboxes, "recent_replies": recent,
            "opens_tracked": False}
