from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.schemas.forms import http_url

Purpose = Literal["marketing_email", "marketing_calls", "whatsapp", "processing_for_service"]


class PrivacySettingsUpdate(BaseModel):
    notice_url: str | None = Field(None, max_length=500)
    notice_text: str | None = Field(None, max_length=2000)
    notice_version: str | None = Field(None, max_length=40)
    contact_name: str | None = Field(None, max_length=120)
    contact_email: str | None = Field(None, max_length=320)
    request_due_days: int | None = Field(None, ge=1, le=90)
    retention_enabled: bool | None = None
    retention_months: int | None = Field(None, ge=1, le=120)

    @field_validator("notice_url")
    @classmethod
    def _url(cls, v):
        return http_url(v, "Privacy notice link")

    @field_validator("contact_email")
    @classmethod
    def _email(cls, v):
        v = (v or "").strip()
        if v and ("@" not in v or " " in v):
            raise ValueError("Enter a valid email address")
        return v or None


class ConsentEventOut(BaseModel):
    id: str
    purpose: str
    purpose_label: str
    action: str
    source: str
    source_ref: str | None
    source_label: str | None
    notice_version: str | None
    consent_text: str | None
    user_agent: str | None
    ip_recorded: bool
    actor_type: str
    actor_name: str | None
    created_at: datetime


class RequestStatusIn(BaseModel):
    status: Literal["open", "in_progress", "completed", "rejected"]
    note: str | None = Field(None, max_length=5000)


class RequestNoteIn(BaseModel):
    note: str = Field(min_length=1, max_length=1000)


class FulfilErasureIn(BaseModel):
    confirm: str = Field("", max_length=20)


class StaffRequestIn(BaseModel):
    """A request received another way (email, phone, letter), logged by the team."""
    contact_id: str | None = Field(None, max_length=36)
    kind: Literal["access", "correction", "erasure", "grievance", "nomination", "withdrawal"]
    message: str | None = Field(None, max_length=5000)


class PortalStartIn(BaseModel):
    identifier: str = Field(min_length=3, max_length=320)


class PortalVerifyIn(BaseModel):
    verification_id: str = Field(min_length=1, max_length=36)
    code: str = Field(min_length=4, max_length=12)


class PortalWithdrawIn(BaseModel):
    purpose: Purpose


class PortalRequestIn(BaseModel):
    kind: Literal["correction", "erasure", "grievance", "nomination"]
    message: str | None = Field(None, max_length=5000)


BreachCategory = Literal["contact", "email", "phone", "financial", "identity", "credentials", "health", "children",
                         "messages", "other"]


class BreachIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(None, max_length=10000)
    detected_at: datetime | None = None  # when you became aware (default: now)
    occurred_at: datetime | None = None
    data_categories: list[BreachCategory] = Field(default_factory=list, max_length=10)
    people_affected: int | None = Field(None, ge=0, le=1_000_000_000)
    consequences: str | None = Field(None, max_length=5000)
    measures: str | None = Field(None, max_length=5000)


class BreachUpdate(BaseModel):
    title: str | None = Field(None, min_length=1, max_length=200)
    description: str | None = Field(None, max_length=10000)
    detected_at: datetime | None = None
    occurred_at: datetime | None = None
    data_categories: list[BreachCategory] | None = Field(None, max_length=10)
    people_affected: int | None = Field(None, ge=0, le=1_000_000_000)
    consequences: str | None = Field(None, max_length=5000)
    measures: str | None = Field(None, max_length=5000)


class BreachStepIn(BaseModel):
    step: Literal["contained", "principals_notified", "board_notified", "board_report", "closed"]
    done: bool = True
