"""CRM reports for one pipeline, in that pipeline's currency: weighted forecast by close month,
win/loss analysis with lost reasons, stage conversion, owner leaderboard and headline numbers.
Deals in another currency are counted separately and left out of money totals."""
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.permissions import Perm
from app.models import CrmActivity, CrmTask, Deal, DealStageHistory, LostReason, PipelineStage
from app.services.crm.common import ensure_defaults, user_ref, users_by_id
from app.services.crm.deals import _pipeline, _stages, effective_probability
from app.services.visibility import own_records_user, require_all_records, scoped
from app.utils.time import utcnow


def _d(v) -> Decimal:
    return Decimal(str(v or 0)).quantize(Decimal("0.01"))


def _month(d: date) -> str:
    return f"{d.year:04d}-{d.month:02d}"


def _add_months(d: date, n: int) -> date:
    m = d.month - 1 + n
    return date(d.year + m // 12, m % 12 + 1, 1)


def forecast(db: Session, ctx, pipeline_id: str | None, months: int = 6, owner_id: str | None = None) -> dict:
    ctx.require(Perm.CRM_READ)
    ensure_defaults(db, ctx)
    p = _pipeline(db, ctx, pipeline_id)
    stages = {s.id: s for s in _stages(db, p.id)}
    q = scoped(select(Deal).where(Deal.application_id == ctx.application_id, Deal.pipeline_id == p.id), ctx, Deal)
    if owner_id:
        q = q.where(Deal.owner_id == (ctx.user.id if owner_id == "me" else owner_id))
    today = utcnow().date()
    first = date(today.year, today.month, 1)
    keys = [_month(_add_months(first, i)) for i in range(months)]
    rows = {k: {"month": k, "deals": 0, "total": Decimal(0), "weighted": Decimal(0), "won": Decimal(0),
                "commit": Decimal(0), "best_case": Decimal(0)} for k in keys}
    overdue = {"deals": 0, "total": Decimal(0), "weighted": Decimal(0)}
    undated = {"deals": 0, "total": Decimal(0), "weighted": Decimal(0)}
    other_currency = 0
    for d in db.scalars(q.where(Deal.status.in_(("open", "won")))):
        if d.currency != p.currency:
            other_currency += 1
            continue
        amount = _d(d.amount)
        if d.status == "won":
            if d.closed_at and _month(d.closed_at.date()) in rows:
                rows[_month(d.closed_at.date())]["won"] += amount
            continue
        prob = effective_probability(d, stages[d.stage_id])
        weighted = _d(amount * prob / 100)
        if d.expected_close_date is None:
            bucket = undated
        elif d.expected_close_date < first:
            bucket = overdue
        else:
            bucket = rows.get(_month(d.expected_close_date))
            if bucket is None:
                continue
            # Commit = likely to close (>= 75%), best case = everything still open in the month.
            if prob >= 75:
                bucket["commit"] += amount
            bucket["best_case"] += amount
        bucket["deals"] += 1
        bucket["total"] += amount
        bucket["weighted"] += weighted
    return {"pipeline_id": p.id, "currency": p.currency, "months": list(rows.values()), "overdue": overdue,
            "no_close_date": undated, "other_currency_deals": other_currency}


def win_loss(db: Session, ctx, pipeline_id: str | None, days: int = 90) -> dict:
    ctx.require(Perm.CRM_READ)
    ensure_defaults(db, ctx)
    p = _pipeline(db, ctx, pipeline_id)
    since = utcnow() - timedelta(days=days)
    closed = list(db.scalars(scoped(select(Deal).where(
        Deal.application_id == ctx.application_id, Deal.pipeline_id == p.id, Deal.status.in_(("won", "lost")),
        Deal.closed_at >= since), ctx, Deal)))
    won = [d for d in closed if d.status == "won"]
    lost = [d for d in closed if d.status == "lost"]
    reasons = {r.id: r.name for r in db.scalars(select(LostReason).where(
        LostReason.application_id == ctx.application_id))}
    by_reason: dict[str, dict] = defaultdict(lambda: {"count": 0, "amount": Decimal(0)})
    for d in lost:
        r = by_reason[reasons.get(d.lost_reason_id or "", "No reason")]
        r["count"] += 1
        r["amount"] += _d(d.amount) if d.currency == p.currency else 0
    won_amount = sum((_d(d.amount) for d in won if d.currency == p.currency), Decimal(0))
    cycles = [(d.closed_at - d.created_at).days for d in won if d.closed_at]
    return {"pipeline_id": p.id, "currency": p.currency, "days": days, "won": len(won), "lost": len(lost),
            "win_rate": round(100 * len(won) / len(closed), 1) if closed else None,
            "won_amount": won_amount, "average_won_amount": _d(won_amount / len(won)) if won else Decimal(0),
            "average_cycle_days": round(sum(cycles) / len(cycles), 1) if cycles else None,
            "lost_reasons": sorted(({"reason": k, **v} for k, v in by_reason.items()), key=lambda x: -x["count"])}


def stage_conversion(db: Session, ctx, pipeline_id: str | None, days: int = 90) -> dict:
    """For deals created in the period: how many reached each stage, and the average days spent there."""
    ctx.require(Perm.CRM_READ)
    ensure_defaults(db, ctx)
    p = _pipeline(db, ctx, pipeline_id)
    stages = _stages(db, p.id)
    since = utcnow() - timedelta(days=days)
    deal_ids = scoped(select(Deal.id).where(Deal.application_id == ctx.application_id, Deal.pipeline_id == p.id,
                                            Deal.created_at >= since), ctx, Deal)
    spent = dict(db.execute(select(DealStageHistory.from_stage_id, func.avg(DealStageHistory.seconds_in_previous))
                            .where(DealStageHistory.deal_id.in_(deal_ids), DealStageHistory.from_stage_id.is_not(None))
                            .group_by(DealStageHistory.from_stage_id)).all())
    # Ordered funnel: open stages, then Won. A deal counts as having reached every stage up to the
    # furthest one it ever entered (deals can skip stages or be created part-way along).
    funnel = [s for s in stages if s.kind == "open"] + [s for s in stages if s.kind == "won"]
    index = {s.id: i for i, s in enumerate(funnel)}
    furthest: dict[str, int] = {}
    for deal_id, to_stage in db.execute(select(DealStageHistory.deal_id, DealStageHistory.to_stage_id).where(
            DealStageHistory.deal_id.in_(deal_ids))).all():
        i = index.get(to_stage)
        if i is not None:
            furthest[deal_id] = max(furthest.get(deal_id, -1), i)
    created = db.scalar(select(func.count()).select_from(deal_ids.subquery())) or 0
    out = []
    for i, st in enumerate(funnel):
        reached = sum(1 for f in furthest.values() if f >= i)
        base = created if i == 0 else out[i - 1]["reached"]
        out.append({"stage_id": st.id, "name": st.name, "kind": st.kind, "reached": reached,
                    "conversion": round(100 * reached / base, 1) if base else None,
                    "average_days": round(float(spent[st.id]) / 86400, 1) if spent.get(st.id) else None})
    return {"pipeline_id": p.id, "days": days, "created": created, "stages": out}


def leaderboard(db: Session, ctx, pipeline_id: str | None, days: int = 30) -> dict:
    ctx.require(Perm.CRM_READ)
    ensure_defaults(db, ctx)
    p = _pipeline(db, ctx, pipeline_id)
    since = utcnow() - timedelta(days=days)
    stats: dict[str, dict] = defaultdict(lambda: {"won": 0, "won_amount": Decimal(0), "lost": 0, "open": 0,
                                                  "open_amount": Decimal(0), "activities": 0, "tasks_done": 0})
    for d in db.scalars(scoped(select(Deal).where(Deal.application_id == ctx.application_id,
                                                  Deal.pipeline_id == p.id, Deal.owner_id.is_not(None)), ctx, Deal)):
        s = stats[d.owner_id]
        same = d.currency == p.currency
        if d.status == "open":
            s["open"] += 1
            s["open_amount"] += _d(d.amount) if same else 0
        elif d.closed_at and d.closed_at >= since:
            s[d.status] += 1
            if d.status == "won" and same:
                s["won_amount"] += _d(d.amount)
    for uid, n in db.execute(select(CrmActivity.actor_user_id, func.count()).where(
            CrmActivity.application_id == ctx.application_id, CrmActivity.type != "system",
            CrmActivity.occurred_at >= since, CrmActivity.actor_user_id.is_not(None))
            .group_by(CrmActivity.actor_user_id)).all():
        stats[uid]["activities"] = n
    for uid, n in db.execute(select(CrmTask.assignee_id, func.count()).where(
            CrmTask.application_id == ctx.application_id, CrmTask.status == "done", CrmTask.completed_at >= since,
            CrmTask.assignee_id.is_not(None)).group_by(CrmTask.assignee_id)).all():
        stats[uid]["tasks_done"] = n
    mine = own_records_user(ctx)
    if mine is not None:  # a sales rep sees only their own numbers, not the team's
        stats = {uid: s for uid, s in stats.items() if uid == mine}
    users = users_by_id(db, stats)
    rows = [{"owner": user_ref(users.get(uid)), **s} for uid, s in stats.items() if uid in users]
    rows.sort(key=lambda r: (-r["won_amount"], -r["won"], -r["activities"]))
    return {"pipeline_id": p.id, "currency": p.currency, "days": days, "rows": rows}


def overview(db: Session, ctx, pipeline_id: str | None) -> dict:
    ctx.require(Perm.CRM_READ)
    ensure_defaults(db, ctx)
    p = _pipeline(db, ctx, pipeline_id)
    stages = {s.id: s for s in db.scalars(select(PipelineStage).where(PipelineStage.pipeline_id == p.id))}
    open_deals = [d for d in db.scalars(scoped(select(Deal).where(
        Deal.application_id == ctx.application_id, Deal.pipeline_id == p.id, Deal.status == "open"), ctx, Deal))
                  if d.currency == p.currency]
    month_start = utcnow().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    won_month = db.execute(scoped(select(func.count(), func.coalesce(func.sum(Deal.amount), 0)).where(
        Deal.application_id == ctx.application_id, Deal.pipeline_id == p.id, Deal.status == "won",
        Deal.currency == p.currency, Deal.closed_at >= month_start), ctx, Deal)).one()
    wl = win_loss(db, ctx, p.id, 90)
    return {"pipeline_id": p.id, "currency": p.currency, "open_deals": len(open_deals),
            "open_amount": sum((_d(d.amount) for d in open_deals), Decimal(0)),
            "weighted_amount": sum((_d(_d(d.amount) * effective_probability(d, stages[d.stage_id]) / 100)
                                    for d in open_deals), Decimal(0)),
            "rotting_deals": sum(1 for d in open_deals if d.rotting_since is not None),
            "won_this_month": won_month[0], "won_amount_this_month": _d(won_month[1]),
            "win_rate_90d": wl["win_rate"], "average_cycle_days": wl["average_cycle_days"]}


# ------------------------------------------------------------------ lead sources (attribution)

NO_CAMPAIGN = "(no campaign)"


def _channel(contact_source: str | None, import_id: str | None, form_name: str | None,
             bot_name: str | None) -> str:
    """How the lead was captured, when no UTM source is known."""
    if form_name:
        return f"Form: {form_name}"
    if bot_name:
        return f"Chatbot: {bot_name}"
    src = (contact_source or "").strip()
    if import_id or src.lower() == "import":
        return "Import"
    if not src or src.lower() == "manual":
        return "Manual"
    return src


def _attribution(db: Session, app_id: str, contact_ids: set[str]) -> dict[str, dict]:
    """First touch per contact: the earliest form submission, else the chat visitor. UTM source wins over the
    capture channel; the campaign is utm_campaign from either."""
    from app.models import ChatBot, ChatVisitor, Contact, LeadForm, LeadFormSubmission

    ids = sorted(contact_ids)
    forms: dict[str, tuple[str, dict]] = {}
    chats: dict[str, tuple[str, dict]] = {}
    contacts: dict[str, tuple[str | None, str | None]] = {}
    for i in range(0, len(ids), 1000):
        chunk = ids[i:i + 1000]
        for cid, src, imp in db.execute(select(Contact.id, Contact.source, Contact.created_via_import_id).where(
                Contact.application_id == app_id, Contact.id.in_(chunk))).all():
            contacts[cid] = (src, imp)
        for cid, name, utm in db.execute(
                select(LeadFormSubmission.contact_id, LeadForm.name, LeadFormSubmission.utm)
                .join(LeadForm, LeadForm.id == LeadFormSubmission.form_id)
                .where(LeadFormSubmission.application_id == app_id, LeadFormSubmission.contact_id.in_(chunk))
                .order_by(LeadFormSubmission.created_at)).all():
            forms.setdefault(cid, (name, utm or {}))
        for cid, name, utm in db.execute(
                select(ChatVisitor.contact_id, ChatBot.name, ChatVisitor.utm)
                .join(ChatBot, ChatBot.id == ChatVisitor.bot_id)
                .where(ChatVisitor.application_id == app_id, ChatVisitor.contact_id.in_(chunk))
                .order_by(ChatVisitor.first_seen_at)).all():
            chats.setdefault(cid, (name, utm or {}))
    out = {}
    for cid in ids:
        src, imp = contacts.get(cid, (None, None))
        form, chat = forms.get(cid), chats.get(cid)
        utms = [u for u in ((form or ("", {}))[1], (chat or ("", {}))[1]) if isinstance(u, dict)]
        utm_source = next((str(u["utm_source"]).strip().lower()[:100] for u in utms
                           if str(u.get("utm_source") or "").strip()), None)
        campaign = next((str(u["utm_campaign"]).strip()[:120] for u in utms
                         if str(u.get("utm_campaign") or "").strip()), None)
        channel = _channel(src, imp, form[0] if form else None, chat[0] if chat else None)
        out[cid] = {"source": utm_source or channel, "kind": "utm" if utm_source else "channel",
                    "channel": channel, "campaign": campaign}
    return out


def lead_sources(db: Session, ctx, start: date | None = None, end: date | None = None,
                 group_by: str = "source") -> dict:
    """New contacts created in the range, and deals won in the range, grouped by where the lead came from:
    utm_source when known, else the capture channel (form, chatbot, import, manual...); or by utm_campaign.
    Days are in the application's timezone. Won value is in the default pipeline's currency."""
    from app.models import Contact
    from app.services.analytics import _bounds, _offset_minutes, _range

    ctx.require(Perm.CRM_READ)
    ensure_defaults(db, ctx)
    currency = _pipeline(db, ctx, None).currency
    tz = ctx.application.timezone if ctx.application else "UTC"
    start, end = _range(start, end, tz)
    lo, hi = _bounds(start, end, _offset_minutes(tz))
    app_id = ctx.application_id
    new_ids = list(db.scalars(scoped(select(Contact.id).where(
        Contact.application_id == app_id, Contact.created_at >= lo, Contact.created_at < hi), ctx, Contact)))
    won = db.execute(scoped(select(Deal.id, Deal.contact_id, Deal.amount, Deal.currency, Deal.source).where(
        Deal.application_id == app_id, Deal.status == "won", Deal.closed_at >= lo, Deal.closed_at < hi),
        ctx, Deal)).all()
    attr = _attribution(db, app_id, set(new_ids) | {d.contact_id for d in won if d.contact_id})

    def key_of(a: dict | None, deal_source: str | None = None) -> tuple[str, str]:
        if a is None:  # a deal with no contact
            return (deal_source or "No contact", "deal") if group_by == "source" else (NO_CAMPAIGN, "campaign")
        if group_by == "campaign":
            return a["campaign"] or NO_CAMPAIGN, "campaign"
        return a["source"], a["kind"]

    rows: dict[str, dict] = {}

    def row(key: str, kind: str) -> dict:
        return rows.setdefault(key, {"key": key, "kind": kind, "leads": 0, "won_deals": 0,
                                     "won_value": Decimal(0)})

    for cid in new_ids:
        row(*key_of(attr.get(cid)))["leads"] += 1
    other_currency = 0
    for d in won:
        r = row(*key_of(attr.get(d.contact_id) if d.contact_id else None, d.source))
        r["won_deals"] += 1
        if d.currency == currency:
            r["won_value"] += _d(d.amount)
        else:
            other_currency += 1
    total_leads = len(new_ids)
    out = sorted(rows.values(), key=lambda r: (-r["leads"], -r["won_value"], -r["won_deals"], r["key"].lower()))
    for r in out:
        r["share"] = round(100 * r["leads"] / total_leads, 1) if total_leads else None
        r["conversion"] = round(100 * r["won_deals"] / r["leads"], 1) if r["leads"] else None
    return {"start": start.isoformat(), "end": end.isoformat(), "timezone": tz, "group_by": group_by,
            "currency": currency, "rows": out,
            "totals": {"leads": total_leads, "won_deals": len(won),
                       "won_value": sum((r["won_value"] for r in out), Decimal(0))},
            "other_currency_deals": other_currency}


def lead_sources_csv(db: Session, ctx, start: date | None, end: date | None, group_by: str = "source") -> str:
    import csv
    import io

    from app.services.billing import plans

    plans.require_feature(db, ctx.organization_id, "analytics_export")
    require_all_records(ctx, "export reports")
    data = lead_sources(db, ctx, start, end, group_by)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([group_by, "kind", "new_leads", "share_of_leads_pct", "won_deals", f"won_value_{data['currency']}"])
    for r in data["rows"]:
        key = r["key"]
        if key[:1] in ("=", "+", "-", "@", "\t", "\r"):
            key = "'" + key  # spreadsheet formula injection
        w.writerow([key, r["kind"], r["leads"], "" if r["share"] is None else r["share"], r["won_deals"],
                    r["won_value"]])
    t = data["totals"]
    w.writerow(["total", "", t["leads"], "", t["won_deals"], t["won_value"]])
    return buf.getvalue()
