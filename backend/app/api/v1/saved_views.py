"""Saved views for the Leads and Deals lists (/apps/{app_id}/views). See services/saved_views.py."""
from typing import Literal

from fastapi import APIRouter, Query, status
from pydantic import BaseModel, Field

from app.api.deps import DB, AppCtx
from app.services import saved_views as views

router = APIRouter(prefix="/apps/{app_id}/views", tags=["Saved views"])


class ViewIn(BaseModel):
    page: Literal["leads", "deals"]
    name: str = Field(max_length=200)
    query: str = Field("", max_length=4000)
    shared: bool = False


class ViewUpdate(BaseModel):
    name: str | None = Field(None, max_length=200)
    query: str | None = Field(None, max_length=4000)
    shared: bool | None = None


@router.get("")
def list_views(ctx: AppCtx, db: DB, page: str = Query(..., max_length=20)):
    return views.list_views(db, ctx, page)


@router.post("", status_code=status.HTTP_201_CREATED)
def create_view(body: ViewIn, ctx: AppCtx, db: DB):
    v = views.create(db, ctx, page=body.page, name=body.name, query=body.query, shared=body.shared)
    db.commit()
    return views.out(db, ctx, v)


@router.patch("/{view_id}")
def update_view(view_id: str, body: ViewUpdate, ctx: AppCtx, db: DB):
    v = views.update(db, ctx, view_id, name=body.name, query=body.query, shared=body.shared)
    db.commit()
    return views.out(db, ctx, v)


@router.delete("/{view_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_view(view_id: str, ctx: AppCtx, db: DB):
    views.delete(db, ctx, view_id)
    db.commit()
