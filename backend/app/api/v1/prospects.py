"""Prospecting: searches (ideal-customer profiles), found companies with the source of every value, decision
makers, free email checks, CSV/Excel exports, erasure, do-not-contact, and adding prospects to the CRM. Scoped to
/apps/{app_id}/prospects. Discovery and crawling run as Celery tasks on the "prospects" queue."""
from typing import Literal

from fastapi import APIRouter, Depends, Query, Response, status

from app.api.deps import DB, AppCtx, not_own_records_role
from app.core.permissions import Perm
from app.models.prospects import ProspectCompany
from app.schemas.prospects import Erase, ExcludeCompany, ExclusionCreate, SearchCreate, SearchPrompt, SearchUpdate
from app.services.prospects import service, understand
from app.tasks.prospects import run_search_task

# Prospecting spends the wallet and finds new companies for the whole team: not for sales reps.
router = APIRouter(prefix="/apps/{app_id}/prospects", tags=["Prospects"], dependencies=[Depends(not_own_records_role)])


@router.get("/meta")
def prospects_meta(ctx: AppCtx, db: DB):
    return service.meta(db, ctx)


@router.post("/understand")
def understand_prompt(body: SearchPrompt, ctx: AppCtx, db: DB):
    """Fill the New search form from a sentence. Searches nothing; may charge a small AI fee (see the service)."""
    out = understand.understand(db, ctx, body.text)
    db.commit()
    return out


@router.get("/searches")
def list_searches(ctx: AppCtx, db: DB):
    return service.list_searches(db, ctx)


@router.post("/searches", status_code=status.HTTP_201_CREATED)
def create_search(body: SearchCreate, ctx: AppCtx, db: DB):
    s = service.create_search(db, ctx, body)
    db.commit()
    if body.run_now:
        run_search_task.delay(s.id)
        db.expire_all()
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
def run_search(search_id: str, ctx: AppCtx, db: DB):
    s = service.start_run(db, ctx, search_id)
    db.commit()
    run_search_task.delay(s.id)
    return {"status": "started"}


@router.get("/companies")
def list_companies(ctx: AppCtx, db: DB, page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100),
                   search_id: str | None = None, q: str | None = Query(None, max_length=80),
                   status_: str | None = Query(None, alias="status"), min_score: int | None = Query(None, ge=0, le=100),
                   email: str | None = None, signal: str | None = Query(None, max_length=40)):
    return service.list_companies(db, ctx, page=page, page_size=page_size, search_id=search_id, q=q, status=status_,
                                  min_score=min_score, email=email, signal=signal)


@router.get("/companies/export")
def export_companies(ctx: AppCtx, db: DB, format: Literal["csv", "xlsx"] = "csv", search_id: str | None = None,
                     q: str | None = Query(None, max_length=80), status_: str | None = Query(None, alias="status"),
                     min_score: int | None = Query(None, ge=0, le=100), email: str | None = None,
                     signal: str | None = Query(None, max_length=40)):
    """Every matching company (up to 10,000) with sources and data licences."""
    from app.services import audit_service
    from app.services.billing import plans
    from app.services.prospects import export

    ctx.require(Perm.PROSPECTS_READ)
    ctx.require(Perm.AUDIENCE_EXPORT)
    plans.require_feature(db, ctx.organization_id, "prospects")
    stmt = service.companies_query(ctx, search_id=search_id, q=q, status=status_, min_score=min_score, email=email,
                                   signal=signal)
    rows = list(db.scalars(stmt.order_by(ProspectCompany.fit_score.desc(), ProspectCompany.created_at.desc())
                           .limit(export.MAX_ROWS)))
    audit_service.record(db, "prospects.exported", actor_user_id=ctx.user.id if ctx.user else None,
                         organization_id=ctx.organization_id, application_id=ctx.application_id,
                         target_type="prospect_company", target_id=None,
                         summary=f"Exported {len(rows)} prospect companies ({format})")
    db.commit()
    if format == "xlsx":
        return Response(export.to_xlsx(db, rows),
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": 'attachment; filename="prospects.xlsx"'})
    return Response(export.to_csv(db, rows), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="prospects.csv"'})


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


@router.post("/companies/{company_id}/erase", status_code=status.HTTP_204_NO_CONTENT)
def erase_company(company_id: str, body: Erase, ctx: AppCtx, db: DB):
    service.erase_company(db, ctx, company_id, body.suppress)
    db.commit()


@router.post("/people/{person_id}/erase", status_code=status.HTTP_204_NO_CONTENT)
def erase_person(person_id: str, body: Erase, ctx: AppCtx, db: DB):
    service.erase_person(db, ctx, person_id, body.suppress)
    db.commit()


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
    ctx.require(Perm.PROSPECTS_WRITE)
    service.delete_exclusion(db, ctx, exclusion_id)
    db.commit()
