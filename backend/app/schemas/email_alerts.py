from pydantic import BaseModel, ConfigDict, Field


class EmailAlertCategoryOut(BaseModel):
    key: str
    label: str
    description: str
    enabled: bool


class EmailAlertPrefsOut(BaseModel):
    categories: list[EmailAlertCategoryOut]


class EmailAlertPrefsUpdate(BaseModel):
    """Partial update: only the categories sent change. Unknown categories are rejected."""

    model_config = ConfigDict(extra="forbid")

    leads: bool | None = None
    tasks: bool | None = None
    chat: bool | None = None
    privacy: bool | None = None
    billing: bool | None = None


class PushStatusOut(BaseModel):
    """Web push: whether the platform has it set up, the key browsers subscribe with, and the user's categories."""

    configured: bool
    public_key: str | None
    categories: list[EmailAlertCategoryOut]


class PushPrefsUpdate(EmailAlertPrefsUpdate):
    """Partial update of the push categories (same keys as email alerts)."""


class PushSubscriptionKeys(BaseModel):
    p256dh: str = Field(min_length=20, max_length=255)
    auth: str = Field(min_length=8, max_length=64)


class PushSubscriptionIn(BaseModel):
    """The browser's PushSubscription.toJSON() (expirationTime is ignored)."""

    endpoint: str = Field(min_length=10, max_length=1024)
    keys: PushSubscriptionKeys


class PushUnsubscribeIn(BaseModel):
    endpoint: str = Field(min_length=10, max_length=1024)
