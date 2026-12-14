"""Lead sources (inbound lead webhooks): API shapes."""
import re
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

LeadSourceKind = Literal["generic", "facebook", "google_ads", "justdial", "indiamart", "99acres", "magicbricks", "housing",
                         "zapier"]
# Where an incoming field can go. "attr:<key>" (a custom field) is accepted as well.
MAPPING_TARGETS = ("first_name", "last_name", "full_name", "email", "phone", "company", "city", "state", "country",
                   "postal_code", "message", "tag", "note", "ignore")
_KEY = re.compile(r"^[a-z0-9_.]{1,80}$")
_ATTR = re.compile(r"^attr:[A-Za-z0-9_]{1,60}$")


def norm_key(k: Any) -> str:
    """Incoming field names compare case-insensitively, with spaces and punctuation as underscores."""
    return re.sub(r"[^a-z0-9.]+", "_", str(k).strip().lower()).strip("_")[:80]


def clean_mapping(v: dict | None) -> dict[str, str]:
    out: dict[str, str] = {}
    for k, t in (v or {}).items():
        key = norm_key(k)
        target = str(t or "").strip()
        if not key:
            continue
        if not _KEY.match(key):
            raise ValueError(f"Invalid field name “{str(k)[:40]}”")
        if target not in MAPPING_TARGETS and not _ATTR.match(target):
            raise ValueError(f"Invalid destination for “{key}”")
        out[key] = target
    if len(out) > 100:
        raise ValueError("Map at most 100 fields")
    return out


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LeadSourceCreate(_Strict):
    name: str = Field(min_length=1, max_length=120)
    kind: LeadSourceKind = "generic"


class LeadSourceUpdate(_Strict):
    name: str | None = Field(None, min_length=1, max_length=120)
    enabled: bool | None = None
    field_mapping: dict[str, str] | None = None
    tag_ids: list[str] | None = Field(None, max_length=20)
    owner_id: str | None = None
    clear_owner: bool = False
    notify_user_ids: list[str] | None = Field(None, max_length=50)
    verify_key: str | None = Field(None, max_length=100)

    @field_validator("field_mapping")
    @classmethod
    def _mapping(cls, v):
        return None if v is None else clean_mapping(v)

    @field_validator("name")
    @classmethod
    def _name(cls, v):
        if v is not None and not v.strip():
            raise ValueError("Enter a name")
        return v.strip() if v else v


class SampleLeadIn(_Strict):
    # A sample payload to run through the source as if it had been posted. Empty: a built-in sample.
    payload: dict[str, Any] | None = None


class PullSettingsIn(_Strict):
    """IndiaMART sources: the Lead Manager CRM key (Pull API) and the automatic pull switch."""
    key: str | None = Field(None, max_length=200)
    enabled: bool | None = None
    clear_key: bool = False

    @field_validator("key")
    @classmethod
    def _key(cls, v):
        if v is None:
            return None
        v = v.strip()
        if not re.fullmatch(r"[A-Za-z0-9+/=_.\-]{16,200}", v):
            raise ValueError("That doesn't look like an IndiaMART CRM key. Copy the whole key from Lead Manager.")
        return v


class PullRunIn(_Strict):
    # Fetch the last 7 days (IndiaMART's longest window) instead of from where the last pull stopped.
    backfill: bool = False


class PullOut(BaseModel):
    has_key: bool
    key_hint: str | None  # "••••abcd"; only for people who can manage lead sources
    enabled: bool
    status: Literal["ok", "error", "rate_limited", "paused"] | None
    error: str | None
    last_pulled_at: datetime | None
    pulled_until: datetime | None
    next_pull_at: datetime | None
    interval_minutes: int


class LeadSourceOut(BaseModel):
    id: str
    name: str
    kind: str
    enabled: bool
    # The webhook URL and Google key are secrets: only people who can manage lead sources see them.
    url: str | None
    verify_key: str | None
    field_mapping: dict[str, str]
    tag_ids: list[str]
    owner_id: str | None
    notify_user_ids: list[str]
    last_received_at: datetime | None
    received_count: int
    error_count: int
    created_at: datetime
    updated_at: datetime
    # IndiaMART sources only: pulling leads with the CRM key.
    pull: PullOut | None = None
    # Facebook & Instagram lead ads sources only: the connected Facebook Page (services/lead_sources/facebook.py).
    facebook: dict | None = None


class PullRunOut(BaseModel):
    status: Literal["ok", "error", "rate_limited", "paused"]
    message: str
    created: int
    updated: int
    duplicates: int
    failed: int
    source: LeadSourceOut


class DeliveryOut(BaseModel):
    id: str
    status: Literal["ok", "error", "rejected"]
    message: str | None
    outcome: str | None
    is_test: bool
    payload: Any
    contact_id: str | None
    contact_name: str | None = None
    created_at: datetime


class SampleLeadOut(BaseModel):
    delivery: DeliveryOut
