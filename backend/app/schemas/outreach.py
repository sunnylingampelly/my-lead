"""Outreach request bodies: mailboxes, sequences, adding prospects, review edits."""
import re
from typing import Literal

from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator

Security = Literal["ssl", "starttls"]
Provider = Literal["gmail", "zoho_in", "zoho_com", "outlook", "hostinger", "godaddy", "custom"]
HOST_RE = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$")
HM_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def _host(v: str | None) -> str | None:
    if v is None:
        return v
    v = v.strip().lower().rstrip(".")
    if not HOST_RE.match(v):
        raise ValueError("Enter a server name like smtp.example.com")
    return v


class MailboxServer(BaseModel):
    smtp_host: str = Field(max_length=253)
    smtp_port: int = 465
    smtp_security: Security = "ssl"
    imap_host: str = Field(max_length=253)
    imap_port: int = 993
    imap_security: Security = "ssl"

    @field_validator("smtp_host", "imap_host")
    @classmethod
    def _hosts(cls, v: str | None) -> str | None:
        return _host(v)

    @field_validator("smtp_port")
    @classmethod
    def _smtp_port(cls, v: int) -> int:
        if v not in (465, 587, 25, 2525):
            raise ValueError("SMTP port must be 465, 587, 25 or 2525")
        return v

    @field_validator("imap_port")
    @classmethod
    def _imap_port(cls, v: int) -> int:
        if v not in (993, 143):
            raise ValueError("IMAP port must be 993 or 143")
        return v


class MailboxTest(MailboxServer):
    provider: Provider = "custom"
    email: EmailStr
    username: str | None = Field(default=None, max_length=254)  # defaults to the email address
    password: str = Field(min_length=1, max_length=500)


class MailboxCreate(MailboxTest):
    from_name: str = Field(min_length=1, max_length=120)
    daily_cap: int = Field(default=30, ge=1, le=100)
    warmup: bool = True
    min_delay_seconds: int = Field(default=120, ge=60, le=1800)
    max_delay_seconds: int = Field(default=360, ge=60, le=1800)
    signature: str | None = Field(default=None, max_length=2000)
    footer: str | None = Field(default=None, max_length=1000)
    skip_test: bool = False  # tests run unless the person explicitly saves without

    @model_validator(mode="after")
    def _delays(self):
        if self.max_delay_seconds < self.min_delay_seconds:
            raise ValueError("The longest gap must be at least the shortest gap")
        return self


class MailboxUpdate(BaseModel):
    from_name: str | None = Field(default=None, min_length=1, max_length=120)
    provider: Provider | None = None
    smtp_host: str | None = Field(default=None, max_length=253)
    smtp_port: int | None = None
    smtp_security: Security | None = None
    imap_host: str | None = Field(default=None, max_length=253)
    imap_port: int | None = None
    imap_security: Security | None = None
    username: str | None = Field(default=None, max_length=254)
    password: str | None = Field(default=None, min_length=1, max_length=500)  # only to replace it
    daily_cap: int | None = Field(default=None, ge=1, le=100)
    warmup: bool | None = None
    min_delay_seconds: int | None = Field(default=None, ge=60, le=1800)
    max_delay_seconds: int | None = Field(default=None, ge=60, le=1800)
    signature: str | None = Field(default=None, max_length=2000)
    footer: str | None = Field(default=None, max_length=1000)
    status: Literal["active", "paused"] | None = None
    forward_replies: bool | None = None  # Google sign-in mailboxes: a copy of each reply to the Gmail address

    @field_validator("smtp_host", "imap_host")
    @classmethod
    def _hosts(cls, v: str | None) -> str | None:
        return _host(v)

    @field_validator("smtp_port")
    @classmethod
    def _smtp_port(cls, v: int | None) -> int | None:
        if v is not None and v not in (465, 587, 25, 2525):
            raise ValueError("SMTP port must be 465, 587, 25 or 2525")
        return v

    @field_validator("imap_port")
    @classmethod
    def _imap_port(cls, v: int | None) -> int | None:
        if v is not None and v not in (993, 143):
            raise ValueError("IMAP port must be 993 or 143")
        return v


class Step(BaseModel):
    subject: str = Field(default="", max_length=300)  # empty on a follow-up: replies in the same thread
    subject_b: str = Field(default="", max_length=300)  # A/B test: half the people get this subject instead
    body: str = Field(min_length=1, max_length=10_000)
    delay_days: int = Field(default=3, ge=0, le=60)


class SequenceSettings(BaseModel):
    steps: list[Step] | None = Field(default=None, max_length=10)
    mailbox_ids: list[str] | None = Field(default=None, max_length=20)
    timezone: str | None = Field(default=None, max_length=64)
    send_days: list[int] | None = Field(default=None, max_length=7)
    window_start: str | None = None
    window_end: str | None = None
    include_guessed: bool | None = None
    review_first: bool | None = None
    ai_classify: bool | None = None
    footer: str | None = Field(default=None, max_length=1000)

    @field_validator("send_days")
    @classmethod
    def _days(cls, v: list[int] | None) -> list[int] | None:
        if v is None:
            return v
        days = sorted({int(d) for d in v})
        if not days or any(d < 0 or d > 6 for d in days):
            raise ValueError("Choose at least one day")
        return days

    @field_validator("window_start", "window_end")
    @classmethod
    def _hm(cls, v: str | None) -> str | None:
        if v is not None and not HM_RE.match(v):
            raise ValueError("Use HH:MM (24-hour)")
        return v


class SequenceCreate(SequenceSettings):
    name: str = Field(min_length=1, max_length=120)


class SequenceUpdate(SequenceSettings):
    name: str | None = Field(default=None, min_length=1, max_length=120)


class Launch(BaseModel):
    acknowledge: bool = False


class AddProspects(BaseModel):
    person_ids: list[str] = Field(default_factory=list, max_length=1000)
    company_ids: list[str] = Field(default_factory=list, max_length=1000)
    search_id: str | None = Field(default=None, max_length=36)  # every company found by a search
    all_people: bool = False  # every person with an email at each company, not only the best address
    dry_run: bool = False


class EnrollmentUpdate(BaseModel):
    personal_line: str | None = Field(default=None, max_length=300)
    subject: str | None = Field(default=None, max_length=300)  # step 1 for this prospect (review)
    body: str | None = Field(default=None, max_length=10_000)


class ApproveAll(BaseModel):
    enrollment_ids: list[str] | None = Field(default=None, max_length=1000)  # None = everyone waiting


class OAuthStart(BaseModel):
    mailbox_id: str | None = Field(default=None, max_length=36)  # reconnect this mailbox (same account)
