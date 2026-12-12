"""My day: one list of what the signed-in person should do today, in the application's time zone.

* Tasks assigned to them: overdue, then due today.
* Their agenda: today's confirmed bookings they host (with the join link, and whether "Running late" can be sent) and
  video meetings they host that aren't tied to a booking.
* Deals they own that are going cold (no activity past the stage's limit).
* New leads assigned to them in the last 24 hours.
Each list is short (the full lists are on their own pages); `counts` gives the totals."""
from datetime import timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.permissions import Perm
from app.models import Contact, CrmTask, Deal, PipelineStage
from app.models.booking import Booking, BookingPage
from app.models.meetings import Meeting
from app.services.crm.common import contact_name
from app.services.crm.work import tasks_out
from app.utils.time import utcnow

LEAD_STAGES = ("subscriber", "lead", "mql", "sql")


def _local_day(ctx):
    try:
        tz = ZoneInfo(getattr(ctx.application, "timezone", None) or "UTC")
    except Exception:  # noqa: BLE001 - unknown zone names fall back to UTC
        tz = ZoneInfo("UTC")
    local = utcnow().astimezone(tz)
    start = local.replace(hour=0, minute=0, second=0, microsecond=0)
    utc = utcnow().tzinfo
    return start.astimezone(utc), (start + timedelta(days=1)).astimezone(utc), tz


def my_day(db: Session, ctx) -> dict:
    from app.services.booking.service import meeting_url
    from app.services.meetings.rooms import join_url

    ctx.require(Perm.CRM_READ)
    me, app_id, now = ctx.user.id, ctx.application_id, utcnow()
    day_start, day_end, tz = _local_day(ctx)

    open_mine = select(CrmTask).where(CrmTask.application_id == app_id, CrmTask.assignee_id == me,
                                      CrmTask.status == "open")
    overdue = list(db.scalars(open_mine.where(CrmTask.due_at < now).order_by(CrmTask.due_at).limit(15)))
    today = list(db.scalars(open_mine.where(CrmTask.due_at >= now, CrmTask.due_at < day_end)
                            .order_by(CrmTask.due_at).limit(15)))

    agenda = []
    for b, page in db.execute(select(Booking, BookingPage).join(BookingPage, BookingPage.id == Booking.page_id).where(
            Booking.application_id == app_id, Booking.host_id == me, Booking.status == "confirmed",
            Booking.start_at >= day_start, Booking.start_at < day_end).order_by(Booking.start_at)):
        agenda.append({"kind": "booking", "id": b.id, "title": f"{page.name} with {b.name}", "start": b.start_at,
                       "end": b.end_at, "contact_id": b.contact_id, "join_url": meeting_url(b),
                       "can_run_late": bool(b.email) and now - timedelta(hours=1) <= b.start_at
                       <= now + timedelta(hours=3), "past": b.end_at < now})
    for m in db.scalars(select(Meeting).where(
            Meeting.application_id == app_id, Meeting.host_id == me, Meeting.booking_id.is_(None),
            Meeting.status.in_(("scheduled", "live")), Meeting.scheduled_start >= day_start,
            Meeting.scheduled_start < day_end)):
        agenda.append({"kind": "meeting", "id": m.id, "title": m.title, "start": m.scheduled_start,
                       "end": m.scheduled_end, "contact_id": m.contact_id, "join_url": join_url(m),
                       "can_run_late": False, "past": bool(m.scheduled_end and m.scheduled_end < now),
                       "live": m.status == "live"})
    agenda.sort(key=lambda x: x["start"])

    cold_q = select(Deal, PipelineStage.name).join(PipelineStage, PipelineStage.id == Deal.stage_id).where(
        Deal.application_id == app_id, Deal.owner_id == me, Deal.status == "open", Deal.rotting_since.is_not(None))
    cold = [{"id": d.id, "title": d.title, "stage": stage, "amount": float(d.amount or 0), "currency": d.currency,
             "idle_days": max(0, (now - d.last_activity_at).days) if d.last_activity_at else None}
            for d, stage in db.execute(cold_q.order_by(Deal.last_activity_at).limit(8))]

    new_q = select(Contact).where(Contact.application_id == app_id, Contact.owner_id == me,
                                  Contact.lifecycle_stage.in_(LEAD_STAGES),
                                  Contact.created_at >= now - timedelta(hours=24))
    leads = [{"id": c.id, "name": contact_name(c), "email": c.email, "phone": c.phone, "created_at": c.created_at,
              "lead_score": c.lead_score}
             for c in db.scalars(new_q.order_by(Contact.created_at.desc()).limit(10))]

    def count(q) -> int:
        return db.scalar(select(func.count()).select_from(q.subquery())) or 0

    return {
        "date": day_start.astimezone(tz).date().isoformat(), "timezone": str(tz),
        "overdue": tasks_out(db, overdue), "today": tasks_out(db, today), "agenda": agenda,
        "deals_going_cold": cold, "new_leads": leads,
        "counts": {"overdue": count(open_mine.where(CrmTask.due_at < now)),
                   "today": count(open_mine.where(CrmTask.due_at >= now, CrmTask.due_at < day_end)),
                   "agenda": len(agenda), "deals_going_cold": count(cold_q), "new_leads": count(new_q)},
    }
