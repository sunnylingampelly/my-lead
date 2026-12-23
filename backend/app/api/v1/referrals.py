"""Refer & earn: an organization's referral link and the referrals it brought (services/referrals.py), and the
public check the sign-up page makes on a `?ref=` code."""
from fastapi import APIRouter, Depends, Path

from app.api.deps import DB, OrgCtx
from app.core.rate_limit import rate_limit
from app.services import referrals

router = APIRouter(tags=["Referrals"])


@router.get("/organizations/{organization_id}/referrals")
def overview(ctx: OrgCtx, db: DB):
    out = referrals.overview(db, ctx)
    db.commit()  # the code is made the first time the page opens
    return out


@router.get("/public/referrals/{code}", dependencies=[Depends(rate_limit("public_referral", 30))])
def public_code(db: DB, code: str = Path(min_length=1, max_length=32)):
    return referrals.public_info(db, code)
