"""Booking pages and bookings: API shapes."""
import re
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

LocationType = Literal["phone", "video", "in_person", "google_meet", "teams", "zoom", "orbit_meet"]
BookingStatus = Literal["confirmed", "cancelled", "rescheduled", "no_show", "completed"]
_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$|^24:00$")
_SLUG = re.compile(r"^[a-z0-9](?:[a-z0-9-]{1,58}[a-z0-9])$")
_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")
MAX_CUSTOM_QUESTIONS = 5


def minutes(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


class TimeRange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    start: str
    end: str

    @model_validator(mode="after")
    def _check(self):
        if not _HHMM.match(self.start) or not _HHMM.match(self.end):
            raise ValueError("Use times like 09:00")
        if minutes(self.end) <= minutes(self.start):
            raise ValueError("Each time range must end after it starts")
        return self


def clean_ranges(ranges: list[TimeRange]) -> list[dict]:
    """Sorted, overlapping ranges merged."""
    out: list[list[int]] = []
    for r in sorted(ranges, key=lambda x: minutes(x.start)):
        s, e = minutes(r.start), minutes(r.end)
        if out and s <= out[-1][1]:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return [{"start": f"{s // 60:02d}:{s % 60:02d}", "end": f"{e // 60:02d}:{e % 60:02d}"} for s, e in out]


class DateOverride(BaseModel):
    model_config = ConfigDict(extra="forbid")
    date: date
    host_id: str | None = Field(default=None, max_length=36)  # None = every host on this page
    ranges: list[TimeRange] = Field(default_factory=list, max_length=12)  # empty = closed / holiday
    label: str | None = Field(default=None, max_length=80)


class CustomQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str | None = Field(default=None, max_length=24)
    label: str = Field(min_length=1, max_length=200)
    type: Literal["text", "textarea", "select"] = "text"
    required: bool = False
    options: list[str] = Field(default_factory=list, max_length=30)

    @field_validator("options")
    @classmethod
    def _opts(cls, v: list[str]) -> list[str]:
        out = []
        for o in v:
            o = (o or "").strip()[:100]
            if o and o not in out:
                out.append(o)
        return out

    @model_validator(mode="after")
    def _select_has_options(self):
        if self.type == "select" and not self.options:
            raise ValueError(f"Add options for “{self.label[:40]}”")
        return self


class MarketingConsent(BaseModel):
    """An optional, unticked checkbox asking for consent to marketing emails (recorded in the consent ledger)."""
    model_config = ConfigDict(extra="forbid")
    enabled: bool = False
    text: str = Field(default="Email me news and offers. I can unsubscribe at any time.", min_length=1,
                      max_length=300)


class Questions(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: Literal["required", "optional"] = "required"
    phone: Literal["required", "optional", "hidden"] = "optional"
    custom: list[CustomQuestion] = Field(default_factory=list, max_length=MAX_CUSTOM_QUESTIONS)
    marketing_consent: MarketingConsent = Field(default_factory=MarketingConsent)

    @model_validator(mode="after")
    def _identity(self):
        if self.email != "required" and self.phone != "required":
            raise ValueError("Ask for an email address or a phone number as required, so the booking can reach a "
                             "contact")
        return self


class BookingPageCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class BookingPageUpdate(BaseModel):
    """Every field optional (PATCH)."""

    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=120)
    slug: str | None = Field(default=None, max_length=60)
    description: str | None = Field(default=None, max_length=2000)
    duration_minutes: int | None = Field(default=None, ge=5, le=480)
    slot_interval_minutes: int | None = Field(default=None, ge=5, le=480)
    location_type: LocationType | None = None
    location_value: str | None = Field(default=None, max_length=500)
    host_ids: list[str] | None = Field(default=None, min_length=1, max_length=20)
    availability: dict[str, dict[Literal["0", "1", "2", "3", "4", "5", "6"], list[TimeRange]]] | None = None
    overrides: list[DateOverride] | None = Field(default=None, max_length=200)
    buffer_before_minutes: int | None = Field(default=None, ge=0, le=240)
    buffer_after_minutes: int | None = Field(default=None, ge=0, le=240)
    min_notice_minutes: int | None = Field(default=None, ge=0, le=60 * 24 * 30)
    max_days_ahead: int | None = Field(default=None, ge=1, le=365)
    max_per_day: int | None = Field(default=None, ge=1, le=200)
    questions: Questions | None = None
    confirmation_message: str | None = Field(default=None, max_length=2000)
    color: str | None = None
    enabled: bool | None = None
    price: float | None = Field(default=None, ge=0, le=10_000_000)

    @field_validator("slug")
    @classmethod
    def _slug(cls, v: str | None) -> str | None:
        if v is None:
            return v
        v = v.strip().lower()
        if not _SLUG.match(v) or "--" in v:
            raise ValueError("Use 3 to 60 lowercase letters, numbers and dashes (like site-visit)")
        return v

    @field_validator("color")
    @classmethod
    def _color(cls, v: str | None) -> str | None:
        if v is not None and not _COLOR.match(v):
            raise ValueError("Use a colour like #4f46e5")
        return v.lower() if v else v


class EmbedInfo(BaseModel):
    hosted_url: str
    iframe_url: str
    script_url: str
    inline: str
    popup: str


class BookingPageOut(BaseModel):
    id: str
    public_id: str
    slug: str
    name: str
    description: str | None
    duration_minutes: int
    slot_interval_minutes: int | None
    location_type: str
    location_value: str | None
    host_ids: list[str]
    availability: dict
    overrides: list
    buffer_before_minutes: int
    buffer_after_minutes: int
    min_notice_minutes: int
    max_days_ahead: int
    max_per_day: int | None
    questions: dict
    confirmation_message: str | None
    color: str
    enabled: bool
    price: float | None = None
    timezone: str
    branding: bool
    embed: EmbedInfo
    upcoming_count: int = 0
    last_booked_at: datetime | None
    created_at: datetime
    updated_at: datetime


class BookingOut(BaseModel):
    id: str
    page_id: str
    page_name: str | None = None
    contact_id: str | None
    host_id: str | None
    host_name: str | None = None
    start_at: datetime
    end_at: datetime
    status: str
    name: str
    email: str | None
    phone: str | None
    answers: dict
    visitor_timezone: str | None
    cancel_reason: str | None
    cancelled_by: str | None
    rescheduled_from_id: str | None
    rescheduled_to_id: str | None
    meeting_url: str | None = None
    payment: dict | None = None
    created_at: datetime


class BookingStatusIn(BaseModel):
    status: Literal["cancelled", "no_show", "completed", "confirmed"]
    reason: str | None = Field(default=None, max_length=500)
    notify_visitor: bool = True


# ------------------------------------------------------------------ public


class PublicBookIn(BaseModel):
    start: datetime
    timezone: str = Field(default="UTC", max_length=64)
    name: str = Field(default="", max_length=160)
    email: str | None = Field(default=None, max_length=320)
    phone: str | None = Field(default=None, max_length=40)
    phone_country: str | None = Field(default=None, max_length=2)
    answers: dict[str, str] = Field(default_factory=dict)
    render_token: str | None = Field(default=None, max_length=200)
    hp: str = Field(default="", max_length=200)  # honeypot: bots fill it
    page_url: str | None = Field(default=None, max_length=1500)
    marketing_consent: bool = False  # ticked the optional marketing checkbox


class PublicRescheduleIn(BaseModel):
    start: datetime
    timezone: str = Field(default="UTC", max_length=64)


class PublicCancelIn(BaseModel):
    reason: str | None = Field(default=None, max_length=500)
