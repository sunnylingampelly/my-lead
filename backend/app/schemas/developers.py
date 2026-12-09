"""Developers settings (API keys, webhook endpoints) and the public REST API's request bodies."""
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.audience import ContactStatus, Lifecycle
from app.schemas.crm import DealCreate, DealUpdate

Scope = Literal["read", "write"]


# ------------------------------------------------------------------ settings (signed-in app)

class ApiKeyCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    scopes: list[Scope] = Field(default_factory=lambda: ["read"], min_length=1, max_length=2)


class ApiKeyUpdate(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class ApiKeyOut(BaseModel):
    id: str
    name: str
    key_prefix: str
    scopes: list[str]
    last_used_at: datetime | None
    revoked_at: datetime | None
    created_at: datetime
    created_by: str | None = None


class ApiKeyCreated(ApiKeyOut):
    # The full key. Returned once, here; only a hash is stored.
    key: str


class WebhookEndpointCreate(BaseModel):
    url: str = Field(min_length=8, max_length=2000)
    events: list[str] = Field(min_length=1, max_length=20)
    description: str | None = Field(default=None, max_length=200)
    enabled: bool = True


class WebhookEndpointUpdate(BaseModel):
    url: str | None = Field(default=None, min_length=8, max_length=2000)
    events: list[str] | None = Field(default=None, min_length=1, max_length=20)
    description: str | None = Field(default=None, max_length=200)
    enabled: bool | None = None


class WebhookEndpointOut(BaseModel):
    id: str
    url: str
    description: str | None
    events: list[str]
    enabled: bool
    # Only for people who can manage webhooks.
    secret: str | None
    failure_count: int
    disabled_reason: str | None
    last_success_at: datetime | None
    last_failure_at: datetime | None
    created_at: datetime
    updated_at: datetime


class WebhookDeliveryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    event_id: str
    event_type: str
    status: str
    attempts: int
    next_attempt_at: datetime | None
    last_attempt_at: datetime | None
    response_status: int | None
    response_body: str | None
    error: str | None
    duration_ms: int | None
    is_test: bool
    payload: dict
    created_at: datetime


class WebhookTestIn(BaseModel):
    event: str | None = Field(default=None, max_length=40)


# ------------------------------------------------------------------ public REST API bodies

_Tags = list[str]


def _clean_tags(v: list[str] | None) -> list[str] | None:
    if v is None:
        return v
    out = [t.strip()[:60] for t in v if t and t.strip()]
    return list(dict.fromkeys(out))


class PublicConsent(BaseModel):
    """Marketing consent collected by your system. Only ever grants; never assumed."""

    model_config = ConfigDict(extra="forbid")

    email: bool = False
    voice: bool = False
    source: str | None = Field(default=None, max_length=255)
    evidence: str | None = Field(default=None, max_length=2000)


class PublicContactFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    first_name: str | None = Field(default=None, max_length=100)
    last_name: str | None = Field(default=None, max_length=100)
    email: str | None = Field(default=None, max_length=320)
    phone: str | None = Field(default=None, max_length=40)
    phone_country: str | None = Field(default=None, min_length=2, max_length=2)
    company: str | None = Field(default=None, max_length=200)
    country: str | None = Field(default=None, max_length=60)
    state: str | None = Field(default=None, max_length=100)
    city: str | None = Field(default=None, max_length=100)
    postal_code: str | None = Field(default=None, max_length=20)
    source: str | None = Field(default=None, max_length=60)
    timezone: str | None = Field(default=None, max_length=64)
    attributes: dict[str, Any] | None = None
    company_id: str | None = Field(default=None, max_length=36)
    owner_id: str | None = Field(default=None, max_length=36)
    lifecycle_stage: Lifecycle | None = None
    tags: _Tags | None = Field(default=None, max_length=50)
    consent: PublicConsent | None = None

    @field_validator("tags")
    @classmethod
    def _tags(cls, v):
        return _clean_tags(v)


class PublicContactUpsert(PublicContactFields):
    """Create a contact, or update the one with the same email or phone (the application's identity rule)."""


class PublicContactUpdate(PublicContactFields):
    status: ContactStatus | None = None


class PublicTagsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tags: _Tags = Field(min_length=1, max_length=50)

    @field_validator("tags")
    @classmethod
    def _tags(cls, v):
        return _clean_tags(v)


class PublicNoteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    body: str = Field(min_length=1, max_length=20000)
    pinned: bool = False


class PublicDealCreate(DealCreate):
    model_config = ConfigDict(extra="forbid")


class PublicDealUpdate(DealUpdate):
    """Update fields and/or move the deal: a Won or Lost stage closes it (Lost needs lost_reason_id)."""

    model_config = ConfigDict(extra="forbid")

    stage_id: str | None = Field(default=None, max_length=36)
    lost_reason_id: str | None = Field(default=None, max_length=36)
    lost_note: str | None = Field(default=None, max_length=500)


class PublicTaskCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    type: Literal["call", "email", "meeting", "follow_up", "todo"] = "todo"
    priority: Literal["low", "normal", "high"] = "normal"
    due_at: datetime | None = None
    notes: str | None = Field(default=None, max_length=5000)
    assignee_id: str | None = Field(default=None, max_length=36)
    contact_id: str | None = Field(default=None, max_length=36)
    deal_id: str | None = Field(default=None, max_length=36)


class PublicHookIn(BaseModel):
    """REST hook subscription (Zapier, Make): send `event` to `target_url`."""

    target_url: str = Field(min_length=8, max_length=2000)
    event: str = Field(min_length=3, max_length=40)
    source: str | None = Field(None, max_length=40)


class PublicListMembersIn(BaseModel):
    contact_ids: list[str] = Field(min_length=1, max_length=500)


class PublicBookingCancelIn(BaseModel):
    reason: str | None = Field(None, max_length=500)
    notify_visitor: bool = True
