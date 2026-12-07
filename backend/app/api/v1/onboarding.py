"""First-run onboarding: "What do you sell?", the industry setup pack, sample data, and hiding the getting-started
checklist. Scoped to /apps/{app_id}/onboarding."""
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.api.deps import DB, AppCtx
from app.services.onboarding import service

router = APIRouter(prefix="/apps/{app_id}", tags=["Onboarding"])

Item = Literal["pipeline", "contact_fields", "form", "chatbot", "booking_page", "workflows", "lead_sources"]


class ApplyIn(BaseModel):
    industry: str = Field(min_length=1, max_length=30)
    items: list[Item] = Field(default_factory=list, max_length=10)
    website: str | None = Field(default=None, max_length=255)  # for the chatbot, when the organization has none
    sample_data: bool = False


class HiddenIn(BaseModel):
    hidden: bool


@router.get("/onboarding")
def get_onboarding(ctx: AppCtx, db: DB):
    out = service.overview(db, ctx)
    db.commit()
    return out


@router.post("/onboarding/apply")
def apply_pack(body: ApplyIn, ctx: AppCtx, db: DB):
    out = service.apply(db, ctx, body.industry, list(dict.fromkeys(body.items)), website=body.website,
                        sample_data=body.sample_data)
    db.commit()
    return out


@router.post("/onboarding/sample-data")
def add_sample_data(ctx: AppCtx, db: DB):
    out = service.add_sample_data(db, ctx)
    db.commit()
    return out


@router.delete("/onboarding/sample-data")
def remove_sample_data(ctx: AppCtx, db: DB):
    out = service.remove_sample_data(db, ctx)
    db.commit()
    return out


@router.put("/dashboard/checklist/hidden")
def set_checklist_hidden(body: HiddenIn, ctx: AppCtx, db: DB):
    hidden = service.set_checklist_hidden(db, ctx, body.hidden)
    db.commit()
    return {"hidden": hidden}
