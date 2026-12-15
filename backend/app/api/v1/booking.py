"""Booking pages (appointment scheduling) and their bookings. Scoped to /apps/{app_id}/bookings."""
from typing import Literal

from fastapi import APIRouter, Query, Response, status
from pydantic import BaseModel, Field

from app.api.deps import DB, AppCtx
from app.core.permissions import Perm
from app.schemas.booking import BookingOut, BookingPageCreate, BookingPageOut, BookingPageUpdate, BookingStatusIn
from app.services.booking import service

router = APIRouter(prefix="/apps/{app_id}/bookings", tags=["Booking pages"])


@router.get("/pages", response_model=list[BookingPageOut])
def list_pages(ctx: AppCtx, db: DB):
    return service.list_pages(db, ctx)


@router.get("/meta")
def booking_meta(ctx: AppCtx, db: DB):
    return service.meta(db, ctx)


@router.post("/pages", response_model=BookingPageOut, status_code=status.HTTP_201_CREATED)
def create_page(body: BookingPageCreate, ctx: AppCtx, db: DB):
    p = service.create_page(db, ctx, body.name)
    db.commit()
    return service.to_out(db, p)


@router.get("/pages/{page_id}", response_model=BookingPageOut)
def get_page(page_id: str, ctx: AppCtx, db: DB):
    ctx.require(Perm.BOOKINGS_READ)
    return service.to_out(db, service.get_page(db, ctx, page_id))


@router.patch("/pages/{page_id}", response_model=BookingPageOut)
def update_page(page_id: str, body: BookingPageUpdate, ctx: AppCtx, db: DB):
    p = service.update_page(db, ctx, page_id, body)
    db.commit()
    return service.to_out(db, p)


@router.delete("/pages/{page_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_page(page_id: str, ctx: AppCtx, db: DB):
    service.delete_page(db, ctx, page_id)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("", response_model=list[BookingOut])
def list_bookings(ctx: AppCtx, db: DB, page_id: str | None = Query(None, max_length=36),
                  status_: Literal["confirmed", "cancelled", "rescheduled", "no_show", "completed"] | None =
                  Query(None, alias="status"), when: Literal["upcoming", "past", "all"] = "upcoming",
                  host_id: str | None = Query(None, max_length=36), contact_id: str | None = Query(None, max_length=36),
                  limit: int = Query(200, ge=1, le=500)):
    return service.list_bookings(db, ctx, page_id=page_id, status=status_, when=when, host_id=host_id,
                                 contact_id=contact_id, limit=limit)


@router.get("/{booking_id}", response_model=BookingOut)
def get_booking(booking_id: str, ctx: AppCtx, db: DB):
    # CRM access alone opens a booking from a contact's page (sales reps: only bookings they can see).
    ctx.require(Perm.BOOKINGS_READ if ctx.has(Perm.BOOKINGS_READ) else Perm.CRM_READ)
    return service.one_out(db, service.get_booking(db, ctx, booking_id))


class RunningLateIn(BaseModel):
    minutes: int = Field(ge=5, le=30)


@router.post("/{booking_id}/running-late", response_model=BookingOut)
def running_late(booking_id: str, body: RunningLateIn, ctx: AppCtx, db: DB):
    """Tell the guest by email that you're running late."""
    b = service.running_late(db, ctx, booking_id, body.minutes)
    db.commit()
    from app.tasks.booking import send_booking_email
    from app.workers.dispatch import dispatch

    dispatch(send_booking_email, b.id, "running_late", body.minutes)
    return service.one_out(db, b)


@router.post("/{booking_id}/status", response_model=BookingOut)
def set_status(booking_id: str, body: BookingStatusIn, ctx: AppCtx, db: DB):
    b, email = service.set_status(db, ctx, booking_id, body)
    db.commit()
    if email:
        from app.tasks.booking import send_booking_email
        from app.workers.dispatch import dispatch

        dispatch(send_booking_email, b.id, "cancelled")
    if b.status == "cancelled":
        from app.services.calendar import events as calendar_events

        calendar_events.queue(db, b)
    return service.one_out(db, b)
