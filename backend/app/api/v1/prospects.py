"""Prospecting: searches (ideal-customer profiles), found companies, decision makers, email verification,
do-not-contact, and adding prospects to the CRM. Scoped to /apps/{app_id}/prospects."""
from fastapi import APIRouter, BackgroundTasks, Depends, Query, status

from app.api.deps import DB, AppCtx, not_own_records_role
from app.core.permissions import Perm
from app.schemas.prospects import ExcludeCompany, ExclusionCreate, SearchCreate, SearchUpdate
from app.services.prospects import engine, service

# Prospecting spends the wallet and finds new companies for the whole team: not for sales reps.
router = APIRouter(prefix="/apps/{app_id}/prospects", tags=["Prospects"], dependencies=[Depends(not_own_records_role)])


@router.get("/meta")
def prospects_meta(ctx: AppCtx, db: DB):
    return service.meta(db, ctx)


@router.get("/searches")
def list_searches(ctx: AppCtx, db: DB):
    return service.list_searches(db, ctx)


@router.post("/searches", status_code=status.HTTP_201_CREATED)
def create_search(body: SearchCreate, ctx: AppCtx, db: DB, tasks: BackgroundTasks):
    s = service.create_search(db, ctx, body)
    db.commit()
    if body.run_now:
        tasks.add_task(engine.run_now, s.id)
    return service.search_out(db, s)


@router.patch("/searches/{search_id}")
def update_search(search_id: str, body: SearchUpdate, ctx: AppCtx, db: DB):
    s = service.update_search(db, ctx, search_id, body)
    db.commit()
    return service.search_out(db, s)


@router.delete("/searches/{search_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_search(search_id: str, ctx: AppCtx, db: DB):
    service.delete_search(db, ctx, search_id)
    db.commit()


@router.post("/searches/{search_id}/run", status_code=status.HTTP_202_ACCEPTED)
def run_search(search_id: str, ctx: AppCtx, db: DB, tasks: BackgroundTasks):
    s = service.start_run(db, ctx, search_id)
    db.commit()
    tasks.add_task(engine.run_now, s.id)
    return {"status": "started"}


@router.get("/companies")
def list_companies(ctx: AppCtx, db: DB, page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100),
                   search_id: str | None = None, q: str | None = Query(None, max_length=80),
                   status_: str | None = Query(None, alias="status"), min_score: int | None = Query(None, ge=0, le=100),
                   email: str | None = None, signal: str | None = Query(None, max_length=40)):
    return service.list_companies(db, ctx, page=page, page_size=page_size, search_id=search_id, q=q, status=status_,
                                  min_score=min_score, email=email, signal=signal)


@router.get("/companies/{company_id}")
def get_company(company_id: str, ctx: AppCtx, db: DB):
    return service.get_company(db, ctx, company_id)


@router.post("/companies/{company_id}/research")
def research_company(company_id: str, ctx: AppCtx, db: DB):
    c = service.research_again(db, ctx, company_id)
    db.commit()
    return service.get_company(db, ctx, c.id)


@router.post("/companies/{company_id}/exclude")
def exclude_company(company_id: str, body: ExcludeCompany, ctx: AppCtx, db: DB):
    c = service.exclude_company(db, ctx, company_id, body.reason)
    db.commit()
    return service.get_company(db, ctx, c.id)


@router.post("/companies/{company_id}/promote")
def promote_company(company_id: str, ctx: AppCtx, db: DB):
    out = service.promote_company(db, ctx, company_id)
    db.commit()
    return out


@router.post("/people/{person_id}/verify")
def verify_person(person_id: str, ctx: AppCtx, db: DB):
    p = service.verify_person(db, ctx, person_id)
    db.commit()
    return service.person_out(p)


@router.get("/exclusions")
def list_exclusions(ctx: AppCtx, db: DB):
    return service.list_exclusions(db, ctx)


@router.post("/exclusions", status_code=status.HTTP_201_CREATED)
def add_exclusion(body: ExclusionCreate, ctx: AppCtx, db: DB):
    r = service.add_exclusion(db, ctx, body.value, body.reason)
    db.commit()
    return {"id": r.id, "kind": r.kind, "value": r.value, "reason": r.reason, "created_at": r.created_at}


@router.delete("/exclusions/{exclusion_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_exclusion(exclusion_id: str, ctx: AppCtx, db: DB):
    ctx.require(Perm.CRM_WRITE)
    service.delete_exclusion(db, ctx, exclusion_id)
    db.commit()
