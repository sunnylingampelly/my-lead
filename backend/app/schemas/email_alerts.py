from pydantic import BaseModel, ConfigDict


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
    billing: bool | None = None
